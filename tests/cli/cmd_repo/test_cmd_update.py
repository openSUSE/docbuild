"""Tests for the 'docbuild repo update' command."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from rich.console import Console
from syrupy.assertion import SnapshotAssertion

from docbuild.cli.cmd_repo import cmd_update as cmd_update_module
from docbuild.cli.cmd_repo.cmd_update import update
from docbuild.cli.context import DocBuildContext
from docbuild.cli.theme import DOCBUILD_THEME
from docbuild.tasks.repo import RepoUpdateSummary


@pytest.fixture
def mock_update_repositories(monkeypatch) -> AsyncMock:
    """Fixture to mock the update_repositories task."""
    mock = AsyncMock(return_value=RepoUpdateSummary(updated=("org/repo1",)))
    monkeypatch.setattr(cmd_update_module, "update_repositories", mock)
    return mock


def _make_context(repo_dir: Path) -> DocBuildContext:
    """Build a context with a minimal environment configuration.

    :param repo_dir: The permanent repository directory to expose.
    :return: A context object usable by the Click command.
    """
    mock_env = MagicMock()
    mock_env.paths.main_portal_config = repo_dir.parent / "portal.xml"
    mock_env.paths.repo_dir = repo_dir
    context = DocBuildContext()
    context.envconfig = mock_env
    return context


@pytest.mark.parametrize(
    ("args", "expected_repos"),
    [
        (["org/repo1"], ("org/repo1",)),
        (["org/repo1", "org/repo2"], ("org/repo1", "org/repo2")),
        (["--all"], ()),
    ],
    ids=["single_repo", "multiple_repos", "all_flag"],
)
@pytest.mark.parametrize(
    "summary",
    [
        RepoUpdateSummary(updated=("org/repo1",)),
        RepoUpdateSummary(failed=("org/repo1",)),
        RepoUpdateSummary(skipped=("org/repo1",)),
    ],
    ids=["all_updated", "failed", "skipped"],
)
def test_update_command_delegates_to_task(
    runner, tmp_path, mock_update_repositories, args, expected_repos, summary
):
    """Test that the update CLI command correctly calls the task module."""
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()
    context = _make_context(repo_dir)

    mock_update_repositories.return_value = summary
    result = runner.invoke(update, args, obj=context)

    assert result.exit_code == summary.exit_code
    mock_update_repositories.assert_awaited_once_with(repo_dir, expected_repos)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "Provide at least one repository argument or --all."),
        (
            ["org/repo1", "--all"],
            "Repository arguments and --all are mutually exclusive.",
        ),
        (
            ["--all", "org/repo1"],
            "Repository arguments and --all are mutually exclusive.",
        ),
        (
            ["org/repo1", "org/repo2", "--all"],
            "Repository arguments and --all are mutually exclusive.",
        ),
    ],
    ids=["missing_all", "repo_then_all", "all_then_repo", "multi_repos_with_all"],
)
def test_update_command_rejects_invalid_selection(
    runner, mock_update_repositories, args, message
):
    """Reject invalid CLI argument selections."""
    context = DocBuildContext(envconfig=MagicMock())

    result = runner.invoke(update, args, obj=context)

    assert result.exit_code == 2
    assert "Usage:" in result.output
    assert message in result.output
    mock_update_repositories.assert_not_called()


def test_update_command_help(runner, mock_update_repositories):
    """Explain both mutually exclusive modes without starting an update."""
    result = runner.invoke(update, ["--help"])

    assert result.exit_code == 0
    output = " ".join(result.output.split())
    assert "REPOS" in output
    assert "--all" in output
    assert "exactly one mode" in output
    assert "all locally available repositories" in output
    assert "docbuild repo clone" in output
    mock_update_repositories.assert_not_called()


@pytest.mark.parametrize(
    "args",
    [
        ["org/repo1"],
        ["--all"],
    ],
    ids=["explicit_repo", "all_flag"],
)
def test_update_command_fails_missing_envconfig(runner, args):
    """Test that the update command aborts cleanly if envconfig is None."""
    context = DocBuildContext()
    context.envconfig = None

    result = runner.invoke(update, args, obj=context)

    assert result.exit_code != 0
    assert "Environment configuration is missing" in result.output


def test_update_command_reports_invalid_selector(
    runner, tmp_path, mock_update_repositories
):
    """Turn an unparsable repository selector into a usage error."""
    mock_update_repositories.side_effect = ValueError("Invalid repository value")
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()

    result = runner.invoke(update, ["not a repo"], obj=_make_context(repo_dir))

    assert result.exit_code == 2
    assert "Invalid repository value" in result.output


def test_update_command_prints_summary(
    runner, tmp_path, mock_update_repositories, monkeypatch, snapshot: SnapshotAssertion
) -> None:
    """Show which repositories were updated, failed, or skipped."""
    monkeypatch.setattr(
        cmd_update_module, "console", Console(theme=DOCBUILD_THEME, width=80, color_system=None)
    )
    monkeypatch.setattr(
        cmd_update_module,
        "console_err",
        Console(theme=DOCBUILD_THEME, width=80, color_system=None, stderr=True),
    )
    mock_update_repositories.return_value = RepoUpdateSummary(
        updated=("org/repo1",),
        failed=("org/repo2",),
        skipped=("org/repo3",),
    )
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()

    result = runner.invoke(update, ["--all"], obj=_make_context(repo_dir))

    assert result.exit_code == 1
    assert result.output == snapshot


def test_update_command_reports_empty_repo_dir(
    runner, tmp_path, mock_update_repositories
):
    """Tell the user when there is nothing to update."""
    mock_update_repositories.return_value = RepoUpdateSummary()
    repo_dir = tmp_path / "repos"

    result = runner.invoke(update, ["--all"], obj=_make_context(repo_dir))

    assert result.exit_code == 0
    output = " ".join(result.output.split())
    assert "No permanent repositories found" in output
    assert "docbuild repo clone" in output
