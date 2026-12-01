"""Tests for the ZIP archive task."""

import errno
import os
from pathlib import Path
import stat
from unittest.mock import Mock, patch
import zipfile

from lxml import etree  # type: ignore
import pytest

from docbuild.models.doctype import Doctype
from docbuild.tasks.build.zip import (
    ALL_SUPPORTED,
    ZipArchiveError,
    ZipTarget,
    collect_zip_targets,
    create_zip_archive,
    find_missing_builds,
    iter_archive_files,
    process,
)

TARGET_DIR_DYN = "{{lang}}/{{product}}/{{docset}}"

PORTAL_XML = """\
<portal>
  <product xml:id="sles">
    <docset xml:id="sles.16.0" path="16.0" lifecycle="supported">
      <resources>
        <locale lang="en-us">
          <deliverable xml:id="sles.16.0.admin">
            <dc file="DC-admin"><format html="1"/></dc>
          </deliverable>
          <deliverable xml:id="sles.16.0.install">
            <dc file="DC-install"><format html="1" pdf="1"/></dc>
          </deliverable>
        </locale>
      </resources>
    </docset>
    <docset xml:id="sles.15-SP6" path="15-SP6" lifecycle="unsupported">
      <resources>
        <locale lang="en-us">
          <deliverable xml:id="sles.15-SP6.admin">
            <dc file="DC-admin"><format html="1"/></dc>
          </deliverable>
        </locale>
      </resources>
    </docset>
  </product>
  <product xml:id="sled">
    <docset xml:id="sled.16.0" path="16.0" lifecycle="supported">
      <resources>
        <locale lang="en-us">
          <deliverable xml:id="sled.16.0.epub">
            <dc file="DC-epub"><format epub="1"/></dc>
          </deliverable>
        </locale>
      </resources>
    </docset>
  </product>
</portal>
"""


@pytest.fixture
def portal_root() -> etree._ElementTree:
    """Return the parsed test portal config."""
    return etree.ElementTree(etree.fromstring(PORTAL_XML))


@pytest.fixture
def target(tmp_path: Path) -> ZipTarget:
    """Return a ZIP target with some built HTML and PDF files."""
    target_dir = tmp_path / "target/en-us/sles/16.0"
    (target_dir / "html/admin").mkdir(parents=True)
    (target_dir / "html/admin/index.html").write_text("<p>Admin</p>")
    (target_dir / "pdf").mkdir()
    (target_dir / "pdf/admin.pdf").write_bytes(b"%PDF-1.7")
    return ZipTarget("sles", "16.0", "en-us", target_dir, ("html", "pdf"))


def read_names(zip_path: Path) -> list[str]:
    """Return the sorted file names inside a ZIP archive."""
    with zipfile.ZipFile(zip_path) as archive:
        return sorted(archive.namelist())


def test_zip_target_names(target: ZipTarget) -> None:
    """The archive and its root folder are named PRODUCT-DOCSET-LANG."""
    assert target.name == "sles-16.0-en-us"
    assert target.zip_path == target.target_dir / "sles-16.0-en-us.zip"


def test_zip_target_name_with_slash(tmp_path: Path) -> None:
    """A slash in the docset path does not create a subdirectory."""
    target = ZipTarget("sles", "16.0/beta", "en-us", tmp_path, ("html",))

    assert target.name == "sles-16.0-beta-en-us"
    assert target.zip_path.parent == tmp_path


def test_collect_zip_targets_merges_formats(
    portal_root: etree._ElementTree, tmp_path: Path
) -> None:
    """Deliverables of one docset share one target with all their formats."""
    targets = collect_zip_targets(
        portal_root, [Doctype.from_str("sles/16.0/en-us")], tmp_path, TARGET_DIR_DYN
    )

    assert targets == [
        ZipTarget(
            "sles", "16.0", "en-us", tmp_path / "en-us/sles/16.0", ("html", "pdf")
        )
    ]


def test_collect_zip_targets_all_supported(
    portal_root: etree._ElementTree, tmp_path: Path
) -> None:
    """Only supported docsets with HTML or PDF output are collected."""
    targets = collect_zip_targets(
        portal_root, [Doctype.from_str(ALL_SUPPORTED)], tmp_path, TARGET_DIR_DYN
    )

    # sles/15-SP6 is unsupported and sled/16.0 only builds EPUB
    assert [t.name for t in targets] == ["sles-16.0-en-us"]


def test_collect_zip_targets_single_html(tmp_path: Path) -> None:
    """Single-HTML output is collected when it is enabled."""
    root = etree.ElementTree(
        etree.fromstring(
            """<portal>
  <product xml:id="sles">
    <docset xml:id="sles.16.0" path="16.0" lifecycle="supported">
      <resources>
        <locale lang="en-us">
          <deliverable xml:id="sles.16.0.admin">
            <dc file="DC-admin"><format html="1" single-html="1" epub="1"/></dc>
          </deliverable>
        </locale>
      </resources>
    </docset>
  </product>
</portal>"""
        )
    )

    targets = collect_zip_targets(
        root, [Doctype.from_str("sles/16.0/en-us")], tmp_path, TARGET_DIR_DYN
    )

    assert [t.formats for t in targets] == [("html", "single-html")]


