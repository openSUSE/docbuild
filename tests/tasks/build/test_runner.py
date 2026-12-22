"""Unit tests for docbuild.tasks.build.runner."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
import shutil
from unittest.mock import AsyncMock, Mock, patch

from lxml import etree  # type: ignore
import pytest
import yaml

from docbuild.cli.defaults import DEFAULT_ENV_CONFIG
from docbuild.exceptions import NoDeliverablesError
from docbuild.models.deliverable import Deliverable
from docbuild.models.doctype import Doctype
from docbuild.models.run import BuildRunState, DeliverableStatus
from docbuild.tasks.build.llms.generator import (
    LLMSContribution,
    generate_llmstxt,
    load_llms_output_path_owners,
    update_llms_txt,
)
import docbuild.tasks.build.runner as build_runner
from docbuild.tasks.build.runner import (
    build_format,
    process,
    process_doctype,
    process_single_deliverable,
)
from docbuild.tasks.worktrees import process_with_shared_worktrees
from docbuild.utils.sync import RsyncOptions


class SortableMock(Mock):
    """A Mock that supports sorting by the full_id attribute."""

    def __lt__(self, other: object) -> bool:
        return str(getattr(self, "full_id", "")) < str(getattr(other, "full_id", ""))


def make_llms_build_deliverable(name: str, category: str) -> Mock:
    """Create a lightweight deliverable for isolated LLMS build tests."""
    deliverable = Mock(
        spec=Deliverable,
        full_id=f"sles/16.1/main/en-us:{name}",
        subdir="",
        format={"html": True},
        branch="main",
    )
    deliverable.xml.dcfile = f"DC-{name}"
    deliverable.xml.deliverableid = name
    deliverable.xml.target_id = name
    deliverable.xml.product_id = "sles"
    deliverable.xml.docset_path = "16.1"
    deliverable.xml.docset_version = "16.1"
    deliverable.xml.productname = "Guide"
    deliverable.xml.lang = "en-us"
    deliverable.xml.translations = {"en-us"}
    deliverable.xml.is_dc = True
    deliverable.xml.category_titles.return_value = [category]
    deliverable.xml.subdeliverables = ()
    deliverable.xml.resolved_prebuilt_html_url = None
    deliverable.xml.basefile = None
    deliverable.git = None
    deliverable.meta.rootid = None
    deliverable.make_safe_name.side_effect = lambda value: (
        str(value).replace("/", "_").replace(":", "_")
    )
    return deliverable


@pytest.fixture
def empty_xml_root() -> etree._ElementTree:
    """Return a minimal empty ElementTree."""
    return etree.ElementTree(etree.fromstring("<docservconfig/>"))


@pytest.mark.asyncio
async def test_build_format_no_dcfile(tmp_path: Path) -> None:
    """Test that missing DC file safely raises error."""
    mock_d = Mock(spec=Deliverable, full_id="test:DC")
    mock_d.xml.dcfile = None

    with pytest.raises(AssertionError, match=r"Deliverable must have a DC file\."):
        await build_format(mock_d, "html", tmp_path, tmp_path, "daps -d {dcfile} html")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("stdout", "stderr", "expected"),
    [
        ("", "Build crashed", "Build crashed"),
        ("Validation failed", "", "Validation failed"),
        (
            "Validation details\nInvalid document",
            "Build crashed",
            "Validation details\nInvalid document\nBuild crashed",
        ),
        ("", "", "No output captured."),
    ],
    ids=["stderr", "stdout", "both-streams", "no-output"],
)
async def test_build_format_failure(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    stdout: str,
    stderr: str,
    expected: str,
) -> None:
    """Include all captured DAPS diagnostics and the failure exit code."""
    mock_d = Mock(spec=Deliverable, full_id="test:DC")
    mock_d.xml.dcfile = "DC-test"
    mock_d.xml.translations = {"en-us"}

    with patch.object(build_runner, "run_command", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = Mock(returncode=1, stdout=stdout, stderr=stderr)

        success, err = await build_format(
            mock_d, "html", tmp_path, tmp_path, "daps -d {dcfile} --builddir {builddir} html"
        )
        assert success is False
        assert err == expected
        assert expected in caplog.text
        assert "exit code 1" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("translations", "expected_parameter"),
    [
        ({"en-us"}, "canonicals.hreflangs=en-us"),
        ({"en-us", "de-de"}, "'canonicals.hreflangs=de-de en-us'"),
    ],
    ids=["single-language", "multiple-languages"],
)
async def test_build_format_default_template_has_no_runtime_braces(
    translations: set[str], expected_parameter: str
) -> None:
    """Verify build templates receive runtime values."""
    mock_d = Mock(spec=Deliverable, full_id="test:DC")
    mock_d.xml.dcfile = "DC-test"
    mock_d.xml.translations = translations
    cwd = Path(".")
    build_dir = Path("build")
    template = str(DEFAULT_ENV_CONFIG["build"]["daps"]["html"]).replace(
        "{build.daps.command}", "daps"
    )

    with patch.object(build_runner, "run_command", new_callable=AsyncMock) as mock_run:
        mock_run.return_value = Mock(returncode=0, stdout="Build OK", stderr="")

        success, _ = await build_format(
            mock_d,
            "html",
            cwd,
            build_dir,
            template,
        )

    assert success is True
    mock_run.assert_awaited_once_with(
        [
            "daps",
            "--builddir",
            "build",
            "-d",
            "DC-test",
            "html",
            "--stringparam",
            expected_parameter,
        ],
        cwd=cwd,
    )


@pytest.mark.parametrize(
    "rsync_options", [None, RsyncOptions(exclude=[]), RsyncOptions(exclude=["*.tmp"])]
)
@pytest.mark.asyncio
async def test_process_single_deliverable_success(tmp_path: Path, rsync_options: RsyncOptions | None) -> None:
    """Test successful build execution and rsync for a single deliverable."""
    mock_deliverable = Mock(
        spec=Deliverable,
        full_id="sles/15:TEST",
        subdir="subdir",
        format={"html": True, "pdf": False},
        branch="main",
    )
    mock_deliverable.xml.dcfile = "DC-test"
    mock_deliverable.xml.product_id = "sles"
    mock_deliverable.xml.docset_path = "15"
    mock_deliverable.xml.lang = "en-us"
    mock_deliverable.xml.translations = {"en-us", "de-de"}
    mock_deliverable.xml.subdeliverables = ()
    mock_deliverable.xml.resolved_prebuilt_html_url = None
    mock_deliverable.xml.basefile = None
    mock_deliverable.xml.category_titles.return_value = []
    mock_deliverable.meta.rootid = None
    mock_deliverable.paths.html = None
    mock_deliverable.make_safe_name.return_value = "safe_sles_15_TEST"

    daps_tmpls = {"html": "daps -d {dcfile} --builddir {builddir} {format}"}

    with (
        patch.object(build_runner, "run_command", new_callable=AsyncMock) as mock_run,
        patch.object(build_runner, "rsync", new_callable=AsyncMock) as mock_rsync,
        patch.object(
            build_runner, "generate_llms_markdown", new_callable=AsyncMock
        ) as mock_generate_llms_markdown,
    ):
        mock_run.return_value = Mock(returncode=0, stdout="Build OK", stderr="")
        mock_rsync.return_value = Mock(returncode=0, stdout="Sync OK", stderr="")
        mock_generate_llms_markdown.return_value = LLMSContribution(
            "sles/15:TEST", ("# sles/15:TEST", "", "## Files")
        )

        success, _ = await process_single_deliverable(
            mock_deliverable,
            tmp_path,
            tmp_path,
            tmp_path / "target",
            "{{product}}/{{docset}}/{{lang}}",
            daps_tmpls,
            rsync_options=rsync_options,
            llms_exclude=["doc-gfdl-license.html"],
            llms_exclude_extra=["rh-*.html"],
        )

        assert success is True
        mock_run.assert_called_once()
        mock_rsync.assert_called_once()
        mock_generate_llms_markdown.assert_awaited_once()
        generation_call = mock_generate_llms_markdown.await_args
        assert generation_call is not None
        assert generation_call.kwargs["llms_exclude"] == ["doc-gfdl-license.html"]
        assert generation_call.kwargs["llms_exclude_extra"] == ["rh-*.html"]
        assert generation_call.kwargs["html_dir"] == Path(mock_rsync.call_args.args[0])
        assert generation_call.kwargs["deliverable_route"] == "sles/15/en-us/html"

        expected_target = tmp_path / "target/sles/15/en-us/html"
        assert expected_target.is_dir()

        # rsync still receives the build directory and the local target
        src, dest = mock_rsync.call_args.args
        src_path = Path(src)
        assert src_path.is_absolute()
        assert src_path.parts[-1].endswith("_html")
        assert dest == expected_target
        assert mock_rsync.call_args.kwargs == {"content_only": True, "options": rsync_options}


@pytest.mark.asyncio
async def test_multi_deliverable_llms_is_scoped_and_collision_safe(
    tmp_path: Path,
) -> None:
    """Keep categories and Markdown outputs distinct for shared HTML paths."""
    tmp_build_base_dir = tmp_path / "build"
    tmp_build_base_dir.mkdir()
    target_base_dir = tmp_path / "target"
    contributions: list[LLMSContribution] = []
    path_owners: dict[Path, str | None] = {}
    path_lock = asyncio.Lock()
    html_build_dirs: dict[str, Path] = {}
    active_builds = 0
    max_active_builds = 0

    async def fake_build_format(
        deliverable: Deliverable,
        fmt: str,
        cwd: Path,
        build_dir: Path,
        daps_tmpl: str,
    ) -> tuple[bool, str]:
        nonlocal active_builds, max_active_builds
        active_builds += 1
        max_active_builds = max(max_active_builds, active_builds)
        await asyncio.sleep(0.01)
        name = str(deliverable.xml.target_id)
        html_build_dirs[name] = build_dir
        (build_dir / "index.html").write_text(
            f"<html><body><h1>{name}</h1></body></html>",
            encoding="utf-8",
        )
        active_builds -= 1
        return True, "built"

    async def fake_rsync(
        source: Path,
        destination: Path,
        **kwargs: object,
    ) -> Mock:
        shutil.copytree(source, destination, dirs_exist_ok=True)
        return Mock(returncode=0, stdout="", stderr="")

    deliverables = [
        make_llms_build_deliverable("guide-a", "Category A"),
        make_llms_build_deliverable("guide-b", "Category B"),
    ]
    with (
        patch.object(build_runner, "build_format", side_effect=fake_build_format),
        patch.object(build_runner, "rsync", side_effect=fake_rsync),
    ):
        results = await asyncio.gather(
            *(
                process_single_deliverable(
                    deliverable,
                    tmp_path,
                    tmp_build_base_dir,
                    target_base_dir,
                    "{{lang}}/{{product}}/{{docset}}",
                    {},
                    llms_contributions=contributions,
                    llms_output_path_owners=path_owners,
                    llms_output_path_lock=path_lock,
                )
                for deliverable in deliverables
            )
        )
    assert all(success for success, _ in results)
    assert max_active_builds == 2

    markdown_files = list((target_base_dir / "docs").rglob("index.md"))
    assert len(markdown_files) == 2
    category_by_path = {
        yaml.safe_load(markdown.read_text().split("---")[1])["categories"][0]: (
            markdown.relative_to(target_base_dir / "docs")
        )
        for markdown in markdown_files
    }
    assert set(category_by_path) == {"Category A", "Category B"}
    common_path = Path("en-us/sles/16.1/html/index.md")
    assert common_path in category_by_path.values()
    assert any(
        Path(deliverable.make_safe_name(deliverable.full_id)) / common_path
        in category_by_path.values()
        for deliverable in deliverables
    )
    for deliverable in deliverables:
        html = (
            html_build_dirs[str(deliverable.xml.target_id)] / "index.html"
        ).read_text()
        assert 'rel="alternate"' in html
        assert "/docs/" in html
    synced_html = (target_base_dir / "en-us/sles/16.1/html/index.html").read_text()
    assert 'rel="alternate"' in synced_html
    assert "/docs/" in synced_html

    update_llms_txt(target_base_dir / "docs", contributions)
    index = (target_base_dir / "docs/llms.txt").read_text()
    for deliverable in deliverables:
        assert index.count(f"# {deliverable.full_id}\n") == 1
    assert index.count("/docs/en-us/sles/16.1/html/index.md") == 1
    assert any(
        f"/docs/{deliverable.make_safe_name(deliverable.full_id)}/" in index
        for deliverable in deliverables
    )


@pytest.mark.asyncio
async def test_partial_build_preserves_existing_markdown_path_owner(
    tmp_path: Path,
) -> None:
    """Keep an unselected deliverable's Markdown when routes collide."""
    tmp_build_base_dir = tmp_path / "build"
    tmp_build_base_dir.mkdir()
    target_base_dir = tmp_path / "target"
    llms_dest = target_base_dir / "docs"
    llms_dest.mkdir(parents=True)
    existing_index_path = llms_dest / "llms.txt"
    existing_index_path.write_text(
        "# unselected\n- [Index](/docs/en-us/sles/16.1/html/index.md)\n",
        encoding="utf-8",
    )
    existing_markdown = llms_dest / "en-us/sles/16.1/html/index.md"
    existing_markdown.parent.mkdir(parents=True)
    existing_markdown.write_text("unselected content", encoding="utf-8")
    contributions: list[LLMSContribution] = []
    path_owners = load_llms_output_path_owners(llms_dest)
    path_lock = asyncio.Lock()
    deliverable = make_llms_build_deliverable("selected", "Selected category")

    async def fake_build_format(
        d: Deliverable,
        fmt: str,
        cwd: Path,
        build_dir: Path,
        daps_tmpl: str,
    ) -> tuple[bool, str]:
        (build_dir / "index.html").write_text(
            "<html><body><h1>Selected</h1></body></html>",
            encoding="utf-8",
        )
        return True, "built"

    async def fake_rsync(
        source: Path,
        destination: Path,
        **kwargs: object,
    ) -> Mock:
        shutil.copytree(source, destination, dirs_exist_ok=True)
        return Mock(returncode=0, stdout="", stderr="")

    with (
        patch.object(build_runner, "build_format", side_effect=fake_build_format),
        patch.object(build_runner, "rsync", side_effect=fake_rsync),
    ):
        success, _ = await process_single_deliverable(
            deliverable,
            tmp_path,
            tmp_build_base_dir,
            target_base_dir,
            "{{lang}}/{{product}}/{{docset}}",
            {},
            llms_contributions=contributions,
            llms_output_path_owners=path_owners,
            llms_output_path_lock=path_lock,
        )

    assert success is True
    assert existing_markdown.read_text(encoding="utf-8") == "unselected content"
    namespaced_markdown = (
        llms_dest
        / deliverable.make_safe_name(deliverable.full_id)
        / "en-us/sles/16.1/html/index.md"
    )
    assert namespaced_markdown.is_file()
    update_llms_txt(llms_dest, contributions)
    updated_index = existing_index_path.read_text(encoding="utf-8")
    assert "# unselected\n" in updated_index
    assert f"/docs/{deliverable.make_safe_name(deliverable.full_id)}/" in updated_index


