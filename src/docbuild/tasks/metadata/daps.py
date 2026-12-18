"""DAPS command construction and deliverable processing."""

import asyncio
from collections.abc import Callable
import json
import logging
import os
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from docbuild.models.cache import Cache
from docbuild.models.deliverable import Deliverable
from docbuild.models.manifest import Document
from docbuild.notifications import record_failure

from ...config.app import normalize_runtime_placeholders
from ...utils.contextmgr import PersistentOnErrorTemporaryDirectory, edit_json
from ...utils.git import ManagedGitRepo
from ...utils.shell import communicate_and_reap, run_command, subprocess_env
from .manifest import metadata_path
from .prebuilt import extract_prebuilt_metadata

log = logging.getLogger(__name__)


async def get_daps_hashes(
    worktree_dir: Path,
    dcfile_path: Path,
    daps_list_srcfiles_tmpl: str,
    *,
    deliverable: Deliverable | None = None,
) -> dict[str, str]:
    """Run daps list-srcfiles --hashes and parse the output.

    Converts absolute paths to relative paths based on the worktree.
    """
    cmd_str = normalize_runtime_placeholders(daps_list_srcfiles_tmpl).format(
        dcfile=str(dcfile_path)
    )
    cmd = shlex.split(cmd_str)

    # Use the centralized run_command utility
    result = await run_command(cmd, cwd=worktree_dir, own_group=True)

    if result.returncode != 0:
        record_failure("Metadata source listing", result.stderr, deliverable)
        log.error("daps list-srcfiles failed: %s", result.stderr)
        return {}

    hashes = {}
    for line in result.stdout.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue

        parts = line.rsplit(":", maxsplit=1)
        if len(parts) == 2:
            abs_path, md5 = parts
            try:
                # Make path relative to worktree for consistent caching across runs
                rel_path = str(Path(abs_path).relative_to(worktree_dir))
                hashes[rel_path] = md5
            except ValueError:
                hashes[abs_path] = md5

    return hashes


def get_daps_command(
    worktree_dir: Path,
    dcfile_path: Path,
    outputjson: Path,
    dapstmpl: str,
) -> list[str]:
    """Construct the DAPS command for native execution.

    :param worktree_dir: The working directory for the git worktree.
    :param dcfile_path: Absolute path to the DC file within the worktree.
    :param outputjson: Path where DAPS should write its JSON output.
    :param dapstmpl: A template string with ``{builddir}``, ``{dcfile}``,
        and ``{output}`` placeholders.
    :return: A list of command arguments suitable for ``subprocess.exec``.
    """
    raw_daps_cmd = normalize_runtime_placeholders(dapstmpl).format(
        builddir=str(worktree_dir),
        dcfile=str(dcfile_path),
        output=str(outputjson),
    )
    return shlex.split(raw_daps_cmd)


def _refresh_metadata(path: Path, deliverable: Deliverable) -> None:
    """Classify decoding errors only when reading the deliverable output."""
    try:
        update_metadata_json(path, deliverable)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise MetadataError(f"Invalid metadata in {path}: {exc}") from exc


def update_metadata_json(outputjson: Path, deliverable: Deliverable) -> None:
    """Update the generated metadata JSON with deliverable-specific details.

    :param outputjson: Path to the JSON file written by DAPS.
    :param deliverable: The Deliverable whose metadata should be merged in.
    """
    fmt = deliverable.format
    with edit_json(outputjson) as jsonconfig:
        if not (
            isinstance(jsonconfig, dict)
            and isinstance(jsonconfig.get("docs"), list)
            and jsonconfig["docs"]
            and isinstance(jsonconfig["docs"][0], dict)
            and isinstance(jsonconfig["docs"][0].get("format"), dict)
        ):
            raise MetadataError(f"Incomplete metadata in {outputjson}")
        doc = jsonconfig["docs"][0]
        doc["dcfile"] = deliverable.xml.dcfile
        doc["format"]["html"] = deliverable.paths.html_path
        if fmt.get("pdf"):
            doc["format"]["pdf"] = deliverable.paths.pdf_path
        else:
            doc["format"].pop("pdf", None)
        if fmt.get("single-html"):
            doc["format"]["single-html"] = deliverable.paths.singlehtml_path
        else:
            doc["format"].pop("single-html", None)
        doc["lang"] = str(deliverable.xml.lang)
        # Keep category at the document level, not per translated doc entry.
        doc.pop("category", None)
        if category := deliverable.xml.categoryid:
            jsonconfig["category"] = category
        else:
            jsonconfig.pop("category", None)


