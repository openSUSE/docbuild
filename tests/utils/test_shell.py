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


@pytest.mark.parametrize("stream", [False, True])
async def test_run_command_complete_output(stream):
    import sys

    from docbuild.utils.shell import run_command

    chunks = []
    command = [
        sys.executable,
        "-c",
        "import sys; print('out'); sys.stderr.write('e'*200000); sys.exit(7)",
    ]
    result = await run_command(command, on_stdout=chunks.append if stream else None)
    assert result.args == command
    assert result.returncode == 7
    assert result.stdout == "out"
    assert result.stderr == "e" * 200000
    if stream:
        assert b"".join(chunks) == b"out\n"


async def test_cancel_streaming_command():
    import asyncio
    import sys

    from docbuild.utils.shell import run_command

    pid = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(
        run_command(
            [
                sys.executable,
                "-c",
                "import os,time; print(os.getpid(), flush=True); time.sleep(60)",
            ],
            on_stdout=lambda chunk: pid.set_result(int(chunk)),
        )
    )
    child = await asyncio.wait_for(pid, 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 5)
    with pytest.raises(ProcessLookupError):
        os.kill(child, 0)


async def test_streaming_returns_all_chunks(tmp_path):
    import asyncio
    import sys

    from docbuild.utils.shell import run_command

    # The second write is released only after the callback sees the first.
    chunks = []

    def release_child(chunk):
        chunks.append(chunk)
        (tmp_path / "continue").touch()

    script = """import os, pathlib, time
os.write(1, b'first\\xc3')
while not pathlib.Path('continue').exists():
    time.sleep(.01)
os.write(1, b'\\xa9last')
"""
    async with asyncio.timeout(5):
        result = await run_command(
            [sys.executable, "-c", script], cwd=tmp_path, on_stdout=release_child
        )
    assert len(chunks) >= 2
    assert b"".join(chunks).decode() == result.stdout == "firstélast"


async def test_callback_error_reaps_child():
    import sys

    from docbuild.utils.shell import run_command

    def reject(chunk):
        nonlocal pid
        pid = int(chunk)
        raise ValueError("callback failed")

    pid = None
    with pytest.raises(ValueError, match="callback failed"):
        await run_command(
            [
                sys.executable,
                "-c",
                "import os,time; print(os.getpid(), flush=True); time.sleep(60)",
            ],
            on_stdout=reject,
        )
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.parametrize("cancel", [False, True])
async def test_stream_cleanup_with_descendant(cancel):
    import asyncio
    import sys

    from docbuild.utils.shell import run_command

    # The descendant retains both pipes. EOF requires terminating it too.
    script = """import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])
print('ready', flush=True)
time.sleep(30)
"""
    ready = asyncio.Event()

    def callback(chunk):
        ready.set()
        if not cancel:
            raise ValueError("callback failed")

    async with asyncio.timeout(6):
        task = asyncio.create_task(
            run_command([sys.executable, "-c", script], on_stdout=callback)
        )
        await ready.wait()
        if cancel:
            task.cancel()
        with pytest.raises(asyncio.CancelledError if cancel else ValueError):
            await task


async def _start_streaming_child(
    script="import os,time; print(os.getpid(),flush=True); time.sleep(10)",
):
    import asyncio
    import sys

    from docbuild.utils.shell import run_command

    ready = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(
        run_command(
            [sys.executable, "-c", script],
            on_stdout=lambda chunk: ready.set_result(int(chunk)),
        )
    )
    return task, await ready


@pytest.mark.parametrize("denied_signal", ["SIGTERM", "SIGKILL"])
async def test_cancel_group_disappears_after_eperm(monkeypatch, denied_signal):
    import asyncio
    import errno
    import signal

    killpg = os.killpg
    attempts = []

    def signal_group(group, sig):
        if sig == getattr(signal, denied_signal):
            attempts.append(sig)
            if len(attempts) == 1:
                # The process exits while cleanup races the child watcher.
                if sig == signal.SIGTERM:
                    killpg(group, signal.SIGKILL)
                raise PermissionError(errno.EPERM, "group is exiting")
        killpg(group, sig)

    monkeypatch.setattr(os, "killpg", signal_group)
    async with asyncio.timeout(6):
        task, pid = await _start_streaming_child()
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as error:
            await task
    assert len(attempts) >= 2
    assert not getattr(error.value, "__notes__", [])
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_cancel_after_leader_exit_retries_group(monkeypatch):
    import asyncio
    import errno
    import signal

    killpg = os.killpg
    attempts = 0

    def signal_group(group, sig):
        nonlocal attempts
        if sig == signal.SIGTERM:
            attempts += 1
            if attempts == 1:
                raise PermissionError(errno.EPERM, "simulated exit race")
        killpg(group, sig)

    monkeypatch.setattr(os, "killpg", signal_group)
    # Leave a live descendant holding the pipes after the group leader is reaped.
    script = """import os, subprocess, sys
subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)'])
print(os.getpid(), flush=True)
"""
    async with asyncio.timeout(5):
        task, leader = await _start_streaming_child(script)
        while True:
            try:
                os.kill(leader, 0)
            except ProcessLookupError:
                break
            await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError) as error:
            await task
    assert attempts >= 2
    assert not getattr(error.value, "__notes__", [])


async def test_persistent_group_permission_error(monkeypatch):
    import asyncio
    import errno
    import signal

    killpg = os.killpg

    def deny_group(group, sig):
        if sig in (signal.SIGTERM, signal.SIGKILL):
            raise PermissionError(errno.EPERM, "access denied")
        killpg(group, sig)

    monkeypatch.setattr(os, "killpg", deny_group)
    async with asyncio.timeout(6):
        task, pid = await _start_streaming_child()
        try:
            task.cancel()
            with pytest.raises(asyncio.CancelledError) as error:
                await task
            assert all(
                any(
                    f"{sig} to process group {pid}" in note
                    for note in error.value.__notes__
                )
                for sig in ("SIGTERM", "SIGKILL")
            )
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)
        finally:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
