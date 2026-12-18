"""Tests for shell command utilities."""

import os
from pathlib import Path

import pytest

from docbuild.utils.shell import execute_git_command, subprocess_env


async def test_execute_git_command_with_gitconfig(tmp_path):
    """Verify that execute_git_command uses the config file.

    This is provided in the`gitconfig` parameter to replace the user's configuration.
    """
    # The tmp_path fixture provides a temporary directory as a Path object
    repo_path = tmp_path

    # Initialize a Git repository in the temporary directory
    await execute_git_command("init", cwd=repo_path)

    # Create a project-specific gitconfig file
    config_content = "[user]\n    name = Test User From Project Config\n"
    project_config_path = repo_path / ".gitconfig"
    project_config_path.write_text(config_content)

    # Execute 'git config' to read the value, passing the project config
    process = await execute_git_command(
        "config", "--get", "user.name", cwd=repo_path, gitconfig=project_config_path
    )

    # Assert that the output matches the value from our project-specific config
    assert process.stdout == "Test User From Project Config"


async def test_execute_git_command_without_gitconfig(tmp_path):
    """Verify that execute_git_command falls back to the default.

    Fall back to GIT_CONFIG_FILENAME when the `gitconfig` parameter is not
    provided.
    """
    repo_path = tmp_path

    # Execute 'git config' to read the value from our default config file.
    # We call it without the `gitconfig` parameter to test the default behavior.
    process = await execute_git_command(
        "config", "--get", "docbuild.name", cwd=repo_path
    )

    # This asserts that the value from 'etc/git/gitconfig' is read correctly.
    assert process.stdout == "docbuild-project"

    color = await execute_git_command("config", "--get", "color.ui", cwd=repo_path)
    assert color.stdout == "never"


async def test_execute_git_command_with_nonexistent_cwd():
    with pytest.raises(FileNotFoundError):
        await execute_git_command(
            "config", "--get", "docbuild.name", cwd=Path("does-not-exist")
        )


async def test_execute_git_command_with_failed_command():
    with pytest.raises(RuntimeError):
        await execute_git_command(
            "foo",  # wrong git command
        )


def test_subprocess_env(monkeypatch):
    source = {
        "DOCBUILD_SMTP_USERNAME": "test-user",
        "DOCBUILD_SMTP_PASSWORD": "test-password",
        "KEEP": "value",
    }
    for key, value in source.items():
        monkeypatch.setenv(key, value)
    original = source.copy()
    assert subprocess_env(source) == {"KEEP": "value"}
    assert source == original
    assert subprocess_env({}) == {}

    child = subprocess_env()
    assert child["KEEP"] == "value"
    for key in ("DOCBUILD_SMTP_USERNAME", "DOCBUILD_SMTP_PASSWORD"):
        assert key not in child
        assert os.environ[key] == source[key]


async def test_cancelled_metadata_subprocess_is_reaped():
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from docbuild.utils.shell import communicate_and_reap

    proc = Mock(returncode=None)
    proc.communicate = AsyncMock(side_effect=[asyncio.CancelledError(), (b"", b"")])
    with pytest.raises(asyncio.CancelledError):
        await communicate_and_reap(proc)
    proc.kill.assert_called_once_with()
    assert proc.communicate.await_count == 2


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("leader_exits", [False, True])
async def test_cancel_owned_process_tree(tmp_path, leader_exits):
    """A descendant holding the pipes must not outlive bounded cleanup."""
    import asyncio
    import signal
    import sys

    from docbuild.utils.shell import run_command

    ready = tmp_path / "ready"
    survivor = tmp_path / "survived"
    child = """
import os, signal, sys, time
from pathlib import Path
signal.signal(signal.SIGTERM, signal.SIG_IGN)
Path(sys.argv[1]).write_text(str(os.getpgrp()))
time.sleep(1)
Path(sys.argv[2]).touch()
time.sleep(5)
"""
    parent = """
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', *sys.argv[1:]])
""" + ("" if leader_exits else "time.sleep(6)")
    task = asyncio.create_task(
        run_command(
            [sys.executable, "-c", parent, child, str(ready), str(survivor)],
            own_group=True,
        )
    )
    try:
        async with asyncio.timeout(4):
            while not ready.exists() or not ready.read_text():
                await asyncio.sleep(0.01)
            group = int(ready.read_text())
            assert group != os.getpgrp()
            task.cancel("strict failure")
            with pytest.raises(asyncio.CancelledError, match="strict failure"):
                await task
            await asyncio.sleep(1)
            assert not survivor.exists()
    finally:
        if not task.done():
            task.cancel()
        if ready.exists() and (pid := int(ready.read_text())) != os.getpgrp():
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


async def test_cleanup_errors_preserve_cancellation():
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from docbuild.utils.shell import communicate_and_reap

    proc = Mock(returncode=None)
    proc.kill.side_effect = PermissionError("denied")
    proc.wait = AsyncMock(return_value=-9)
    original = asyncio.CancelledError("interrupted")
    proc.communicate = AsyncMock(side_effect=[original, OSError("pipe closed")])
    with pytest.raises(asyncio.CancelledError) as caught:
        await communicate_and_reap(proc)
    assert caught.value is original
    proc.wait.assert_awaited_once_with()


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
@pytest.mark.parametrize("error", [PermissionError, ProcessLookupError])
async def test_group_signal_errors_preserve_cancellation(error, monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock, Mock

    from docbuild.utils.shell import communicate_and_reap

    signal_group = Mock(side_effect=error())
    monkeypatch.setattr(os, "killpg", signal_group)
    proc = Mock(pid=1234, returncode=None)
    original = asyncio.CancelledError("original")
    proc.communicate = AsyncMock(side_effect=[original, OSError("broken pipe")])
    proc.wait = AsyncMock(side_effect=OSError("wait failed"))
    with pytest.raises(asyncio.CancelledError) as caught:
        await communicate_and_reap(proc, own_group=True)
    assert caught.value is original
    assert signal_group.call_count == 2
    assert proc.kill.call_count == int(error is PermissionError)
    proc.wait.assert_awaited_once()


@pytest.mark.skipif(os.name != "posix", reason="POSIX process groups")
async def test_repeated_cancellation_still_escalates(monkeypatch):
    import asyncio
    import signal
    from unittest.mock import AsyncMock, Mock, call

    from docbuild.utils.shell import communicate_and_reap

    stopping = asyncio.Event()
    signal_group = Mock(side_effect=lambda *_: stopping.set())
    monkeypatch.setattr(os, "killpg", signal_group)
    proc = Mock(pid=1234, returncode=None)
    proc.communicate = AsyncMock(
        side_effect=[asyncio.CancelledError("first"), (b"", b"")]
    )
    async with asyncio.timeout(2):
        task = asyncio.create_task(communicate_and_reap(proc, own_group=True))
        await stopping.wait()
        task.cancel("second")
        with pytest.raises(asyncio.CancelledError, match="first"):
            await task
    assert signal_group.call_args_list == [
        call(proc.pid, signal.SIGTERM),
        call(proc.pid, signal.SIGKILL),
    ]


async def test_stalled_cleanup_has_one_deadline():
    import asyncio
    from unittest.mock import Mock

    from docbuild.utils.shell import communicate_and_reap

    async def stall():
        await asyncio.Future()

    proc = Mock(pid=1234, returncode=None, communicate=stall, wait=stall)
    async with asyncio.timeout(3):
        task = asyncio.create_task(communicate_and_reap(proc))
        await asyncio.sleep(0)
        task.cancel("original")
        with pytest.raises(asyncio.CancelledError, match="original"):
            await task
    proc.kill.assert_called_once()