def test_collect_zip_targets_skips_non_dc(tmp_path: Path) -> None:
    """Deliverables without a DC file have no build output."""
    deliverable = Mock()
    deliverable.xml.is_dc = False

    with patch(
        "docbuild.tasks.build.zip.get_deliverable_from_doctype",
        return_value=[deliverable],
    ):
        targets = collect_zip_targets(
            Mock(), [Doctype.from_str("sles/16.0")], tmp_path, TARGET_DIR_DYN
        )

    assert targets == []


def test_find_missing_builds(target: ZipTarget) -> None:
    """Missing and empty format directories are reported."""
    assert find_missing_builds([target]) == []

    (target.target_dir / "pdf/admin.pdf").unlink()
    other = ZipTarget("sles", "15", "en-us", target.target_dir.parent / "15", ("html",))

    assert find_missing_builds([target, other]) == [
        target.target_dir / "pdf",
        other.target_dir / "html",
    ]


def test_find_missing_builds_format_links(target: ZipTarget) -> None:
    """A linked format directory is checked, and a broken one is an error."""
    html_dir = target.target_dir / "html"
    html_dir.rename(target.target_dir / "html-real")
    html_dir.symlink_to(target.target_dir / "html-real")

    assert find_missing_builds([target]) == []

    html_dir.unlink()
    html_dir.symlink_to(target.target_dir / "does-not-exist")

    with pytest.raises(ZipArchiveError, match="Broken symlink"):
        find_missing_builds([target])


def test_create_zip_archive(target: ZipTarget) -> None:
    """The archive has one root folder with the format folders inside."""
    zip_path = create_zip_archive(target)

    assert zip_path == target.zip_path
    assert read_names(zip_path) == [
        "sles-16.0-en-us/html/admin/index.html",
        "sles-16.0-en-us/pdf/admin.pdf",
    ]
    assert not list(target.target_dir.glob(".*.tmp"))


def test_create_zip_archive_single_html(target: ZipTarget) -> None:
    """Single-HTML output gets its own folder in the archive."""
    (target.target_dir / "single-html/admin").mkdir(parents=True)
    (target.target_dir / "single-html/admin/index.html").write_text("<p>All</p>")
    target = ZipTarget(
        "sles", "16.0", "en-us", target.target_dir, ("html", "single-html", "pdf")
    )

    assert read_names(create_zip_archive(target)) == [
        "sles-16.0-en-us/html/admin/index.html",
        "sles-16.0-en-us/pdf/admin.pdf",
        "sles-16.0-en-us/single-html/admin/index.html",
    ]


def test_create_zip_archive_follows_outside_links(
    target: ZipTarget, tmp_path: Path
) -> None:
    """Links outside the target directory are stored as real files."""
    outside = tmp_path / "outside"
    (outside / "images").mkdir(parents=True)
    (outside / "images/logo.svg").write_text("<svg/>")
    (outside / "style.css").write_text("body {}")
    html_dir = target.target_dir / "html"
    (html_dir / "images").symlink_to(outside / "images", target_is_directory=True)
    (html_dir / "style.css").symlink_to(outside / "style.css")

    zip_path = create_zip_archive(target)

    assert read_names(zip_path) == [
        "sles-16.0-en-us/html/admin/index.html",
        "sles-16.0-en-us/html/images/logo.svg",
        "sles-16.0-en-us/html/style.css",
        "sles-16.0-en-us/pdf/admin.pdf",
    ]
    with zipfile.ZipFile(zip_path) as archive:
        assert archive.read("sles-16.0-en-us/html/style.css") == b"body {}"
        for info in archive.infolist():
            assert not stat.S_ISLNK(info.external_attr >> 16)


def test_create_zip_archive_broken_link(target: ZipTarget) -> None:
    """A broken link stops the archive and keeps the old one."""
    target.zip_path.write_bytes(b"old archive")
    (target.target_dir / "html/missing.css").symlink_to("does-not-exist.css")

    with pytest.raises(ZipArchiveError, match="Broken symlink"):
        create_zip_archive(target)

    assert target.zip_path.read_bytes() == b"old archive"
    assert not list(target.target_dir.glob(".*.tmp"))


def test_create_zip_archive_write_error(tmp_path: Path) -> None:
    """A file system error is reported as an archive error."""
    target = ZipTarget("sles", "16.0", "en-us", tmp_path / "missing", ("html",))

    with pytest.raises(ZipArchiveError, match="Cannot create"):
        create_zip_archive(target)


