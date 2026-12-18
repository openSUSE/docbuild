from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, Mock

import pytest

from docbuild.models.repo import Repo

# Import the module itself to allow patching
from docbuild.tasks import repo as repo_module
from docbuild.tasks.repo import (
    RepoUpdateSummary,
    clone_repositories,
    update_repositories,
)


@pytest.fixture
def mock_managed_git_repo(monkeypatch) -> AsyncMock:
    """Fixture to mock the ManagedGitRepo class."""
    mock_instance = AsyncMock()
    mock_instance.clone_bare.return_value = True
    mock_class = Mock(return_value=mock_instance)
    monkeypatch.setattr(repo_module, "ManagedGitRepo", mock_class)
    return mock_class


@pytest.fixture
def mock_parse_portal_config(monkeypatch) -> AsyncMock:
    """Fixture to mock parse_portal_config to return a predefined set of repos."""
    stitch_mock = Mock()
    git_node1 = Mock()
    git_node1.attrib.get.return_value = "https://github.com/fakeorg/repo1.git"
    git_node2 = Mock()
    git_node2.attrib.get.return_value = "https://github.com/fakeorg/repo2.git"
    # Use to_thread to simulate the async call to a sync function
    stitch_mock.xpath = Mock(return_value=[git_node1, git_node2])

    mock = AsyncMock(return_value=stitch_mock)
    monkeypatch.setattr(repo_module, "parse_portal_config", mock)
    return mock


async def test_clone_repositories_with_specific_repos(
    tmp_path, mock_managed_git_repo, monkeypatch
):
    """Test cloning when specific repos are provided, including duplicates."""
    monkeypatch.setattr(
        repo_module, "parse_portal_config", AsyncMock(return_value=Mock())
    )

    main_portal_config = tmp_path / "config" / "portal.xml"
    repo_dir = tmp_path / "repos"

    input_repos = ("org/repo1", "org/repo2", "org/repo1")

    exit_code = await clone_repositories(main_portal_config, repo_dir, input_repos)

    assert exit_code == 0
    assert mock_managed_git_repo.call_count == 2
    called_repos = [Repo(call[0][0]) for call in mock_managed_git_repo.call_args_list]
    expected_repos = [Repo("org/repo1"), Repo("org/repo2")]
    assert called_repos == expected_repos


async def test_clone_repositories_with_all_repos_from_xml(
    tmp_path, mock_managed_git_repo, mock_parse_portal_config
):
    """Test cloning when no specific repos are provided, using XML config."""
    main_portal_config = tmp_path / "config" / "portal.xml"
    repo_dir = tmp_path / "repos"

    exit_code = await clone_repositories(main_portal_config, repo_dir, ())

    assert exit_code == 0
    mock_parse_portal_config.assert_awaited_once()

    assert mock_managed_git_repo.call_count == 2
    called_repos = [Repo(call[0][0]) for call in mock_managed_git_repo.call_args_list]
    expected_repos = [
        Repo("https://github.com/fakeorg/repo1.git"),
        Repo("https://github.com/fakeorg/repo2.git"),
    ]
    assert called_repos == expected_repos


async def test_clone_repositories_with_no_repos_found(
    tmp_path, mock_managed_git_repo, monkeypatch
):
    """Test cloning when no repositories are found, ensuring it exits gracefully."""
    stitch_mock = Mock()
    stitch_mock.xpath.return_value = []  # No git nodes found
    monkeypatch.setattr(
        repo_module, "parse_portal_config", AsyncMock(return_value=stitch_mock)
    )

    mock_log_info = Mock()
    monkeypatch.setattr(repo_module.log, "info", mock_log_info)

    main_portal_config = tmp_path / "config" / "portal.xml"
    repo_dir = tmp_path / "repos"

    exit_code = await clone_repositories(main_portal_config, repo_dir, ())

    assert exit_code == 0
    mock_managed_git_repo.assert_not_called()
    mock_log_info.assert_called_once_with("No repositories found to clone.")


