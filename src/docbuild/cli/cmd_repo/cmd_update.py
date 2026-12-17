"""Update permanent repositories.

Choose exactly one mode: provide one or more REPOS repository arguments,
or use --all to update all locally available repositories. Do not combine
them.

Only repositories that exist in the permanent directory are updated. A
repository that is not cloned yet is skipped; run ``docbuild repo clone``
for it first.
"""

import logging
from pathlib import Path

import click

from ...cli.console import console, console_err
from ...cli.context import DocBuildContext
from ...constants import GITLOGGER_NAME
from ...tasks.repo import RepoUpdateSummary, update_repositories
from ...utils.concurrency import run_named

log = logging.getLogger(__name__)

git_logger = logging.getLogger(GITLOGGER_NAME)


@click.command()
@click.argument(
    "repos",
    nargs=-1,
)
@click.option(
    "--all",
    "all_repos",
    is_flag=True,
    help="Update all locally available repositories instead of specifying REPOS.",
)
@click.pass_context
def update(ctx: click.Context, repos: tuple[str, ...], all_repos: bool) -> None:
    """Update the permanent repositories that are already cloned.

    Choose exactly one mode: provide one or more repository arguments,
    or use --all to update all locally available repositories. Do not
    combine them.

    Only repositories in the permanent directory (the same ones shown by
    ``docbuild repo list``) can be updated. Repositories that are not cloned
    yet are skipped; run ``docbuild repo clone`` for them first.

    \f

    :param repos: A tuple of repository selectors. If empty, all locally
        available repositories are updated.
    :param all_repos: Whether the ``--all`` option was given.
    :param ctx: The Click context object.
    """  # noqa: D301
    if repos and all_repos:
        raise click.UsageError("Repository arguments and --all are mutually exclusive.")
    if not (repos or all_repos):
        raise click.UsageError("Provide at least one repository argument or --all.")

    context: DocBuildContext = ctx.obj
    # Type guard: Ensure envconfig is loaded before accessing its attributes
    if context.envconfig is None:
        raise click.ClickException("Environment configuration is missing.")

    repo_dir = context.envconfig.paths.repo_dir

    async def main() -> RepoUpdateSummary:
        return await update_repositories(repo_dir, repos)

    try:
        summary = run_named(main(), name="repo:update")
    except ValueError as err:
        raise click.UsageError(str(err)) from err

    print_summary(summary, repo_dir)
    log.info("Update process completed with exit code: %d", summary.exit_code)
    ctx.exit(summary.exit_code)


def print_summary(summary: RepoUpdateSummary, repo_dir: Path) -> None:
    """Print a short overview of the update run.

    :param summary: The outcome of the update run.
    :param repo_dir: Path to the permanent repository directory.
    """
    if not (summary.updated or summary.failed or summary.skipped):
        console_err.print(
            f"[warning]No permanent repositories found in {repo_dir}.[/]"
        )
        console_err.print(
            "[hint]Run 'docbuild repo clone --all' to clone the "
            "configured repositories first.[/]"
        )
        return

    if summary.updated:
        count = len(summary.updated)
        console.print(f"[succeeded]Updated {count} {_plural(count)}:[/]")
        for name in summary.updated:
            console.print(f"  [succeeded]-[/] {name}")

    if summary.failed:
        count = len(summary.failed)
        console_err.print(f"[failed]Failed {count} {_plural(count)}:[/]")
        for name in summary.failed:
            console_err.print(f"  [failed]-[/] {name}")

    if summary.skipped:
        count = len(summary.skipped)
        console_err.print(f"[skipped]Skipped {count} {_plural(count)}:[/]")
        for name in summary.skipped:
            console_err.print(f"  [skipped]-[/] {name}")
        console_err.print(
            "[hint]Run 'docbuild repo clone REPO' for the skipped "
            "repositories first.[/]"
        )


def _plural(count: int) -> str:
    """Return the noun for a repository count.

    :param count: The number of repositories.
    :return: ``repository`` for one, ``repositories`` otherwise.
    """
    return "repository" if count == 1 else "repositories"
