"""Task-level Git worktree orchestration."""

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
import logging
from pathlib import Path

from aiostream import pipe, stream

from docbuild.notifications import record_failure

from ..models.deliverable import Deliverable
from ..models.run import BuildRunState, DeliverableStatus
from ..utils.contextmgr import PersistentOnErrorTemporaryDirectory
from ..utils.git import ManagedGitRepo
from .metadata.runner import get_deliverable_worker_limit

log = logging.getLogger(__name__)


def _record_deliverable_failure(
    run_state: BuildRunState | None,
    deliverable: Deliverable,
    stage: str,
    error: str,
    repo_url: str | None = None,
    branch: str | None = None,
) -> None:
    """Mark all enabled formats of a deliverable as FAILED in run_state."""
    if run_state is None:
        return
    now = datetime.now(UTC)
    prod = deliverable.xml.product_id or "unknown"
    docset = deliverable.xml.docset_path or "unknown"
    lang = str(deliverable.xml.lang)
    deliv_id = deliverable.xml.deliverableid or deliverable.xml.target_id or deliverable.full_id
    resolved_repo = repo_url or (deliverable.git.url if deliverable.git else None)
    try:
        resolved_branch = branch or deliverable.branch
    except ValueError:
        resolved_branch = None

    enabled_formats = [fmt for fmt, enabled in deliverable.format.items() if enabled]
    if not enabled_formats:
        run_state.record_deliverable(
            product=prod,
            docset=docset,
            lang=lang,
            status=DeliverableStatus.FAILED,
            stage=stage,
            error=error,
            repo_url=resolved_repo,
            branch=resolved_branch,
            deliverable_id=deliv_id,
            dcfile=deliverable.xml.dcfile,
            title=deliverable.xml.productname,
            end_time=now,
            preserve_terminal=True,
        )
        return

    for fmt in enabled_formats:
        run_state.record_deliverable(
            product=prod,
            docset=docset,
            lang=lang,
            format=fmt,
            status=DeliverableStatus.FAILED,
            stage=stage,
            error=error,
            repo_url=resolved_repo,
            branch=resolved_branch,
            deliverable_id=deliv_id,
            dcfile=deliverable.xml.dcfile,
            title=deliverable.xml.productname,
            end_time=now,
            preserve_terminal=True,
        )


async def _safe_process_one(
    d: Deliverable,
    wt_dir: Path,
    semaphore: asyncio.Semaphore,
    process_single_func: Callable[[Deliverable, Path], Awaitable[tuple[bool, Deliverable]]],
    run_state: BuildRunState | None = None,
) -> tuple[bool, Deliverable]:
    """Safely process a single deliverable using the provided function and semaphore."""
    try:
        async with semaphore:
            return await process_single_func(d, wt_dir)
    except (OSError, KeyError, ValueError) as exc:
        record_failure("Build", exc, d, worktree=wt_dir)
        _record_deliverable_failure(
            run_state, d, stage="build execution", error=f"Unexpected error: {exc}"
        )
        log.error("Unexpected error for %s: %s", d.full_id, exc)
        return False, d
    except Exception as exc:
        record_failure("Build", exc, d, worktree=wt_dir)
        _record_deliverable_failure(
            run_state, d, stage="build execution", error=f"Fatal error: {exc}"
        )
        log.error("Fatal error for %s: %s", d.full_id, exc)
        return False, d


