"""Runner for the build task."""

import asyncio
from contextlib import nullcontext
from datetime import UTC, datetime
import logging
from pathlib import Path
import shlex
import tempfile
from typing import Literal

from lxml import etree  # type: ignore

from docbuild.notifications import record_failure
from docbuild.tasks.build.llms.generator import (
    LLMSContribution,
    generate_llms_markdown,
    generate_llmstxt as generate_llmstxt,
    load_llms_output_path_owners,
    update_llms_txt,
)

from ...config.app import normalize_runtime_placeholders
from ...exceptions import NoDeliverablesError
from ...models.deliverable import Deliverable
from ...models.doctype import Doctype
from ...models.run import BuildRunState, DeliverableStatus
from ...utils.display import get_live_manager
from ...utils.git import get_head_commit
from ...utils.shell import run_command
from ...utils.sync import RsyncOptions, rsync
from ..metadata.deliverables import find_missing_deliverables
from ..metadata.repos import update_repositories
from ..metadata.runner import get_deliverable_from_doctype
from ..portal import parse_portal_config, report_unmatched_doctypes
from ..publish import render_target_suffix
from ..translations import resolve_actual_translations
from ..worktrees import process_with_shared_worktrees

log = logging.getLogger(__name__)


async def build_format(
    deliverable: Deliverable,
    fmt: Literal["html", "pdf", "single-html", "epub"],
    cwd: Path,
    build_dir: Path,
    daps_tmpl: str,
) -> tuple[bool, str]:
    """Execute the DAPS build command dynamically from a config template."""
    dcfile = deliverable.xml.dcfile
    assert dcfile is not None, "Deliverable must have a DC file."

    cmd_str = normalize_runtime_placeholders(daps_tmpl).format(
        dcfile=dcfile,
        builddir=str(build_dir),
        format=fmt,
    )
    args = shlex.split(cmd_str)

    # Inject canonicals and hreflangs for HTML outputs via DAPS
    if args and args[0] == "daps" and fmt in ("html", "single-html"):
        translations = getattr(deliverable, "resolved_translations", deliverable.xml.translations)
        if translations:
            hreflangs = " ".join(sorted(translations))
            args.extend(["--stringparam", shlex.quote(f"canonicals.hreflangs={hreflangs}")])
            log.debug("Injecting canonicals.hreflangs=%s", hreflangs)

    log.info("Building %s for %s...", fmt, deliverable.full_id)

    try:
        process = await run_command(args, cwd=cwd)
        if process.returncode == 0:
            log.info("Successfully built %s for %s", fmt, deliverable.full_id)
            log.info(" -> Artifacts stored in: %s", build_dir)
            return True, process.stdout

        output = "\n".join(
            text for text in (process.stdout, process.stderr) if text
        ) or "No output captured."
        log.error(
            "Failed to build %s for %s (exit code %s):\n%s",
            fmt,
            deliverable.full_id,
            process.returncode,
            output,
        )
        return False, output
    except Exception as e:
        log.error("Error executing daps for %s: %s", deliverable.full_id, e)
        return False, str(e)


def _record_format_outcome(
    run_state: BuildRunState | None,
    deliverable: Deliverable,
    fmt: str,
    status: DeliverableStatus,
    *,
    stage: str,
    start_time: datetime,
    commit: str | None = None,
    error: str | None = None,
) -> None:
    """Record a single format outcome in run_state when tracking is active."""
    if run_state is None:
        return
    run_state.record_deliverable(
        product=deliverable.xml.product_id or "unknown",
        docset=deliverable.xml.docset_path or "unknown",
        lang=str(deliverable.xml.lang),
        format=fmt,
        status=status,
        stage=stage,
        error=error,
        deliverable_id=deliverable.xml.deliverableid or deliverable.xml.target_id or deliverable.full_id,
        dcfile=deliverable.xml.dcfile,
        title=deliverable.xml.productname,
        repo_url=deliverable.git.url if deliverable.git else None,
        branch=deliverable.branch,
        commit=commit,
        start_time=start_time,
        end_time=datetime.now(UTC),
    )