async def test_clone_repositories_failure_if_one_clone_fails(
    tmp_path, mock_managed_git_repo, monkeypatch
):
    """Test that it returns 1 if any clone operation fails."""
    monkeypatch.setattr(
        repo_module, "parse_portal_config", AsyncMock(return_value=Mock())
    )
    # Simulate one success and one failure
    mock_managed_git_repo.return_value.clone_bare.side_effect = [True, False]

    main_portal_config = tmp_path / "config" / "portal.xml"
    repo_dir = tmp_path / "repos"

    exit_code = await clone_repositories(main_portal_config, repo_dir, ("org/repo1", "org/repo2"))

    assert exit_code == 1
    assert mock_managed_git_repo.call_count == 2


# --- Tests for updating permanent repositories ---


@pytest.fixture
def mock_fetch_all_branches(monkeypatch) -> AsyncMock:
    """Fixture to mock the Git fetch call, so no network access happens."""
    mock = AsyncMock()
    monkeypatch.setattr(repo_module, "fetch_all_branches", mock)
    return mock


def _make_bare_repo(repo_dir: Path, selector: str) -> Path:
    """Create a fake bare repository directory for the given selector.

    :param repo_dir: The permanent repository directory.
    :param selector: A repository selector like ``org/repo``.
    :return: The created directory.
    """
    bare_repo_path = repo_dir / Repo(selector).slug
    bare_repo_path.mkdir(parents=True)
    return bare_repo_path


async def test_update_repositories_updates_existing_repo(
    tmp_path, mock_fetch_all_branches
):
    """Fetch a repository that is already cloned."""
    repo_dir = tmp_path / "repos"
    bare_repo_path = _make_bare_repo(repo_dir, "org/repo1")

    summary = await update_repositories(repo_dir, ("org/repo1",))

    assert summary.updated == ("org/repo1",)
    assert summary.failed == ()
    assert summary.skipped == ()
    assert summary.exit_code == 0
    mock_fetch_all_branches.assert_awaited_once_with(bare_repo_path)


async def test_update_repositories_skips_repo_not_cloned(
    tmp_path, mock_fetch_all_branches
):
    """Never clone implicitly; skip repositories that are not cloned yet."""
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()

    summary = await update_repositories(repo_dir, ("org/repo1",))

    assert summary.updated == ()
    assert summary.failed == ()
    assert summary.skipped == ("org/repo1",)
    assert summary.exit_code == 1
    mock_fetch_all_branches.assert_not_awaited()


async def test_update_repositories_continues_after_failure(
    tmp_path, mock_fetch_all_branches
):
    """Keep updating the remaining repositories when one fails."""
    repo_dir = tmp_path / "repos"
    _make_bare_repo(repo_dir, "org/repo1")
    _make_bare_repo(repo_dir, "org/repo2")
    mock_fetch_all_branches.side_effect = [RuntimeError("boom"), None]

    summary = await update_repositories(repo_dir, ("org/repo1", "org/repo2"))

    assert summary.updated == ("org/repo2",)
    assert summary.failed == ("org/repo1",)
    assert summary.skipped == ()
    assert summary.exit_code == 1
    assert mock_fetch_all_branches.await_count == 2


async def test_update_repositories_deduplicates_selectors(
    tmp_path, mock_fetch_all_branches
):
    """Update a repository only once, regardless of its notation."""
    repo_dir = tmp_path / "repos"
    _make_bare_repo(repo_dir, "org/repo1")

    summary = await update_repositories(repo_dir, ("org/repo1", "gh://org/repo1"))

    assert summary.updated == ("org/repo1",)
    mock_fetch_all_branches.assert_awaited_once()


@pytest.mark.parametrize(
    "selector",
    [
        "org/repo1",
        "gh://org/repo1",
        "https://github.com/org/repo1.git",
        "git@github.com:org/repo1.git",
    ],
    ids=["abbreviated", "service", "https", "ssh"],
)
async def test_update_repositories_labels_use_abbreviated_name(
    tmp_path, mock_fetch_all_branches, selector
):
    """Label explicit repos by 'org/repo', never by the typed notation."""
    repo_dir = tmp_path / "repos"
    _make_bare_repo(repo_dir, "org/repo1")

    summary = await update_repositories(repo_dir, (selector,))

    assert summary.updated == ("org/repo1",)
    assert summary.exit_code == 0


