"""Unit tests for docbuild.utils.sync."""

import asyncio
from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, patch

import pytest

from docbuild.constants import DEFAULT_RSYNC_EXCLUDES
import docbuild.utils.sync as sync_mod
from docbuild.utils.sync import (
    RsyncOptions,
    is_remote_path,
    rsync,
)

DEFAULT_EXCLUDE_ARGS = [
    arg for pattern in DEFAULT_RSYNC_EXCLUDES for arg in ("--exclude", pattern)
]


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("user@host:/var/www", True),
        ("host:/var/www", True),
        ("host:relative/path", True),
        ("host:", True),
        ("user@host::module/path", True),
        ("host::module", True),
        ("rsync://user@host/module/path", True),
        ("rsync://host/module", True),
        ("/var/www/docs", False),
        ("relative/path", False),
        ("docs", False),
        ("./dir/with:colon", False),
        ("/dir/with:colon/file", False),
        (Path("/local/path"), False),
    ],
    ids=[
        "ssh_with_user",
        "ssh_host_only",
        "ssh_relative_path",
        "ssh_host_colon_only",
        "daemon_with_user",
        "daemon_host_only",
        "url_with_user",
        "url_host_only",
        "local_absolute",
        "local_relative",
        "local_single_dir",
        "local_relative_with_colon",
        "local_absolute_with_colon",
        "local_pathlib_object",
    ],
)
def test_is_remote_path(path: str | Path, expected: bool) -> None:
    """Test remote path detection."""
    assert is_remote_path(path) is expected


@pytest.mark.parametrize(
    ("options", "expected"),
    [
        (
            RsyncOptions(),
            ["-a", *DEFAULT_EXCLUDE_ARGS],
        ),
        (
            RsyncOptions(
                archive=False,
                compress=True,
                delete=True,
                dry_run=True,
                verbose=True,
                partial=True,
                extra_args=["--exclude=*.tmp"],
            ),
            [
                "-z",
                "--delete",
                "--dry-run",
                "-v",
                "--partial",
                *DEFAULT_EXCLUDE_ARGS,
                "--exclude=*.tmp",
            ],
        ),
        (
            RsyncOptions(exclude=["*.log", ".git"]),
            ["-a", "--exclude", "*.log", "--exclude", ".git"],
        ),
        (
            RsyncOptions(files_from=Path("list.txt")),
            ["-a", *DEFAULT_EXCLUDE_ARGS, "--files-from", "list.txt", "-r"],
        ),
        (
            RsyncOptions(archive=False, files_from=Path("list.txt")),
            [*DEFAULT_EXCLUDE_ARGS, "--files-from", "list.txt"],
        ),
        (
            RsyncOptions(files_from="list.txt"),
            ["-a", *DEFAULT_EXCLUDE_ARGS, "--files-from", "list.txt", "-r"],
        ),
        (
            RsyncOptions(exclude=["*.log"], files_from=Path("list.txt")),
            ["-a", "--exclude", "*.log", "--files-from", "list.txt", "-r"],
        ),
        (
            RsyncOptions(files_from=Path("list.txt"), extra_args=["--no-recursive"]),
            ["-a", *DEFAULT_EXCLUDE_ARGS, "--files-from", "list.txt", "-r", "--no-recursive"],
        ),
        (
            RsyncOptions(
                archive=False,
                files_from="list.txt",
                extra_args=["--bwlimit=1000"],
            ),
            [*DEFAULT_EXCLUDE_ARGS, "--files-from", "list.txt", "--bwlimit=1000"],
        ),
    ],
    ids=[
        "defaults",
        "custom_flags",
        "exclude_list",
        "files_from",
        "files_from_no_archive_no_recursion",
        "files_from_str",
        "files_from_with_exclude",
        "files_from_with_extra_args",
        "files_from_no_archive_with_extra_args",
    ],
)
def test_rsync_options_to_args(options: RsyncOptions, expected: list[str]) -> None:
    """Test rsync options generation."""
    assert options.to_args() == expected


