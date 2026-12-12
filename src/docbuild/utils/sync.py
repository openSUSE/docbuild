"""Synchronization utilities."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, fields
import os
from pathlib import Path
import re
import subprocess

from ..constants import DEFAULT_RSYNC_EXCLUDES
from .shell import run_command


@dataclass(frozen=True, slots=True)
class RsyncOptions:
    """Configuration options for rsync execution."""

    archive: bool = field(
        default=True,
        metadata={"flag": "-a"},
    )
    """Enable archive mode. Preserves permissions, timestamps, and ownership."""

    recursive: bool = field(
        default=False,
        metadata={"flag": "-r"},
        kw_only=True,
    )
    """Copy directories recursively (``-r``). Only needed without archive mode."""

    compress: bool = field(
        default=False,
        metadata={"flag": "-z"},
    )
    """Enable compression during transfer. Useful for slow connections but increases CPU usage."""

    delete: bool = field(
        default=False,
        metadata={"flag": "--delete"},
    )
    """Delete files on the destination that do not exist on the source."""

    dry_run: bool = field(
        default=False,
        metadata={"flag": "--dry-run"},
    )
    """Perform a trial run showing what would be transferred without actually doing it."""

    verbose: bool = field(
        default=False,
        metadata={"flag": "-v"},
    )
    """Increase verbosity to see what rsync is doing."""

    partial: bool = field(
        default=False,
        metadata={"flag": "--partial"},
    )
    """Keep partially transferred files. Useful for resuming interrupted transfers."""

    exclude: list[str] | tuple[str, ...] = field(
        default=DEFAULT_RSYNC_EXCLUDES,
        metadata={"flag": "--exclude"},
    )
    """Patterns excluded from transfer, replacing the defaults when supplied.

    Pass an empty list or tuple to disable exclusions. Each pattern becomes a
    separate ``--exclude`` flag.
    """

    files_from: Path | str | None = field(
        default=None,
        metadata={"flag": "--files-from"},
        kw_only=True,
    )
    """Path (or string) to a file that lists what to transfer (``--files-from``).

    Each path in the file is relative to the source path. In archive mode, ``-r`` is
    also passed, because rsync turns off the recursion implied by ``-a`` when a file
    list is used. The file is not read or validated by ``rsync()``.
    """

    extra_args: list[str] = field(default_factory=list)
    """Additional arbitrary rsync command-line arguments not modeled as explicit fields.
    Enables use of 100+ unsupported rsync options (e.g., ["--exclude=*.tmp", "--bwlimit=1000"]).
    """

    def to_args(self) -> list[str]:
        """Convert the configured options into a list of command-line arguments.

        :return: A list of string arguments formatted for the rsync command.
        """
        args: list[str] = []

        for f in fields(self):
            # Retrieve the flag string from metadata (returns None if not present)
            flag = f.metadata.get("flag")
            if not flag:
                continue

            # Get the actual value the user provided for this instance
            value = getattr(self, f.name)

            match value:
                # Append the flag if the boolean is True (e.g., archive=True -> "-a")
                case True:
                    args.append(flag)

                # Skip the flag entirely if it is False or explicitly set to None
                case False | None:
                    pass

                # Expand lists or tuples by repeating the flag for each item
                # (e.g., ["*.tmp", ".git"] -> "--exclude", "*.tmp", "--exclude", ".git")
                case list() | tuple():
                    for item in value:
                        args.extend([flag, str(item)])

                # Catch-all for single configuration values like strings or integers
                # (e.g., timeout=60 -> "--timeout", "60")
                # This branch enables extensibility for future fields beyond booleans/lists.
                case _:
                    args.extend([flag, str(value)])

        # Restore the recursion implied by -a only in archive mode; extra_args
        # follow so callers can override this behavior.
        if self.files_from is not None and self.archive and not self.recursive:
            args.append("-r")

        args.extend(self.extra_args)
        return args


def is_remote_path(path: str | os.PathLike[str]) -> bool:
    """Determine whether a path specification refers to a remote location in rsync syntax.

    :param path: The path string or PathLike object to evaluate.
    :return: True if the path is remote; False otherwise.
    """
    path_str = os.fspath(path)

    if path_str.startswith("rsync://"):
        return True

    if ":" in path_str:
        colon_idx = path_str.find(":")
        slash_idx = path_str.find("/")
        if slash_idx == -1 or colon_idx < slash_idx:
            return True

    return False


class _RsyncProgress:
    """Extract percentages from rsync's CR-prefixed progress records."""

    _record = re.compile(
        rb" *(?:\d+|\d{1,3}(?:,\d{3})+) +(\d{1,3})% +"
        rb"\d+(?:\.\d+)?[kKMGTPE]?B/s +\d+:[0-5]\d:[0-5]\d"
        rb"(?: +\(xfr\#\d+, (?:to-chk|ir-chk)=\d+/\d+\))? *"
    )

    def __init__(self, notify: Callable[[int], None]) -> None:
        self.notify = notify
        self.pending = b""

    def feed(self, chunk: bytes) -> None:
        records = re.split(rb"[\r\n]", chunk)
        for index, record in enumerate(records):
            if index:
                self.finish()
            # Length 257 marks an oversized record until the next delimiter.
            self.pending += record[: 257 - len(self.pending)]

    def finish(self) -> None:
        if len(self.pending) <= 256 and (match := self._record.fullmatch(self.pending)):
            percent = int(match[1])
            if percent <= 100:
                self.notify(percent)
        self.pending = b""