def test_iter_archive_files_broken_root_link(tmp_path: Path) -> None:
    """A broken link as the format directory is reported."""
    (tmp_path / "html").symlink_to(tmp_path / "does-not-exist")

    with pytest.raises(ZipArchiveError, match="Broken symlink"):
        list(iter_archive_files(tmp_path / "html", "root"))


def test_iter_archive_files_self_link(tmp_path: Path) -> None:
    """A link that points to itself is a loop."""
    (tmp_path / "self").symlink_to(tmp_path / "self")

    with pytest.raises(ZipArchiveError, match="Symlink loop"):
        list(iter_archive_files(tmp_path, "root"))


def test_iter_archive_files_directory_loop(tmp_path: Path) -> None:
    """A link back to a parent directory is a loop."""
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub/up").symlink_to("..", target_is_directory=True)

    with pytest.raises(ZipArchiveError, match="Symlink loop"):
        list(iter_archive_files(tmp_path, "root"))


@pytest.mark.parametrize(
    "error, message",
    [
        (RuntimeError("Symlink loop from 'link'"), "Symlink loop"),
        (PermissionError(errno.EACCES, "Permission denied"), "Cannot resolve symlink"),
    ],
)
def test_iter_archive_files_resolve_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception, message: str
) -> None:
    """Other errors from resolving a link stop the archive, too."""
    (tmp_path / "link").symlink_to("file.txt")
    (tmp_path / "file.txt").write_text("text")
    resolve = Path.resolve

    def fake_resolve(path: Path, strict: bool = False) -> Path:
        if path.name == "link":
            raise error
        return resolve(path, strict=strict)

    monkeypatch.setattr(Path, "resolve", fake_resolve)

    with pytest.raises(ZipArchiveError, match=message):
        list(iter_archive_files(tmp_path, "root"))


def test_iter_archive_files_skips_special_files(tmp_path: Path) -> None:
    """Special files like named pipes are skipped."""
    os.mkfifo(tmp_path / "pipe")
    (tmp_path / "file.txt").write_text("text")

    names = [name for _, name in iter_archive_files(tmp_path, "root")]

    assert names == ["root/file.txt"]


def test_iter_archive_files_same_target_twice(tmp_path: Path) -> None:
    """Two links to the same directory are no loop."""
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "a.txt").write_text("a")
    source = tmp_path / "source"
    source.mkdir()
    (source / "one").symlink_to(shared, target_is_directory=True)
    (source / "two").symlink_to(shared, target_is_directory=True)

    names = [name for _, name in iter_archive_files(source, "root")]

    assert names == ["root/one/a.txt", "root/two/a.txt"]


@pytest.mark.asyncio
async def test_process(tmp_path: Path, target: ZipTarget) -> None:
    """The process creates one archive for each docset."""
    portal = tmp_path / "portal.xml"
    portal.write_text(PORTAL_XML, encoding="utf-8")

    zip_paths = await process(
        portal, tmp_path / "target", TARGET_DIR_DYN, [Doctype.from_str("sles/16.0")]
    )

    assert zip_paths == [target.zip_path]
    assert target.zip_path.is_file()


@pytest.mark.asyncio
async def test_process_missing_build(tmp_path: Path, target: ZipTarget) -> None:
    """No archive is created if a build is missing."""
    portal = tmp_path / "portal.xml"
    portal.write_text(PORTAL_XML, encoding="utf-8")
    (target.target_dir / "pdf/admin.pdf").unlink()

    with pytest.raises(ZipArchiveError, match="Missing build output"):
        await process(
            portal, tmp_path / "target", TARGET_DIR_DYN, [Doctype.from_str("sles/16.0")]
        )

    assert not target.zip_path.exists()


@pytest.mark.asyncio
async def test_process_broken_format_link(tmp_path: Path, target: ZipTarget) -> None:
    """A broken link as a format directory is reported as a broken link."""
    portal = tmp_path / "portal.xml"
    portal.write_text(PORTAL_XML, encoding="utf-8")
    html_dir = target.target_dir / "html"
    html_dir.rename(target.target_dir / "html-old")
    html_dir.symlink_to(target.target_dir / "does-not-exist")

    with pytest.raises(ZipArchiveError, match="Broken symlink"):
        await process(
            portal, tmp_path / "target", TARGET_DIR_DYN, [Doctype.from_str("sles/16.0")]
        )

    assert not target.zip_path.exists()


@pytest.mark.asyncio
async def test_process_no_deliverables(tmp_path: Path) -> None:
    """A docset with only EPUB output is an error."""
    portal = tmp_path / "portal.xml"
    portal.write_text(PORTAL_XML, encoding="utf-8")

    with pytest.raises(
        ZipArchiveError, match="No HTML, single-HTML or PDF output enabled"
    ):
        await process(
            portal,
            tmp_path / "target",
            TARGET_DIR_DYN,
            [Doctype.from_str("sled/16.0/en-us")],
        )