@pytest.mark.parametrize("exclude", [[], ()])
def test_rsync_exclusions_can_be_disabled(exclude: list[str] | tuple[str, ...]) -> None:
    """An explicit empty collection disables the default exclusions."""
    assert RsyncOptions(exclude=exclude).to_args() == ["-a"]


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
async def test_rsync_custom_exclusions(mock_run_command: AsyncMock) -> None:
    """Pass user patterns literally, without shell expansion or default merging."""
    await rsync(
        "source_dir",
        "target_dir",
        options=RsyncOptions(exclude=["draft files/", "*.tmp"]),
    )
    mock_run_command.assert_called_once_with(
        [
            "rsync",
            "-a",
            "--exclude",
            "draft files/",
            "--exclude",
            "*.tmp",
            "source_dir",
            "target_dir",
        ]
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("options", "excluded"),
    [
        (None, True),
        (RsyncOptions(exclude=[]), False),
    ],
)
async def test_rsync_default_exclusions_transfer(tmp_path, options, excluded):
    """Omit hidden directories and temporary/VCS files, preserving deliverables."""
    source = tmp_path / "source"
    target = tmp_path / "target"
    unwanted = [
        ".git/config",
        "nested/.svn/entries",
        ".hg/store",
        ".bzr/branch",
        "html/.assembly/data",
        "html/.images/data",
        "pdf/.profiled/data",
        "pdf/.tmp/data",
        "chapter~",
        "chapter.old",
        "chapter.bak",
        "chapter.BAK",
        "chapter.orig",
        "chapter.rej",
        "chapter.html.new",
        "log/make_html.log",
    ]
    wanted = ["index.html", "book.pdf", ".gitignore", "nested/chapter.html"]
    for name in [*unwanted, *wanted]:
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("content", encoding="utf-8")
    target.mkdir()
    result = await rsync(source, target, content_only=True, options=options)
    assert result.returncode == 0, result.stderr
    for name in wanted:
        assert (target / name).read_text(encoding="utf-8") == "content"
    for name in unwanted:
        transferred = not excluded
        assert (target / name).exists() is transferred


def test_rsync_options_positional_extra_args() -> None:
    """Keep the existing positional extra_args argument compatible."""
    options = RsyncOptions(
        True,
        False,
        False,
        False,
        False,
        False,
        [],
        ["--bwlimit=1000"],
    )

    assert options.to_args() == ["-a", "--bwlimit=1000"]


@pytest.mark.parametrize(
    "name",
    [
        "my list.txt",
        "a  b.txt",
        "it's.txt",
        'say "hi".txt',
        "back\\slash.txt",
        "hash#tag.txt",
        "dollar$HOME.txt",
        "semi;colon.txt",
        "amp&pipe|x.txt",
        "glob*?[x].txt",
        "tilde~.txt",
        "-list.txt",
    ],
    ids=[
        "space",
        "double_space",
        "single_quote",
        "double_quote",
        "backslash",
        "hash",
        "dollar",
        "semicolon",
        "ampersand_pipe",
        "glob",
        "tilde",
        "leading_dash",
    ],
)
def test_rsync_options_files_from_special_names(name: str) -> None:
    """Test special file names remain single command-line arguments."""
    for files_from in (name, Path(name)):
        expected = name if isinstance(files_from, str) else str(Path(name))
        assert RsyncOptions(files_from=files_from).to_args() == [
            "-a",
            *DEFAULT_EXCLUDE_ARGS,
            "--files-from",
            expected,
            "-r",
        ]


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
async def test_rsync_basic(mock_run_command: AsyncMock) -> None:
    """Test rsync execution with basic paths."""
    await rsync("source_dir", "target_dir")

    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "source_dir", "target_dir"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
async def test_rsync_content_only_inferred(mock_run_command: AsyncMock) -> None:
    """Test trailing slash inference."""
    await rsync("source_dir/", "target_dir")

    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "source_dir/", "target_dir"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
async def test_rsync_content_only_explicit(mock_run_command: AsyncMock) -> None:
    """Test explicit content_only override."""
    # Even without trailing slash in input, it should be appended
    await rsync("source_dir", "target_dir", content_only=True)
    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "source_dir/", "target_dir"]
    )

    mock_run_command.reset_mock()

    # Even with trailing slash in input, if False, it should NOT append
    await rsync("source_dir/", "target_dir", content_only=False)
    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "source_dir", "target_dir"]
    )

    mock_run_command.reset_mock()

    # Root directory / should not be stripped to empty string
    await rsync("/", "target_dir", content_only=False)
    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, str(Path("/")), "target_dir"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
