"""Publish documentation deliverables to a remote server."""

import asyncio
from dataclasses import replace
from pathlib import Path

import click

from ...models.doctype import Doctype
from ...tasks.publish import (
    collect_publish_paths,
    publish_deliverables,
    stage_server_root_files,
)
from ...utils.display import LiveProgressManager
from ...utils.sync import RsyncOptions
from ...utils.sysdeps import requires_system_tools
from ..callback import validate_doctypes
from ..completion import complete_doctypes
from ..console import console, console_err
from ..context import DocBuildContext
from ..decorators import requires_valid_portal


def _handle_server_root_files_staging(
    server_rootfiles_dir: Path,
    target_base_dir: Path,
    rsync_opts: RsyncOptions,
) -> None:
    """Stage server root files, reporting warnings if missing or raising if transfer fails."""
    if not server_rootfiles_dir.is_dir():
        console.print(
            f"[warning]Warning:[/] Server root files directory '{server_rootfiles_dir}' not found. "
            "Continuing without it."
        )
        return

    try:
        staged = asyncio.run(
            stage_server_root_files(server_rootfiles_dir, target_base_dir, rsync_options=rsync_opts)
        )
    except RuntimeError as exc:
        raise click.ClickException(str(exc)) from exc

    if not staged:
        raise click.ClickException(
            f"Server root files directory '{server_rootfiles_dir}' disappeared "
            "during staging; aborting publish."
        )


@click.command(
    name="run",
    help="""Publish built documentation deliverables to a remote destination.

    A document (or "doctype") consists of the following syntax:

        [PRODUCT]/[DOCSET][@LIFECYCLES]/LANGS
    """,
)
@click.argument(
    "doctypes",
    nargs=-1,
    shell_complete=complete_doctypes,
    callback=validate_doctypes,
)
@click.option(
    "--with-server-files/--without-server-files",
    "with_server_files",
    default=True,
    help="Stage and publish server root files (assets, robots.txt, etc.). Enabled by default.",
)
@click.option(
    "-n",
    "--dry-run",
    is_flag=True,
    default=False,
    help="Perform a trial run with no changes made.",
)
@click.option(
    "-y",
    "--yes",
    is_flag=True,
    default=False,
    help="Confirm publishing without prompting.",
)
@click.option(
    "-L", "--live", is_flag=True, default=False, help="Enable live progress view."
)
@requires_system_tools(["rsync"])
@requires_valid_portal
@click.pass_obj
def run(
    context: DocBuildContext,
    doctypes: tuple[Doctype, ...] | list[Doctype],
    *,
    with_server_files: bool,
    dry_run: bool,
    yes: bool,
    live: bool,
) -> None:
    """Run the publish command."""
    envconfig = context.envconfig
    if not envconfig.remote or not envconfig.remote.server or not envconfig.remote.path:
        console_err.print(
            r"[error]Error:[/] The \[remote] section is not configured in your environment config. "
            "Publish requires both 'server' and 'path'."
        )
        raise click.exceptions.Exit(1)

    remote_server = str(envconfig.remote.server)
    remote_path = str(envconfig.remote.path)
    target_base_dir = Path(envconfig.paths.target.target_base_dir)
    target_dir_dyn = envconfig.paths.target.target_dir_dyn
    server_rootfiles_dir = (
        Path(envconfig.paths.server_rootfiles_dir) if envconfig.paths.server_rootfiles_dir else None
    )

    base_opts = envconfig.rsync.to_options()
    rsync_opts = replace(base_opts, dry_run=dry_run) if dry_run else base_opts

    # 1. Optionally stage server root files
    if with_server_files and server_rootfiles_dir:
        _handle_server_root_files_staging(
            server_rootfiles_dir, target_base_dir, rsync_opts
        )

    with LiveProgressManager(console=console, disable=not live):
        # 2. Collect files to sync
        portal_config = envconfig.paths.main_portal_config
        paths_to_sync = asyncio.run(
            collect_publish_paths(
                portal_config=portal_config,
                doctypes=doctypes,
                target_base_dir=target_base_dir,
                target_dir_dyn=target_dir_dyn,
                include_server_files=with_server_files,
                server_rootfiles_dir=server_rootfiles_dir,
            )
        )

    if not paths_to_sync:
        console.print("[warning]No deliverables or files found to publish.[/]")
        raise click.exceptions.Exit(0)

    dry_prefix = r"[bold yellow]\[DRY RUN][/] " if dry_run else ""
    console.print(
        f"{dry_prefix}Ready to publish [bold cyan]{len(paths_to_sync)}[/bold cyan] item(s) from "
        f"[bold]{target_base_dir}[/bold] to [bold green]{remote_server}:{remote_path}[/bold green]:"
    )
    for p in paths_to_sync[:10]:
        console.print(f"  • {p}")
    if len(paths_to_sync) > 10:
        console.print(f"  [dim]... and {len(paths_to_sync) - 10} more[/dim]")

    # 3. Confirmation prompt (skip if --yes or --dry-run)
    if not yes and not dry_run:
        click.confirm("Do you want to continue?", abort=True)

    # 4. Perform remote rsync
    progress = LiveProgressManager(console=console, disable=not live)
    # SSH writes prompts directly to the terminal. Refresh on transfer events and stage changes.
    progress.live.auto_refresh = False
    with progress:
        ret = asyncio.run(
            publish_deliverables(
                target_base_dir=target_base_dir,
                remote_server=remote_server,
                remote_path=remote_path,
                paths_to_sync=paths_to_sync,
                rsync_options=rsync_opts,
            )
        )

    if ret != 0:
        console_err.print(f"[error]Publish failed with returncode {ret}.[/]")
        raise click.exceptions.Exit(ret)

    if dry_run:
        console.print("[success]Dry run completed successfully![/]")
    else:
        console.print("[success]Publish completed successfully![/]")
