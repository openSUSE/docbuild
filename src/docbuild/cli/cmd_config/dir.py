"""CLI interface to show configuration file search locations and status."""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import click
from rich.table import Table

from ...constants import (
    APP_CONFIG_BASENAMES,
    CONFIG_PATHS,
    DEFAULT_ENV_CONFIG_FILENAME,
    PROJECT_LEVEL_APP_CONFIG_FILENAMES,
)
from ..console import console
from ..theme import ThemeTag


class ConfigFileStatus(StrEnum):
    """Discovery status of a candidate configuration file."""

    FOUND = "Found"
    NOT_SET = "Not set"
    SKIPPED = "Skipped"


STATUS_STYLES: dict[ConfigFileStatus, ThemeTag] = {
    ConfigFileStatus.FOUND: ThemeTag.SUCCESS,
    ConfigFileStatus.NOT_SET: ThemeTag.MUTED,
    ConfigFileStatus.SKIPPED: ThemeTag.SKIPPED,
}


@dataclass(frozen=True, slots=True)
class ConfigCandidate:
    """A candidate configuration file path and its discovery status."""

    path: Path
    status: ConfigFileStatus


def collect_candidates(
    user_path: Path | str | None,
    search_dirs: Iterable[str | Path],
    basenames: Iterable[str],
) -> list[ConfigCandidate]:
    """Evaluate configuration file candidates in discovery order.

    Mirrors :func:`docbuild.config.load.handle_config`:

    - If ``user_path`` is set, auto-discovery is skipped and only that path is checked.
    - Otherwise, each directory in ``search_dirs`` is checked in order, and only
      the first existing basename in a directory is active (``Found``); later
      existing basenames in the same directory are marked ``Skipped``.

    :param user_path: Explicit override path from ``--app-config`` or ``--env-config``.
    :param search_dirs: Directories searched in order of increasing priority.
    :param basenames: Candidate filenames per directory in priority order.
    :return: Ordered list of evaluated :class:`ConfigCandidate` entries.
    """
    if user_path is not None:
        path = Path(user_path)
        status = (
            ConfigFileStatus.FOUND if path.exists() else ConfigFileStatus.NOT_SET
        )
        return [ConfigCandidate(path=path, status=status)]

    names = tuple(basenames)
    candidates: list[ConfigCandidate] = []
    for search_dir in search_dirs:
        directory = Path(search_dir)
        matched_in_dir = False
        for basename in names:
            candidate = directory / basename
            if candidate.exists():
                if not matched_in_dir:
                    status = ConfigFileStatus.FOUND
                    matched_in_dir = True
                else:
                    status = ConfigFileStatus.SKIPPED
            else:
                status = ConfigFileStatus.NOT_SET
            candidates.append(ConfigCandidate(path=candidate, status=status))
    return candidates


def _filter_candidates(
    candidates: list[ConfigCandidate],
    found_only: bool,
    missing_only: bool,
) -> list[ConfigCandidate]:
    """Filter candidates according to ``--found`` and ``--missing`` flags."""
    if found_only == missing_only:
        return candidates
    if found_only:
        return [
            c
            for c in candidates
            if c.status in (ConfigFileStatus.FOUND, ConfigFileStatus.SKIPPED)
        ]
    return [c for c in candidates if c.status == ConfigFileStatus.NOT_SET]


def _render_section(title: str, candidates: list[ConfigCandidate]) -> None:
    """Render a Rich table for a configuration section."""
    console.print()
    if not candidates:
        console.print(f"[header]{title}[/]: [muted]No matching files.[/]")
        return

    table = Table(
        title=title,
        show_header=True,
        header_style="header",
    )
    table.add_column("Path", style="cyan", overflow="fold")
    table.add_column("Status", justify="left")

    for candidate in candidates:
        style = STATUS_STYLES[candidate.status].value
        table.add_row(str(candidate.path), f"[{style}]{candidate.status.value}[/]")

    console.print(table)


@click.command(name="dir")
@click.option("--app", is_flag=True, help="Show only application configuration paths.")
@click.option("--env", is_flag=True, help="Show only environment configuration paths.")
@click.option("--found", is_flag=True, help="Show only existing configuration files.")
@click.option("--missing", is_flag=True, help="Show only missing configuration files.")
@click.pass_context
def dir_config(
    ctx: click.Context,
    app: bool,
    env: bool,
    found: bool,
    missing: bool,
) -> None:
    """Show configuration file search paths and which files are found.

    Displays candidate paths in discovery order (lowest to highest priority).
    Files found across different directories are all loaded and merged.

    \b
    Statuses:
      * Found:    File exists and is loaded (merged with other Found files).
      * Skipped:  File exists, but a higher-priority filename in the same
                  directory took precedence (e.g., :file:`.config.toml` over :file:`config.toml`).
      * Not set:  No file exists at this path.
    \f

    :param ctx: The Click context object.
    :param app: Show only application configuration paths.
    :param env: Show only environment configuration paths.
    :param found: Show only existing configuration files.
    :param missing: Show only missing configuration files.
    """  # noqa: D301 - Click requires interpreted formatting controls.
    show_all = not (app or env)
    root_params = ctx.find_root().params

    if app or show_all:
        app_candidates = collect_candidates(
            user_path=root_params.get("app_config"),
            search_dirs=CONFIG_PATHS,
            basenames=APP_CONFIG_BASENAMES + PROJECT_LEVEL_APP_CONFIG_FILENAMES,
        )
        _render_section(
            "Application Configuration",
            _filter_candidates(app_candidates, found_only=found, missing_only=missing),
        )

    if env or show_all:
        env_candidates = collect_candidates(
            user_path=root_params.get("env_config"),
            search_dirs=CONFIG_PATHS,
            basenames=(str(DEFAULT_ENV_CONFIG_FILENAME),),
        )
        _render_section(
            "Environment Configuration",
            _filter_candidates(env_candidates, found_only=found, missing_only=missing),
        )
