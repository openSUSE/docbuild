"""Tests for CLI decorators such as @requires_valid_portal."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import click
from click.testing import CliRunner
from lxml import etree
import pytest

from docbuild.cli.cmd_build.cmd_run import run as build_run
from docbuild.cli.cmd_build.cmd_zip import zip_cmd as build_zip
from docbuild.cli.cmd_check import check_files
from docbuild.cli.cmd_metadata import run_cmd as metadata_run
from docbuild.cli.cmd_portal.cmd_list import list_cmd as portal_list
from docbuild.cli.cmd_publish.cmd_run import run as publish_run
from docbuild.cli.cmd_repo.cmd_clone import clone as repo_clone
from docbuild.cli.context import DocBuildContext
import docbuild.cli.decorators as decorators_mod
from docbuild.cli.decorators import requires_valid_portal
from docbuild.exceptions import PortalConfigError
from docbuild.models.product import ProductCatalog


def _make_dummy_command() -> click.Command:
    @click.command(name="dummy")
    @requires_valid_portal
    @click.pass_context
    def dummy(ctx: click.Context) -> None:
        click.echo("command-executed")

    return dummy


def test_requires_valid_portal_runs_command_when_valid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Valid portal config allows the decorated command to execute."""
    catalog = ProductCatalog.from_mapping({"*": "*", "sles": "SUSE Linux Enterprise Server"})
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"
    env.product_catalog = catalog

    mock_validate = AsyncMock(return_value=0)
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    ctx = DocBuildContext(envconfig=env)
    ctx.verbose = 1

    result = CliRunner().invoke(_make_dummy_command(), [], obj=ctx)

    assert result.exit_code == 0
    assert "command-executed" in result.output
    mock_validate.assert_awaited_once_with(
        env.paths.main_portal_config,
        env.paths.portal_rncschema,
        verbose=1,
        catalog=catalog,
    )


def test_requires_valid_portal_missing_envconfig() -> None:
    """Missing environment configuration raises a ClickException before running."""
    ctx = DocBuildContext(envconfig=None)
    result = CliRunner().invoke(_make_dummy_command(), [], obj=ctx)

    assert result.exit_code != 0
    assert "Environment configuration is missing." in result.output


def test_requires_valid_portal_exits_on_validation_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Non-zero return code from validate_portal_config aborts before command execution."""
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    mock_validate = AsyncMock(return_value=10)
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    result = CliRunner().invoke(_make_dummy_command(), [], obj=DocBuildContext(envconfig=env))

    assert result.exit_code == 10
    assert "command-executed" not in result.output


def test_requires_valid_portal_handles_os_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """OSError during validation is converted into a ClickException."""
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    mock_validate = AsyncMock(side_effect=OSError("Permission denied"))
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    result = CliRunner().invoke(_make_dummy_command(), [], obj=DocBuildContext(envconfig=env))

    assert result.exit_code != 0
    assert "Cannot validate Portal Config: Permission denied" in result.output
    assert "command-executed" not in result.output


def test_requires_valid_portal_handles_portal_config_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """PortalConfigError is surfaced cleanly as a ClickException."""
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    mock_validate = AsyncMock(side_effect=PortalConfigError("Unresolved XInclude"))
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    result = CliRunner().invoke(_make_dummy_command(), [], obj=DocBuildContext(envconfig=env))

    assert result.exit_code != 0
    assert "Unresolved XInclude" in result.output
    assert "command-executed" not in result.output


@pytest.mark.parametrize(
    "exc",
    [
        ValueError("Recursive xi:include detected: /tmp/portal.xml"),
        etree.XIncludeError("could not load /tmp/missing.xml"),
    ],
    ids=["xinclude-value-error", "lxml-xinclude-error"],
)
def test_requires_valid_portal_handles_xinclude_errors(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, exc: Exception
) -> None:
    """XInclude resolution failures are normalized to PortalConfigError / ClickException."""
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    mock_validate = AsyncMock(side_effect=exc)
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    result = CliRunner().invoke(_make_dummy_command(), [], obj=DocBuildContext(envconfig=env))

    assert result.exit_code == 1
    assert f"Error: {exc}" in result.output
    assert "command-executed" not in result.output

    standalone_result = CliRunner().invoke(
        _make_dummy_command(),
        [],
        obj=DocBuildContext(envconfig=env),
        standalone_mode=False,
    )
    assert isinstance(standalone_result.exception, click.ClickException)
    assert isinstance(standalone_result.exception.__cause__, PortalConfigError)


def test_requires_valid_portal_handles_xml_syntax_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """XMLSyntaxError is formatted with Rich and exits with code 1."""
    portal_xml = tmp_path / "portal.xml"
    portal_xml.write_text("<portal><broken></portal>", encoding="utf-8")

    env = MagicMock()
    env.paths.main_portal_config = portal_xml
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    err = etree.XMLSyntaxError("Opening and ending tag mismatch", 1, 1, 16)
    mock_validate = AsyncMock(side_effect=err)
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)

    result = CliRunner().invoke(_make_dummy_command(), [], obj=DocBuildContext(envconfig=env))

    assert result.exit_code == 1
    assert "XML syntax error in config file" in result.output
    assert "command-executed" not in result.output


@pytest.mark.parametrize(
    ("command", "args"),
    [
        (build_run, ["//en-us"]),
        (build_zip, ["//en-us"]),
        (metadata_run, ["//en-us"]),
        (repo_clone, ["--all"]),
        (check_files, ["--all"]),
        (publish_run, ["//en-us"]),
        (portal_list, []),
    ],
)
def test_portal_commands_validate_before_execution(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    command: click.Command,
    args: list[str],
) -> None:
    """All portal-dependent subcommands stop early when portal validation fails."""
    env = MagicMock()
    env.paths.main_portal_config = tmp_path / "portal.xml"
    env.paths.portal_rncschema = tmp_path / "portal.rnc"

    mock_validate = AsyncMock(return_value=10)
    monkeypatch.setattr(decorators_mod, "validate_portal_config", mock_validate)
    monkeypatch.setattr("shutil.which", lambda tool: f"/usr/bin/{tool}")

    result = CliRunner().invoke(command, args, obj=DocBuildContext(envconfig=env))

    assert result.exit_code == 10
    mock_validate.assert_awaited_once()