def _publish_staged_markdown(
    staging_dir: Path,
    llms_dest: Path,
    contribution: LLMSContribution,
    llms_contributions: list[LLMSContribution] | None,
    deliverable: Deliverable,
    fmt: str,
    worktree_dir: Path,
    run_state: BuildRunState | None,
    fmt_start: datetime,
    commit: str | None,
) -> bool:
    """Publish Markdown after HTML sync."""
    try:
        for staged_path in staging_dir.rglob("*"):
            if not (staged_path.is_file() or staged_path.is_symlink()):
                continue
            destination = llms_dest / staged_path.relative_to(staging_dir)
            destination.parent.mkdir(parents=True, exist_ok=True)
            staged_path.replace(destination)
        if llms_contributions is None:
            update_llms_txt(llms_dest, [contribution])
        else:
            llms_contributions.append(contribution)
    except Exception as e:
        record_failure(
            "llms.txt generation",
            e,
            deliverable,
            fmt,
            worktree=worktree_dir,
        )
        log.error("Failed to publish Markdown for %s: %s", deliverable.full_id, e)
        _record_format_outcome(
            run_state,
            deliverable,
            fmt,
            DeliverableStatus.FAILED,
            stage="llms publication",
            start_time=fmt_start,
            commit=commit,
            error=str(e),
        )
        return False
    return True


async def _release_llms_output_path_ownership(
    output_path_owners: dict[Path, str | None] | None,
    output_path_lock: asyncio.Lock | None,
    newly_owned_paths: set[Path],
    deliverable_id: str,
) -> None:
    """Release only paths newly assigned to a failed deliverable."""
    if output_path_owners is None or output_path_lock is None:
        return
    async with output_path_lock:
        for output_path in newly_owned_paths:
            if output_path_owners.get(output_path) == deliverable_id:
                del output_path_owners[output_path]