class MetadataError(Exception):
    """Invalid or unavailable metadata for one deliverable."""


def validate_document(path: Path) -> Document:
    """Read a complete document before accepting it for build or cache reuse."""
    try:
        document = Document.model_validate_json(path.read_bytes())
    except FileNotFoundError as exc:
        raise MetadataError(f"Missing metadata: {path}") from exc
    except ValidationError as exc:
        raise MetadataError(f"Invalid metadata in {path}: {exc}") from exc
    if not document.docs or any(
        not (doc.title or "").strip()
        or not (doc.lang or "").strip()
        or not doc.format.html.strip()
        for doc in document.docs
    ):
        raise MetadataError(f"Incomplete document metadata in {path}")
    return document


async def process_deliverable(  # noqa: C901
    deliverable: Deliverable,
    repo_dir: Path,
    tmp_repo_dir: Path,
    meta_cache_dir: Path,
    prebuilt_dir: Path,
    *,
    dapstmpl: str,
    daps_list_srcfiles_tmpl: str,
    skip_repo_update: bool = False,
    env_config_hash: str = "",
    validate_output: bool = False,
    documents: dict[str, Document] | None = None,
    on_skip: Callable[[], None] | None = None,
    on_status: Callable[[str], None] | None = None,
) -> tuple[bool, Deliverable]:
    """Process a single deliverable asynchronously.

    Creates a temporary clone of the deliverable's repository, checks out the
    correct branch, and executes DAPS to generate metadata.

    :param deliverable: The Deliverable object to process.
    :param repo_dir: Path to the base repositories directory.
    :param tmp_repo_dir: Path to the temporary worktree directory.
    :param meta_cache_dir: Path to the metadata cache output directory.
    :param dapstmpl: A template string with the daps command and potential placeholders.
    :param skip_repo_update: If True, do not update/fetch the bare repository.
    :param validate_output: Validate generated metadata before saving dependency hashes.
    :param documents: Retain validated output for this build's manifest.
    :return: A tuple of ``(success, deliverable)``.
    """
    log.info("> Processing deliverable: %s", deliverable.full_id)

    if not deliverable.xml.dcfile:
        log.info(
            "Deliverable %s is prebuilt. Extracting metadata from Antora HTML...",
            deliverable.full_id,
        )

        try:
            # 1. Run the extractor
            try:
                meta_dict = extract_prebuilt_metadata(
                    deliverable, prebuilt_dir, validate_output=validate_output
                )
            except (ValidationError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise MetadataError(f"Invalid prebuilt metadata: {exc}") from exc

            # 2. Write it to the metadata cache JSON file
            outputdir = meta_cache_dir / deliverable.paths.relpath
            outputdir.mkdir(parents=True, exist_ok=True)

            outputjson = metadata_path(deliverable, meta_cache_dir)
            if outputjson is None:
                if validate_output:
                    raise MetadataError("Missing metadata filename")
                outputjson = (
                    outputdir / f"{deliverable._node.get('id', 'prebuilt')}.json"
                )

            with open(outputjson, "w", encoding="utf-8") as f:
                json.dump(meta_dict, f, indent=2)

            log.debug(
                "Successfully extracted and saved prebuilt metadata for %s",
                deliverable.full_id,
            )
            return True, deliverable

        except Exception as e:
            if validate_output:
                raise
            record_failure("Prebuilt metadata", e, deliverable)
            log.error(
                "Failed to extract metadata for prebuilt deliverable %s: %s",
                deliverable.full_id,
                e,
            )
            return False, deliverable

    bare_repo_path = repo_dir / deliverable.git.slug
    if not bare_repo_path.is_dir():
        record_failure(
            "Repository preparation",
            f"Bare repository missing: {bare_repo_path}",
            deliverable,
        )
        log.error(
            "Bare repository not found for %s at %s",
            deliverable.git.name,
            bare_repo_path,
        )
        if validate_output:
            raise FileNotFoundError(bare_repo_path)
        return False, deliverable

    outputdir = meta_cache_dir / deliverable.paths.relpath
    outputdir.mkdir(parents=True, exist_ok=True)
    outputjson = outputdir / deliverable.xml.dcfile

    diagnostic = ""
    stage = "Repository preparation"
    try:
        async with PersistentOnErrorTemporaryDirectory(
            dir=str(tmp_repo_dir),
            prefix=(
                f"clone-{deliverable.xml.product_id}-{deliverable.xml.docset_path}"
                f"-{deliverable.xml.lang}-{deliverable.xml.dcfile}_"
            ),
        ) as worktree_dir:
            mg = ManagedGitRepo(deliverable.git.url, repo_dir)
            if not skip_repo_update:
                if not await mg.clone_bare():
                    raise RuntimeError(
                        f"Failed to ensure bare repository for {deliverable.full_id}"
                    )

            stage = "Worktree creation"
            if on_status:
                on_status(f"Creating worktree for {deliverable.full_id}")
            try:
                await mg.create_worktree(worktree_dir, deliverable.branch)
            except Exception as e:
                raise RuntimeError(
                    f"Failed to create worktree for {deliverable.full_id}: {e}"
                ) from e
            finally:
                if on_status:
                    on_status(deliverable.full_id)

            stage = "Metadata generation"
            full_dcfile_path = (
                Path(worktree_dir) / deliverable.subdir / deliverable.xml.dcfile
            )

            # --- CACHE CHECK LOGIC ---
            cache_file = outputdir / f"{deliverable.xml.dcfile}.cache.json"
            old_cache = Cache.from_json(cache_file)

            # Fetch current hashes using our new helper with the configured template
            current_file_hashes = await get_daps_hashes(
                Path(worktree_dir),
                full_dcfile_path,
                daps_list_srcfiles_tmpl,
                deliverable=deliverable,
            )
            new_cache = Cache(
                env_config_hash=env_config_hash, file_hashes=current_file_hashes
            )

            # If the hashes match, SKIP!
            if (
                old_cache.combined_hash == new_cache.combined_hash
                and outputjson.is_file()
            ):
                _refresh_metadata(outputjson, deliverable)
                log.info(
                    "Cache hit for %s! Skipping DAPS execution.", deliverable.full_id
                )
                if on_skip:
                    on_skip()
                return True, deliverable

            log.info("Cache miss for %s. Running full build...", deliverable.full_id)

            # Never let a failed generation overwrite a previous cache hit.
            with TemporaryDirectory(dir=outputdir, prefix=".metadata-") as staging:
                pending = Path(staging) / outputjson.name
                cmd = get_daps_command(
                    Path(worktree_dir),
                    full_dcfile_path,
                    pending,
                    dapstmpl,
                )

                daps_proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    env=subprocess_env(),
                    stdin=asyncio.subprocess.DEVNULL,
                    start_new_session=os.name == "posix",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                _, stderr_data = await communicate_and_reap(
                    daps_proc, own_group=os.name == "posix"
                )

                if daps_proc.returncode != 0:
                    diagnostic = stderr_data.decode(errors="replace").strip()
                    log.error("DAPS Error: %s", diagnostic)
                    raise MetadataError(
                        diagnostic or f"DAPS failed for {deliverable.full_id}"
                    )

                if not pending.is_file():
                    raise MetadataError(f"Missing metadata: {outputjson}")
                _refresh_metadata(pending, deliverable)
                document = validate_document(pending) if validate_output else None
                pending_cache = Path(staging) / cache_file.name
                new_cache.to_json(pending_cache)
                # Retire the previous hash only after both new files are ready.
                # An interruption between renames must leave a cache miss.
                cache_file.unlink(missing_ok=True)
                pending.replace(outputjson)
                pending_cache.replace(cache_file)

        if document is not None and documents is not None:
            documents[deliverable.full_id] = document

        log.debug("Updated metadata JSON and cache for %s", deliverable.full_id)
        return True, deliverable

    except Exception as e:
        if validate_output:
            raise
        record_failure(stage, diagnostic or e, deliverable)
        log.error("Error processing %s: %s", deliverable.full_id, str(e))
        return False, deliverable
