"""Unit tests for worktree orchestration."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import pytest

from docbuild.models.deliverable import Deliverable
from docbuild.tasks.worktrees import process_with_shared_worktrees


@pytest.mark.asyncio
async def test_process_shared_worktrees_skips_missing_git(tmp_path: Path) -> None:
    """Ensure deliverables missing Git configurations do not crash the pipeline."""
    # Create a deliverable with NO git attribute
    mock_d = Mock(spec=Deliverable, full_id="missing:git")
    mock_d.git = None  # Explicitly missing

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

    # It should gracefully fail and return the deliverable in the failed list, not crash!
    assert len(failed) == 1
    assert failed[0].full_id == "missing:git"


@pytest.mark.asyncio
async def test_process_with_shared_worktrees_names_tasks(tmp_path: Path) -> None:
    """Verify group worktree and deliverable build tasks receive descriptive names."""
    observed_group_tasks: list[str] = []
    observed_build_tasks: list[str] = []

    deliverable_named = Mock(spec=Deliverable, full_id="sles/16.0/main/en-us/admin")
    deliverable_named.branch = "main"
    deliverable_named.git = Mock(url="https://github.com/openSUSE/doc-sle.git")
    deliverable_named.git.name = "opensuse/doc-sle"
    deliverable_named.make_safe_name.return_value = "admin"

    deliverable_fallback = Mock(spec=Deliverable, full_id="sled/16.0/dev/de-de/guide")
    deliverable_fallback.branch = "dev"
    deliverable_fallback.git = Mock(url="https://example.org/org/custom-repo.git")
    deliverable_fallback.git.name = None
    deliverable_fallback.make_safe_name.return_value = "guide"

    async def fake_create_worktree(wt_dir: Path, branch: str) -> None:
        task = asyncio.current_task()
        if task is not None:
            observed_group_tasks.append(task.get_name())

    async def fake_process(d: Deliverable, wt: Path) -> tuple[bool, Deliverable]:
        task = asyncio.current_task()
        if task is not None:
            observed_build_tasks.append(task.get_name())
        return True, d

    with patch("docbuild.tasks.worktrees.ManagedGitRepo", autospec=True) as mock_mgr:
        mock_mgr.return_value.create_worktree = AsyncMock(
            side_effect=fake_create_worktree
        )
        failed = await process_with_shared_worktrees(
            [deliverable_named, deliverable_fallback],
            tmp_path,
            tmp_path,
            max_workers=2,
            semaphore=asyncio.Semaphore(2),
            process_single_func=fake_process,
        )

    assert failed == []
    assert observed_group_tasks == [
        "worktree:opensuse/doc-sle:main",
        "worktree:org/custom-repo:dev",
    ]
    assert observed_build_tasks == [
        "build:sles/16.0/main/en-us/admin",
        "build:sled/16.0/dev/de-de/guide",
    ]
