"""Unit tests for docbuild.tasks.publish."""

import asyncio
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest

from docbuild.models.deliverable import Deliverable
from docbuild.models.doctype import Doctype
from docbuild.tasks import publish
from docbuild.tasks.publish import (
    collect_publish_paths,
    publish_deliverables,
    render_target_suffix,
    stage_server_root_files,
)
from docbuild.utils.display import ItemState, LiveProgressManager, get_live_manager
from docbuild.utils.sync import RsyncOptions


def test_render_target_suffix() -> None:
    """Verify render_target_suffix renders runtime placeholders correctly."""
    mock_d = Mock(spec=Deliverable)
    mock_d.xml.product_id = "sles"
    mock_d.xml.docset_path = "16.0"
    mock_d.xml.lang = "en-us"

    path = render_target_suffix("{product}/{docset}/{lang}", mock_d)
    assert path == Path("sles/16.0/en-us")


@pytest.mark.asyncio
async def test_stage_server_root_files_missing(tmp_path: Path) -> None:
    """Verify non-existent server root directory safely returns False."""
    res = await stage_server_root_files(tmp_path / "nonexistent", tmp_path / "target")
    assert res is False


@pytest.mark.asyncio
async def test_stage_server_root_files_success(tmp_path: Path) -> None:
    """Verify server root directory is synced to target base dir."""
    server_dir = tmp_path / "server_files"
    server_dir.mkdir()
    target_dir = tmp_path / "target"

    with patch("docbuild.tasks.publish.rsync", new_callable=AsyncMock) as mock_rsync:
        mock_rsync.return_value = Mock(returncode=0)
        res = await stage_server_root_files(server_dir, target_dir)
        assert res is True
        mock_rsync.assert_called_once()


@pytest.mark.asyncio
async def test_stage_server_root_files_failure(tmp_path: Path) -> None:
    """Verify rsync failure raises a RuntimeError."""
    server_dir = tmp_path / "server_files"
    server_dir.mkdir()
    target_dir = tmp_path / "target"

    with patch("docbuild.tasks.publish.rsync", new_callable=AsyncMock) as mock_rsync:
        mock_rsync.return_value = Mock(returncode=1, stderr="Rsync error")
        with pytest.raises(RuntimeError, match="Failed to stage server root files"):
            await stage_server_root_files(server_dir, target_dir)


@pytest.mark.asyncio
@pytest.mark.parametrize("track", [False, True])
async def test_collect_publish_paths(tmp_path: Path, track: bool) -> None:
    """Verify relative publish paths are collected based on deliverables."""
    portal_config = tmp_path / "portal.xml"
    portal_config.write_text("<portal/>", encoding="utf-8")

    doctype = Doctype.from_str("sles/16.0/en-us")
    mock_d = Mock(spec=Deliverable)
    mock_d.xml.is_dc = True
    mock_d.xml.product_id = "sles"
    mock_d.xml.docset_path = "16.0"
    mock_d.xml.lang = "en-us"
    mock_d.format = {"html": True, "pdf": False}

    target_base = tmp_path / "target"
    html_dir = target_base / "sles/16.0/en-us/html"
    html_dir.mkdir(parents=True)

    with (
        patch("docbuild.tasks.publish.parse_portal_config", new_callable=AsyncMock),
        patch.object(
            publish,
            "get_deliverable_from_doctype",
            side_effect=[[mock_d], [mock_d], []],
        ),
        LiveProgressManager(disable=True) if track else nullcontext() as manager,
    ):
        paths = await collect_publish_paths(
            portal_config=portal_config,
            doctypes=[doctype, doctype, Doctype.from_str("sles/16.0/de-de")],
            target_base_dir=target_base,
            target_dir_dyn="{product}/{docset}/{lang}",
            include_server_files=False,
        )

    assert paths == ["sles/16.0/en-us/html"]
    if track:
        (stage,) = manager.stages
        assert stage.counts == {ItemState.SUCCEEDED: 3, ItemState.SKIPPED: 1}
        assert not stage.running


