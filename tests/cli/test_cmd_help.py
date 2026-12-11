"""Test topic help through the Docbuild CLI."""

import pytest

from docbuild.cli.cmd_cli import docbuild as cli


@pytest.mark.parametrize(
    ("topic", "title", "detail", "doc_path"),
    [
        (
            "envconfig",
            "Environment configuration",
            "env.production.toml",
            "user/concepts/config-files.html",
        ),
        (
            "appconfig",
            "Application configuration",
            "--app-config",
            "user/concepts/config-files.html",
        ),
        (
            "portalxml",
            "Portal configuration",
            "<docset>",
            "user/portal-config/index.html",
        ),
        (
            "doctypes",
            "Doctype syntax",
            "sles/15-SP6/en-us",
            "user/concepts/doctypes.html",
        ),
        (
            "logs",
            "Logging",
            "paths.tmp.log_dir",
            "user/config/view.html#config-viewing-flat",
        ),
    ],
)
def test_help_topic(runner, topic, title, detail, doc_path):
    result = runner.invoke(cli, ["help", topic], env={"COLUMNS": "120"})

    assert result.exit_code == 0, result.output
    assert f"Topic: {title}" in result.output
    assert detail in result.output
    assert "See also" in result.output
    assert f"https://opensuse.github.io/docbuild/latest/{doc_path}" in result.output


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
