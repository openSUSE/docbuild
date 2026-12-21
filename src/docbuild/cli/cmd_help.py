"""Show short help topics with links to the full documentation."""

import click

from ..constants import DEFAULT_ENV_CONFIG_FILENAME, DOCS_BASE_URL
from .alias import AliasGroup
from .console import console


def show_topic(title: str, description: str, doc_path: str) -> None:
    """Print a help topic and its documentation link."""
    console.print(f"[header]Topic: {title}[/]\n")
    console.print(description, markup=False)
    console.print(f"\n[header]See also[/]\n{DOCS_BASE_URL}/{doc_path}")


@click.group(name="help", cls=AliasGroup, invoke_without_command=True)
@click.pass_context
def help_topics(ctx: click.Context) -> None:
    """Show quick guides to common Docbuild topics."""
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


@help_topics.command(aliases="env")
def envconfig() -> None:
    """Find and inspect environment configuration files."""
    show_topic(
        "Environment configuration",
        "Environment configuration controls paths, repositories, products, and "
        f"build targets. Docbuild looks for {DEFAULT_ENV_CONFIG_FILENAME} in system, user, "
        "and project directories. Pass --env-config FILE before the command to "
        "use a different file.\n\n"
        "Inspect the merged settings with docbuild config list --env.",
        "user/concepts/config-files.html",
    )


@help_topics.command(aliases="app")
def appconfig() -> None:
    """Find and inspect application configuration files."""
    show_topic(
        "Application configuration",
        "Application configuration controls settings such as logging, themes, "
        "and worker limits. Docbuild looks for files such as config.toml in "
        "system, user, and project directories. Pass --app-config FILE before "
        "the command to use a specific file.\n\n"
        "Inspect the merged settings with docbuild config list --app.",
        "user/concepts/config-files.html",
    )


@help_topics.command(aliases="xml")
def portalxml() -> None:
    """Explain how the portal XML file is organized."""
    show_topic(
        "Portal configuration",
        "The portal XML file groups documentation by product and release. "
        "A <portal> contains <product> elements, each with <docset> elements. "
        "A docset defines the deliverables and translations for its release.\n\n"
        "Check the configured portal XML with docbuild portal validate.",
        "user/portal-config/index.html",
    )


@help_topics.command()
def doctypes() -> None:
    """Show how to select documents with a doctype."""
    show_topic(
        "Doctype syntax",
        "A doctype selects documentation by product, docset, optional "
        "lifecycle, language, and optional deliverables: "
        "PRODUCT/DOCSET[@LIFECYCLE][/LANGUAGE][:DELIVERABLES].\n\n"
        "sles/15-SP6/en-us selects the English deliverables for SLES 15-SP6.\n"
        "sles/16.1/en-us:DC-foo,DC-bar selects specific deliverables.\n"
        "*/*/de-de selects German deliverables across products and releases.\n"
        "sles/@supported/en-us selects supported English SLES deliverables.",
        "user/concepts/doctypes.html",
    )


@help_topics.command()
def logs() -> None:
    """Find log settings and increase console verbosity."""
    show_topic(
        "Logging",
        "Application configuration controls logging handlers. The environment "
        "setting paths.tmp.log_dir controls where log files go. Find its "
        "effective value with docbuild config list --env --flat.\n\n"
        "Pass -v or -vv before a command to increase console verbosity.",
        "user/config/view.html#config-viewing-flat",
    )
