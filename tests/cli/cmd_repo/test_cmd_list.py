from pathlib import Path
from unittest.mock import patch

from rich.console import Console
from syrupy.assertion import SnapshotAssertion

from docbuild.cli.cmd_repo.cmd_list import cmd_list
from docbuild.cli.context import DocBuildContext


class _DummyPaths:
    """Minimal paths holder exposing ``repo_dir`` only."""

    def __init__(self, repo_dir: Path) -> None:
        self.repo_dir = repo_dir


class _DummyEnv:
    """Fake EnvConfig-like object with a ``paths`` attribute."""

    def __init__(self, repo_dir: Path) -> None:
        self.paths = _DummyPaths(repo_dir)


def test_cmd_list_repo_dir_not_exists(runner, tmp_path):
    repo_dir = tmp_path / "repos"
    context = DocBuildContext(envconfig=_DummyEnv(repo_dir))
    result = runner.invoke(cmd_list, obj=context)
    assert result.exit_code == 1
    assert "No permanent repositories found" in result.output
    assert str(repo_dir) in result.output.replace("\n", "")


def test_cmd_list_success(runner, tmp_path, snapshot: SnapshotAssertion) -> None:
    """List visible repositories in directory traversal order."""
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()
    entries = [repo_dir / name for name in ("repo2", ".hidden", "repo1")]
    for entry in entries:
        entry.mkdir()
    context = DocBuildContext(envconfig=_DummyEnv(repo_dir))

    # Keep filesystem order and path wrapping independent of the host.
    console = Console(width=len(str(repo_dir)) + 80, color_system=None)
    with (
        patch.object(Path, "iterdir", return_value=iter(entries)),
        patch("docbuild.cli.cmd_repo.cmd_list.console", console),
    ):
        result = runner.invoke(cmd_list, obj=context)

    assert result.exit_code == 0, result.output
    assert result.output.replace(str(tmp_path), "<tmp>") == snapshot
