"""Shell command utilities."""

import asyncio
from collections.abc import Sequence
import logging
import os
from pathlib import Path
import signal
from subprocess import CompletedProcess

from ..constants import GIT_CONFIG_FILENAME, GITLOGGER_NAME

log = logging.getLogger(GITLOGGER_NAME)


def subprocess_env(env: dict[str, str] | None = None) -> dict[str, str]:
    """Keep SMTP credentials in the parent process when invoking external tools."""
    source = os.environ if env is None else env
    mail_keys = ("DOCBUILD_SMTP_USERNAME", "DOCBUILD_SMTP_PASSWORD")
    return {key: value for key, value in source.items() if key not in mail_keys}


def _stop_command(
    process: asyncio.subprocess.Process, *, own_group: bool, force: bool
) -> None:
    """Signal only a group created for this command, even if its leader exited."""
    try:
        if own_group:
            os.killpg(process.pid, signal.SIGKILL if force else signal.SIGTERM)
        elif process.returncode is None:
            process.kill()
    except ProcessLookupError:
        pass
    except OSError as exc:
        log.warning("Cannot stop command %s: %s", process.pid, exc)
        if own_group and force:
            _stop_command(process, own_group=False, force=True)


async def communicate_and_reap(
    process: asyncio.subprocess.Process, *, own_group: bool = False
) -> tuple[bytes, bytes]:
    """Capture output and bound cleanup without masking cancellation."""
    try:
        return await process.communicate()
    except asyncio.CancelledError:
        if own_group:
            _stop_command(process, own_group=True, force=False)
            try:
                await asyncio.sleep(0.25)
            except asyncio.CancelledError:
                pass
        _stop_command(process, own_group=own_group, force=True)
        deadline = asyncio.get_running_loop().time() + 2
        try:
            async with asyncio.timeout_at(deadline):
                await process.communicate()
        except (Exception, asyncio.CancelledError) as exc:
            log.warning("Could not drain interrupted command %s: %s", process.pid, exc)
            # A broken pipe can prevent communicate() from reaching wait().
            try:
                async with asyncio.timeout_at(deadline):
                    await process.wait()
            except (Exception, asyncio.CancelledError) as wait_error:
                log.warning("Could not reap command %s: %s", process.pid, wait_error)
        raise


async def run_command(
    args: Sequence[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    own_group: bool = False,
) -> CompletedProcess:
    """Run an external command and capture its output.

    :param args: The command and its arguments separated as tuple elements.
    :param cwd: The working directory for the command.
    :param env: A dictionary of environment variables for the new process.
    :param own_group: Isolate the command and its descendants for cancellation.
    :return: a :class:`~subprocess.CompletedProcess` object.
    :raises FileNotFoundError: if the command is not found.
    """
    # 1. Start the subprocess and connect the pipes
    # We always pipe because we must return the output strings.
    own_group = own_group and os.name == "posix"
    process = await asyncio.create_subprocess_exec(
        args[0],
        *args[1:],
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=subprocess_env(env),
        start_new_session=own_group,
    )
    # 2. Wait for the process to finish
    bstdout, bstderr = await communicate_and_reap(process, own_group=own_group)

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
