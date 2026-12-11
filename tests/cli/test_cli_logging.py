"""Check file logging selection through the Docbuild CLI."""

from types import SimpleNamespace
from unittest.mock import Mock

from click.exceptions import Exit
import pytest

from docbuild.cli import cmd_cli
from docbuild.cli.context import DocBuildContext


@pytest.mark.parametrize(
    ("args", "file_logging"),
    [
        (["build", "index"], True),
        (["build", "llms"], True),
        (["build", "run"], True),
        (["build", "sitemap"], True),
        (["metadata", "run"], True),
        (["publish", "run"], True),
        (["build", "--", "run"], True),
        (["build", "dir"], False),
        (["metadata", "dir"], False),
        (["config", "list"], False),
        (["portal", "list"], False),
    ],
)
def test_cli_selects_file_logging(runner, monkeypatch, tmp_path, args, file_logging):
    app_logging = Mock()
    app_logging.model_dump.return_value = {"version": 1}
    context = DocBuildContext(
        appconfig=SimpleNamespace(logging=app_logging),
        envconfig=SimpleNamespace(
            paths=SimpleNamespace(tmp=SimpleNamespace(log_dir=tmp_path))
        ),
    )
    monkeypatch.setattr(cmd_cli, "load_app_config", Mock())
    monkeypatch.setattr(cmd_cli, "load_env_config", Mock())
    logging_setup = Mock(side_effect=Exit())
    monkeypatch.setattr(cmd_cli, "setup_logging", logging_setup)

    result = runner.invoke(cmd_cli.docbuild, ["-v", *args], obj=context)

    assert result.exit_code == 0, result.output
    logging_setup.assert_called_once_with(
        cliverbosity=1,
        log_dir=tmp_path if file_logging else None,
        user_config={"logging": {"version": 1}},
    )


def test_logging_fallback_is_console_only(monkeypatch):
    logging_setup = Mock()
    monkeypatch.setattr(cmd_cli, "setup_logging", logging_setup)

    cmd_cli.setup_logging_from_context(DocBuildContext(), 1, file_logging=True)

    assert logging_setup.call_args.kwargs["log_dir"] is None
