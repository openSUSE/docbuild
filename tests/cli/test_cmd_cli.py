"""Tests for the main CLI entry point and configuration loading flow."""

from pathlib import Path
import tomllib
from unittest.mock import Mock, patch

import click
from pydantic import ValidationError
import pytest

import docbuild.cli.cmd_cli as cli_mod
from docbuild.cli.context import DocBuildContext
from docbuild.constants import DOCBUILD_BANNER
from docbuild.models.config.app import AppConfig
from docbuild.models.config.env import EnvConfig
from docbuild.utils.pidlock import LockAcquisitionError

cli = cli_mod.docbuild


@pytest.fixture
def fake_handle_config(monkeypatch):
    """Fixture to mock the handle_config function behavior.
    This allows us to simulate different filesystem states (finding/not finding configs)
    without actual IO.
    """
    def _setup(resolver_func):
        monkeypatch.setattr(cli_mod, "handle_config", resolver_func)
    return _setup


@pytest.fixture(autouse=True)
def register_capture_command():
    """Autouse fixture to register a temporary `capture` Click command.

    The command is removed after each test to avoid leaking state.
    """
    @click.command("capture")
    @click.pass_context
    def capture(ctx: click.Context) -> None:
        click.echo("capture")

    cli.add_command(capture)
    yield
    cli.commands.pop("capture", None)


@pytest.fixture
def mock_config_models(monkeypatch):
    """Fixture to mock AppConfig.from_dict and EnvConfig.from_dict.

    Ensures the mock AppConfig instance has the necessary
    logging attributes and methods that the CLI calls during setup.
    """
    # Mock the nested logging attribute and its model_dump method
    mock_logging_dump = Mock(return_value={"version": 1, "log_setup": True})
    mock_logging_attribute = Mock()
    mock_logging_attribute.model_dump = mock_logging_dump

    # Create simple mock Pydantic objects
    mock_app_instance = Mock(spec=AppConfig)
    mock_app_instance.logging = mock_logging_attribute

    mock_env_dump = Mock(return_value={"env_data": "from_mock_dump"})
    mock_env_instance = Mock()
    mock_env_instance.model_dump.return_value = mock_env_dump
    mock_env_instance.paths.tmp.log_dir = Path("/tmp")

    # Mock the static methods that perform validation
    mock_app_from_dict = Mock(return_value=mock_app_instance)
    mock_env_from_dict = Mock(return_value=mock_env_instance)

    # Patch the actual classes
    monkeypatch.setattr(AppConfig, "from_dict", mock_app_from_dict)
    monkeypatch.setattr(EnvConfig, "from_dict", mock_env_from_dict)

    return {
        "app_instance": mock_app_instance,
        "env_instance": mock_env_instance,
        "app_from_dict": mock_app_from_dict,
        "env_from_dict": mock_env_from_dict,
    }


# --- Tests focused on CLI flow and coverage ---

def test_cli_no_subcommand_shows_help(runner):
    """Verify that calling docbuild without a command shows help.
    Covers the 'if ctx.invoked_subcommand is None' block.
    """
    result = runner.invoke(cli)
    assert result.exit_code == 0
    assert cli.help in result.output
    assert DOCBUILD_BANNER in result.output


def test_cli_banner_not_on_version(runner):
    """Test that the banner is NOT displayed when just checking the version."""
    result = runner.invoke(cli, ["--version"])

    assert result.exit_code == 0
    assert DOCBUILD_BANNER not in result.output


def test_cli_defaults(
    runner,
    app_config_file,
    fake_handle_config,
    mock_config_models,
):
    """Test standard execution flow with default config handling."""
    app_file = app_config_file

    def resolver(user_path, *args, **kwargs):
        if user_path == app_file:
            return (user_path,), {"logging": {"version": 1}}, False
        return (Path("default_env.toml"),), {"env_data": "from_default"}, True

    fake_handle_config(resolver)
    context = DocBuildContext()

    result = runner.invoke(
        cli,
        ["--app-config", str(app_file), "capture"],
        obj=context,
    )

    assert result.exit_code == 0
    assert "capture" in result.output
    assert context.appconfig_from_defaults is False
    assert context.envconfig_from_defaults is True


def test_cli_with_app_and_env_config(
    runner,
    app_config_file,
    env_config_file,
    fake_handle_config,
    mock_config_models,
):
    """Test execution when both config files are explicitly provided."""
    app_file, env_file = app_config_file, env_config_file

    def resolver(user_path, *args, **kwargs):
        if str(user_path) == str(app_file):
            return (app_file,), {"logging": {"version": 1}}, False
        if str(user_path) == str(env_file):
            return (env_file,), {"server": {"host": "1.2.3.4"}}, False
        return (None,), {}, True

    fake_handle_config(resolver)

    context = DocBuildContext()
    result = runner.invoke(
        cli,
        ["--app-config", str(app_file), "--env-config", str(env_file), "capture"],
        obj=context,
    )

    assert result.exit_code == 0
    assert context.envconfigfiles == (env_file,)