async def process_single_deliverable(
    deliverable: Deliverable,
    worktree_dir: Path,
    tmp_build_base_dir: Path,
    target_base_dir: Path,
    target_dir_dyn: str,
    daps_tmpls: dict[str, str],
    build_llmstxt: bool = True,
    llmstxt_dir: str = "docs",
    rsync_options: RsyncOptions | None = None,
    llms_result_dir_dyn: str | None = None,
    llms_exclude: list[str] | None = None,
    llms_exclude_extra: list[str] | None = None,
    run_state: BuildRunState | None = None,
    *,
    llms_contributions: list[LLMSContribution] | None = None,
    llms_output_path_owners: dict[Path, str | None] | None = None,
    llms_output_path_lock: asyncio.Lock | None = None,
) -> tuple[bool, Deliverable]:
    """Build and sync formats for one deliverable."""
    safe_id = deliverable.make_safe_name(deliverable.full_id)
    success = True
    cwd = worktree_dir / deliverable.subdir if deliverable.subdir else worktree_dir
    commit = await get_head_commit(worktree_dir) if run_state is not None else None

    for fmt, is_enabled in deliverable.format.items():
        if is_enabled:
            fmt_start = datetime.now(UTC)
            # Fixed string formatting template (removed double braces)
            tmpl = daps_tmpls.get(fmt, "daps -d {dcfile} --builddir {builddir} {format}")

            deliverable_build_dir = Path(
                tempfile.mkdtemp(
                    dir=tmp_build_base_dir,
                    prefix=f"build_{safe_id}_",
                    suffix=f"_{fmt}",
                )
            )

            fmt_success, output = await build_format(
                deliverable, fmt, cwd, deliverable_build_dir, tmpl
            )

            if not fmt_success:
                record_failure(
                    "DAPS build", output, deliverable, fmt, worktree=worktree_dir
                )
                _record_format_outcome(
                    run_state,
                    deliverable,
                    fmt,
                    DeliverableStatus.FAILED,
                    stage="daps build",
                    start_time=fmt_start,
                    commit=commit,
                    error=output.strip() if output else "DAPS command failed",
                )
                success = False
            else:
                # Resolve placeholders for the target path using upstream's normalize_runtime_placeholders
                target_suffix = render_target_suffix(target_dir_dyn, deliverable)
                local_target = Path(target_base_dir) / target_suffix / fmt
                local_target.mkdir(parents=True, exist_ok=True)
                target_dest = local_target

                log.debug("Syncing %s result to %s", fmt, target_dest)

                llms_dest = Path(target_base_dir) / llmstxt_dir
                newly_owned_paths: set[Path] = set()
                try:
                    if fmt == "html" and build_llmstxt:
                        llms_dest.mkdir(parents=True, exist_ok=True)
                        staging_context = tempfile.TemporaryDirectory(
                            dir=llms_dest,
                            prefix=".llms-stage-",
                        )
                    else:
                        staging_context = nullcontext(None)
                    with staging_context as staging_path:
                        contribution = None
                        if staging_path is not None:
                            contribution = await generate_llms_markdown(
                                deliverable=deliverable,
                                target_base_dir=target_base_dir,
                                build_llmstxt=True,
                                llmstxt_dir=llmstxt_dir,
                                llms_exclude=llms_exclude,
                                llms_exclude_extra=llms_exclude_extra,
                                html_dir=deliverable_build_dir,
                                llms_result_dir_dyn=llms_result_dir_dyn,
                                target_dir_dyn=target_dir_dyn,
                                deliverable_route=(target_suffix / fmt).as_posix(),
                                markdown_output_dir=Path(staging_path),
                                output_path_owners=llms_output_path_owners,
                                output_path_lock=llms_output_path_lock,
                                newly_owned_paths=newly_owned_paths,
                            )
                            if contribution is None:
                                await _release_llms_output_path_ownership(
                                    llms_output_path_owners,
                                    llms_output_path_lock,
                                    newly_owned_paths,
                                    deliverable.full_id,
                                )
                                _record_format_outcome(
                                    run_state,
                                    deliverable,
                                    fmt,
                                    DeliverableStatus.FAILED,
                                    stage="llms generation",
                                    start_time=fmt_start,
                                    commit=commit,
                                    error="Failed to generate deliverable Markdown.",
                                )
                                success = False
                                continue

                        sync_result = await rsync(
                            deliverable_build_dir,
                            target_dest,
                            content_only=True,
                            options=rsync_options,
                        )

                        if sync_result.returncode == 0:
                            if (
                                contribution is not None
                                and staging_path is not None
                                and not _publish_staged_markdown(
                                    Path(staging_path),
                                    llms_dest,
                                    contribution,
                                    llms_contributions,
                                    deliverable,
                                    fmt,
                                    worktree_dir,
                                    run_state,
                                    fmt_start,
                                    commit,
                                )
                            ):
                                await _release_llms_output_path_ownership(
                                    llms_output_path_owners,
                                    llms_output_path_lock,
                                    newly_owned_paths,
                                    deliverable.full_id,
                                )
                                success = False
                                continue

                            log.info(
                                "Successfully synced %s for %s",
                                fmt,
                                deliverable.full_id,
                            )
                            _record_format_outcome(
                                run_state,
                                deliverable,
                                fmt,
                                DeliverableStatus.SUCCESS,
                                stage="complete",
                                start_time=fmt_start,
                                commit=commit,
                            )
                        else:
                            await _release_llms_output_path_ownership(
                                llms_output_path_owners,
                                llms_output_path_lock,
                                newly_owned_paths,
                                deliverable.full_id,
                            )
                            log.error(
                                "Failed to sync %s for %s to %s:\n%s",
                                fmt,
                                deliverable.full_id,
                                target_dest,
                                sync_result.stderr,
                            )
                            record_failure(
                                "Sync",
                                sync_result.stderr,
                                deliverable,
                                fmt,
                                worktree=worktree_dir,
                            )
                            _record_format_outcome(
                                run_state,
                                deliverable,
                                fmt,
                                DeliverableStatus.FAILED,
                                stage="rsync",
                                start_time=fmt_start,
                                commit=commit,
                                error=sync_result.stderr.strip() or "rsync failed",
                            )
                            success = False
                except Exception as e:
                    await _release_llms_output_path_ownership(
                        llms_output_path_owners,
                        llms_output_path_lock,
                        newly_owned_paths,
                        deliverable.full_id,
                    )
                    record_failure("Sync", e, deliverable, fmt, worktree=worktree_dir)
                    log.error(
                        "Exception occurred while syncing %s for %s: %s",
                        fmt,
                        deliverable.full_id,
                        e,
                    )
                    _record_format_outcome(
                        run_state,
                        deliverable,
                        fmt,
                        DeliverableStatus.FAILED,
                        stage="rsync",
                        start_time=fmt_start,
                        commit=commit,
                        error=str(e),
                    )
                    success = False

    return success, deliverable


def _register_deliverables_in_run_state(
    deliverables: list[Deliverable],
    run_state: BuildRunState | None,
) -> None:
    """Pre-register discovered deliverables in run_state as SKIPPED or UNSTARTED."""
    if run_state is None:
        return
    for d in deliverables:
        prod = d.xml.product_id or "unknown"
        docset = d.xml.docset_path or "unknown"
        lang = str(d.xml.lang)
        deliv_id = d.xml.deliverableid or d.xml.target_id or d.full_id
        try:
            branch = d.branch
        except ValueError:
            branch = None
        if not d.xml.is_dc:
            run_state.record_deliverable(
                product=prod,
                docset=docset,
                lang=lang,
                status=DeliverableStatus.SKIPPED,
                stage="discovery",
                deliverable_id=deliv_id,
                dcfile=d.xml.dcfile,
                title=d.xml.productname,
            )
            continue

        enabled_formats = [fmt for fmt, enabled in d.format.items() if enabled]
        if not enabled_formats:
            run_state.record_deliverable(
                product=prod,
                docset=docset,
                lang=lang,
                status=DeliverableStatus.SKIPPED,
                stage="format selection",
                deliverable_id=deliv_id,
                dcfile=d.xml.dcfile,
                title=d.xml.productname,
                repo_url=d.git.url if d.git else None,
                branch=branch,
            )
            continue

        for fmt in enabled_formats:
            run_state.record_deliverable(
                product=prod,
                docset=docset,
                lang=lang,
                format=fmt,
                status=DeliverableStatus.UNSTARTED,
                deliverable_id=deliv_id,
                dcfile=d.xml.dcfile,
                title=d.xml.productname,
                repo_url=d.git.url if d.git else None,
                branch=branch,
            )


