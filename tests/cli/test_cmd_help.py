"""Test topic help through the Docbuild CLI."""

import pytest
from rich.console import Console
from syrupy.assertion import SnapshotAssertion

from docbuild.cli import cmd_help
from docbuild.cli.cmd_cli import docbuild as cli
from docbuild.cli.theme import DOCBUILD_THEME


@pytest.mark.parametrize(
    "topic", ["envconfig", "appconfig", "portalxml", "doctypes", "logs"]
)
def test_help_topic(runner, topic, monkeypatch, snapshot: SnapshotAssertion) -> None:
    console = Console(theme=DOCBUILD_THEME, width=120, color_system=None)
    monkeypatch.setattr(cmd_help, "console", console)
    result = runner.invoke(cli, ["help", topic])

    assert result.exit_code == 0, result.output
    assert result.output == snapshot


@pytest.mark.parametrize(
    ("alias", "topic"),
    [("env", "envconfig"), ("app", "appconfig"), ("xml", "portalxml")],
)
def test_help_topic_alias(runner, alias, topic):
    canonical = runner.invoke(cli, ["help", topic])
    aliased = runner.invoke(cli, ["help", alias])

    assert canonical.exit_code == aliased.exit_code == 0
    assert canonical.output == aliased.output


def test_help_lists_topics(runner):
    result = runner.invoke(cli, ["help"])

    assert result.exit_code == 0, result.output
    for topic in (
        "envconfig (env)",
        "appconfig (app)",
        "portalxml (xml)",
        "doctypes",
        "logs",
    ):
        assert topic in result.output


def test_help_unknown_topic(runner):
    result = runner.invoke(cli, ["help", "unknown"])

    assert result.exit_code == 2
    assert "No such command 'unknown'" in result.output


def test_help_works_with_invalid_configuration(runner, tmp_path):
    config = tmp_path / "env.production.toml"
    config.write_text("[paths\n", encoding="utf-8")

    result = runner.invoke(cli, ["--env-config", str(config), "help", "envconfig"])

    assert result.exit_code == 0, result.output
    assert "Topic: Environment configuration" in result.output