@pytest.mark.parametrize("is_app_config_failure", [True, False])
def test_cli_config_validation_failure(
    monkeypatch,
    runner,
    fake_handle_config,
    mock_config_models,
    is_app_config_failure,
):
    """Verify that the CLI handles Pydantic ValidationErrors with the custom formatter."""
    mock_validation_error = ValidationError.from_exception_data(
        "TestModel",
        [{"type": "int_parsing", "loc": ("server", "port"), "input": "x"}]
    )

    if is_app_config_failure:
        mock_config_models["app_from_dict"].side_effect = mock_validation_error
    else:
        mock_config_models["env_from_dict"].side_effect = mock_validation_error

    fake_handle_config(lambda *a, **k: ((Path("test.toml"),), {"x": 1}, False))

    result = runner.invoke(cli, ["capture"])
    assert result.exit_code == 1
    assert "Validation error" in result.output
    assert "server.port" in result.output
    assert "'test.toml'" in result.output


@pytest.mark.parametrize("is_app_config_failure", [True, False])
def test_cli_config_validation_failure_from_defaults(
    runner,
    fake_handle_config,
    mock_config_models,
    is_app_config_failure,
):
    """Verify that CLI validation errors with no config file report 'defaults' instead of 'unknown'."""
    mock_validation_error = ValidationError.from_exception_data(
        "TestModel",
        [{"type": "int_parsing", "loc": ("server", "port"), "input": "x"}]
    )

    if is_app_config_failure:
        mock_config_models["app_from_dict"].side_effect = mock_validation_error
    else:
        mock_config_models["env_from_dict"].side_effect = mock_validation_error

    fake_handle_config(lambda *a, **k: (None, {"x": 1}, True))

    result = runner.invoke(cli, ["capture"])
    assert result.exit_code == 1
    assert "Validation error" in result.output
    assert "'defaults'" in result.output
    assert "'unknown'" not in result.output


def test_cli_config_list_validate_invalid_override_reports_defaults(
    runner, tmp_path, monkeypatch
):
    """Test issue #435: 'config list --validate' with invalid override reports 'defaults'."""
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        cli,
        [
            "-C",
            "configx.canonical_url_domain=https://doc.example.net",
            "config",
            "list",
            "--validate",
        ],
    )
    assert result.exit_code == 1
    assert "Validation error in config file 'defaults':" in result.output
    assert "'unknown'" not in result.output


@pytest.mark.parametrize("model_target", ["AppConfig", "EnvConfig"])
def test_cli_generic_value_error(
    monkeypatch,
    runner,
    mock_config_models,
    fake_handle_config,
    model_target,
):
    """Verify handling of generic ValueErrors (non-Pydantic) in the loading phase."""
    mock_log_error = Mock()
    monkeypatch.setattr(cli_mod.log, "error", mock_log_error)

    if model_target == "AppConfig":
        mock_config_models["app_from_dict"].side_effect = ValueError("Generic App Error")
    else:
        mock_config_models["env_from_dict"].side_effect = ValueError("Generic Env Error")

    fake_handle_config(lambda *a, **k: ((Path("test.toml"),), {"x": 1}, False))

    result = runner.invoke(cli, ["capture"])
    assert result.exit_code == 1
    assert mock_log_error.called


def test_cli_lock_acquisition_failure(
    monkeypatch,
    runner,
    mock_config_models,
    fake_handle_config,
):
    """Verify the CLI exits correctly when a PID lock cannot be acquired."""
    mock_log_error = Mock()
    monkeypatch.setattr(cli_mod.log, "error", mock_log_error)

    # Return a path so the lock logic triggers
    fake_handle_config(lambda *a, **k: ((Path("env.toml"),), {"s": "t"}, False))

    with patch("docbuild.cli.cmd_cli.PidFileLock") as mock_lock:
        mock_lock.return_value.__enter__.side_effect = LockAcquisitionError("Lock busy")

        result = runner.invoke(cli, ["capture"])
        assert result.exit_code == 1
        mock_log_error.assert_any_call("Lock busy")


def test_cli_general_lock_exception(
    monkeypatch,
    runner,
    mock_config_models,
    fake_handle_config,
):
    """Verify handling of unexpected exceptions during the locking phase."""
    mock_log_error = Mock()
    monkeypatch.setattr(cli_mod.log, "error", mock_log_error)

    fake_handle_config(lambda *a, **k: ((Path("env.toml"),), {"s": "t"}, False))

    with patch("docbuild.cli.cmd_cli.PidFileLock") as mock_lock:
        mock_lock.return_value.__enter__.side_effect = Exception("System Crash")

        result = runner.invoke(cli, ["capture"])
        assert result.exit_code == 1
        assert any("Failed to set up environment lock" in str(arg)
                   for arg, kw in mock_log_error.call_args_list)


