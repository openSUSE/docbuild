"""Create ZIP archives from the built HTML, single-HTML and PDF output."""

import asyncio
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
import errno
import logging
import os
from pathlib import Path
import secrets
from typing import Literal
import zipfile

from lxml import etree  # type: ignore

from ...exceptions import ZipArchiveError
from ...models.doctype import Doctype
from ...utils.concurrency import TaskFailedError, run_parallel
from ..metadata.deliverables import get_deliverable_from_doctype
from ..portal import parse_portal_config
from ..publish import render_target_suffix

log = logging.getLogger(__name__)

ZIP_FORMATS: tuple[Literal["html", "single-html", "pdf"], ...] = (
    "html",
    "single-html",
    "pdf",
)
"""The build formats that go into a ZIP archive, in this order."""


@dataclass(frozen=True)
class ZipTarget:
    """One ZIP archive for a product, a docset and a language.

    :param product: The product acronym, for example ``sles``.
    :param docset: The docset path of the product, for example ``16.0``.
    :param lang: The language code, for example ``en-us``.
    :param target_dir: The docset directory in the target directory.
        It holds the format directories and the ZIP archive.
    :param formats: The formats that go into the ZIP archive.
    """

    product: str
    docset: str
    lang: str
    target_dir: Path
    formats: tuple[str, ...]

    @property
    def name(self) -> str:
        """Return the base name of the archive, ``PRODUCT-DOCSET-LANG``.

        It is also the name of the root folder inside the archive.
        A ``/`` in the docset path becomes ``-``, so the name stays one
        file name.
        """
        docset = self.docset.replace("/", "-")
        return f"{self.product}-{docset}-{self.lang}"

    @property
    def zip_path(self) -> Path:
        """Return the path of the ZIP archive inside the docset directory."""
        return self.target_dir / f"{self.name}.zip"


def collect_zip_targets(
    root: etree._ElementTree,
    doctypes: Iterable[Doctype],
    target_base_dir: Path,
    target_dir_dyn: str,
) -> list[ZipTarget]:
    """Collect one ZIP target for each product, docset and language.

    All deliverables of a docset share the same format directories.
    So the formats of a target are all formats of :data:`ZIP_FORMATS`
    that at least one of its deliverables enables.

    :param root: The parsed portal config.
    :param doctypes: The doctypes to collect the targets for.
    :param target_base_dir: The base directory of the build output.
    :param target_dir_dyn: The template for the docset directory below
        ``target_base_dir``, for example ``{{lang}}/{{product}}/{{docset}}``.
    :return: The ZIP targets, sorted by their docset directory.
    """
    found: dict[Path, tuple[str, str, str]] = {}
    formats: dict[Path, set[str]] = {}

    for doctype in doctypes:
        for deliverable in get_deliverable_from_doctype(root, doctype):
            if not deliverable.xml.is_dc:
                continue

            target_dir = target_base_dir / render_target_suffix(
                target_dir_dyn, deliverable
            )
            found.setdefault(
                target_dir,
                (
                    deliverable.xml.product_id,
                    str(deliverable.xml.docset_path),
                    str(deliverable.xml.lang),
                ),
            )
            enabled = formats.setdefault(target_dir, set())
            enabled.update(fmt for fmt in ZIP_FORMATS if deliverable.format.get(fmt))

    targets = []
    for target_dir, (product, docset, lang) in sorted(found.items()):
        enabled = tuple(fmt for fmt in ZIP_FORMATS if fmt in formats[target_dir])
        if not enabled:
            log.warning(
                "No HTML, single-HTML or PDF format enabled for %s. Skipping.",
                target_dir,
            )
            continue
        targets.append(ZipTarget(product, docset, lang, target_dir, enabled))

    return targets


def find_missing_builds(
    targets: Iterable[ZipTarget], trusted_root: Path | None
) -> list[Path]:
    """Find the format directories that have no file for the archive.

    A format directory that only holds empty directories counts as missing,
    because the archive would get nothing from it.

    :param targets: The ZIP targets to check.
    :param trusted_root: The real path that all symlinks must stay below,
        or ``None`` to follow symlinks to anywhere.
    :return: The missing format directories.
    :raises ZipArchiveError: If a link is broken, part of a loop or points
        outside ``trusted_root``, or if a directory cannot be read.
    """
    missing = []
    for target in targets:
        for fmt in target.formats:
            format_dir = target.target_dir / fmt
            if format_dir.is_symlink():
                # Report a broken or outside link as such, not as a missing build
                _resolve_trusted_link(format_dir, trusted_root)
            files = iter_archive_files(format_dir, fmt, trusted_root)
            if not format_dir.is_dir() or next(files, None) is None:
                missing.append(format_dir)
    return missing


