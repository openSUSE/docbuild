"""Unit tests for build run state and outcome data models."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from lxml import etree
import pytest

from docbuild.cli.cmd_build.cmd_run import CANCELLED_EXIT_CODE, finalize_run_state
from docbuild.models.deliverable import Deliverable
from docbuild.models.run import (
    BuildRunState,
    DeliverableResult,
    DeliverableStatus,
    RunOutcome,
)
from docbuild.tasks.build.runner import (
    _register_deliverables_in_run_state,
    process_single_deliverable,
)
from docbuild.tasks.worktrees import _safe_process_one, process_with_shared_worktrees


def test_deliverable_result_creation() -> None:
    """Verify DeliverableResult stores all deliverable execution facts."""
    res = DeliverableResult(
        product="sles",
        docset="15-sp5",
        lang="en-us",
        format="html",
        status=DeliverableStatus.SUCCESS,
        dcfile="DC-sles",
        title="SLES Deployment Guide",
        repo_url="https://github.com/SUSE/doc-sles.git",
        branch="main",
        commit="abc1234",
        duration_seconds=5.42,
    )
    assert res.product == "sles"
    assert res.status == DeliverableStatus.SUCCESS
    assert res.commit == "abc1234"
    assert res.duration_seconds == 5.42


def test_build_run_state_counts_and_in_place_updates() -> None:
    """Verify state model tracks deliverable counts and preserves metadata on update."""
    now = datetime.now(UTC)
    state = BuildRunState(
        run_id=42,
        run_id_str="build-42",
        environment="default-env",
        role="production",
        start_time=now,
    )

    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.UNSTARTED,
        dcfile="DC-sles",
        title="SLES Guide",
        repo_url="https://github.com/SUSE/doc-sles.git",
        branch="main",
    )
    assert state.total_count == 1
    assert state.unstarted_count == 1

    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.SUCCESS,
        stage="complete",
        commit="deadbeef",
        duration_seconds=10.0,
    )
    assert state.total_count == 1
    assert state.unstarted_count == 0
    assert state.success_count == 1
    assert state.deliverables[0].dcfile == "DC-sles"
    assert state.deliverables[0].commit == "deadbeef"

    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="pdf",
        status=DeliverableStatus.FAILED,
        stage="daps build",
        error="Syntax error in XML",
    )
    state.record_deliverable(
        product="leap",
        docset="16.0",
        lang="en-us",
        status=DeliverableStatus.SKIPPED,
    )
    state.record_deliverable(
        product="sles-ha",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.UNSTARTED,
    )

    assert state.total_count == 4
    assert state.success_count == 1
    assert state.failed_count == 1
    assert state.skipped_count == 1
    assert state.unstarted_count == 1


def test_build_run_state_finish_and_json_roundtrip(tmp_path: Path) -> None:
    """Verify finish outcome derivation and JSON persistence/deserialization."""
    now = datetime.now(UTC)
    state = BuildRunState(
        run_id=10,
        run_id_str="build-10",
        environment="default-env",
        role="production",
        start_time=now,
        run_dir=tmp_path / "10",
    )
    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.SUCCESS,
        commit="1234567",
        duration_seconds=3.14,
    )
    state.finish()

    saved_file = state.save()
    assert saved_file == tmp_path / "10" / "run_state.json"
    loaded = BuildRunState.load(saved_file)
    assert loaded.run_id == 10
    assert loaded.environment == "default-env"
    assert loaded.overall_outcome == RunOutcome.SUCCESS
    assert loaded.deliverables[0].commit == "1234567"

    state_failed = BuildRunState(
        run_id=11,
        run_id_str="build-11",
        environment="default-env",
        role="production",
        start_time=now,
    )
    state_failed.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="pdf",
        status=DeliverableStatus.FAILED,
    )
    state_failed.finish()
    assert state_failed.overall_outcome == RunOutcome.FAILED


def test_finalize_run_state_outcomes(tmp_path: Path) -> None:
    """Verify finalize_run_state preserves CANCELLED and sets SUCCESS/FAILED."""
    now = datetime.now(UTC)

    state_cancel = BuildRunState(
        run_id=101,
        run_id_str="build-101",
        environment="default-env",
        role="testing",
        start_time=now,
        run_dir=tmp_path / "101",
    )
    finalize_run_state(state_cancel, CANCELLED_EXIT_CODE)
    assert state_cancel.overall_outcome == RunOutcome.CANCELLED
    assert (tmp_path / "101" / "run_state.json").is_file()

    state_ok = BuildRunState(
        run_id=102,
        run_id_str="build-102",
        environment="default-env",
        role="testing",
        start_time=now,
        run_dir=tmp_path / "102",
    )
    finalize_run_state(state_ok, 0)
    assert state_ok.overall_outcome == RunOutcome.SUCCESS

    state_err = BuildRunState(
        run_id=103,
        run_id_str="build-103",
        environment="default-env",
        role="testing",
        start_time=now,
        run_dir=tmp_path / "103",
    )
    finalize_run_state(state_err, 1)
    assert state_err.overall_outcome == RunOutcome.FAILED


def test_register_deliverables_in_run_state() -> None:
    """Verify pre-registration marks non-DC/disabled-format deliverables SKIPPED and enabled UNSTARTED."""
    xml = etree.fromstring(
        """
        <portal>
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="ds16" path="16.0">
              <resources>
                <git remote="https://github.com/SUSE/doc-sles.git"/>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="d-dc">
                    <dc file="DC-sles">
                      <format html="1" pdf="0"/>
                    </dc>
                  </deliverable>
                  <deliverable xml:id="d-disabled">
                    <dc file="DC-disabled">
                      <format html="0" pdf="0"/>
                    </dc>
                  </deliverable>
                  <deliverable xml:id="d-prebuilt-1" type="prebuilt">
                    <prebuilt>
                      <url format="html" href="https://example.com/1"/>
                    </prebuilt>
                  </deliverable>
                  <deliverable xml:id="d-prebuilt-2" type="prebuilt">
                    <prebuilt>
                      <url format="html" href="https://example.com/2"/>
                    </prebuilt>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    deliverables = [Deliverable(node) for node in xml.xpath("//deliverable")]
    state = BuildRunState(
        run_id=1,
        run_id_str="build-1",
        environment="default-env",
        role="production",
        start_time=datetime.now(UTC),
    )

    _register_deliverables_in_run_state(deliverables, state)
    assert state.total_count == 4
    assert state.unstarted_count == 1
    assert state.skipped_count == 3