@pytest.mark.asyncio
async def test_failed_html_sync_releases_new_path_ownership(
    tmp_path: Path,
) -> None:
    """Do not publish Markdown or an index contribution when HTML sync fails."""
    tmp_build_base_dir = tmp_path / "build"
    tmp_build_base_dir.mkdir()
    target_base_dir = tmp_path / "target"
    contributions: list[LLMSContribution] = []
    html_build_dirs: list[Path] = []
    deliverable = make_llms_build_deliverable("guide", "Category")
    existing_owner_path = Path("en-us/sles/16.1/html/index.html")
    path_owners = {existing_owner_path: deliverable.full_id}
    path_lock = asyncio.Lock()
    run_state = BuildRunState(
        run_id=1,
        run_id_str="build-1",
        environment="test",
        role="test",
        start_time=datetime.now(UTC),
    )
    build_runner._register_deliverables_in_run_state([deliverable], run_state)

    async def fake_build_format(
        d: Deliverable,
        fmt: str,
        cwd: Path,
        build_dir: Path,
        daps_tmpl: str,
    ) -> tuple[bool, str]:
        html_build_dirs.append(build_dir)
        (build_dir / "index.html").write_text(
            "<html><body><h1>Guide</h1></body></html>",
            encoding="utf-8",
        )
        (build_dir / "chapter.html").write_text(
            "<html><body><h1>Chapter</h1></body></html>",
            encoding="utf-8",
        )
        return True, "built"

    async def failed_rsync(
        source: Path,
        destination: Path,
        **kwargs: object,
    ) -> Mock:
        return Mock(returncode=1, stdout="", stderr="sync failed")

    with (
        patch.object(build_runner, "build_format", side_effect=fake_build_format),
        patch.object(build_runner, "rsync", side_effect=failed_rsync),
        patch.object(build_runner, "get_head_commit", return_value="commit"),
    ):
        success, _ = await process_single_deliverable(
            deliverable,
            tmp_path,
            tmp_build_base_dir,
            target_base_dir,
            "{{lang}}/{{product}}/{{docset}}",
            {},
            llms_contributions=contributions,
            llms_output_path_owners=path_owners,
            llms_output_path_lock=path_lock,
            run_state=run_state,
        )

    assert success is False
    assert contributions == []
    assert path_owners == {existing_owner_path: deliverable.full_id}
    assert run_state.deliverables[0].status == DeliverableStatus.FAILED
    assert run_state.deliverables[0].stage == "rsync"
    assert not list((target_base_dir / "docs").glob("**/*.md"))
    assert not list((target_base_dir / "docs").glob(".llms-stage-*"))
    assert 'rel="alternate"' in (html_build_dirs[0] / "index.html").read_text()