async def test_rsync_with_pathlib(mock_run_command: AsyncMock) -> None:
    """Test execution using Path objects."""
    await rsync(Path("src"), Path("dest"), content_only=True)

    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "src/", "dest"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    ("source", "content_only", "expected_source_arg"),
    [
        ("user@host:/srv/docs/", None, "user@host:/srv/docs/"),
        ("user@host:/srv/docs", None, "user@host:/srv/docs"),
        ("user@host:/srv/docs", True, "user@host:/srv/docs/"),
        ("user@host:/srv/docs/", True, "user@host:/srv/docs/"),
        ("user@host:/srv/docs/", False, "user@host:/srv/docs"),
        ("user@host:/srv/docs", False, "user@host:/srv/docs"),
        ("host:/", None, "host:/"),
        ("host:/", True, "host:/"),
        ("host:/", False, "host:/"),
    ],
    ids=[
        "inferred_trailing_slash",
        "inferred_no_slash",
        "explicit_true_without_slash",
        "explicit_true_with_slash",
        "explicit_false_with_slash",
        "explicit_false_without_slash",
        "remote_root_inferred",
        "remote_root_explicit_true",
        "remote_root_explicit_false",
    ],
)
async def test_rsync_remote_source(
    mock_run_command: AsyncMock,
    source: str,
    content_only: bool | None,
    expected_source_arg: str,
) -> None:
    """Test rsync with remote source under various content_only settings."""
    await rsync(source, "local_dest", content_only=content_only)
    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, expected_source_arg, "local_dest"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    ("target", "expected_target_arg"),
    [
        ("user@host:/srv/docs", "user@host:/srv/docs"),
        ("user@host:/srv/docs/", "user@host:/srv/docs/"),
        ("rsync://user@host/module/docs", "rsync://user@host/module/docs"),
    ],
    ids=["ssh_target", "ssh_target_trailing_slash", "daemon_target"],
)
async def test_rsync_remote_target(
    mock_run_command: AsyncMock,
    target: str,
    expected_target_arg: str,
) -> None:
    """Test rsync execution with remote target."""
    await rsync("source_dir", target, content_only=True)
    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "source_dir/", expected_target_arg]
    )


@pytest.mark.asyncio
async def test_rsync_both_remote_raises() -> None:
    """Test that specifying both source and target as remote raises ValueError."""
    with pytest.raises(
        ValueError, match=r"Both source and target cannot be remote paths\."
    ):
        await rsync("user@host1:/src", "user@host2:/dest")




@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    ("source", "target", "content_only", "expected_command"),
    [
        (
            "source_dir",
            "target_dir",
            None,
            [
                "rsync",
                "-a",
                *DEFAULT_EXCLUDE_ARGS,
                "--files-from",
                "list.txt",
                "-r",
                "source_dir",
                "target_dir",
            ],
        ),
        (
            "source_dir",
            "target_dir",
            True,
            [
                "rsync",
                "-a",
                *DEFAULT_EXCLUDE_ARGS,
                "--files-from",
                "list.txt",
                "-r",
                "source_dir/",
                "target_dir",
            ],
        ),
        (
            "source_dir",
            "user@host:/srv/docs",
            True,
            [
                "rsync",
                "-a",
                *DEFAULT_EXCLUDE_ARGS,
                "--files-from",
                "list.txt",
                "-r",
                "source_dir/",
                "user@host:/srv/docs",
            ],
        ),
    ],
    ids=["default_content_only", "content_only_true", "publish_shape"],
)
async def test_rsync_files_from_reaches_command_line(
    mock_run_command: AsyncMock,
    source: str,
    target: str,
    content_only: bool | None,
    expected_command: list[str],
) -> None:
    """Test files_from reaches the rsync command line with -r appended."""
    await rsync(
        source,
        target,
        content_only=content_only,
        options=RsyncOptions(files_from=Path("list.txt")),
    )
    mock_run_command.assert_called_once_with(expected_command)


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    "name",
    ["my list.txt", "x; rm -rf ~.txt"],
    ids=["space", "shell_special"],
)
async def test_rsync_files_from_special_names_reaches_command_line(
    mock_run_command: AsyncMock, name: str
) -> None:
    """Test special file names remain single command-line arguments."""
    await rsync(
        "source_dir",
        "target_dir",
        options=RsyncOptions(files_from=name),
    )

    mock_run_command.assert_called_once_with(
        ["rsync", "-a", *DEFAULT_EXCLUDE_ARGS, "--files-from", name, "-r", "source_dir", "target_dir"]
    )


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    ("returncode", "stderr"),
    [
        (1, "usage error"),
        (23, "partial transfer due to error"),
        (30, "timeout in data send/receive"),
        (255, "connection unexpectedly closed"),
    ],
    ids=["usage", "partial_transfer", "timeout", "exec_failure"],
)
async def test_rsync_nonzero_exit_returned_unchanged(
    mock_run_command: AsyncMock, returncode: int, stderr: str
) -> None:
    """Test non-zero rsync exit codes are returned unchanged without raising."""
    mock_run_command.return_value = CompletedProcess(
        ["rsync"], returncode=returncode, stdout="", stderr=stderr
    )
    result = await rsync("source_dir", "target_dir")
    assert result.returncode == returncode
    assert result.stderr == stderr


