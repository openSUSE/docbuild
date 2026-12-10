"""Small Click group supporting aliases for docbuild subcommands.

Use :class:`AliasGroup` as the ``cls`` of a Click group. Its subcommands
can then also be called by a short alias, for example
:command:`docbuild cache ls` for :command:`docbuild cache list`.
"""

from collections.abc import Callable, Sequence
from typing import Any

import click


class AliasGroup(click.Group):
    """Register aliases while keeping canonical command names authoritative.

    An alias is another name for a subcommand. If an alias has the same name
    as a real command, the real command wins. The help output shows each
    command once, with its aliases in parentheses.

    >>> group = AliasGroup(name="cache")
    >>> @group.command(name="list", aliases=["ls"])
    ... def list_cmd():
    ...     pass
    >>> ctx = click.Context(group)
    >>> group.get_command(ctx, "ls").name
    'list'
    >>> group.get_command(ctx, "unknown") is None
    True
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401
        """Create the group with an empty alias table.

        :param args: Positional arguments for :class:`click.Group`.
        :param kwargs: Keyword arguments for :class:`click.Group`.
        """
        super().__init__(*args, **kwargs)
        self._aliases: dict[str, str] = {}

    def add_command(
        self,
        cmd: click.Command,
        name: str | None = None,
        aliases: str | Sequence[str] = (),
    ) -> None:
        """Register a command with one alias or a sequence of aliases.

        :param cmd: The command to register.
        :param name: The name of the command. If it is ``None``, the name
            of ``cmd`` is used.
        :param aliases: One alias as a string, or a sequence of aliases.

        >>> group = AliasGroup(name="portal")
        >>> group.add_command(click.Command("list"), aliases="ls")
        >>> group.get_command(click.Context(group), "ls").name
        'list'
        """
        super().add_command(cmd, name)
        target = name or cmd.name
        assert target is not None  # Click rejects unnamed commands above.
        if isinstance(aliases, str):
            aliases = (aliases,)
        for alias in aliases:
            self._aliases[alias] = target

    def command(
        self,
        *args: Any,  # noqa: ANN401
        aliases: str | Sequence[str] = (),
        **kwargs: Any,  # noqa: ANN401
    ) -> Callable[[Callable[..., Any]], click.Command]:
        """Decorate a subcommand, optionally registering alternative names.

        :param args: Positional arguments for :meth:`click.Group.command`.
        :param aliases: One alias as a string, or a sequence of aliases.
        :param kwargs: Keyword arguments for :meth:`click.Group.command`.
        :return: A decorator that creates the command and registers it
            together with its aliases.
        """
        register = super().command(*args, **kwargs)

        def decorator(callback: Callable[..., Any]) -> click.Command:
            cmd = register(callback)
            self.add_command(cmd, aliases=aliases)
            return cmd

        return decorator

    def get_command(self, ctx: click.Context, cmd_name: str) -> click.Command | None:
        """Look up canonical commands before resolving aliases.

        :param ctx: The Click context.
        :param cmd_name: The command name or alias to look up.
        :return: The command, or ``None`` if no command or alias has
            this name.

        >>> group = AliasGroup(name="config")
        >>> group.add_command(click.Command("list"), aliases="ls")
        >>> group.add_command(click.Command("ls"))
        >>> group.get_command(click.Context(group), "ls").name
        'ls'
        """
        cmd = super().get_command(ctx, cmd_name)
        if cmd is not None:
            return cmd
        return super().get_command(ctx, self._aliases.get(cmd_name, cmd_name))

    def format_commands(
        self, ctx: click.Context, formatter: click.HelpFormatter
    ) -> None:
        """Show each visible command once, with its effective aliases.

        Hidden commands are left out. An alias with the same name as a real
        command is not shown, because that name calls the real command.

        :param ctx: The Click context.
        :param formatter: The formatter that writes the help text.

        >>> group = AliasGroup(name="cache")
        >>> group.add_command(click.Command("list", help="List the cache."), aliases="ls")
        >>> formatter = click.HelpFormatter()
        >>> group.format_commands(click.Context(group), formatter)
        >>> print(formatter.getvalue(), end="")
        Commands:
          list (ls)  List the cache.
        """
        commands = [
            (name, cmd)
            for name in self.list_commands(ctx)
            if (cmd := self.get_command(ctx, name)) is not None and not cmd.hidden
        ]
        if not commands:
            return
        labels = []
        for name, cmd in commands:
            aliases = sorted(
                alias
                for alias, target in self._aliases.items()
                if target == name and alias not in self.commands
            )
            label = f"{name} ({', '.join(aliases)})" if aliases else name
            labels.append((label, cmd))
        limit = formatter.width - 6 - max(len(label) for label, _ in labels)
        with formatter.section("Commands"):
            formatter.write_dl(
                [(label, cmd.get_short_help_str(limit)) for label, cmd in labels]
            )