async def test_update_repositories_all_uses_local_directories(
    tmp_path, mock_fetch_all_branches, monkeypatch
):
    """Update all repositories found in the permanent directory."""
    repo_dir = tmp_path / "repos"
    first = _make_bare_repo(repo_dir, "org/repo1")
    second = _make_bare_repo(repo_dir, "org/repo2")
    urls = AsyncMock(
        side_effect=[
            "https://github.com/org/repo1.git",
            "https://github.com/org/repo2.git",
        ]
    )
    monkeypatch.setattr(repo_module, "_read_origin_url", urls)

    summary = await update_repositories(repo_dir)

    assert summary.updated == ("org/repo1", "org/repo2")
    assert summary.exit_code == 0
    fetched = [call.args[0] for call in mock_fetch_all_branches.await_args_list]
    assert fetched == [first, second]


async def test_update_repositories_all_falls_back_to_dir_name(
    tmp_path, mock_fetch_all_branches, monkeypatch
):
    """Use the directory name when the remote URL cannot be read."""
    repo_dir = tmp_path / "repos"
    _make_bare_repo(repo_dir, "org/repo1")
    monkeypatch.setattr(
        repo_module, "_read_origin_url", AsyncMock(return_value=None)
    )

    summary = await update_repositories(repo_dir)

    expected = Repo("org/repo1").slug
    assert summary.updated == (expected,)


async def test_update_repositories_all_falls_back_for_unparsable_remote(
    tmp_path, mock_fetch_all_branches, monkeypatch
):
    """Use the directory name when the remote URL is not a known notation."""
    repo_dir = tmp_path / "repos"
    _make_bare_repo(repo_dir, "org/repo1")
    monkeypatch.setattr(
        repo_module,
        "_read_origin_url",
        AsyncMock(return_value="/home/user/some/local/repo"),
    )

    summary = await update_repositories(repo_dir)

    expected = Repo("org/repo1").slug
    assert summary.updated == (expected,)


async def test_update_repositories_all_ignores_hidden_entries(
    tmp_path, mock_fetch_all_branches, monkeypatch
):
    """Ignore hidden directories and plain files, like 'repo list' does."""
    repo_dir = tmp_path / "repos"
    repo_dir.mkdir()
    (repo_dir / ".hidden").mkdir()
    (repo_dir / "plain-file").write_text("not a repo")
    monkeypatch.setattr(
        repo_module, "_read_origin_url", AsyncMock(return_value=None)
    )

    summary = await update_repositories(repo_dir)

    assert summary == RepoUpdateSummary()
    mock_fetch_all_branches.assert_not_awaited()


async def test_update_repositories_all_without_repo_dir(
    tmp_path, mock_fetch_all_branches
):
    """Return an empty summary if the permanent directory does not exist."""
    summary = await update_repositories(tmp_path / "missing")

    assert summary == RepoUpdateSummary()
    mock_fetch_all_branches.assert_not_awaited()


async def test_read_origin_url_returns_url(tmp_path, monkeypatch):
    """Return the configured remote URL of a bare repository."""
    mock_execute_git = AsyncMock(
        return_value=CompletedProcess(
            args=[],
            returncode=0,
            stdout="https://github.com/org/repo.git\n",
            stderr="",
        )
    )
    monkeypatch.setattr(repo_module, "execute_git_command", mock_execute_git)

    result = await repo_module._read_origin_url(tmp_path)

    assert result == "https://github.com/org/repo.git"
    mock_execute_git.assert_awaited_once_with(
        "config", "--get", "remote.origin.url", cwd=tmp_path
    )


async def test_read_origin_url_returns_none_on_error(tmp_path, monkeypatch):
    """Return None if Git cannot read the remote URL."""
    mock_execute_git = AsyncMock(side_effect=RuntimeError("no config"))
    monkeypatch.setattr(repo_module, "execute_git_command", mock_execute_git)

    result = await repo_module._read_origin_url(tmp_path)

    assert result is None


@pytest.mark.parametrize(
    ("summary", "expected"),
    [
        (RepoUpdateSummary(updated=("a/b",)), 0),
        (RepoUpdateSummary(), 0),
        (RepoUpdateSummary(updated=("a/b",), failed=("c/d",)), 1),
        (RepoUpdateSummary(skipped=("e/f",)), 1),
    ],
    ids=["all_updated", "nothing_to_do", "one_failed", "one_skipped"],
)
def test_repo_update_summary_exit_code(summary, expected):
    """Return a non-zero exit code if a repository failed or was skipped."""
    assert summary.exit_code == expected