def test_cli_verbose_and_debug(
    runner,
    app_config_file,
    fake_handle_config,
    mock_config_models,
):
    """Verify that verbosity and debug flags are correctly set in the context."""
    app_file = app_config_file

    def resolver(user_path, *args, **kwargs):
        return (app_file,), {"logging": {"version": 1}}, False

    fake_handle_config(resolver)
    context = DocBuildContext()

    result = runner.invoke(
        cli,
        ["-vvv", "--debug", "--app-config", str(app_file), "capture"],
        obj=context,
    )

    assert result.exit_code == 0
    assert context.verbose == 3
    assert context.debug is True


@pytest.mark.parametrize("is_app_config_failure", [True, False])
def test_cli_toml_syntax_error(
    runner,
    fake_handle_config,
    mock_config_models,
    is_app_config_failure,
):
    """Verify that the CLI handles TOML syntax errors gracefully."""

    def resolver_with_syntax_error(user_path, *args, **kwargs):
        # If we are testing Env failure, let the App config pass first
        if not is_app_config_failure and "default_app" in str(user_path):
             return (Path("app.toml"),), {"logging": {"version": 1}}, False

        raise tomllib.TOMLDecodeError("Invalid value", "test.toml", 0)

    fake_handle_config(resolver_with_syntax_error)

    result = runner.invoke(cli, ["capture"])

    assert result.exit_code == 1
    assert "Syntax error in config file" in result.output
    assert "Invalid value" in result.output
    assert "Booleans must be lowercase" in result.output
    assert "Traceback (most recent call last)" not in result.output


def test_load_config_helpers_populate_context(fake_handle_config, mock_config_models):
    """Verify that the refactored helper functions correctly update the context object."""
    from docbuild.cli.cmd_cli import load_app_config, load_env_config

    # Setup mock resolver
    fake_handle_config(lambda *a, **k: ((Path("test.toml"),), {"key": "val"}, False))

    mock_ctx = Mock()
    mock_ctx.obj = DocBuildContext()

    # Test App Loader
    load_app_config(mock_ctx, Path("app.toml"), max_workers="5")
    assert mock_ctx.obj.appconfig is not None

    # Test Env Loader
    load_env_config(mock_ctx, Path("env.toml"), env_overrides=())
    assert mock_ctx.obj.envconfig is not None


def test_load_env_config_applies_cli_overrides(fake_handle_config, mock_config_models):
    """Verify that --set-env / -C overrides are properly parsed into raw_envconfig."""
    from docbuild.cli.cmd_cli import load_env_config

    # Setup mock resolver to return a basic dictionary
    fake_handle_config(lambda *a, **k: ((Path("env.toml"),), {"server": {"host": "localhost"}}, False))

    mock_ctx = Mock()
    mock_ctx.obj = DocBuildContext()

    # 1. Test successful override
    overrides = ("server.host=192.168.1.1", "paths.tmp.log_dir=/custom/log")
    load_env_config(mock_ctx, Path("env.toml"), env_overrides=overrides)

    raw = mock_ctx.obj.raw_envconfig
    assert raw["server"]["host"] == "192.168.1.1"
    assert raw["paths"]["tmp"]["log_dir"] == "/custom/log"

    # 2. Test invalid syntax raises BadParameter
    with pytest.raises(click.BadParameter, match="Invalid format for override"):
        load_env_config(mock_ctx, Path("env.toml"), env_overrides=("invalid_override_without_equals",))


def test_load_env_config_missing_equals_sign_fails(runner, context, fake_handle_config, mock_config_models):
    """Verify that providing an override without an '=' sign raises an error on the CLI."""
    fake_handle_config(lambda *a, **k: ((Path("env.toml"),), {"server": {"host": "localhost"}}, False))

    result = runner.invoke(cli, ["-C", "server.host", "config", "list"], obj=context)

    assert result.exit_code != 0
    assert "Invalid format for override" in result.output or "server.host" in result.output


def test_cli_catches_xml_syntax_error_and_prints_rich_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Top-level cli() catches XMLSyntaxError and prints a Rich message without traceback."""
    from docbuild.config.xml.xinclude import parse_xml_with_xinclude_base

    broken_include = tmp_path / "3.7.xml"
    broken_include.write_text(
        '<product xml:id="suse-edge">\n  <123invalid/>\n</product>\n',
        encoding="utf-8",
    )
    portal_xml = tmp_path / "portal.xml"
    portal_xml.write_text(
        '<portal xmlns:xi="http://www.w3.org/2001/XInclude">\n'
        '  <xi:include href="3.7.xml"/>\n'
        "</portal>\n",
        encoding="utf-8",
    )

    with (
        patch.object(
            cli_mod,
            "docbuild",
            side_effect=lambda: parse_xml_with_xinclude_base(portal_xml),
        ),
        pytest.raises(SystemExit) as exc_info,
    ):
        cli_mod.cli()

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "Traceback (most recent call last)" not in captured.err
    assert "XML syntax error in config file" in captured.err
    assert str(broken_include.resolve()) in captured.err