@pytest.mark.asyncio
async def test_failed_html_build_does_not_generate_markdown(
    tmp_path: Path,
) -> None:
    """Do not generate or contribute Markdown when DAPS HTML build fails."""
    tmp_build_base_dir = tmp_path / "build"
    tmp_build_base_dir.mkdir()
    contributions: list[LLMSContribution] = []

    with (
        patch.object(
            build_runner,
            "build_format",
            new_callable=AsyncMock,
            return_value=(False, "DAPS failed"),
        ),
        patch.object(
            build_runner, "generate_llms_markdown", new_callable=AsyncMock
        ) as mock_generate,
    ):
        success, _ = await process_single_deliverable(
            make_llms_build_deliverable("failed", "Category"),
            tmp_path,
            tmp_build_base_dir,
            tmp_path / "target",
            "{{lang}}/{{product}}/{{docset}}",
            {},
            llms_contributions=contributions,
        )

    assert success is False
    assert contributions == []
    mock_generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_llms_generation_does_not_sync_modified_html(
    tmp_path: Path,
) -> None:
    """Do not publish partially modified HTML if Markdown generation fails."""
    tmp_build_base_dir = tmp_path / "build"
    tmp_build_base_dir.mkdir()
    target_base_dir = tmp_path / "target"
    contributions: list[LLMSContribution] = []
    deliverable = make_llms_build_deliverable("guide", "Category")
    run_state = BuildRunState(
        run_id=1,
        run_id_str="build-1",
        environment="test",
        role="test",
        start_time=datetime.now(UTC),
    )
    build_runner._register_deliverables_in_run_state([deliverable], run_state)

    async def fake_build_format(
        d: Deliverable,
        fmt: str,
        cwd: Path,
        build_dir: Path,
        daps_tmpl: str,
    ) -> tuple[bool, str]:
        (build_dir / "index.html").write_text(
            "<html><body><h1>Guide</h1></body></html>",
            encoding="utf-8",
        )
        return True, "built"

    async def failed_generation(**kwargs: object) -> None:
        html_dir = kwargs["html_dir"]
        assert isinstance(html_dir, (str, Path))
        html_path = Path(html_dir) / "index.html"
        html_path.write_text(
            '<html><head><link rel="alternate"></head></html>',
            encoding="utf-8",
        )

    with (
        patch.object(build_runner, "build_format", side_effect=fake_build_format),
        patch.object(build_runner, "rsync", new_callable=AsyncMock) as mock_rsync,
        patch.object(
            build_runner,
            "generate_llms_markdown",
            side_effect=failed_generation,
        ),
        patch.object(build_runner, "get_head_commit", return_value="commit"),
    ):
        success, _ = await process_single_deliverable(
            deliverable,
            tmp_path,
            tmp_build_base_dir,
            target_base_dir,
            "{{lang}}/{{product}}/{{docset}}",
            {},
            llms_contributions=contributions,
            run_state=run_state,
        )

    assert success is False
    mock_rsync.assert_not_awaited()
    assert contributions == []
    assert run_state.deliverables[0].status == DeliverableStatus.FAILED
    assert run_state.deliverables[0].stage == "llms generation"
    assert not list((target_base_dir / "docs").glob("**/*.md"))
    assert not list((target_base_dir / "docs").glob(".llms-stage-*"))


def test_update_llms_txt_replaces_only_built_sections(tmp_path: Path) -> None:
    """Replace duplicate rebuilt sections while retaining partial-build
    entries.
    """
    llms_dest = tmp_path / "docs"
    llms_dest.mkdir()
    index_path = llms_dest / "llms.txt"
    index_path.write_text(
        "# selected\nold section\n\n"
        "# unrelated\npreserve this section\n\n"
        "# selected\nduplicate old section\n",
        encoding="utf-8",
    )

    update_llms_txt(
        llms_dest,
        [
            LLMSContribution("z-last", ("# z-last", "", "last section")),
            LLMSContribution("selected", ("# selected", "", "new section")),
            LLMSContribution("a-first", ("# a-first", "", "first section")),
        ],
    )

    updated = index_path.read_text(encoding="utf-8")
    assert updated.count("# selected\n") == 1
    assert "new section" in updated
    assert "old section" not in updated
    assert "duplicate old section" not in updated
    assert updated.count("# unrelated\n") == 1
    assert "preserve this section" in updated
    assert updated.index("# a-first\n") < updated.index("# selected\n")
    assert updated.index("# selected\n") < updated.index("# z-last\n")

    update_llms_txt(
        llms_dest,
        [
            LLMSContribution("z-last", ("# z-last", "", "last section")),
            LLMSContribution("selected", ("# selected", "", "new section")),
            LLMSContribution("a-first", ("# a-first", "", "first section")),
        ],
    )
    assert index_path.read_text(encoding="utf-8") == updated
    update_llms_txt(llms_dest, [])
    assert index_path.read_text(encoding="utf-8") == updated


@pytest.mark.asyncio
@patch("docbuild.tasks.worktrees.ManagedGitRepo", autospec=True)
async def test_process_with_shared_worktrees_success(
    mock_mgr_class: Mock, tmp_path: Path
) -> None:
    """Test the reusable grouping abstraction creates worktrees and executes the pipeline."""
    mock_d = SortableMock(spec=Deliverable, full_id="sles/15:A", branch="main")
    mock_d.git.url = "https://git.test"
    mock_d.make_safe_name.return_value = "safe"

    mock_mgr_instance = mock_mgr_class.return_value
    mock_mgr_instance.create_worktree = AsyncMock()

    async def dummy_process(d: Deliverable, wt: Path) -> tuple[bool, Deliverable]:
        return True, d

    failed = await process_with_shared_worktrees(
        [mock_d],
        tmp_path,
        tmp_path,
        max_workers=2,
        semaphore=asyncio.Semaphore(2),
        process_single_func=dummy_process,
    )

    assert failed == []
    mock_mgr_instance.create_worktree.assert_called_once()


@pytest.mark.asyncio
async def test_process_doctype_build(
    empty_xml_root: etree._ElementTree, tmp_path: Path
) -> None:
    """Test process_doctype pipeline for build task."""
    doctype = Doctype.from_str("sles/15/en-us")
    d1 = SortableMock(
        spec=Deliverable,
        full_id="sles/15:A",
        subdir="",
        branch="main",
        format={"html": True},
    )
    d1.xml.is_dc = True
    d1.xml.is_xref = False
    d1.xml.dcfile = "DC-test"
    d1.git = None
    daps_tmpls = {"html": "daps {format}"}

    with (
        patch.object(build_runner, "get_deliverable_from_doctype", return_value=[d1]),
        patch.object(build_runner, "process_with_shared_worktrees", new_callable=AsyncMock) as mock_group_build,
        patch.object(build_runner, "update_repositories", new_callable=AsyncMock) as mock_update,
    ):
        mock_group_build.return_value = []
        failed = await process_doctype(
            root=empty_xml_root,
            doctype=doctype,
            repo_dir=tmp_path,
            tmp_repo_dir=tmp_path,
            tmp_build_base_dir=tmp_path,
            target_base_dir=tmp_path / "target",
            target_dir_dyn="{product}",
            max_workers=2,
            semaphore=asyncio.Semaphore(2),
            daps_tmpls=daps_tmpls,
            skip_repo_update=False,
            rsync_options=RsyncOptions(exclude=["*.tmp"]),
        )

        assert failed == []
        mock_group_build.assert_called_once()
        mock_update.assert_called_once()


