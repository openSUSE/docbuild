"""CLI interface to manage and view configuration."""

import click

from ...cli.alias import AliasGroup
from .dir import dir_config
from .init import init_config
from .list import list_config
from .theme import theme_cmd
from .validate import validate


@click.group(
    cls=AliasGroup, name="config", help="Manage and view docbuild configuration."
)
@click.pass_context
def config(ctx: click.Context) -> None:
    """Subcommand to manage the configuration files and their content."""
    pass


config.add_command(dir_config)
config.add_command(init_config)
config.add_command(list_config, aliases=["ls"])
config.add_command(theme_cmd)
config.add_command(validate)
