"""Reusable status messages for consistent docbuild CLI output.

A status message is a short label like ``OK`` or ``Error`` with a style
from :class:`~docbuild.cli.theme.ThemeTag` and an optional symbol, for
example ``✓``. Commands print these messages instead of their own
strings, so all commands look the same.

This module has these parts:

* :class:`~docbuild.cli.message.Message` holds one label, its style
  and its symbol, and turns it into Rich text.
* Ready-made messages like :data:`~docbuild.cli.message.OK`,
  :data:`~docbuild.cli.message.ERROR` or
  :data:`~docbuild.cli.message.WARNING`.
* :func:`~docbuild.cli.message.set_app_symbols` and
  :func:`~docbuild.cli.message.get_app_symbols` control if the symbols
  are shown. The CLI sets this from the ``symbols`` option of the
  application configuration.
"""

from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass

from rich.console import Console, ConsoleOptions
from rich.text import Text

from .theme import ThemeTag

_app_symbols_enabled: ContextVar[bool] = ContextVar(
    "docbuild_app_symbols_enabled", default=True
)
"""Application-config default for status symbols."""


def set_app_symbols(enabled: bool) -> None:
    """Set the application-config default for status symbols.

    The value is stored in a :class:`~contextvars.ContextVar`. It is
    used by every :class:`Message` that is rendered without an explicit
    ``symbols`` argument.

    :param enabled: ``True`` to show the symbols, ``False`` to hide them.
    """
    _app_symbols_enabled.set(enabled)


def get_app_symbols() -> bool:
    """Return whether status symbols are enabled.

    Symbols are enabled by default. The application configuration can change
    the default through :func:`set_app_symbols`.

    :return: ``True`` if status symbols are shown, otherwise ``False``.
    """
    return _app_symbols_enabled.get()


@dataclass(frozen=True, slots=True)
class Message:
    """A reusable CLI label with a semantic style and optional symbol.

    A message can be printed directly with a Rich console, or turned
    into styled text with :meth:`render`.

    >>> done = Message("Done", ThemeTag.SUCCESS, symbol="✓")
    >>> str(done)
    'Done'
    >>> done.render(symbols=True).plain
    '✓ Done'
    """

    label: str
    """The plain text of the message, for example ``OK``."""

    style: ThemeTag
    """The semantic style of the message, for example
    :attr:`ThemeTag.SUCCESS <docbuild.cli.theme.ThemeTag.SUCCESS>`.
    """

    symbol: str | None = None
    """An optional symbol shown before the label, for example ``✓``."""

    def __str__(self) -> str:
        """Return the plain label without styling or decoration.

        :return: The value of :attr:`label`.

        >>> str(ERROR)
        'Error'
        """
        return self.label

    def _build_text(self, encoding: str | None, symbols: bool | None) -> Text:
        """Build styled text and omit the symbol when it cannot be encoded.

        :param encoding: The encoding of the output, or ``None`` to skip
            the encoding check.
        :param symbols: Whether to include the symbol. When ``None``, the
            shared :func:`get_app_symbols` setting is used.
        :return: Styled text with the label and, if shown, the symbol.
        """
        show_symbols = get_app_symbols() if symbols is None else symbols
        symbol = self.symbol if show_symbols else None

        if symbol and encoding:
            try:
                symbol.encode(encoding)
            except UnicodeEncodeError:
                symbol = None

        content = f"{symbol} {self.label}" if symbol else self.label
        return Text(content, style=self.style.value)

    def render(
        self,
        *,
        console: Console | None = None,
        symbols: bool | None = None,
    ) -> Text:
        """Build styled text, omitting an unencodable symbol if needed.

        When combining a message with other output on the same line, pass
        ``console`` and print the returned text; Rich otherwise starts a new
        line before rendering the message.

        :param console: Optional console used to check whether the destination
            encoding can represent the symbol.
        :param symbols: Whether to include the symbol. When ``None``, the
            shared :func:`get_app_symbols` setting is used.
        :returns: Styled text containing the label and optional symbol.

        >>> OK.render(symbols=True).plain
        '✓ OK'
        >>> OK.render(symbols=False).plain
        'OK'
        >>> INFO.render(symbols=True).plain
        'Info'
        """
        encoding = console.encoding if console is not None else None
        return self._build_text(encoding, symbols)

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> Iterator[Text]:
        """Render using the encoding of Rich's destination console.

        Rich calls this method when a :class:`Message` is printed with
        :meth:`rich.console.Console.print`.

        :param console: The Rich console that prints the message.
        :param options: The render options from Rich. They are not used.
        :return: An iterator with one styled text.
        """
        yield self.render(console=console)


OK = Message("OK", ThemeTag.SUCCESS, symbol="✓")
"""Successful operation."""

ERROR = Message("Error", ThemeTag.ERROR, symbol="✗")
"""Failed operation."""

WARNING = Message("Warning", ThemeTag.WARNING, symbol="⚠")
"""Non-fatal problem or caution."""

INFO = Message("Info", ThemeTag.INFO)
"""Informational label."""

VALID = Message("Valid", ThemeTag.SUCCESS, symbol="✓")
"""Valid configuration or input."""

INVALID = Message("Invalid", ThemeTag.ERROR, symbol="✗")
"""Invalid configuration or input."""

SKIPPED = Message("Skipped", ThemeTag.WARNING, symbol="→")
"""Operation intentionally not performed."""

MISSING = Message("Missing", ThemeTag.ERROR, symbol="✗")
"""Required item that was not found."""