@pytest.mark.asyncio
async def test_process_doctype_without_deliverables_raises(
    empty_xml_root: etree._ElementTree,
    tmp_path: Path,
) -> None:
    """Raise and skip the build when a doctype matches no deliverables."""
    doctype = Doctype.from_str("sles/16.0/en-us")

    with (
        patch.object(build_runner, "process_with_shared_worktrees", new_callable=AsyncMock) as mock_group_build,
        patch.object(build_runner, "update_repositories", new_callable=AsyncMock) as mock_update,
        pytest.raises(NoDeliverablesError, match=r"sles/16\.0"),
    ):
        await process_doctype(
            root=empty_xml_root,
            doctype=doctype,
            repo_dir=tmp_path,
            tmp_repo_dir=tmp_path,
            tmp_build_base_dir=tmp_path,
            target_base_dir=tmp_path / "target",
            target_dir_dyn="{product}",
            max_workers=1,
            semaphore=asyncio.Semaphore(1),
            daps_tmpls={},
        )

    mock_group_build.assert_not_called()
    mock_update.assert_not_called()


@pytest.mark.asyncio
async def test_process_without_deliverables_fails(tmp_path: Path) -> None:
    """Return a non-zero exit code and print an error for unmatched doctypes."""
    doctypes = [Doctype.from_str("sles/16.0/en-us"), Doctype.from_str("sles/16.1/en-us")]

    async def fake_process_doctype(root: object, dt: Doctype, *args: object, **kwargs: object) -> list:
        if "16.0" in str(dt):
            raise NoDeliverablesError(str(dt))
        return []

    with (
        patch.object(build_runner, "parse_portal_config", new_callable=AsyncMock),
        patch.object(build_runner, "process_doctype", side_effect=fake_process_doctype) as mock_pd,
        patch.object(build_runner, "report_unmatched_doctypes") as mock_report,
    ):
        result = await process(
            tmp_path, tmp_path, tmp_path, tmp_path,
            tmp_path / "target", "{product}",
            1, doctypes, {},
        )

    assert result == 1
    assert mock_pd.call_count == 2
    mock_report.assert_called_once_with([doctypes[0]])


@pytest.mark.asyncio
async def test_process_doctype_partial_missing_deliverables_raises(
    tmp_path: Path,
) -> None:
    """Raise NoDeliverablesError naming missing selectors on partial match."""
    root = etree.ElementTree(
        etree.fromstring(
            """
            <portal xmlns:xml="http://www.w3.org/XML/1998/namespace">
              <product xml:id="sles">
                <docset xml:id="sles.16.1" path="16.1">
                  <resources>
                    <locale lang="en-us">
                      <branch>main</branch>
                      <deliverable xml:id="sles.16.1.admin">
                        <dc file="DC-admin"><format html="1"/></dc>
                      </deliverable>
                    </locale>
                  </resources>
                </docset>
              </product>
            </portal>
            """
        )
    )
    doctype = Doctype.from_str("sles/16.1/en-us:DC-admin,DC-missing")

    with (
        patch.object(
            build_runner, "process_with_shared_worktrees", new_callable=AsyncMock
        ) as mock_group_build,
        patch.object(
            build_runner, "update_repositories", new_callable=AsyncMock
        ) as mock_update,
        pytest.raises(NoDeliverablesError, match=r"sles/16\.1@unknown/en-us:DC-missing"),
    ):
        await process_doctype(
            root=root,
            doctype=doctype,
            repo_dir=tmp_path,
            tmp_repo_dir=tmp_path,
            tmp_build_base_dir=tmp_path,
            target_base_dir=tmp_path / "target",
            target_dir_dyn="{product}",
            max_workers=1,
            semaphore=asyncio.Semaphore(1),
            daps_tmpls={},
        )

    mock_group_build.assert_not_called()
    mock_update.assert_not_called()


@pytest.mark.asyncio
async def test_process_reports_missing_deliverable_selector(tmp_path: Path) -> None:
    """Report only the missing selector when process_doctype raises it."""
    doctype = Doctype.from_str("sles/16.1/en-us:DC-admin,DC-missing")
    missing_dt = Doctype.from_str("sles/16.1/en-us:DC-missing")

    with (
        patch.object(build_runner, "parse_portal_config", new_callable=AsyncMock),
        patch.object(
            build_runner,
            "process_doctype",
            side_effect=NoDeliverablesError(str(missing_dt)),
        ),
        patch.object(build_runner, "report_unmatched_doctypes") as mock_report,
    ):
        result = await process(
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path / "target",
            "{product}",
            1,
            [doctype],
            {},
        )

    assert result == 1
    mock_report.assert_called_once_with([missing_dt])


@pytest.mark.asyncio
async def test_process_entry_point(tmp_path: Path) -> None:
    """Test the main process() orchestration function."""
    doctype = Doctype.from_str("sles/15/en-us")
    daps_tmpls = {"html": "daps html"}

    with (
        patch.object(build_runner, "parse_portal_config", new_callable=AsyncMock),
        patch.object(build_runner, "process_doctype", new_callable=AsyncMock) as mock_pd,
    ):
        mock_pd.return_value = []
        result = await process(
            tmp_path, tmp_path, tmp_path, tmp_path,
            tmp_path / "target", "{product}",
            1, [doctype], daps_tmpls,
            rsync_options=RsyncOptions(exclude=[]),
        )
        assert result == 0
        assert mock_pd.call_args.kwargs["rsync_options"].exclude == []

        mock_pd.return_value = [Mock(spec=Deliverable)]
        result = await process(
            tmp_path, tmp_path, tmp_path, tmp_path,
            tmp_path / "target", "{product}",
            1, [doctype], daps_tmpls
        )
        assert result == 1


@pytest.mark.asyncio
async def test_process_updates_llms_once_after_all_doctypes_complete(
    tmp_path: Path,
) -> None:
    """Write the aggregate LLMS index only after all doctype tasks finish."""
    doctypes = [
        Doctype.from_str("sles/16.0/en-us"),
        Doctype.from_str("sles/16.1/en-us"),
    ]
    target_base_dir = tmp_path / "target"
    llms_dest = target_base_dir / "docs"
    llms_dest.mkdir(parents=True)
    (llms_dest / "llms.txt").write_text(
        "# existing\n- [Index](/docs/en-us/sles/16.0/html/index.md)\n",
        encoding="utf-8",
    )
    completed: set[str] = set()

    async def fake_process_doctype(
        root: etree._ElementTree,
        doctype: Doctype,
        *args: object,
        llms_contributions: list[LLMSContribution] | None = None,
        llms_output_path_owners: dict[Path, str | None] | None = None,
        **kwargs: object,
    ) -> list[Deliverable]:
        await asyncio.sleep(0)
        assert llms_contributions is not None
        assert llms_output_path_owners is not None
        assert (
            llms_output_path_owners.get(Path("en-us/sles/16.0/html/index.html"))
            == "existing"
        )
        completed.add(str(doctype))
        llms_contributions.append(
            LLMSContribution(str(doctype), (f"# {doctype}", "", "- [Index](index.md)"))
        )
        return []

    def assert_all_completed(
        llms_dest: Path,
        contributions: list[LLMSContribution],
    ) -> None:
        assert len(completed) == len(doctypes)
        assert len(contributions) == len(doctypes)

    with (
        patch.object(
            build_runner,
            "parse_portal_config",
            new_callable=AsyncMock,
            return_value=etree.ElementTree(etree.fromstring("<portal/>")),
        ),
        patch.object(build_runner, "process_doctype", side_effect=fake_process_doctype),
        patch.object(
            build_runner, "update_llms_txt", side_effect=assert_all_completed
        ) as mock_update,
    ):
        result = await process(
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            target_base_dir,
            "{{lang}}/{{product}}/{{docset}}",
            2,
            doctypes,
            {},
        )

    assert result == 0
    mock_update.assert_called_once()


@pytest.mark.asyncio
async def test_process_updates_completed_llms_when_a_doctype_raises(
    tmp_path: Path,
) -> None:
    """Keep completed deliverable contributions if a doctype task fails."""
    doctypes = [
        Doctype.from_str("sles/16.0/en-us"),
        Doctype.from_str("sles/16.1/en-us"),
    ]
    async def fake_process_doctype(
        root: etree._ElementTree,
        doctype: Doctype,
        *args: object,
        llms_contributions: list[LLMSContribution] | None = None,
        **kwargs: object,
    ) -> list[Deliverable]:
        assert llms_contributions is not None
        if "16.0" in str(doctype):
            await asyncio.sleep(0.01)
            raise RuntimeError("doctype failed")
        llms_contributions.append(
            LLMSContribution("completed", ("# completed", "", ""))
        )
        return []

    with (
        patch.object(
            build_runner,
            "parse_portal_config",
            new_callable=AsyncMock,
            return_value=etree.ElementTree(etree.fromstring("<portal/>")),
        ),
        patch.object(build_runner, "process_doctype", side_effect=fake_process_doctype),
        patch.object(build_runner, "update_llms_txt") as mock_update,
        pytest.raises(ExceptionGroup) as exc_info,
    ):
        await process(
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path / "target",
            "{{lang}}/{{product}}/{{docset}}",
            2,
            doctypes,
            {},
        )

    mock_update.assert_called_once()
    assert mock_update.call_args.args[1] == [
        LLMSContribution("completed", ("# completed", "", ""))
    ]
    assert "doctype failed" in str(exc_info.value.exceptions[0])