def _ensure_deliverables_matched(
    deliverables: list[Deliverable],
    doctype: Doctype,
) -> None:
    """Raise NoDeliverablesError when a doctype or any selector has no match."""
    if not deliverables:
        raise NoDeliverablesError(str(doctype))
    if doctype.deliverables:
        missing = find_missing_deliverables(deliverables, doctype.deliverables)
        if missing:
            raise NoDeliverablesError(
                str(doctype.model_copy(update={"deliverables": missing}))
            )


async def process_doctype(
    root: etree._ElementTree,
    doctype: Doctype,
    repo_dir: Path,
    tmp_repo_dir: Path,
    tmp_build_base_dir: Path,
    target_base_dir: Path,
    target_dir_dyn: str,
    max_workers: int,
    semaphore: asyncio.Semaphore,
    daps_tmpls: dict[str, str],
    *,
    skip_repo_update: bool = False,
    build_llmstxt: bool = True,
    llmstxt_dir: str = "docs",
    rsync_options: RsyncOptions | None = None,
    llms_result_dir_dyn: str | None = None,
    llms_exclude: list[str] | None = None,
    llms_exclude_extra: list[str] | None = None,
    run_state: BuildRunState | None = None,
    llms_contributions: list[LLMSContribution] | None = None,
    llms_output_path_owners: dict[Path, str | None] | None = None,
    llms_output_path_lock: asyncio.Lock | None = None,
) -> list[Deliverable]:
    """Process a doctype and build its deliverables using grouped aiostream pipelines.

    :raises NoDeliverablesError: If the doctype matches no deliverables.
    """
    raw_deliverables: list[Deliverable] = await asyncio.to_thread(
        lambda: list(get_deliverable_from_doctype(root, doctype))
    )
    _register_deliverables_in_run_state(raw_deliverables, run_state)

    deliverables = [deli for deli in raw_deliverables if deli.xml.is_dc]
    deliverables.sort()

    _ensure_deliverables_matched(deliverables, doctype)

    manager = get_live_manager()
    stage = manager._active if manager else None
    if stage is not None:
        current_total = stage._total or 0
        stage.set_total(current_total + len(deliverables))

    if skip_repo_update:
        log.info("Skipping repository updates for %s as requested.", repo_dir)
    else:
        await update_repositories(deliverables, repo_dir)

    # Pre-resolve valid translations across all languages for these deliverables
    translations_map = await resolve_actual_translations(root, doctype, repo_dir)
    for d in deliverables:
        key = getattr(d.xml, "target_id", None) or getattr(d.xml, "dcfile", None)
        if key and key in translations_map:
            d.resolved_translations = translations_map[key]
        else:
            d.resolved_translations = {str(getattr(d.xml, "lang", "en-us"))}

    manager = get_live_manager()
    stage = manager._active if manager else None

    async def build_single(d: Deliverable, worktree_dir: Path) -> tuple[bool, Deliverable]:
        item_ctx = stage.item(d.full_id) if stage else nullcontext()
        with item_ctx as item:
            try:
                success, deliverable = await process_single_deliverable(
                    d,
                    worktree_dir,
                    tmp_build_base_dir,
                    target_base_dir,
                    target_dir_dyn,
                    daps_tmpls,
                    build_llmstxt,
                    llmstxt_dir,
                    rsync_options=rsync_options,
                    llms_result_dir_dyn=llms_result_dir_dyn,
                    llms_exclude=llms_exclude,
                    llms_exclude_extra=llms_exclude_extra,
                    run_state=run_state,
                    llms_contributions=llms_contributions,
                    llms_output_path_owners=llms_output_path_owners,
                    llms_output_path_lock=llms_output_path_lock,
                )
                if item and not success:
                    item.fail()
                return success, deliverable
            except Exception:
                if item:
                    item.fail()
                raise

    return await process_with_shared_worktrees(
        deliverables, repo_dir, tmp_repo_dir, max_workers, semaphore, build_single, run_state=run_state
    )


