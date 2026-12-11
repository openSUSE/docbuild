"""CLI command to create ZIP archives of the built documentation."""

import asyncio
from pathlib import Path

import click
from lxml import etree

from ...constants import ALL_SUPPORTED_DELIVERABLES
from ...exceptions import ZipArchiveError
from ...models.doctype import Doctype
from ...tasks.build.zip import process
from ...tasks.portal import find_unmatched_doctypes, report_unmatched_doctypes
from ...utils.errors import format_xml_syntax_error
from ..callback import validate_doctypes
from ..completion import complete_doctypes
from ..console import console, console_err
from ..context import DocBuildContext


@click.command(name="zip")
@click.argument(
    "doctypes", nargs=-1, callback=validate_doctypes, shell_complete=complete_doctypes
)
@click.option(
    "--all",
    "all_docs",
    is_flag=True,
    default=False,
    help="Create ZIP archives for all supported docsets in all languages.",
)
@click.option(
    "--follow-external-links",
    is_flag=True,
    default=False,
    help="Also add files from symlinks that point outside the target directory.",
)
@click.pass_context
def zip_cmd(
    ctx: click.Context,
    doctypes: tuple[Doctype, ...],
    all_docs: bool,
    follow_external_links: bool,
) -> None:
    """Create ZIP archives from the built HTML, single-HTML and PDF documentation.

    Each product, docset and language gets its own ZIP archive
    PRODUCT-DOCSET-LANG.zip in its docset directory.
    Build the documentation first with "docbuild build run".

    \f

    :param ctx: The Click context that holds the environment config.
    :param doctypes: The doctypes to create the ZIP archives for.
    :param all_docs: Create the ZIP archives for all supported docsets.
    :param follow_external_links: Also follow symlinks that point outside
        the target directory.
    """  # noqa: D301
    if all_docs and doctypes:
        raise click.UsageError("Use either DOCTYPES or --all, not both.")
    if not (doctypes or all_docs):
        raise click.UsageError("Give at least one doctype or use --all.")

    context: DocBuildContext = ctx.obj
    env = context.envconfig
    assert env is not None, "Environment configuration is missing."

    if all_docs:
        doctypes = (Doctype.from_str(ALL_SUPPORTED_DELIVERABLES),)

    assert context.appconfig is not None, "Application configuration is missing."

    try:
        unmatched = asyncio.run(
            find_unmatched_doctypes(env.paths.main_portal_config, doctypes)
        )
    except etree.XMLSyntaxError as err:
        format_xml_syntax_error(err, env.paths.main_portal_config)
        ctx.exit(1)
    if unmatched:
        report_unmatched_doctypes(unmatched)
        ctx.exit(1)

    try:
        zip_paths = asyncio.run(
            process(
                main_portal_config=env.paths.main_portal_config,
                target_base_dir=Path(env.paths.target.target_base_dir),
                target_dir_dyn=env.paths.target.target_dir_dyn,
                doctypes=doctypes,
                follow_external_links=follow_external_links,
                max_workers=context.appconfig.max_workers,
            )
        )
    except ZipArchiveError as err:
        console_err.print(f"ERROR: {err}", style="error", markup=False, soft_wrap=True)
        ctx.exit(1)

    for zip_path in zip_paths:
        console.print(
            f"Created {zip_path}", style="success", markup=False, soft_wrap=True
        )
