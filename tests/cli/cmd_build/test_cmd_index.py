"""Tests for the docbuild build index CLI command router."""

import asyncio
from unittest.mock import patch

from click.testing import CliRunner

from docbuild.cli.cmd_build import cmd_index
from docbuild.cli.cmd_build.cmd_index import index
from docbuild.cli.context import DocBuildContext
from docbuild.models.config.env import EnvConfig


def test_build_index_requires_doctype() -> None:
    """Verify command fails when no DOCTYPE argument is supplied."""
    runner = CliRunner()
    result = runner.invoke(index, [])
    assert result.exit_code != 0
    assert "Missing argument" in result.output or "DOCTYPES" in result.output


def test_build_index_help() -> None:
    """Verify --help flag displays documentation and options."""
    runner = CliRunner()
    result = runner.invoke(index, ["--help"])
    assert result.exit_code == 0
    assert "--keep-index" in result.output


def test_build_index_names_task() -> None:
    """Verify 'docbuild build index' runs inside a task named 'build:index'."""
    env = EnvConfig.from_dict({})
    context = DocBuildContext(envconfig=env)
    observed_names: list[str] = []

    async def fake_process(**kwargs: object) -> int:
        task = asyncio.current_task()
        if task is not None:
            observed_names.append(task.get_name())
        return 0

    with patch.object(cmd_index, "process", side_effect=fake_process):
        result = CliRunner().invoke(index, ["sles/16.0/en-us"], obj=context)

    assert result.exit_code == 0, result.output
    assert observed_names == ["build:index"]