def _resolve_link(path: Path) -> Path:
    """Return the real path of a symlink.

    :param path: The symlink to resolve.
    :return: The resolved path.
    :raises ZipArchiveError: If the link is broken, part of a loop or
        cannot be read.
    """
    try:
        return path.resolve(strict=True)
    except RuntimeError as err:
        # Python 3.12 raises RuntimeError for a symlink loop
        raise ZipArchiveError(f"Symlink loop at {path}") from err
    except OSError as err:
        if err.errno == errno.ELOOP:
            raise ZipArchiveError(f"Symlink loop at {path}") from err
        if err.errno in (errno.ENOENT, errno.ENOTDIR):
            raise ZipArchiveError(
                f"Broken symlink {path} -> {os.readlink(path)}"
            ) from err
        raise ZipArchiveError(f"Cannot resolve symlink {path}: {err}") from err


def _check_trusted(path: Path, real: Path, trusted_root: Path | None) -> None:
    """Make sure that the real path of ``path`` stays below the trusted root.

    :param path: The path as it appears in the build output.
    :param real: The real path of ``path``.
    :param trusted_root: The real path that ``real`` must stay below, or
        ``None`` to allow every path.
    :raises ZipArchiveError: If ``real`` is outside ``trusted_root``.
    """
    if trusted_root is not None and not real.is_relative_to(trusted_root):
        raise ZipArchiveError(
            f"{path} points outside the target directory to {real}. "
            "Use --follow-external-links to add files from outside."
        )


def _resolve_trusted_link(path: Path, trusted_root: Path | None) -> Path:
    """Return the real path of a symlink that stays below the trusted root.

    :param path: The symlink to resolve.
    :param trusted_root: The real path that the link must stay below, or
        ``None`` to allow links to anywhere.
    :return: The resolved path.
    :raises ZipArchiveError: If the link is broken, part of a loop or
        points outside ``trusted_root``.
    """
    real = _resolve_link(path)
    _check_trusted(path, real, trusted_root)
    return real


def _walk(
    directory: Path,
    arcname: str,
    active: frozenset[Path],
    trusted_root: Path | None,
) -> Iterator[tuple[Path, str]]:
    """Walk a directory and follow all symlinks.

    :param directory: The directory to walk. It can be a symlink.
    :param arcname: The name of ``directory`` inside the archive.
    :param active: The real paths of all directories above ``directory``
        that are still being walked.
    :param trusted_root: The real path that all symlinks must stay below,
        or ``None`` to follow symlinks to anywhere.
    :yields: The real path of each file and its name inside the archive.
    :raises ZipArchiveError: If a link is broken, points outside
        ``trusted_root`` or leads back into a directory that is still
        being walked, or if a directory cannot be read.
    """
    if directory.is_symlink():
        real_dir = _resolve_trusted_link(directory, trusted_root)
    else:
        real_dir = directory.resolve()
        # A parent directory can be a symlink, too
        _check_trusted(directory, real_dir, trusted_root)
    if real_dir in active:
        raise ZipArchiveError(f"Symlink loop at {directory} -> {real_dir}")
    active = active | {real_dir}

    try:
        with os.scandir(directory) as scan:
            entries = sorted(scan, key=lambda entry: entry.name)
    except OSError as err:
        raise ZipArchiveError(f"Cannot read directory {directory}: {err}") from err

    for entry in entries:
        path = Path(entry.path)
        name = f"{arcname}/{entry.name}"
        real = _resolve_trusted_link(path, trusted_root) if entry.is_symlink() else path

        if real.is_dir():
            yield from _walk(path, name, active, trusted_root)
        elif real.is_file():
            yield real, name
        else:
            log.warning("Skipping special file %s", path)


def iter_archive_files(
    source_dir: Path, arcname: str, trusted_root: Path | None
) -> Iterator[tuple[Path, str]]:
    """Iterate over all files below a directory for a ZIP archive.

    Symlinks are followed. The archive gets the real file under the name of
    the link, so the archive never contains a link.
    If ``trusted_root`` is set, every link must stay below it. This keeps
    other files of the host out of the archive.

    :param source_dir: The directory to walk, for example the HTML directory.
    :param arcname: The name of ``source_dir`` inside the archive.
    :param trusted_root: The real path that all symlinks must stay below,
        or ``None`` to follow symlinks to anywhere.
    :yields: The real path of each file and its name inside the archive,
        sorted by name.
    :raises ZipArchiveError: If a link is broken, part of a loop or points
        outside ``trusted_root``, or if a directory cannot be read.
    """
    yield from _walk(source_dir, arcname, frozenset(), trusted_root)