def _update_llms_index(
    llms_dest: Path,
    contributions: list[LLMSContribution],
) -> bool:
    """Update the shared index and report write failures."""
    try:
        update_llms_txt(llms_dest, contributions)
    except Exception as e:
        record_failure("llms.txt generation", e)
        log.error("Failed to update global llms.txt: %s", e)
        return False
    return True


def _resolve_unmatched_doctype(
    dt: Doctype,
    exc: NoDeliverablesError,
) -> Doctype:
    """Resolve the unmatched doctype."""
    if dt.deliverables and exc.args:
        try:
            return Doctype.from_str(str(exc.args[0]))
        except ValueError:
            pass
    return dt


async def process(
    main_portal_config: Path,
    repo_dir: Path,
    tmp_repo_dir: Path,
    tmp_build_base_dir: Path,
    target_base_dir: Path,
    target_dir_dyn: str,
    max_workers: int,
    doctypes: tuple[Doctype, ...] | list[Doctype],
    daps_tmpls: dict[str, str],
    *,
    skip_repo_update: bool = False,
    build_llmstxt: bool = True,
    llmstxt_dir: str = "docs",
    rsync_options: RsyncOptions | None = None,
    llms_result_dir_dyn: str | None = None,
    llms_exclude: list[str] | None = None,
    llms_exclude_extra: list[str] | None = None,
    run_state: BuildRunState | None = None,
) -> int:
    """Execute the build task pipeline."""
    root = await parse_portal_config(main_portal_config)
    global_semaphore = asyncio.Semaphore(max_workers)

    manager = get_live_manager()
    stage_context = (
        manager.stage(
            "3/4 Building deliverables…",
            total=sum(
                len(dt.deliverables)
                for dt in doctypes
                if getattr(dt, "deliverables", [])
            )
            or 1,
        )
        if manager is not None
        else nullcontext()
    )

    unmatched: list[Doctype] = []
    llms_dest = Path(target_base_dir) / llmstxt_dir
    llms_contributions: list[LLMSContribution] = []
    llms_output_path_owners: dict[Path, str | None] = {}
    llms_output_path_lock = asyncio.Lock()
    if build_llmstxt:
        try:
            llms_output_path_owners = load_llms_output_path_owners(llms_dest)
        except (OSError, UnicodeError) as e:
            record_failure("llms.txt generation", e)
            log.error("Failed to read global llms.txt: %s", e)
            return 1

    try:
        with stage_context as stage:
            if stage is not None:
                stage.set_total(0)


            async def _wrapped_process(dt: "Doctype") -> list:
                try:
                    return await process_doctype(
                        root,
                        dt,
                        repo_dir,
                        tmp_repo_dir,
                        tmp_build_base_dir,
                        target_base_dir,
                        target_dir_dyn,
                        max_workers,
                        global_semaphore,
                        daps_tmpls,
                        skip_repo_update=skip_repo_update,
                        build_llmstxt=build_llmstxt,
                        llmstxt_dir=llmstxt_dir,
                        rsync_options=rsync_options,
                        llms_result_dir_dyn=llms_result_dir_dyn,
                        llms_exclude=llms_exclude,
                        llms_exclude_extra=llms_exclude_extra,
                        run_state=run_state,
                        llms_contributions=llms_contributions,
                        llms_output_path_owners=llms_output_path_owners,
                        llms_output_path_lock=llms_output_path_lock,
                    )
                except NoDeliverablesError as exc:
                    unmatched.append(_resolve_unmatched_doctype(dt, exc))
                    return []


            async with asyncio.TaskGroup() as task_group:
                tasks = [
                    task_group.create_task(_wrapped_process(dt), name=f"build:{dt}")
                    for dt in doctypes
                ]
    except BaseException:
        if build_llmstxt:
            _update_llms_index(llms_dest, llms_contributions)
        raise

    index_failed = build_llmstxt and not _update_llms_index(
        llms_dest, llms_contributions
    )

    results_per_doctype = [task.result() for task in tasks]

    all_failed = [d for failed_list in results_per_doctype for d in failed_list]

    report_unmatched_doctypes(unmatched)

    if all_failed or index_failed:
        log.error("Build completed with %d failures.", len(all_failed))
        return 1

    if unmatched:
        log.error("No matched deliverables for %s", unmatched)
        return 1

    log.info("All deliverables built successfully and synced to target!")
    return 0