async def test_collection_error(tmp_path):
    with pytest.raises(OSError), LiveProgressManager(disable=True) as manager:
        await collect_publish_paths(tmp_path / "missing.xml", [], tmp_path, "{lang}")
    (stage,) = manager.stages
    assert stage.counts == {ItemState.FAILED: 1}
    assert not stage.running
    assert get_live_manager() is None


async def test_empty_publish(tmp_path):
    portal = tmp_path / "portal.xml"
    portal.write_text("<docservconfig/>")
    with LiveProgressManager(disable=True) as manager:
        paths = await collect_publish_paths(portal, [], tmp_path, "{lang}")
        assert paths == []
        assert await publish_deliverables(tmp_path, "localhost", "/docs", paths) == 0
    (collection,) = manager.stages
    assert collection.counts == {ItemState.SUCCEEDED: 1}


@pytest.mark.parametrize("cancel", [False, True])
async def test_transfer_interruption(tmp_path, monkeypatch, cancel):
    error = asyncio.CancelledError if cancel else OSError
    file_list = None

    async def interrupt(source, dest, *, content_only, options):
        nonlocal file_list
        file_list = options.files_from
        assert file_list.read_text().splitlines() == ["first", "second"]
        (stage,) = manager.stages
        assert list(stage.running.values()) == [dest]
        assert not stage.counts
        raise error()

    monkeypatch.setattr("docbuild.tasks.publish.rsync", interrupt)
    with pytest.raises(error), LiveProgressManager(disable=True) as manager:
        await publish_deliverables(tmp_path, "localhost", "/docs", ["first", "second"])
    (stage,) = manager.stages
    assert stage.counts == ({} if cancel else {ItemState.FAILED: 1})
    assert not stage.running
    assert file_list is not None and not file_list.exists()
    assert get_live_manager() is None


@pytest.mark.asyncio
async def test_publish_deliverables(tmp_path: Path) -> None:
    """Verify rsync is called with files-from temporary file."""
    with patch("docbuild.tasks.publish.rsync", new_callable=AsyncMock) as mock_rsync:
        mock_rsync.return_value = Mock(returncode=0)
        ret = await publish_deliverables(
            target_base_dir=tmp_path,
            remote_server="doc@example.com",
            remote_path="/srv/docs",
            paths_to_sync=["sles/16.0/en-us/html"],
            rsync_options=RsyncOptions(),
        )
        assert ret == 0
        assert mock_rsync.called
        args, kwargs = mock_rsync.call_args
        assert args[0] == tmp_path
        assert args[1] == "doc@example.com:/srv/docs"
        assert kwargs["options"].files_from is not None


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("exitcode", [0, 23])
@pytest.mark.parametrize("events", [[], [14, 57, 100]])
async def test_publish_transfer_updates(tmp_path, enabled, exitcode, events):
    from io import StringIO

    from rich.console import Console

    output = StringIO()
    manager = LiveProgressManager(
        console=Console(file=output, force_terminal=True), disable=not enabled
    )
    manager.live.auto_refresh = False

    async def transfer(*args, **kwargs):
        stage = manager.stages[-1]
        if enabled:
            for percent in events:
                kwargs["on_progress"](percent)
                assert f"{percent}%  host:/docs" in output.getvalue()
                assert not stage.counts
        else:
            assert "on_progress" not in kwargs
        return Mock(returncode=exitcode, stderr="")

    with manager, patch.object(publish, "rsync", side_effect=transfer):
        result = await publish_deliverables(tmp_path, "host", "/docs", ["payload"])

    assert result == exitcode
    state = ItemState.FAILED if exitcode else ItemState.SUCCEEDED
    assert manager.stages[-1].counts == {state: 1}
    assert get_live_manager() is None
