"""Logic for repository management tasks."""

import asyncio
from dataclasses import dataclass
import logging
from pathlib import Path

from docbuild.constants import GITLOGGER_NAME
from docbuild.models.repo import Repo
from docbuild.tasks.portal import parse_portal_config
from docbuild.utils.contextmgr import make_timer
from docbuild.utils.git import ManagedGitRepo, fetch_all_branches
from docbuild.utils.shell import execute_git_command

log = logging.getLogger(GITLOGGER_NAME)

STATUS_UPDATED = "updated"
"""The repository was fetched successfully."""

STATUS_FAILED = "failed"
"""Fetching the repository failed."""

STATUS_SKIPPED = "skipped"
"""The repository is not cloned yet and therefore was not updated."""


@dataclass(frozen=True, slots=True)
class RepoUpdateSummary:
    """Summary of a run over the permanent repositories.

    The labels are abbreviated repository names like ``org/repo`` or, for
    repositories without a readable remote, the directory name.
    """

    updated: tuple[str, ...] = ()
    """Repositories that were fetched successfully."""

    failed: tuple[str, ...] = ()
    """Repositories whose update failed."""

    skipped: tuple[str, ...] = ()
    """Repositories that are not cloned yet and were not updated."""

    @property
    def exit_code(self) -> int:
        """Return ``0`` if every repository was updated, ``1`` otherwise."""
        return 0 if not (self.failed or self.skipped) else 1


async def _read_origin_url(bare_repo_path: Path) -> str | None:
    """Return the ``origin`` URL of a bare repository, or ``None``.

    :param bare_repo_path: Path to the bare repository.
    :return: The configured remote URL or ``None`` if it cannot be read.
    """
    try:
        result = await execute_git_command(
            "config", "--get", "remote.origin.url", cwd=bare_repo_path
        )
    except (RuntimeError, FileNotFoundError) as exc:
        log.debug("Cannot read the origin URL of %s: %s", bare_repo_path, exc)
        return None

    return result.stdout.strip() or None


def _local_repo_paths(repo_dir: Path) -> list[Path]:
    """Return the permanent repository directories, like 'repo list' does.

    :param repo_dir: Path to the directory with the permanent repositories.
    :return: Sorted list of repository directories, excluding hidden ones.
    """
    if not repo_dir.is_dir():
        return []

    return sorted(
        path
        for path in repo_dir.iterdir()
        if path.is_dir() and not path.name.startswith(".")
    )


async def _label_for(bare_repo_path: Path) -> str:
    """Return a human readable label for an existing bare repository.

    :param bare_repo_path: Path to the bare repository.
    :return: The abbreviated repository name if the remote is readable,
        otherwise the directory name.
    """
    url = await _read_origin_url(bare_repo_path)
    if url:
        try:
            return Repo(url).name
        except ValueError:
            log.debug(
                "Cannot derive a repository name from %r, using the "
                "directory name instead.",
                url,
            )

    return bare_repo_path.name


async def _update_one(label: str, bare_repo_path: Path) -> tuple[str, str]:
    """Fetch one permanent repository.

    :param label: The label used in the summary.
    :param bare_repo_path: Path to the bare repository.
    :return: A tuple of the status constant and the label.
    """
    if not bare_repo_path.is_dir():
        log.warning(
            "Repository '%s' is not cloned yet. "
            "Run 'docbuild repo clone %s' first.",
            label,
            label,
        )
        return STATUS_SKIPPED, label

    try:
        await fetch_all_branches(bare_repo_path)
    except (RuntimeError, FileNotFoundError) as exc:
        log.error("Failed to update repository '%s': %s", label, exc)
        return STATUS_FAILED, label

    log.info("Updated repository '%s'", label)
    return STATUS_UPDATED, label


async def update_repositories(
    repo_dir: Path,
    repos: tuple[str, ...] = (),
) -> RepoUpdateSummary:
    """Update the permanent repositories that are already cloned.

    A repository that is not cloned yet is skipped, it is never cloned
    implicitly. Use :func:`clone_repositories` for that.

    :param repo_dir: Path to the directory where bare repos are stored.
    :param repos: A tuple of repository selectors. If empty, all repositories
        found in ``repo_dir`` are updated.
    :return: A summary of the updated, failed, and skipped repositories.
    :raises ValueError: If a repository selector cannot be parsed.
    """
    if repos:
        # Create a unique list from user input, preserving order
        targets = [
            (selector.name, repo_dir / selector.slug)
            for selector in dict.fromkeys(Repo(repo) for repo in repos)
        ]
    else:
        targets = [
            (await _label_for(path), path) for path in _local_repo_paths(repo_dir)
        ]

    if not targets:
        log.info("No permanent repositories found in %s.", repo_dir)
        return RepoUpdateSummary()

    timer = make_timer("git-update-repos")
    with timer() as t:
        tasks = [
            asyncio.create_task(
                _update_one(label, bare_repo_path), name=f"update:{label}"
            )
            for label, bare_repo_path in targets
        ]
        results = await asyncio.gather(*tasks)

    log.info("Elapsed time:  %0.3f seconds", t.elapsed)

    return RepoUpdateSummary(
        updated=tuple(label for status, label in results if status == STATUS_UPDATED),
        failed=tuple(label for status, label in results if status == STATUS_FAILED),
        skipped=tuple(label for status, label in results if status == STATUS_SKIPPED),
    )


async def clone_repositories(
    main_portal_config: Path,
    repo_dir: Path,
    repos: tuple[str, ...]
) -> int:
    """Process the cloning of repositories.

    :param main_portal_config: Path to the main portal config XML.
    :param repo_dir: Path to the directory where bare repos should be stored.
    :param repos: A tuple of repository selectors. If empty, all repos are used.
    :return: An integer exit code (0 for success, 1 for failure).
    """
    stitchnode = await parse_portal_config(main_portal_config)

    if not repos:
        git_nodes = await asyncio.to_thread(stitchnode.xpath, ".//git")
        all_remotes = [
            Repo(repo.attrib.get("remote"))
            for repo in git_nodes
            if repo.attrib.get("remote") is not None
        ]
        # Create a unique list while preserving order
        unique_git_repos = list(dict.fromkeys(all_remotes))
    else:
        # Create a unique list from user input, preserving order
        unique_git_repos = list(dict.fromkeys(Repo(r) for r in repos))
        log.debug("User-specified repositories: %s", unique_git_repos)

    if not unique_git_repos:
        log.info("No repositories found to clone.")
        return 0

    timer = make_timer("git-clone-repos")
    with timer() as t:
        tasks = [
            asyncio.create_task(
                ManagedGitRepo(str(repo), repo_dir).clone_bare(), name=f"clone:{repo.name}"
            )
            for repo in unique_git_repos
        ]
        results = await asyncio.gather(*tasks)

    log.info("Elapsed time:  %0.3f seconds", t.elapsed)

    # Return 0 for success (all clones succeeded), 1 for failure.
    if all(results):
        return 0
    return 1
