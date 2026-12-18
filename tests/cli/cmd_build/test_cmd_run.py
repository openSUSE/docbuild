"""Tests for docbuild build run subcommand."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner
import pytest

from docbuild.cli.cmd_build import build, cmd_run
from docbuild.cli.cmd_build.cmd_run import run
from docbuild.cli.cmd_cli import docbuild as cli
from docbuild.cli.context import DocBuildContext
from docbuild.models.config.env import EnvConfig
from docbuild.models.doctype import Doctype
from docbuild.utils import sysdeps


def test_build_group_registers_run_command():
    """Verify 'run' is registered under the 'build' click group."""
    assert "run" in build.commands
    assert build.commands["run"] is run


def test_build_run_help():
    """Verify 'docbuild build run --help' displays descriptions and options."""
    runner = CliRunner()
    result = runner.invoke(build, ["run", "--help"])

    assert result.exit_code == 0
    assert "Build a documentation deliverables from source" in result.output
    assert "--skip-repo-update" in result.output
    assert "--skip-metadata" in result.output
    assert "--strict" in result.output
    assert "-l, --skip-llms" in result.output


def test_build_group_help_shows_run_subcommand():
    """Verify 'docbuild build --help' lists 'run' as an available subcommand."""
    runner = CliRunner()
    result = runner.invoke(build, ["--help"])

    assert result.exit_code == 0
    assert "run" in result.output


@pytest.mark.parametrize(
    "build_result,options,expected",
    [
        (0, [], True),
        (1, [], False),
        (0, ["--no-sitemap"], False),
    ],
)
def test_run_sitemap_after_success(build_result, options, expected):
    """Only successful builds with sitemap enabled use the progress wrapper."""
    env = EnvConfig.from_dict({})
    context = DocBuildContext(envconfig=env, verbose=2)
    with (
        patch.object(sysdeps, "check_dependencies", return_value=[]),
        patch.object(cmd_run, "build_process", new_callable=AsyncMock) as process,
        patch.object(
            cmd_run, "generate_sitemap_with_progress", new_callable=AsyncMock
        ) as generate,
    ):
        process.return_value = build_result
        result = CliRunner().invoke(run, ["--skip-metadata", *options], obj=context)

    assert result.exit_code == build_result, result.output
    if expected:
        generate.assert_awaited_once_with(
            Path(env.paths.target.target_base_dir),
            str(env.general.canonical_url_domain),
            verbose=2,
        )
    else:
        generate.assert_not_awaited()


def test_run_forwards_llms_result_dir_dyn():
    """Verify 'docbuild build run' forwards paths.llms_result_dir_dyn to build_process."""
    template = "{{lang}}/{{product}}/{{docset}}/{{deliverable}}"
    env = EnvConfig.from_dict({"paths": {"llms_result_dir_dyn": template}})
    context = DocBuildContext(envconfig=env)

    with (
        patch.object(sysdeps, "check_dependencies", return_value=[]),
        patch.object(cmd_run, "build_process", new_callable=AsyncMock) as process,
        patch.object(
            cmd_run, "generate_sitemap_with_progress", new_callable=AsyncMock
        ),
    ):
        process.return_value = 0
        result = CliRunner().invoke(run, ["--skip-metadata"], obj=context)

    assert result.exit_code == 0, result.output
    assert process.call_args.kwargs["llms_result_dir_dyn"] == template


@pytest.mark.parametrize(
    ("build_config", "options", "expected"),
    [
        pytest.param({}, [], True, id="default"),
        pytest.param(
            {"build_llmstxt": True},
            [],
            True,
            id="enabled-without-flag",
        ),
        pytest.param(
            {"build_llmstxt": False},
            [],
            False,
            id="disabled-without-flag",
        ),
        pytest.param(
            {"build_llmstxt": True},
            ["--skip-llms"],
            False,
            id="enabled-long-option",
        ),
        pytest.param(
            {"build_llmstxt": False},
            ["--skip-llms"],
            False,
            id="disabled-long-option",
        ),
        pytest.param(
            {"build_llmstxt": True},
            ["-l"],
            False,
            id="enabled-short-option",
        ),
        pytest.param(
            {"build_llmstxt": False},
            ["-l"],
            False,
            id="disabled-short-option",
        ),
    ],
)
def test_run_skip_llms(tmp_path, build_config, options, expected):
    """Respect LLMS configuration unless generation is explicitly skipped."""
    env = EnvConfig.from_dict({"build": build_config})
    context = DocBuildContext(envconfig=env)
    original_setting = env.build.build_llmstxt

    with (
        patch.object(cmd_run, "get_next_run_id", return_value=(1, tmp_path)),
        patch.object(cmd_run, "metadata_process", new_callable=AsyncMock) as metadata,
        patch.object(cmd_run, "build_process", new_callable=AsyncMock) as process,
        patch.object(
            cmd_run, "generate_sitemap_with_progress", new_callable=AsyncMock
        ) as generate,
        patch.object(cmd_run.log, "info") as log_info,
    ):
        metadata.return_value = 0
        process.return_value = 0
        result = CliRunner().invoke(run, options, obj=context)

    assert result.exit_code == 0, result.output
    metadata.assert_awaited_once()
    process.assert_awaited_once()
    generate.assert_awaited_once()

    assert process.await_args.kwargs["build_llmstxt"] is expected
    assert env.build.build_llmstxt is original_setting

    if options:
        log_info.assert_called_once_with("Skipped LLMS generation")
    else:
        log_info.assert_not_called()


def test_run_invalid_llms_result_dir_dyn_fails_early():
    """Verify 'docbuild build run' rejects unknown placeholders before building."""
    with patch.object(cmd_run, "build_process", new_callable=AsyncMock) as process:
        result = CliRunner().invoke(
            cli,
            [
                "-C",
                "paths.llms_result_dir_dyn={{lang}}/{{bogus}}",
                "build",
                "run",
            ],
        )

    assert result.exit_code != 0
    assert "bogus" in result.output
    process.assert_not_awaited()


def test_run_unmatched_doctype_aborts_early():
    """Abort before metadata and build when a doctype matches nothing."""
    env = EnvConfig.from_dict({})
    context = DocBuildContext(envconfig=env)
    unmatched = [Doctype.from_str("sles/16.0/en-us")]
    with (
        patch.object(sysdeps, "check_dependencies", return_value=[]),
        patch.object(
            cmd_run, "find_unmatched_doctypes", new_callable=AsyncMock
        ) as find_unmatched,
        patch.object(cmd_run, "report_unmatched_doctypes") as report,
        patch.object(cmd_run, "metadata_process", new_callable=AsyncMock) as metadata,
        patch.object(cmd_run, "build_process", new_callable=AsyncMock) as process,
        patch.object(
            cmd_run, "generate_sitemap_with_progress", new_callable=AsyncMock
        ) as generate,
    ):
        find_unmatched.return_value = unmatched
        result = CliRunner().invoke(run, ["sles/16.0/en-us"], obj=context)

    assert result.exit_code == 1, result.output
    report.assert_called_once_with(unmatched)
    metadata.assert_not_awaited()
    process.assert_not_awaited()
    generate.assert_not_awaited()


def test_run_names_pipeline_task() -> None:
    """Verify 'docbuild build run' runs both build and sitemap stages in 'build:run'."""
    env = EnvConfig.from_dict({})
    context = DocBuildContext(envconfig=env)
    observed_names: list[str] = []

    async def fake_build(**kwargs: object) -> int:
        task = asyncio.current_task()
        if task is not None:
            observed_names.append(task.get_name())
        return 0

    async def fake_sitemap(
        target_dir: Path, base_url: str, *, verbose: int = 0
    ) -> Path:
        task = asyncio.current_task()
        if task is not None:
            observed_names.append(task.get_name())
        return target_dir / "sitemap.xml"

    with (
        patch.object(sysdeps, "check_dependencies", return_value=[]),
        patch.object(cmd_run, "find_unmatched_doctypes", AsyncMock(return_value=[])),
        patch.object(cmd_run, "build_process", side_effect=fake_build),
        patch.object(
            cmd_run, "generate_sitemap_with_progress", side_effect=fake_sitemap
        ),
    ):
        result = CliRunner().invoke(run, ["--skip-metadata"], obj=context)

    assert result.exit_code == 0, result.output
    assert observed_names == ["build:run", "build:run"]