@pytest.mark.asyncio
async def test_process_single_deliverable_records_commit_and_outcomes(
    tmp_path: Path,
) -> None:
    """Verify process_single_deliverable populates commit, timestamps, and outcomes."""
    xml = etree.fromstring(
        """
        <portal>
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="ds16" path="16.0">
              <resources>
                <git remote="https://github.com/SUSE/doc-sles.git"/>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="d1">
                    <dc file="DC-sles">
                      <format html="1" pdf="1"/>
                    </dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    d = Deliverable(xml.xpath("//deliverable")[0])
    state = BuildRunState(
        run_id=5,
        run_id_str="build-5",
        environment="default-env",
        role="production",
        start_time=datetime.now(UTC),
    )
    _register_deliverables_in_run_state([d], state)

    async def fake_build_format(
        deliv: Deliverable, fmt: str, cwd: Path, build_dir: Path, tmpl: list[str]
    ) -> tuple[bool, str]:
        if fmt == "html":
            return True, "ok"
        return False, "FOP error"

    fake_sync = Mock(returncode=0, stderr="")

    with (
        patch(
            "docbuild.tasks.build.runner.get_head_commit",
            new=AsyncMock(return_value="cafebabe1234"),
        ),
        patch(
            "docbuild.tasks.build.runner.build_format",
            side_effect=fake_build_format,
        ),
        patch(
            "docbuild.tasks.build.runner.rsync",
            new=AsyncMock(return_value=fake_sync),
        ),
        patch(
            "docbuild.tasks.build.runner.generate_llmstxt",
            new=AsyncMock(),
        ),
    ):
        build_base = tmp_path / "build"
        build_base.mkdir()
        ok, _ = await process_single_deliverable(
            d,
            tmp_path,
            build_base,
            tmp_path / "target",
            "{{lang}}/{{product}}/{{docset}}",
            {},
            run_state=state,
        )

    assert not ok
    assert state.unstarted_count == 0
    assert state.success_count == 1
    assert state.failed_count == 1
    by_fmt = {r.format: r for r in state.deliverables}
    assert by_fmt["html"].commit == "cafebabe1234"
    assert by_fmt["html"].start_time is not None
    assert by_fmt["html"].end_time is not None
    assert by_fmt["pdf"].status == DeliverableStatus.FAILED
    assert by_fmt["pdf"].stage == "daps build"
    assert by_fmt["pdf"].error == "FOP error"
    assert by_fmt["pdf"].commit == "cafebabe1234"


@pytest.mark.asyncio
async def test_worktree_failures_update_run_state_formats(tmp_path: Path) -> None:
    """Verify missing Git and execution exceptions mark pre-registered format rows FAILED."""
    mock_d = Mock(spec=Deliverable, full_id="missing:git")
    mock_d.git = None
    mock_d.xml = Mock(
        product_id="sles",
        docset_path="15",
        lang="en-us",
        dcfile="DC-sles",
        productname="SLES",
        deliverableid="d-sles",
        target_id="d-sles",
    )
    mock_d.format = {"html": True, "pdf": True}
    mock_d.branch = "main"

    state = BuildRunState(
        run_id=1,
        run_id_str="build-1",
        environment="default-env",
        role="testing",
        start_time=datetime.now(UTC),
    )
    for fmt in ("html", "pdf"):
        state.record_deliverable(
            product="sles",
            docset="15",
            lang="en-us",
            format=fmt,
            status=DeliverableStatus.UNSTARTED,
        )

    async def dummy(d: Deliverable, wt: Path) -> tuple[bool, Deliverable]:
        return True, d

    failed = await process_with_shared_worktrees(
        [mock_d],
        tmp_path,
        tmp_path,
        max_workers=2,
        semaphore=asyncio.Semaphore(2),
        process_single_func=dummy,
        run_state=state,
    )
    assert len(failed) == 1
    assert state.unstarted_count == 0
    assert state.failed_count == 2
    assert all(r.stage == "git config" for r in state.deliverables)

    async def boom(d: Deliverable, wt: Path) -> tuple[bool, Deliverable]:
        raise RuntimeError("boom")

    state2 = BuildRunState(
        run_id=2,
        run_id_str="build-2",
        environment="default-env",
        role="testing",
        start_time=datetime.now(UTC),
    )
    state2.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.UNSTARTED,
    )
    mock_d.format = {"html": True}
    ok, _ = await _safe_process_one(
        mock_d, tmp_path, asyncio.Semaphore(1), boom, run_state=state2
    )
    assert not ok
    assert state2.failed_count == 1
    assert state2.deliverables[0].stage == "build execution"


@pytest.mark.asyncio
async def test_worktree_failure_preserves_completed_formats(tmp_path: Path) -> None:
    """Verify unexpected errors fail only unstarted formats without overwriting completed ones."""
    mock_d = Mock(spec=Deliverable, full_id="sles/15/main/en-us:DC-sles")
    mock_d.git = Mock(url="https://github.com/SUSE/doc-sles.git")
    mock_d.xml = Mock(
        product_id="sles",
        docset_path="15",
        lang="en-us",
        dcfile="DC-sles",
        productname="SLES",
        target_id="d-sles",
        deliverableid="d-sles",
    )
    mock_d.format = {"html": True, "pdf": True}
    mock_d.branch = "main"

    state = BuildRunState(
        run_id=3,
        run_id_str="build-3",
        environment="default-env",
        role="testing",
        start_time=datetime.now(UTC),
    )
    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="html",
        status=DeliverableStatus.SUCCESS,
        deliverable_id="d-sles",
        dcfile="DC-sles",
    )
    state.record_deliverable(
        product="sles",
        docset="15",
        lang="en-us",
        format="pdf",
        status=DeliverableStatus.UNSTARTED,
        deliverable_id="d-sles",
        dcfile="DC-sles",
    )

    async def partial_boom(d: Deliverable, wt: Path) -> tuple[bool, Deliverable]:
        raise RuntimeError("pdf crashed")

    ok, _ = await _safe_process_one(
        mock_d, tmp_path, asyncio.Semaphore(1), partial_boom, run_state=state
    )
    assert not ok
    by_fmt = {r.format: r for r in state.deliverables}
    assert by_fmt["html"].status == DeliverableStatus.SUCCESS
    assert by_fmt["pdf"].status == DeliverableStatus.FAILED
    assert by_fmt["pdf"].stage == "build execution"


def test_build_run_state_save_is_atomic(tmp_path: Path) -> None:
    """Verify atomic save leaves no leftover temp files and preserves valid JSON."""
    run_dir = tmp_path / "1"
    state = BuildRunState(
        run_id=1,
        run_id_str="build-1",
        environment="default-env",
        role="testing",
        start_time=datetime.now(UTC),
        run_dir=run_dir,
    )
    saved = state.save()
    assert saved == run_dir / "run_state.json"
    assert [p.name for p in run_dir.iterdir()] == ["run_state.json"]
    assert BuildRunState.load(saved).run_id == 1