@pytest.mark.asyncio
async def test_process_does_not_build_when_existing_llms_index_is_unreadable(
    tmp_path: Path,
) -> None:
    """Do not build if the existing index cannot be read."""
    target_base_dir = tmp_path / "target"
    llms_dest = target_base_dir / "docs"
    llms_dest.mkdir(parents=True)
    (llms_dest / "llms.txt").write_bytes(b"\xff")
    doctype = Doctype.from_str("sles/16.0/en-us")

    with (
        patch.object(
            build_runner,
            "parse_portal_config",
            new_callable=AsyncMock,
            return_value=etree.ElementTree(etree.fromstring("<portal/>")),
        ),
        patch.object(
            build_runner, "process_doctype", new_callable=AsyncMock
        ) as mock_process_doctype,
    ):
        result = await process(
            tmp_path,
            tmp_path,
            tmp_path,
            tmp_path,
            target_base_dir,
            "{{lang}}/{{product}}/{{docset}}",
            1,
            [doctype],
            {},
        )

    assert result == 1
    mock_process_doctype.assert_not_called()


@pytest.fixture
def llms_deliverable() -> Deliverable:
    """Return an XML-backed deliverable for LLM frontmatter tests."""
    root = etree.fromstring("""
            <portal schemaversion="7.0">
                <product xml:id="sles">
                    <name>SUSE Linux Enterprise Server</name>
                    <docset xml:id="sles-16.1" path="16.1">
                        <version>16.1</version>
                        <resources>
                            <locale lang="en-us">
                                <branch>main</branch>
                                <deliverable xml:id="test-deliverable">
                                    <dc file="DC-test"><format html="1"/></dc>
                                </deliverable>
                            </locale>
                        </resources>
                    </docset>
                </product>
            </portal>
    """)
    node = root.find(".//deliverable")
    assert node is not None
    return Deliverable(node)


@pytest.mark.asyncio
async def test_generate_llmstxt_yaml_frontmatter_extraction(
    tmp_path: Path, llms_deliverable: Deliverable
) -> None:
    """Test YAML frontmatter extraction, relative path URL building, and date handling."""
    target_dir = tmp_path / "target"
    target_dir.mkdir()

    # Create nested HTML file to verify rel_path.as_posix() in URL
    html_file = target_dir / "en-us" / "sles" / "16.1" / "html" / "books" / "chapter.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)

    html_content = """<!DOCTYPE html>
    <html>
    <head>
        <script type="application/ld+json">
        {
            "name": "Dynamic Chapter Title",
            "description": "Dynamic chapter description.",
            "dateModified": "2026-02-15T12:00:00Z"
        }
        </script>
    </head>
    <body><h1>Test Content</h1><p>Some text</p></body>
    </html>"""
    html_file.write_text(html_content, encoding="utf-8")

    await generate_llmstxt(
        deliverable=llms_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
    )

    md_file = target_dir / "docs" / "en-us" / "sles" / "16.1" / "html" / "books" / "chapter.md"
    assert md_file.exists()

    content = md_file.read_text(encoding="utf-8")
    assert content.startswith("---")

    frontmatter_raw = content.split("---")[1]
    data = yaml.safe_load(frontmatter_raw)

    assert data["title"] == "Dynamic Chapter Title"
    assert data["description"] == "Dynamic chapter description."
    assert "source_url" not in data
    assert data["product"] == "SUSE Linux Enterprise Server"
    assert data["version"] == "16.1"
    assert "language" not in data
    assert data["dateModified"] == "2026-02-15T12:00:00Z"
    assert "generator" not in data
    assert "deliverable_id" not in data


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("json_ld", "expected_description"),
    [
        (None, "HTML meta description"),
        (
            '<script type="application/ld+json">'
            '{"name": "Chapter", "description": "JSON-LD description"}'
            "</script>",
            "JSON-LD description",
        ),
    ],
    ids=["meta-description-fallback", "json-ld-description-preferred"],
)
async def test_generate_llmstxt_meta_description_fallback(
    tmp_path: Path,
    llms_deliverable: Deliverable,
    json_ld: str | None,
    expected_description: str,
) -> None:
    """Use the HTML meta description when JSON-LD omits description."""
    target_dir = tmp_path / "target"
    html_file = target_dir / "en-us" / "sles" / "16.1" / "html" / "index.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)
    json_ld_markup = json_ld or ""
    html_file.write_text(
        "<!DOCTYPE html><html><head>"
        '<meta name="description" content="HTML meta description">'
        f"{json_ld_markup}</head><body><h1>Chapter</h1></body></html>",
        encoding="utf-8",
    )

    await generate_llmstxt(
        deliverable=llms_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
    )

    markdown = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "html" / "index.md"
    ).read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(markdown.split("---")[1])
    assert frontmatter["description"] == expected_description


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "html_subdir",
    [Path("."), Path("en-us/sles/16.1/html")],
    ids=["target-base", "doctype-target"],
)
async def test_generate_llmstxt_logs_markdown_output_directory(
    tmp_path: Path,
    llms_deliverable: Deliverable,
    caplog: pytest.LogCaptureFixture,
    html_subdir: Path,
) -> None:
    """Log the Markdown output directory for base and doctype scans."""
    target_dir = tmp_path / "target"
    html_dir = target_dir / html_subdir
    html_dir.mkdir(parents=True)
    (html_dir / "index.html").write_text(
        "<html><body><h1>Test</h1></body></html>", encoding="utf-8"
    )

    with caplog.at_level("INFO", logger="docbuild.tasks.build.llms.generator"):
        await generate_llmstxt(
            deliverable=llms_deliverable,
            target_base_dir=target_dir,
            build_llmstxt=True,
            llmstxt_dir="docs",
            html_dir=html_dir,
        )

    expected_output_dir = target_dir / "docs" / html_subdir
    assert f"LLMS Markdown output directory: {expected_output_dir}" in caplog.text


@pytest.fixture
async def generated_link_markdowns(
    tmp_path: Path, llms_deliverable: Deliverable
) -> tuple[Path, Path, Path]:
    """Generate Markdown covering links to generated, omitted, and external pages."""
    target_dir = tmp_path / "target"
    html_dir = target_dir / "en-us" / "sles" / "16.1" / "html"
    html_dir.mkdir(parents=True)
    (html_dir / "index.html").write_text(
        """<html><body>
<h2 id="source-heading">Source: Login & Setup</h2>
<a href="#source-heading">Current section</a>
<a href="guide.html#guide-section">Guide</a>
<a href="legacy.htm#htm-section">Legacy guide</a>
<a href="guide.html#fig-workflow">Figure</a>
<a href="guide.html#ex-command">Example</a>
<a href="guide.html#tbl-options">Table</a>
<a href="guide.html#vle-server">Term</a>
<a href="guide.html#dup-one">First duplicate</a>
<a href="guide.html#dup-two">Second duplicate</a>
<a href="rh-notes.html#release">Release notes</a>
<a href="custom-license.html#license">License</a>
<a href="missing.html#missing">Missing</a>
<a href="/absolute/path.html#root">Root relative</a>
<a href="https://example.test/absolute.html#external">Absolute</a>
<a href="legacy.htm#image-antora">Antora image</a>
</body></html>""",
        encoding="utf-8",
    )
    (html_dir / "guide.html").write_text(
        '<html><body><section id="guide-section"><h1>Guide: Start</h1></section>'
        '<div class="figure" id="fig-workflow"><img alt="Workflow"></div>'
        '<div class="example" id="ex-command"><pre>command</pre></div>'
        '<div class="table" id="tbl-options"><p>Options</p></div>'
        '<dl><dt id="vle-server">Server</dt><dd>Host</dd></dl>'
        '<h2 id="dup-one">Duplicate</h2><h2 id="dup-two">Duplicate</h2>'
        '<div id="id-1.3.4.3"><p>Generated noise</p></div></body></html>',
        encoding="utf-8",
    )
    (html_dir / "legacy.htm").write_text(
        '<html><body><h1 id="htm-section">Legacy Guide</h1>'
        '<div class="imageblock" id="image-antora"><img alt="Image"></div>'
        "</body></html>",
        encoding="utf-8",
    )
    (html_dir / "rh-notes.html").write_text(
        '<html><body><section id="release">Release notes</section></body></html>',
        encoding="utf-8",
    )
    (html_dir / "custom-license.html").write_text(
        '<html><body><section id="license">License</section></body></html>',
        encoding="utf-8",
    )

    await generate_llmstxt(
        deliverable=llms_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
        llms_exclude=["rh-*.html"],
        llms_exclude_extra=["custom-license.html"],
    )

    markdown_dir = target_dir / "docs" / "en-us" / "sles" / "16.1" / "html"
    return markdown_dir / "index.md", markdown_dir / "guide.md", markdown_dir / "legacy.md"