async def rsync(
    source: str | os.PathLike[str],
    target: str | os.PathLike[str],
    *,
    content_only: bool | None = None,
    options: RsyncOptions | None = None,
    on_progress: Callable[[int], None] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Asynchronously execute the rsync command.

    Supports both local and remote paths. Remote paths use rsync syntax:
    SSH (``user@host:/path``), daemon (``host::module``), or URL (``rsync://host/path``).

    When options are omitted, :class:`~docbuild.utils.sync.RsyncOptions` applies
    :data:`~docbuild.constants.DEFAULT_RSYNC_EXCLUDES` to every transfer,
    including remote-source pulls. Pass ``RsyncOptions(exclude=[])`` to
    transfer matching files too, or supply a replacement list explicitly.

    :param source: Path to the source file or directory (local or remote).
    :param target: Path to the target destination (local or remote).
    :param content_only: If True, appends a trailing slash to the source to sync contents.
                         If False, ensures no trailing slash on the source to sync the directory itself.
                         If None, infers the intent from the raw source string.
    :param on_progress: Receive aggregate transfer percentages when supported.
    :param options: Configuration object containing the rsync flags.
    :return: Process execution results containing stdout, stderr, and exit code.
    :raises ValueError: If both source and target are remote paths.

    Example:
      * Sync from remote to local::

          await rsync("user@remote:/docs", "/local/backup")

      * Sync from local to remote (contents only)::

          await rsync("/local/docs", "remote:/backups", content_only=True)

    """
    options = options or RsyncOptions()

    source_str = os.fspath(source)
    target_str = os.fspath(target)

    source_is_remote = is_remote_path(source_str)
    target_is_remote = is_remote_path(target_str)

    if source_is_remote and target_is_remote:
        msg = "Both source and target cannot be remote paths."
        raise ValueError(msg)

    # Inspect raw string for a trailing slash before normalization
    has_trailing_slash = source_str.endswith("/")
    should_have_slash = content_only is True or (
        content_only is None and has_trailing_slash
    )

    if source_is_remote:
        # Avoid stripping root slash in 'host:/' which would turn it into 'host:' ($HOME)
        if source_str.endswith(":/"):
            base_source = source_str
        else:
            base_source = source_str.rstrip("/")
    else:
        expanded = str(Path(source).expanduser())
        base_source = expanded if expanded == "/" else expanded.rstrip("/")

    if should_have_slash:
        source_arg = base_source if base_source.endswith("/") else f"{base_source}/"
    else:
        source_arg = (
            base_source.rstrip("/")
            if base_source != "/" and not base_source.endswith(":/")
            else base_source
        )

    if target_is_remote:
        target_arg = target_str
    else:
        target_arg = str(Path(target).expanduser())

    command = [
        "rsync",
        *options.to_args(),
        source_arg,
        target_arg,
    ]

    if on_progress is not None:
        probe = await run_command(
            ["rsync", "--info=progress2", "--outbuf=N", "--version"]
        )
        parser = _RsyncProgress(on_progress) if probe.returncode == 0 else None
        if parser:
            command[1:1] = ["--info=progress2", "--outbuf=N"]

        # The transfer owns the terminal. Relay its foreground group's SIGINT
        # to asyncio.run so Click handles Ctrl+C even if ssh reports exit 255.
        result = await run_command(
            [
                "/bin/sh",
                "-c",
                """parent=$1; shift; trap 'kill -INT "$parent"' INT; "$@"; exit $?""",
                "docbuild-rsync",
                str(os.getpid()),
                *command,
            ],
            on_stdout=parser.feed if parser else lambda chunk: None,
        )
        if parser:
            parser.finish()
        result.args = command
        return result
    return await run_command(command)