def create_zip_archive(target: ZipTarget, trusted_root: Path | None) -> Path:
    """Create the ZIP archive of one product, docset and language.

    The archive has one root folder, ``PRODUCT-DOCSET-LANG``. It holds one
    folder for each format, for example ``html`` and ``pdf``.
    The archive is first written to a new temporary file with a random name.
    It replaces an older archive only when it is complete.

    :param target: The ZIP target to create the archive for.
    :param trusted_root: The real path that all symlinks must stay below,
        or ``None`` to follow symlinks to anywhere.
    :return: The path of the new ZIP archive.
    :raises ZipArchiveError: If a link is broken, part of a loop or points
        outside ``trusted_root``, or if a file cannot be read or written.
    """
    tmp_path = target.zip_path.with_name(
        f".{target.zip_path.name}.{secrets.token_hex(8)}.tmp"
    )
    try:
        # O_EXCL fails if anything already exists at the path, including a symlink
        fd = os.open(tmp_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
    except OSError as err:
        raise ZipArchiveError(f"Cannot create {target.zip_path}: {err}") from err

    try:
        with (
            os.fdopen(fd, "wb") as tmp_file,
            zipfile.ZipFile(
                tmp_file,
                "w",
                compression=zipfile.ZIP_DEFLATED,
                strict_timestamps=False,
            ) as archive,
        ):
            for fmt in target.formats:
                for real_file, arcname in iter_archive_files(
                    target.target_dir / fmt, f"{target.name}/{fmt}", trusted_root
                ):
                    archive.write(real_file, arcname)
        tmp_path.replace(target.zip_path)
    except Exception as err:
        tmp_path.unlink(missing_ok=True)
        if isinstance(err, OSError):
            raise ZipArchiveError(f"Cannot create {target.zip_path}: {err}") from err
        raise

    log.info("Created ZIP archive %s", target.zip_path)
    return target.zip_path


async def create_zip_archive_in_thread(
    target: ZipTarget, trusted_root: Path | None
) -> Path:
    """Run :func:`create_zip_archive` in a worker thread.

    This way, the event loop is not blocked, and several archives can be
    written at the same time.

    :param target: The ZIP target to create the archive for.
    :param trusted_root: The real path that all symlinks must stay below,
        or ``None`` to follow symlinks to anywhere.
    :return: The path of the new ZIP archive.
    :raises ZipArchiveError: See :func:`create_zip_archive`.
    """
    return await asyncio.to_thread(create_zip_archive, target, trusted_root)


async def process(
    main_portal_config: Path,
    target_base_dir: Path,
    target_dir_dyn: str,
    doctypes: Iterable[Doctype],
    follow_external_links: bool = False,
    max_workers: int | None = None,
) -> list[Path]:
    """Create the ZIP archives for all given doctypes.

    All builds are checked first. If one is missing, no archive is created.
    By default, all symlinks must stay below ``target_base_dir``.

    Up to ``max_workers`` archives are created at the same time.
    If an archive fails, the other archives are still created.
    All errors are reported together at the end.

    :param main_portal_config: The path of the main portal config.
    :param target_base_dir: The base directory of the build output.
    :param target_dir_dyn: The template for the docset directory below
        ``target_base_dir``.
    :param doctypes: The doctypes to create the archives for.
    :param follow_external_links: Also follow symlinks that point outside
        ``target_base_dir``.
    :param max_workers: The maximum number of archives that are created
        at the same time. If it is ``None``, half of the CPUs are used,
        like the default ``half`` of ``max_workers`` in the app config.
    :return: The paths of the new ZIP archives, sorted by path.
    :raises ZipArchiveError: If no deliverable enables a format of
        :data:`ZIP_FORMATS`, if a build is missing, if a link is broken,
        part of a loop or points outside ``target_base_dir`` without
        ``follow_external_links``, or if a file cannot be read or written.
    """
    trusted_root = None if follow_external_links else target_base_dir.resolve()
    root = await parse_portal_config(main_portal_config)
    doctypes = list(doctypes)
    targets = await asyncio.to_thread(
        collect_zip_targets, root, doctypes, target_base_dir, target_dir_dyn
    )
    if not targets:
        raise ZipArchiveError(
            "No HTML, single-HTML or PDF output enabled for "
            + ", ".join(str(dt) for dt in doctypes)
        )

    missing = await asyncio.to_thread(find_missing_builds, targets, trusted_root)
    if missing:
        raise ZipArchiveError(
            "Missing build output. Build these first:\n"
            + "\n".join(f"  {path}" for path in missing)
        )

    if max_workers is None:
        max_workers = max(1, (os.cpu_count() or 1) // 2)

    created: list[Path] = []
    failed: list[TaskFailedError[ZipTarget]] = []
    async for result in run_parallel(
        targets,
        create_zip_archive_in_thread,
        max_workers,
        name="zip",
        trusted_root=trusted_root,
    ):
        if isinstance(result, TaskFailedError):
            failed.append(result)
        else:
            created.append(result)

    failed.sort(key=lambda error: error.item.zip_path)
    for error in failed:
        if not isinstance(error.original_exception, ZipArchiveError):
            raise error.original_exception
    if failed:
        raise ZipArchiveError(
            "\n".join(str(error.original_exception) for error in failed)
        )

    return sorted(created)
