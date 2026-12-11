"""Clone repositories.

Choose exactly one mode: provide one or more REPOS repository arguments,
or use --all to clone all configured repositories. Do not combine them.

Pass any of the following URLs to clone:

\b
* HTTPS URLs like ``https://github.com/org/repo.git``
* SSH URLS like git@github.com:org/repo.git
* Abbreviated URLs like 'org/repo'
"""  # noqa: D301

import asyncio
import logging

import click
from lxml import etree

from ...cli.context import DocBuildContext
from ...constants import GITLOGGER_NAME
from ...tasks.repo import clone_repositories
from ...utils.errors import format_xml_syntax_error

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
    help="Clone all configured repositories instead of specifying REPOS.",
)
@click.pass_context
def clone(ctx: click.Context, repos: tuple[str, ...], all_repos: bool) -> None:
    """Clone repositories into permanent directory.

    Choose exactly one mode: provide one or more repository arguments,
    or use --all to clone all configured repositories. Do not combine them.

    Pass any of the following URLs to clone:

    \b
    * HTTPS URLs like ``https://github.com/org/repo.git``
    * SSH URLS like git@github.com:org/repo.git
    * Abbreviated URLs like 'org/repo'

    \f

    :param repos: A tuple of repository selectors. If empty, all repos
        are cloned.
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

    main_portal_config = context.envconfig.paths.main_portal_config
    repo_dir = context.envconfig.paths.repo_dir

    async def main() -> int:
        return await asyncio.create_task(
            clone_repositories(main_portal_config, repo_dir, repos), name="repo-clone"
        )

    try:
        result = asyncio.run(main())
    except etree.XMLSyntaxError as err:
        format_xml_syntax_error(err, main_portal_config)
        ctx.exit(1)
    log.info(f"Clone process completed with exit code: {result}")
    ctx.exit(result)
