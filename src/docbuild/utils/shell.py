"""Shell command utilities."""

import asyncio
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
import errno
import logging
import os
from pathlib import Path
import signal
from subprocess import CompletedProcess
import termios

from ..constants import GIT_CONFIG_FILENAME, GITLOGGER_NAME

log = logging.getLogger(GITLOGGER_NAME)


def subprocess_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Keep SMTP credentials in the parent process when invoking external tools."""
    source = os.environ if env is None else env
    mail_keys = ("DOCBUILD_SMTP_USERNAME", "DOCBUILD_SMTP_PASSWORD")
    return {key: value for key, value in source.items() if key not in mail_keys}


@contextmanager
def _foreground_group(group: int) -> Iterator[None]:
    """Let SSH read the controlling terminal, restoring ownership and echo on exit."""
    try:
        tty = os.open("/dev/tty", os.O_RDWR)
    except OSError:
        yield
        return
    try:
        parent = os.getpgrp()
        if os.tcgetpgrp(tty) != parent:
            yield
            return
        settings = termios.tcgetattr(tty)
        try:
            os.tcsetpgrp(tty, group)
            # A fast reader may have received SIGTTIN before the handoff.
            with suppress(ProcessLookupError):
                os.killpg(group, signal.SIGCONT)
        except ProcessLookupError:
            pass
        try:
            yield
        finally:
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTTOU})
            try:
                os.tcsetpgrp(tty, parent)
                termios.tcsetattr(tty, termios.TCSANOW, settings)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
    finally:
        os.close(tty)


async def _signal_group(group: int, sig: signal.Signals) -> None:
    """Signal the group, allowing time for a zombie-only Darwin group to disappear."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + 0.25
    while True:
        try:
            os.killpg(group, sig)
            return
        except ProcessLookupError:
            return
        except PermissionError as exc:
            if exc.errno != errno.EPERM or loop.time() >= deadline:
                raise
            await asyncio.sleep(0.01)


async def _stop_process_group(
    process: asyncio.subprocess.Process, original: BaseException
) -> None:
    """Drain and reap the interrupted command, reporting cleanup errors separately."""
    # Descendants can survive TERM even after the leader exits or pipes close.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            await _signal_group(process.pid, sig)
        except PermissionError as exc:
            message = f"Could not send {sig.name} to process group {process.pid}: {exc}"
            original.add_note(message)
            log.error(message)
            if sig == signal.SIGKILL and process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                except PermissionError as child_error:
                    original.add_note(str(child_error))
        try:
            await asyncio.wait_for(process.communicate(), timeout=3)
        except TimeoutError:
            if sig == signal.SIGKILL:
                message = f"Timed out draining or reaping process group {process.pid}"
                original.add_note(message)
                log.error(message)


async def run_command(
    args: Sequence[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    on_stdout: Callable[[bytes], None] | None = None,
) -> CompletedProcess:
    """Run an external command and capture its output.

    :param args: The command and its arguments separated as tuple elements.
    :param cwd: The working directory for the command.
    :param env: A dictionary of environment variables for the new process.
    :param on_stdout: Optional callback receiving raw stdout chunks during execution.
    :return: a :class:`~subprocess.CompletedProcess` object.
    :raises FileNotFoundError: if the command is not found.
    """
    # 1. Start the subprocess and connect the pipes
    # We always pipe because we must return the output strings.
    process = await asyncio.create_subprocess_exec(
        args[0],
        *args[1:],
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=subprocess_env(env),
        **({"process_group": 0} if on_stdout is not None else {}),
    )
    # 2. Wait for the process to finish
    if on_stdout is None:
        bstdout, bstderr = await process.communicate()
    else:
        assert process.stdout is not None and process.stderr is not None
        output = bytearray()

        async def read_stdout(reader: asyncio.StreamReader) -> None:
            while chunk := await reader.read(65536):
                output.extend(chunk)
                on_stdout(chunk)

        readers = [
            asyncio.create_task(read_stdout(process.stdout)),
            asyncio.create_task(process.stderr.read()),
        ]
        try:
            with _foreground_group(process.pid):
                _, bstderr = await asyncio.gather(*readers)
                await process.wait()
        except BaseException as original:
            for reader in readers:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            await _stop_process_group(process, original)
            raise
        bstdout = output

    # 3. Decode and return the result
    return CompletedProcess(
        args=args,
        returncode=process.returncode or 0,
        stdout=bstdout.decode("utf-8").strip(),
        stderr=bstderr.decode("utf-8").strip(),
    )


async def execute_git_command(
    *args: str,
    cwd: Path | None = None,
    extra_env: dict[str, str] | None = None,
    gitconfig: Path | None = None,
) -> CompletedProcess[str]:
    """Execute a Git command asynchronously in a given directory.

    :param args: Command arguments for Git.
    :param cwd: The working directory for the Git command. If None, the
        current working directory is used.
    :param extra_env: Additional environment variables to set for the command.
    :param gitconfig: The path to a separate Git configuration file. If None,
        the default config from etc/git/gitconfig is used.
    :return: a :class:`~subprocess.CompletedProcess` object.
    :raises RuntimeError: If the command fails.
    :raises FileNotFoundError: If `cwd` is specified but does not exist.
    """
    if cwd and not cwd.is_dir():
        raise FileNotFoundError(f"Git working directory not found: {cwd}")

    # Determine which config file to use
    gconfig = gitconfig if gitconfig else GIT_CONFIG_FILENAME

    command = ("git", *args)
    log.debug("Executing Git command: %s in %s", " ".join(command), cwd)

    # Default environment for secure and non-interactive execution
    default_env = {
        "LANG": "C",
        "LC_ALL": "C",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PROGRESS_FORCE": "1",
        "GIT_CONFIG_SYSTEM": "/dev/null",
        # 'GIT_CONFIG_NOSYSTEM': '1',  # For older Git versions
        "GIT_CONFIG_GLOBAL": str(gconfig),
    }

    # Merge environments, allowing kwargs to override defaults
    merged_env = {**default_env, **(extra_env or {})}

    # Delegate execution to the generic run_command utility
    process = await run_command(
        command,
        cwd=cwd,
        env=merged_env,
    )

    if process.returncode != 0:
        raise RuntimeError(
            f"Git command failed with exit code {process.returncode}: "
            f"{' '.join(command)}\nStderr: {process.stderr}"
        )

    return process