async def _process_group(
    group_item: tuple[tuple[str, str], list[Deliverable]],
    repo_dir: Path,
    tmp_repo_dir: Path,
    build_limit: int,
    semaphore: asyncio.Semaphore,
    process_single_func: Callable[[Deliverable, Path], Awaitable[tuple[bool, Deliverable]]],
    run_state: BuildRunState | None = None,
) -> list[Deliverable]:
    """Process a single repository group within an isolated worktree."""
    group_key, group_deliverables = group_item
    repo_url, branch = group_key
    safe_prefix = f"wt_{group_deliverables[0].make_safe_name(group_deliverables[0].full_id)}_grp{len(group_deliverables)}_"

    async with PersistentOnErrorTemporaryDirectory(dir=tmp_repo_dir, prefix=safe_prefix) as wt_dir:
        mg = ManagedGitRepo(repo_url, repo_dir)
        try:
            await mg.create_worktree(wt_dir, branch)
        except Exception as e:
            log.error("Failed to create worktree for %s branch %s: %s", repo_url, branch, e)
            for d in group_deliverables:
                record_failure("Worktree creation", e, d, worktree=wt_dir)
                _record_deliverable_failure(
                    run_state,
                    d,
                    stage="git worktree",
                    error=f"Failed to create worktree: {e}",
                    repo_url=repo_url,
                    branch=branch,
                )
            return group_deliverables

        async def process_mapped(d: Deliverable) -> tuple[bool, Deliverable]:
            if current_task := asyncio.current_task():
                current_task.set_name(f"build:{d.full_id}")
            return await _safe_process_one(d, wt_dir, semaphore, process_single_func, run_state=run_state)

        pipeline = stream.iterate(group_deliverables) | pipe.map(
            process_mapped,
            task_limit=build_limit,
            ordered=True,
        )

        failed_in_group = []
        try:
            async with pipeline.stream() as streamer:
                async for success, d in streamer:
                    if not success:
                        failed_in_group.append(d)
        except Exception as e:
            log.error("Group pipeline failed: %s", e)
            group_err = f"Processing branch {branch} stopped ({type(e).__name__})"
            for d in group_deliverables:
                record_failure("Worktree group", group_err, d)
                _record_deliverable_failure(
                    run_state,
                    d,
                    stage="worktree group",
                    error=group_err,
                    repo_url=repo_url,
                    branch=branch,
                )
            failed_in_group.extend(group_deliverables)

        return failed_in_group


def _resolve_repo_label(repo_url: str, deliverables: list[Deliverable]) -> str:
    """Return a short, safe repository label for worktree task naming."""
    if deliverables:
        git_obj = getattr(deliverables[0], "git", None)
        repo_name = getattr(git_obj, "name", None)
        if isinstance(repo_name, str) and repo_name:
            return repo_name
    return repo_url.rstrip("/").rsplit("/", 1)[-1].removesuffix(".git") or repo_url


async def process_with_shared_worktrees(
    deliverables: list[Deliverable],
    repo_dir: Path,
    tmp_repo_dir: Path,
    max_workers: int,
    semaphore: asyncio.Semaphore,
    process_single_func: Callable[[Deliverable, Path], Awaitable[tuple[bool, Deliverable]]],
    run_state: BuildRunState | None = None,
) -> list[Deliverable]:
    """Group deliverables by repo/branch and create a shared Git worktree per group.

    Process them concurrently using a global semaphore to cap active workers.
    """
    groups: dict[tuple[str, str], list[Deliverable]] = defaultdict(list)
    failed: list[Deliverable] = []

    for d in deliverables:
        # Prevent failure on deliverables missing Git config
        if not getattr(d, "git", None) or not getattr(d.git, "url", None):
            log.error("Deliverable %s is missing Git remote configuration. Skipping.", d.full_id)
            record_failure(
                "Repository preparation", "Missing Git remote configuration", d
            )
            _record_deliverable_failure(
                run_state,
                d,
                stage="git config",
                error="Deliverable is missing Git remote configuration.",
            )
            failed.append(d)
            continue
        groups[(d.git.url, d.branch)].append(d)

    if not groups:
        return failed

    group_limit = get_deliverable_worker_limit(max_workers, len(groups))
    build_limit = get_deliverable_worker_limit(max_workers, len(deliverables))

    async def mapped_process_group(item: tuple[tuple[str, str], list[Deliverable]]) -> list[Deliverable]:
        if current_task := asyncio.current_task():
            (repo_url, branch), group_deliverables = item
            repo_label = _resolve_repo_label(repo_url, group_deliverables)
            current_task.set_name(f"worktree:{repo_label}:{branch}")
        return await _process_group(
            item, repo_dir, tmp_repo_dir, build_limit, semaphore, process_single_func, run_state=run_state
        )

    pipeline = stream.iterate(list(groups.items())) | pipe.map(
        mapped_process_group, task_limit=group_limit, ordered=True
    )

    try:
        async with pipeline.stream() as streamer:
            async for group_failed in streamer:
                failed.extend(group_failed)
    except Exception as e:
        log.error("Global pipeline failed: %s", e)
        record_failure("Build pipeline", e)
        for group in groups.values():
            for d in group:
                record_failure(
                    "Build pipeline", "Shared worktree processing stopped", d
                )
                _record_deliverable_failure(
                    run_state,
                    d,
                    stage="build pipeline",
                    error="Shared worktree processing stopped",
                )
            failed.extend(group)

    return failed