@pytest.mark.asyncio
@patch.object(sync_mod, "run_command", new_callable=AsyncMock)
@pytest.mark.parametrize(
    "error",
    [
        FileNotFoundError("rsync not found"),
        PermissionError("permission denied"),
        asyncio.CancelledError(),
    ],
    ids=["file_not_found", "permission_error", "cancelled"],
)
async def test_rsync_run_command_errors_propagate(
    mock_run_command: AsyncMock, error: BaseException
) -> None:
    """Test exceptions from run_command propagate unchanged."""
    mock_run_command.side_effect = error
    with pytest.raises(type(error)):
        await rsync("source_dir", "target_dir")


@pytest.mark.parametrize(
    "options",
    [
        RsyncOptions(archive=False, recursive=True),
        RsyncOptions(recursive=True, files_from="list.txt"),
    ],
    ids=["without_archive", "with_files_from"],
)
def test_rsync_options_recursive(options: RsyncOptions) -> None:
    """Pass -r exactly once, also after the extra arguments are replaced."""
    changed = replace(options, extra_args=["--bwlimit=1000"])
    assert changed.to_args().count("-r") == 1


def test_progress_records_across_chunks():
    from docbuild.utils.sync import _RsyncProgress

    values = []
    parser = _RsyncProgress(values.append)
    for chunk in (
        b"file 16%\n\r      1,024  1",
        b"6%   1.01kB/s    0:00:0",
        b"1\r      2,048  32%   1.01kB/s    0:00:02\r",
        b"bad 99%\r 1 999% 1B/s 0:00:00\n",
    ):
        parser.feed(chunk)
    parser.feed(b"\r , 55% ,.B/s 0:99:99\r1 42% 1B/s 0:00:01suffix\n")
    parser.feed(b"10 100% 1B/s 0:00:00 (xfr#1, to-chk=0/1)")
    parser.finish()
    assert values == [16, 32, 100]


async def test_progress_unsupported_rsync(monkeypatch):
    run = AsyncMock(side_effect=[CompletedProcess([], 1), CompletedProcess([], 23)])
    monkeypatch.setattr(sync_mod, "run_command", run)
    result = await rsync(
        "source", "host:/docs", on_progress=lambda percent: pytest.fail()
    )
    assert result.returncode == 23
    assert run.await_count == 2
    command = run.await_args.args[0]
    assert command[-2:] == ["source", "host:/docs"]
    assert "--info=progress2" not in command
    assert callable(run.await_args.kwargs["on_stdout"])


@pytest.mark.parametrize("phase", ["authentication", "transfer", "rejected"])
def test_live_rsync_terminal_interrupt(tmp_path, monkeypatch, phase):
    import os
    import sys

    pexpect = pytest.importorskip("pexpect")
    # Emulate SSH's ambiguous exit 255 on both SIGINT and denied credentials.
    executable = tmp_path / "rsync"
    executable.write_text(
        f"#!{sys.executable}\n"
        """import getpass, os, signal, sys, time
if "--version" in sys.argv:
    sys.exit(0)
signal.signal(signal.SIGINT, lambda *_: sys.exit(255))
if os.environ["TEST_PHASE"] == "transfer":
    print("\\r 12 42% 1B/s 0:00:02\\r", end="", flush=True)
    time.sleep(10)
else:
    getpass.getpass("Password: ")
sys.exit(255)
"""
    )
    executable.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    monkeypatch.setenv("TEST_PHASE", phase)
    driver = """import asyncio, click, os
from docbuild.utils.sync import rsync
@click.command()
def publish():
    result = asyncio.run(rsync("src", "host:/dest", on_progress=lambda n: print(f"{n}%", flush=True)))
    raise SystemExit(result.returncode)
try:
    publish()
finally:
    print("foreground restored", os.tcgetpgrp(0) == os.getpgrp(), flush=True)
"""
    child = pexpect.spawn(sys.executable, ["-c", driver], encoding="utf8", timeout=5)
    try:
        child.expect_exact("42%" if phase == "transfer" else "Password: ")
        if phase == "rejected":
            child.sendline("invalid")
        else:
            child.sendcontrol("c")
            child.expect_exact("Aborted!")
        child.expect_exact("foreground restored True")
        child.expect(pexpect.EOF)
        assert child.getecho()
    finally:
        child.close()
    assert child.exitstatus == (255 if phase == "rejected" else 1)
