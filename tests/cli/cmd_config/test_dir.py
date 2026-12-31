"""Tests for the 'config dir' CLI command."""

from pathlib import Path

from click.testing import CliRunner
import pytest
from rich.console import Console
from syrupy.assertion import SnapshotAssertion

from docbuild.cli import cmd_cli
from docbuild.cli.cmd_config import config
import docbuild.cli.cmd_config.dir as dir_mod
from docbuild.cli.cmd_config.dir import ConfigFileStatus, collect_candidates
from docbuild.cli.theme import DOCBUILD_THEME


def test_collect_candidates_discovery_and_shadowing(tmp_path: Path):
    """First existing basename per dir is Found; lower-priority ones are Skipped."""
    sys_dir = tmp_path / "sys"
    user_dir = tmp_path / "user"
    sys_dir.mkdir()
    user_dir.mkdir()

    # In sys_dir, both .config.toml and config.toml exist -> .config.toml wins
    first = sys_dir / ".config.toml"
    second = sys_dir / "config.toml"
    first.write_text("[logging]\nversion = 1\n")
    second.write_text("[logging]\nversion = 1\n")

    results = collect_candidates(
        user_path=None,
        search_dirs=(sys_dir, user_dir),
        basenames=(".config.toml", "config.toml"),
    )

    assert [(c.path, c.status) for c in results] == [
        (first, ConfigFileStatus.FOUND),
        (second, ConfigFileStatus.SKIPPED),
        (user_dir / ".config.toml", ConfigFileStatus.NOT_SET),
        (user_dir / "config.toml", ConfigFileStatus.NOT_SET),
    ]


def test_collect_candidates_user_override(tmp_path: Path):
    """Explicit user_path bypasses search_dirs and checks only that file."""
    custom = tmp_path / "custom.toml"
    custom.write_text("[logging]\nversion = 1\n")

    results = collect_candidates(
        user_path=custom,
        search_dirs=(tmp_path / "ignored_dir",),
        basenames=("config.toml",),
    )

    assert len(results) == 1
    assert results[0].path == custom
    assert results[0].status == ConfigFileStatus.FOUND


@pytest.fixture
def wide_runner() -> CliRunner:
    """CliRunner with wide terminal width so long tmp_path values do not wrap."""
    return CliRunner(env={"COLUMNS": "240"})


@pytest.fixture
def patched_dir_paths(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    """Patch CONFIG_PATHS and basenames in dir_mod and cmd_cli to isolated dirs."""
    sys_dir = tmp_path / "etc"
    user_dir = tmp_path / "home"
    sys_dir.mkdir()
    user_dir.mkdir()

    monkeypatch.setattr(dir_mod, "CONFIG_PATHS", (sys_dir, user_dir))
    monkeypatch.setattr(dir_mod, "APP_CONFIG_BASENAMES", (".config.toml", "config.toml"))
    monkeypatch.setattr(dir_mod, "PROJECT_LEVEL_APP_CONFIG_FILENAMES", ())
    monkeypatch.setattr(dir_mod, "DEFAULT_ENV_CONFIG_FILENAME", Path("env.production.toml"))
    monkeypatch.setattr(cmd_cli, "CONFIG_PATHS", (sys_dir, user_dir))
    return sys_dir, user_dir


def test_config_dir_shows_both_sections_by_default(
    runner, patched_dir_paths, monkeypatch, tmp_path, snapshot: SnapshotAssertion
) -> None:
    """Without --app or --env, both Application and Environment tables are shown."""
    _sys_dir, user_dir = patched_dir_paths
    (user_dir / "config.toml").write_text("[logging]\nversion = 1\n")

    # Relative paths keep Rich's table widths independent of the temporary directory.
    monkeypatch.chdir(tmp_path)
    search_dirs = tuple(path.relative_to(tmp_path) for path in patched_dir_paths)
    monkeypatch.setattr(dir_mod, "CONFIG_PATHS", search_dirs)
    console = Console(theme=DOCBUILD_THEME, width=80, color_system=None)
    monkeypatch.setattr(dir_mod, "console", console)

    result = runner.invoke(config, ["dir"])

    assert result.exit_code == 0, result.output
    assert result.output == snapshot


def test_config_dir_app_and_env_filters(wide_runner, patched_dir_paths):
    """--app and --env restrict output to the selected configuration type."""
    app_res = wide_runner.invoke(config, ["dir", "--app"])
    assert app_res.exit_code == 0
    assert "Application Configuration" in app_res.output
    assert "Environment Configuration" not in app_res.output

    env_res = wide_runner.invoke(config, ["dir", "--env"])
    assert env_res.exit_code == 0
    assert "Environment Configuration" in env_res.output
    assert "Application Configuration" not in env_res.output


def test_config_dir_found_and_missing_filters(wide_runner, patched_dir_paths):
    """--found and --missing filter rows by existence status."""
    sys_dir, user_dir = patched_dir_paths
    found_env = user_dir / "env.production.toml"
    missing_env = sys_dir / "env.production.toml"
    found_env.write_text('general.name = "test"\n')

    found_res = wide_runner.invoke(config, ["dir", "--env", "--found"])
    assert found_res.exit_code == 0
    assert str(found_env) in found_res.output
    assert str(missing_env) not in found_res.output
    assert "Not set" not in found_res.output

    missing_res = wide_runner.invoke(config, ["dir", "--env", "--missing"])
    assert missing_res.exit_code == 0
    assert str(missing_env) in missing_res.output
    assert str(found_env) not in missing_res.output
    assert "Found" not in missing_res.output


def test_config_dir_no_matches_message(wide_runner, patched_dir_paths):
    """When --found matches nothing, a clear 'No matching files.' message is printed."""
    result = wide_runner.invoke(config, ["dir", "--env", "--found"])

    assert result.exit_code == 0
    assert "No matching files." in result.output


def test_config_dir_with_global_override_options(wide_runner, patched_dir_paths, tmp_path: Path):
    """Global --app-config and --env-config bypass CONFIG_PATHS discovery."""
    sys_dir, user_dir = patched_dir_paths
    custom_app = tmp_path / "custom-app.toml"
    custom_env = tmp_path / "custom-env.toml"
    custom_app.write_text("[logging]\nversion = 1\n")
    custom_env.write_text("")

    result = wide_runner.invoke(
        cmd_cli.docbuild,
        [
            "--app-config",
            str(custom_app),
            "--env-config",
            str(custom_env),
            "config",
            "dir",
        ],
    )

    assert result.exit_code == 0
    assert str(custom_app) in result.output
    assert str(custom_env) in result.output
    assert str(sys_dir) not in result.output
    assert str(user_dir) not in result.output


def test_config_dir_help_explains_statuses(wide_runner):
    """--help documents Found, Skipped, and Not set statuses."""
    result = wide_runner.invoke(config, ["dir", "--help"])

    assert result.exit_code == 0
    assert "Found" in result.output
    assert "Skipped" in result.output
    assert "Not set" in result.output
