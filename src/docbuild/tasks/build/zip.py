"""Create ZIP archives from the built HTML, single-HTML and PDF output."""

import asyncio
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
import errno
import logging
import os
from pathlib import Path
from typing import Literal
import zipfile

from lxml import etree  # type: ignore

from ...models.doctype import Doctype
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

ALL_SUPPORTED = "*/*@supported/*"
"""The doctype that selects all supported docsets in all languages."""


class ZipArchiveError(Exception):
    """Raised when a ZIP archive cannot be created."""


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


def find_missing_builds(targets: Iterable[ZipTarget]) -> list[Path]:
    """Find the format directories that do not exist or are empty.

    :param targets: The ZIP targets to check.
    :return: The missing format directories.
    :raises ZipArchiveError: If a format directory is a broken link or
        part of a loop.
    """
    missing = []
    for target in targets:
        for fmt in target.formats:
            format_dir = target.target_dir / fmt
            if format_dir.is_symlink():
                # Report a broken link as such, not as a missing build
                _resolve_link(format_dir)
            if not format_dir.is_dir() or not any(format_dir.iterdir()):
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


def _walk(
    directory: Path, arcname: str, active: frozenset[Path]
) -> Iterator[tuple[Path, str]]:
    """Walk a directory and follow all symlinks.

    :param directory: The directory to walk. It can be a symlink.
    :param arcname: The name of ``directory`` inside the archive.
    :param active: The real paths of all directories above ``directory``
        that are still being walked.
    :yields: The real path of each file and its name inside the archive.
    :raises ZipArchiveError: If a link is broken or leads back into a
        directory that is still being walked.
    """
    real_dir = (
        _resolve_link(directory) if directory.is_symlink() else directory.resolve()
    )
    if real_dir in active:
        raise ZipArchiveError(f"Symlink loop at {directory} -> {real_dir}")
    active = active | {real_dir}

    with os.scandir(directory) as scan:
        entries = sorted(scan, key=lambda entry: entry.name)

    for entry in entries:
        path = Path(entry.path)
        name = f"{arcname}/{entry.name}"
        real = _resolve_link(path) if entry.is_symlink() else path

        if real.is_dir():
            yield from _walk(path, name, active)
        elif real.is_file():
            yield real, name
        else:
            log.warning("Skipping special file %s", path)


def iter_archive_files(source_dir: Path, arcname: str) -> Iterator[tuple[Path, str]]:
    """Iterate over all files below a directory for a ZIP archive.

    Symlinks are followed, even when they point outside the target directory.
    The archive gets the real file under the name of the link.
    So the archive never contains a link.

    :param source_dir: The directory to walk, for example the HTML directory.
    :param arcname: The name of ``source_dir`` inside the archive.
    :yields: The real path of each file and its name inside the archive,
        sorted by name.
    :raises ZipArchiveError: If a link is broken or part of a loop.
    """
    yield from _walk(source_dir, arcname, frozenset())


def create_zip_archive(target: ZipTarget) -> Path:
    """Create the ZIP archive of one product, docset and language.

    The archive has one root folder, ``PRODUCT-DOCSET-LANG``. It holds one
    folder for each format, for example ``html`` and ``pdf``.
    The archive is first written to a temporary file. It replaces an older
    archive only when it is complete.

    :param target: The ZIP target to create the archive for.
    :return: The path of the new ZIP archive.
    :raises ZipArchiveError: If a link is broken or part of a loop, or if a
        file cannot be read or written.
    """
    tmp_path = target.zip_path.with_name(f".{target.zip_path.name}.tmp")
    try:
        with zipfile.ZipFile(
            tmp_path, "w", compression=zipfile.ZIP_DEFLATED, strict_timestamps=False
        ) as archive:
            for fmt in target.formats:
                for real_file, arcname in iter_archive_files(
                    target.target_dir / fmt, f"{target.name}/{fmt}"
                ):
                    archive.write(real_file, arcname)
        tmp_path.replace(target.zip_path)
    except BaseException as err:
        tmp_path.unlink(missing_ok=True)
        if isinstance(err, OSError):
            raise ZipArchiveError(f"Cannot create {target.zip_path}: {err}") from err
        raise

    log.info("Created ZIP archive %s", target.zip_path)
    return target.zip_path


async def process(
    main_portal_config: Path,
    target_base_dir: Path,
    target_dir_dyn: str,
    doctypes: Iterable[Doctype],
) -> list[Path]:
    """Create the ZIP archives for all given doctypes.

    All builds are checked first. If one is missing, no archive is created.

    :param main_portal_config: The path of the main portal config.
    :param target_base_dir: The base directory of the build output.
    :param target_dir_dyn: The template for the docset directory below
        ``target_base_dir``.
    :param doctypes: The doctypes to create the archives for.
    :return: The paths of the new ZIP archives.
    :raises ZipArchiveError: If no deliverable enables a format of
        :data:`ZIP_FORMATS`, if a build is missing, if a link is broken or
        part of a loop, or if a file cannot be read or written.
    """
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

    missing = await asyncio.to_thread(find_missing_builds, targets)
    if missing:
        raise ZipArchiveError(
            "Missing build output. Build these first:\n"
            + "\n".join(f"  {path}" for path in missing)
        )

    return [await asyncio.to_thread(create_zip_archive, target) for target in targets]