@pytest.mark.asyncio
async def test_generate_llmstxt_rewrites_heading_links(
    generated_link_markdowns: tuple[Path, Path, Path],
) -> None:
    """Rewrite heading IDs to GFM slugs within and across generated pages."""
    index_file, _, _ = generated_link_markdowns
    markdown = index_file.read_text(encoding="utf-8")
    assert "[Current section](#source-login--setup)" in markdown
    assert "[Guide](guide.md#guide-start)" in markdown
    assert "[Legacy guide](legacy.md#legacy-guide)" in markdown
    assert "[First duplicate](guide.md#duplicate)" in markdown
    assert "[Second duplicate](guide.md#duplicate-1)" in markdown


@pytest.mark.asyncio
async def test_generate_llmstxt_preserves_non_heading_targets(
    generated_link_markdowns: tuple[Path, Path, Path],
) -> None:
    """Preserve referenced IDs on figures, examples, tables, terms, and blocks."""
    index_file, guide_file, legacy_file = generated_link_markdowns
    markdown = index_file.read_text(encoding="utf-8")
    guide_markdown = guide_file.read_text(encoding="utf-8")
    assert "[Figure](guide.md#fig-workflow)" in markdown
    assert "[Example](guide.md#ex-command)" in markdown
    assert "[Table](guide.md#tbl-options)" in markdown
    assert "[Term](guide.md#vle-server)" in markdown
    assert "[Antora image](legacy.md#image-antora)" in markdown
    assert '<a id="guide-section"></a>' not in guide_markdown
    assert '<a id="fig-workflow"></a>' in guide_markdown
    assert '<a id="ex-command"></a>' in guide_markdown
    assert '<a id="tbl-options"></a>' in guide_markdown
    assert '<a id="vle-server"></a>' in guide_markdown
    assert '<a id="image-antora"></a>' in legacy_file.read_text(encoding="utf-8")
    assert '<a id="id-1.3.4.3"></a>' not in guide_markdown


@pytest.mark.asyncio
async def test_generate_llmstxt_omits_dead_links(
    generated_link_markdowns: tuple[Path, Path, Path],
) -> None:
    """Unwrap omitted links while preserving absolute and root-relative URLs."""
    index_file, _, _ = generated_link_markdowns
    markdown = index_file.read_text(encoding="utf-8")
    assert "[Root relative](/absolute/path.html#root)" in markdown
    assert "[Absolute](https://example.test/absolute.html#external)" in markdown
    assert "Release notes" in markdown
    assert "License" in markdown
    assert "Missing" in markdown
    assert "rh-notes.html" not in markdown
    assert "custom-license.html" not in markdown
    assert "missing.html" not in markdown
    assert not (index_file.parent / "rh-notes.md").exists()
    assert not (index_file.parent / "custom-license.md").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("category", "expected"),
    [
        ("administration", ["Administration"]),
        ("administration security", ["Administration", "Security"]),
        ("unknown", []),
        (None, []),
    ],
    ids=["single", "multiple", "unknown", "missing"],
)
async def test_generate_llmstxt_assigned_categories(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    category: str | None,
    expected: list[str],
) -> None:
    """Serialize assigned category names instead of IDs."""
    root = etree.fromstring("""
            <docservconfig>
                <product xml:id="sles">
                    <categories>
                        <category>
                            <language xml:id="administration"><title>Administration</title></language>
                            <language xml:id="security"><title>Security</title></language>
                            <language xml:id="unused"><title>Unused</title></language>
                        </category>
                    </categories>
                    <docset xml:id="sles-16.1" path="16.1">
                    <version>16.1</version>
                        <resources>
                            <locale lang="en-us">
                                <branch>main</branch>
                                <deliverable><dc file="DC-test"/></deliverable>
                            </locale>
                        </resources>
                    </docset>
                </product>
            </docservconfig>
    """)
    node = root.find(".//deliverable")
    assert node is not None
    if category is not None:
        node.set("category", category)
    html_file = tmp_path / "en-us" / "sles" / "16.1" / "html" / "index.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        "<html><head><title>Test</title></head><body>Content</body></html>",
        encoding="utf-8",
    )

    caplog.set_level("DEBUG", logger="docbuild.tasks.metadata.prebuilt")
    await generate_llmstxt(
        deliverable=Deliverable(node),
        target_base_dir=tmp_path,
        build_llmstxt=True,
        llmstxt_dir="docs",
    )

    content = (tmp_path / "docs" / "en-us" / "sles" / "16.1" / "html" / "index.md").read_text(encoding="utf-8")
    data = yaml.safe_load(content.split("---")[1])
    if expected:
        assert data["categories"] == expected
    else:
        assert "categories" not in data
    assert "/docs/en-us/sles/16.1/html/index.md" in html_file.read_text(encoding="utf-8")
    assert "/docs/en-us/sles/16.1/html/index.md" in (tmp_path / "docs" / "llms.txt").read_text(encoding="utf-8")
    assert f"No JSON-LD block found in {html_file}" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("html_head", "expected_warning"),
    [
        ("", "No JSON-LD block found"),
        (
            '<script type="application/ld+json">{invalid json</script>',
            "Invalid JSON-LD",
        ),
        (
            '<script type="application/ld+json">["not", "a", "dict"]</script>',
            "is not a JSON object",
        ),
        (
            '<script type="application/ld+json">{"name": "Only Name"}</script>',
            "Missing JSON-LD field(s) description, dateCreated, dateModified, datePublished",
        ),
        (
            '<meta name="description" content="HTML description">'
            '<script type="application/ld+json">{"name": "Only Name"}</script>',
            "Missing JSON-LD field(s) dateCreated, dateModified, datePublished",
        ),
        (
            '<script type="application/ld+json">{"name": 123}</script>',
            "Invalid JSON-LD fields",
        ),
        (
            '<script type="application/ld+json">{"name": "Valid", "dateModified": "not-a-date"}</script>',
            "Invalid JSON-LD fields",
        ),
    ],
    ids=[
        "no-json-ld",
        "invalid-json-ld",
        "non-object-json-ld",
        "missing-fields",
        "meta-description-fallback",
        "invalid-field-type",
        "invalid-date-format",
    ],
)
async def test_generate_llmstxt_warns_on_missing_or_invalid_json_ld(
    tmp_path: Path,
    llms_deliverable: Deliverable,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    html_head: str,
    expected_warning: str,
) -> None:
    """Warn via logger and Rich stderr when JSON-LD metadata is missing or incomplete."""
    target_dir = tmp_path / "target"
    html_file = target_dir / "en-us" / "sles" / "16.1" / "html" / "index.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        f"<!DOCTYPE html><html><head>{html_head}</head><body><h1>Index</h1></body></html>",
        encoding="utf-8",
    )

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        await generate_llmstxt(
            deliverable=llms_deliverable,
            target_base_dir=target_dir,
            build_llmstxt=True,
            llmstxt_dir="docs",
        )

    assert expected_warning in caplog.text
    stderr = " ".join(capsys.readouterr().err.split())
    assert "Warning" in stderr
    assert expected_warning in stderr


@pytest.mark.asyncio
async def test_generate_llmstxt_frontmatter_omits_missing_date(
    tmp_path: Path, llms_deliverable: Deliverable
) -> None:
    """Test that build_date is omitted from frontmatter if dateModified is absent."""
    target_dir = tmp_path / "target"
    target_dir.mkdir()

    html_file = target_dir / "en-us" / "sles" / "16.1" / "html" / "index.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_content = """<!DOCTYPE html>
    <html>
    <head>
        <script type="application/ld+json">
        {
            "name": "Title Without Date"
        }
        </script>
    </head>
    <body><h1>Index</h1></body>
    </html>"""
    html_file.write_text(html_content, encoding="utf-8")

    await generate_llmstxt(
        deliverable=llms_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
    )

    md_file = target_dir / "docs" / "en-us" / "sles" / "16.1" / "html" / "index.md"
    assert md_file.exists()

    content = md_file.read_text(encoding="utf-8")
    frontmatter_raw = content.split("---")[1]
    data = yaml.safe_load(frontmatter_raw)

    assert data["title"] == "Title Without Date"
    assert "build_date" not in data


@pytest.mark.asyncio
async def test_generate_llmstxt_llms_result_dir_dyn_none_preserves_layout(
    tmp_path: Path, llms_deliverable: Deliverable
) -> None:
    """Preserve the existing HTML directory layout when llms_result_dir_dyn is None."""
    target_dir = tmp_path / "target"
    html_file = (
        target_dir / "en-us" / "sles" / "16.1" / "html" / "SLES-compose" / "index.html"
    )
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        "<!DOCTYPE html><html><head><title>Compose</title></head>"
        "<body><h1>Compose</h1></body></html>",
        encoding="utf-8",
    )

    await generate_llmstxt(
        deliverable=llms_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
        llms_result_dir_dyn=None,
    )

    md_file = (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "16.1"
        / "html"
        / "SLES-compose"
        / "index.md"
    )
    assert md_file.exists()


@pytest.fixture
def sles_compose_deliverable() -> Deliverable:
    """Return an XML-backed SLES-compose deliverable for dynamic path tests."""
    root = etree.fromstring("""
        <portal schemaversion="7.0">
            <product xml:id="sles">
                <name>SUSE Linux Enterprise Server</name>
                <docset xml:id="sles-16.1" path="16.1">
                    <version>16.1</version>
                    <resources>
                        <locale lang="en-us">
                            <branch>main</branch>
                            <deliverable xml:id="sles-compose">
                                <dc file="DC-SLES-compose"><format html="1"/></dc>
                            </deliverable>
                        </locale>
                    </resources>
                </docset>
            </product>
        </portal>
    """)
    node = root.find(".//deliverable")
    assert node is not None
    return Deliverable(node)


@pytest.mark.asyncio
async def test_generate_llmstxt_llms_result_dir_dyn_with_deliverable(
    tmp_path: Path, sles_compose_deliverable: Deliverable
) -> None:
    """Remap output paths using all supported placeholders without duplicating deliverable."""
    target_dir = tmp_path / "target"
    html_dir = target_dir / "en-us" / "sles" / "16.1" / "html"
    index_html = html_dir / "SLES-compose" / "index.html"
    nested_html = html_dir / "SLES-compose" / "sec" / "page.html"
    index_html.parent.mkdir(parents=True, exist_ok=True)
    nested_html.parent.mkdir(parents=True, exist_ok=True)

    index_content = (
        "<!DOCTYPE html><html><head><title>Compose</title></head>"
        '<body><h1 id="top">Compose</h1><p>Body</p>'
        '<a href="sec/page.html#details">Nested</a>'
        '<a href="index.html#top">Same page</a></body></html>'
    )
    nested_content = (
        "<!DOCTYPE html><html><head><title>Page</title></head>"
        '<body><section id="details">Details</section>'
        '<a href="../index.html#top">Back</a></body></html>'
    )
    index_html.write_text(index_content, encoding="utf-8")
    nested_html.write_text(nested_content, encoding="utf-8")

    await generate_llmstxt(
        deliverable=sles_compose_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
        llms_result_dir_dyn="{{lang}}/{{product}}/{{docset}}/{{deliverable}}",
    )

    md_index = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "SLES-compose" / "index.md"
    )
    md_nested = (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "16.1"
        / "SLES-compose"
        / "sec"
        / "page.md"
    )
    assert md_index.exists()
    assert md_nested.exists()
    assert not (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "html"
    ).exists()
    assert not (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "16.1"
        / "SLES-compose"
        / "SLES-compose"
    ).exists()

    frontmatter = yaml.safe_load(md_index.read_text(encoding="utf-8").split("---")[1])
    assert frontmatter["product"] == "SUSE Linux Enterprise Server"
    assert frontmatter["version"] == "16.1"
    index_markdown = md_index.read_text(encoding="utf-8")
    nested_markdown = md_nested.read_text(encoding="utf-8")
    assert "[Nested](sec/page.md#details)" in index_markdown
    assert "[Same page](#compose)" in index_markdown
    assert "[Back](../index.md#compose)" in nested_markdown

    assert "/docs/en-us/sles/16.1/SLES-compose/index.md" in index_html.read_text(
        encoding="utf-8"
    )
    llms_txt = (target_dir / "docs" / "llms.txt").read_text(encoding="utf-8")
    assert "/docs/en-us/sles/16.1/SLES-compose/index.md" in llms_txt
    assert "/docs/en-us/sles/16.1/SLES-compose/sec/page.md" in llms_txt


@pytest.mark.asyncio
async def test_generate_llmstxt_llms_result_dir_dyn_without_deliverable_placeholder(
    tmp_path: Path, sles_compose_deliverable: Deliverable
) -> None:
    """Keep the deliverable subdirectory when {{deliverable}} is omitted from the template."""
    target_dir = tmp_path / "target"
    html_file = (
        target_dir / "en-us" / "sles" / "16.1" / "html" / "SLES-compose" / "index.html"
    )
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        "<!DOCTYPE html><html><head><title>Compose</title></head>"
        "<body><h1>Compose</h1></body></html>",
        encoding="utf-8",
    )

    await generate_llmstxt(
        deliverable=sles_compose_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
        llms_result_dir_dyn="{{lang}}/{{product}}/{{docset}}",
    )

    md_file = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "SLES-compose" / "index.md"
    )
    assert md_file.exists()


@pytest.mark.asyncio
async def test_generate_llmstxt_llms_result_dir_dyn_deliverable_from_dcfile(
    tmp_path: Path, sles_compose_deliverable: Deliverable
) -> None:
    """Resolve {{deliverable}} from dcfile when HTML files live directly under html/."""
    target_dir = tmp_path / "target"
    html_dir = target_dir / "en-us" / "sles" / "16.1" / "html"
    index_html = html_dir / "index.html"
    nested_html = html_dir / "sec" / "page.html"
    index_html.parent.mkdir(parents=True, exist_ok=True)
    nested_html.parent.mkdir(parents=True, exist_ok=True)
    html_content = (
        "<!DOCTYPE html><html><head><title>Compose</title></head>"
        "<body><h1>Compose</h1></body></html>"
    )
    index_html.write_text(html_content, encoding="utf-8")
    nested_html.write_text(html_content, encoding="utf-8")

    await generate_llmstxt(
        deliverable=sles_compose_deliverable,
        target_base_dir=target_dir,
        build_llmstxt=True,
        llmstxt_dir="docs",
        llms_result_dir_dyn="{{lang}}/{{product}}/{{docset}}/{{deliverable}}",
    )

    md_index = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "SLES-compose" / "index.md"
    )
    md_nested = (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "16.1"
        / "SLES-compose"
        / "sec"
        / "page.md"
    )
    assert md_index.exists()
    assert md_nested.exists()
    assert not (target_dir / "docs" / "en-us" / "sles" / "16.1" / "sec" / "page.md").exists()


@pytest.mark.asyncio
async def test_process_single_deliverable_forwards_llms_result_dir_dyn(
    tmp_path: Path,
) -> None:
    """Forward LLMS path options to Markdown generation."""
    mock_deliverable = Mock(
        spec=Deliverable,
        full_id="sles/16.1:SLES-compose",
        subdir="",
        format={"html": True},
        branch="main",
    )
    mock_deliverable.xml.dcfile = "DC-SLES-compose"
    mock_deliverable.xml.product_id = "sles"
    mock_deliverable.xml.docset_path = "16.1"
    mock_deliverable.xml.lang = "en-us"
    mock_deliverable.xml.translations = {"en-us"}
    mock_deliverable.make_safe_name.return_value = "safe_sles_16_1"

    template = "{{lang}}/{{product}}/{{docset}}/{{deliverable}}"

    with (
        patch.object(build_runner, "run_command", new_callable=AsyncMock) as mock_run,
        patch.object(build_runner, "rsync", new_callable=AsyncMock) as mock_rsync,
        patch.object(
            build_runner, "generate_llms_markdown", new_callable=AsyncMock
        ) as mock_llms,
    ):
        mock_run.return_value = Mock(returncode=0, stdout="OK", stderr="")
        mock_rsync.return_value = Mock(returncode=0, stdout="OK", stderr="")
        mock_llms.return_value = LLMSContribution(
            mock_deliverable.full_id, ("# sles/16.1:SLES-compose", "", "## Files")
        )

        success, _ = await process_single_deliverable(
            mock_deliverable,
            tmp_path,
            tmp_path,
            tmp_path / "target",
            "{{lang}}/{{product}}/{{docset}}",
            {"html": "daps -d {dcfile} --builddir {builddir} {format}"},
            build_llmstxt=True,
            llmstxt_dir="docs",
            llms_result_dir_dyn=template,
        )

    assert success is True
    mock_llms.assert_awaited_once()
    assert mock_llms.call_args.kwargs["llms_result_dir_dyn"] == template
    assert (
        mock_llms.call_args.kwargs["target_dir_dyn"]
        == "{{lang}}/{{product}}/{{docset}}"
    )


def test_resolve_llms_output_rel_path_non_html_and_custom_target_dir_dyn(
    llms_deliverable: Deliverable,
    sles_compose_deliverable: Deliverable,
) -> None:
    """Handle paths without an 'html' segment, None deliverable, and custom target_dir_dyn."""
    from docbuild.tasks.build.llms.generator import resolve_llms_output_rel_path

    template = "{{lang}}/{{product}}/{{docset}}/{{deliverable}}"

    # Non-html source path with Deliverable deduplicates leading deliverable dir.
    resolved_with_deliv = resolve_llms_output_rel_path(
        Path("custom/test/chapter.html"),
        Path("test/chapter.html"),
        llms_deliverable,
        template,
    )
    assert resolved_with_deliv == Path("en-us/sles/16.1/test/chapter.html")

    # Non-html path with deliverable=None falls back cleanly without failing.
    resolved_no_deliv = resolve_llms_output_rel_path(
        Path("custom/index.html"),
        Path("index.html"),
        None,
        template,
    )
    assert resolved_no_deliv == Path("index.html")

    # Nested directory not matching xml_deliverable is kept as page path.
    resolved_nested_section = resolve_llms_output_rel_path(
        Path("en-us/sles/16.1/html/sec/page.html"),
        Path("sec/page.html"),
        sles_compose_deliverable,
        template,
    )
    assert resolved_nested_section == Path(
        "en-us/sles/16.1/SLES-compose/sec/page.html"
    )

    # Custom target_dir_dyn ordering aligns lang/product/docset accurately.
    resolved_custom_target = resolve_llms_output_rel_path(
        Path("sles/16.1/en-us/html/SLES-compose/index.html"),
        Path("SLES-compose/index.html"),
        None,
        template,
        target_dir_dyn="{{product}}/{{docset}}/{{lang}}",
    )
    assert resolved_custom_target == Path("en-us/sles/16.1/SLES-compose/index.html")

    # Shorter target_dir_dyn (e.g. {{product}}) does not shift placeholders.
    resolved_short_target = resolve_llms_output_rel_path(
        Path("sles/html/SLES-compose/index.html"),
        Path("SLES-compose/index.html"),
        None,
        "{{product}}/{{deliverable}}",
        target_dir_dyn="{{product}}",
    )
    assert resolved_short_target == Path("sles/SLES-compose/index.html")

    # Literal segments in target_dir_dyn are skipped; short prefixes return empty.
    resolved_literal_target = resolve_llms_output_rel_path(
        Path("custom/sles/html/index.html"),
        Path("index.html"),
        None,
        "{{product}}",
        target_dir_dyn="custom/{{product}}",
    )
    assert resolved_literal_target == Path("sles/index.html")

    resolved_insufficient_prefix = resolve_llms_output_rel_path(
        Path("sles/html/index.html"),
        Path("index.html"),
        None,
        "{{product}}/{{deliverable}}",
        target_dir_dyn="{{lang}}/{{product}}/{{docset}}",
    )
    assert resolved_insufficient_prefix == Path("index.html")


def test_llms_path_and_xml_component_helpers(
    sles_compose_deliverable: Deliverable,
) -> None:
    """Validate strict target length matching, path splitting, and XML component reads."""
    from types import SimpleNamespace

    from docbuild.tasks.build.llms.generator import (
        extract_path_components,
        extract_target_placeholders,
        extract_xml_components,
    )

    # Extra or missing segments must not shift target placeholder alignment.
    assert extract_target_placeholders(("extra", "en-us", "sles", "16.1")) == (
        "",
        "",
        "",
    )
    assert extract_target_placeholders(
        ("sles", "16.1", "en-us"), "{{product}}/{{docset}}/{{lang}}/"
    ) == ("en-us", "sles", "16.1")

    # Direct extract_path_components behavior with target_rel_dir and html_output_rel_path.
    assert extract_path_components(
        Path("en-us/sles/16.1"),
        Path("SLES-compose/sec/page.html"),
        xml_deliverable="SLES-compose",
    ) == (
        "en-us",
        "sles",
        "16.1",
        "SLES-compose",
        Path("SLES-compose/sec/page.html"),
        Path("sec/page.html"),
    )
    assert extract_path_components(
        Path("en-us/sles/16.1"),
        Path("sec/page.html"),
        xml_deliverable="SLES-compose",
    ) == (
        "en-us",
        "sles",
        "16.1",
        "",
        Path("sec/page.html"),
        Path("sec/page.html"),
    )

    # Direct attribute access on DummyXML-like objects (dcfile/target_id = None, "unknown").
    dummy = SimpleNamespace(
        xml=SimpleNamespace(
            lang="unknown",
            product_id="unknown",
            docset_path="unknown",
            docset_version="unknown",
            dcfile=None,
            target_id=None,
        )
    )
    assert extract_xml_components(dummy) == ("", "", "", "")  # type: ignore[arg-type]
    assert extract_xml_components(sles_compose_deliverable) == (
        "en-us",
        "sles",
        "16.1",
        "SLES-compose",
    )


@pytest.mark.parametrize(
    ("html_output_rel_path", "expected_page_with_deliv", "expected_page_after_deliv"),
    [
        (
            Path("SLE-comparison/html/SLE-comparison/index.html"),
            Path("SLE-comparison/index.html"),
            Path("index.html"),
        ),
        (
            Path("SLE-comparison/html/SLE-comparison/sec/page.html"),
            Path("SLE-comparison/sec/page.html"),
            Path("sec/page.html"),
        ),
        (
            Path("SLE-comparison/SLE-comparison/index.html"),
            Path("SLE-comparison/index.html"),
            Path("index.html"),
        ),
        (
            Path("SLE-comparison/html/other/index.html"),
            Path("SLE-comparison/html/other/index.html"),
            Path("html/other/index.html"),
        ),
    ],
    ids=[
        "nested-html-deliverable",
        "nested-html-deliverable-section",
        "nested-direct-deliverable",
        "non-matching-nested-dir-preserved",
    ],
)
def test_extract_path_components_strips_repeated_deliverable_prefix(
    html_output_rel_path: Path,
    expected_page_with_deliv: Path,
    expected_page_after_deliv: Path,
) -> None:
    """Strip nested deliverable prefix only when it repeats the deliverable name."""
    from docbuild.tasks.build.llms.generator import extract_path_components

    assert extract_path_components(
        Path("en-us/sles/16.1"),
        html_output_rel_path,
    ) == (
        "en-us",
        "sles",
        "16.1",
        "SLE-comparison",
        expected_page_with_deliv,
        expected_page_after_deliv,
    )


@pytest.mark.parametrize(
    "html_output_rel_path",
    [
        Path("SLE-comparison/html/SLE-comparison/index.html"),
        Path("SLE-comparison/SLE-comparison/index.html"),
    ],
    ids=["nested-html-deliverable", "nested-direct-deliverable"],
)
def test_resolve_llms_output_rel_path_strips_nested_repeated_deliverable(
    html_output_rel_path: Path,
) -> None:
    """Resolve DAPS nested deliverable paths cleanly for Tom's template."""
    from docbuild.tasks.build.llms.generator import resolve_llms_output_rel_path

    source_rel_path = Path("en-us/sles/16.1/html") / html_output_rel_path
    resolved = resolve_llms_output_rel_path(
        source_rel_path,
        html_output_rel_path,
        None,
        "{{lang}}/{{product}}-{{docset}}/{{deliverable}}",
    )
    assert resolved == Path("en-us/sles-16.1/SLE-comparison/index.html")
