"""Tests for the docbuild build index CLI command router."""

import json
from types import SimpleNamespace

from click.testing import CliRunner
import pytest

from docbuild.cli.cmd_build.cmd_index import index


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
    assert "-L" in result.output and "--live" in result.output


@pytest.mark.parametrize("live", [False, True])
@pytest.mark.parametrize(
    "failure, diagnostic",
    [
        ("directory", "Jinja directory not found"),
        ("template", "Template 'index.html.jinja' not found"),
        ("json", "Failed to read JSON"),
        ("schema", "Validation error"),
        ("render", "Failed to render template"),
    ],
)
def test_index_failure(live, failure, diagnostic, tmp_path):
    jinja = tmp_path / "jinja"
    cache = tmp_path / "json"
    cache.mkdir()
    if failure != "directory":
        jinja.mkdir()
    if failure not in {"directory", "template"}:
        (jinja / "index.html.jinja").write_text("{{ missing() }}")
        manifest = {
            "id": "sles-16",
            "title": "Guide",
            "productname": "SLES",
            "acronym": "sles",
            "version": "16",
            "dateModified": "2026-01-01T00:00:00Z",
        }
        content = {"json": "{", "schema": "{}", "render": json.dumps(manifest)}
        (cache / "guide.json").write_text(content[failure])

    paths = SimpleNamespace(
        jinja_dir=jinja,
        json_cache_dir=cache,
        target=SimpleNamespace(
            target_base_dir=tmp_path / "target", target_dir_dyn="{{lang}}"
        ),
    )
    result = CliRunner().invoke(
        index,
        [*(["-L"] if live else []), "sles/16/en-us"],
        obj=SimpleNamespace(envconfig=SimpleNamespace(paths=paths)),
    )
    assert result.exit_code == 1, result.exception
    assert diagnostic in result.stderr
    if live:
        assert "(failed)" in result.stdout
        count = 0 if failure in {"directory", "template"} else 1
        assert f"{count}/{count}" in result.stdout
        assert f"✘ {count:>3}" in result.stdout
    else:
        assert "Generate index pages" not in result.stdout


def test_live_diagnostic_clears_progress_row(tmp_path, monkeypatch):
    import os
    import re

    from rich.console import Console

    from docbuild.cli.cmd_build import cmd_index
    from docbuild.cli.theme import DOCBUILD_THEME
    from docbuild.tasks.build import index as index_task

    master, slave = os.openpty()
    with os.fdopen(master, "rb", buffering=0) as reader, os.fdopen(slave, "w") as tty:
        monkeypatch.setenv("TERM", "xterm")
        monkeypatch.setattr(
            cmd_index, "console", Console(file=tty, theme=DOCBUILD_THEME, width=160)
        )
        monkeypatch.setattr(
            index_task, "console_err", Console(file=tty, theme=DOCBUILD_THEME)
        )
        paths = SimpleNamespace(
            jinja_dir=tmp_path / "missing",
            json_cache_dir=tmp_path,
            target=SimpleNamespace(target_base_dir=tmp_path, target_dir_dyn="{{lang}}"),
        )
        result = CliRunner().invoke(
            index,
            ["-L", "sles/16/en-us"],
            obj=SimpleNamespace(envconfig=SimpleNamespace(paths=paths)),
        )
        assert result.exit_code == 1
        os.set_blocking(master, False)
        display = re.sub(rb"\x1b\[[\d;]*m", b"", reader.read() or b"")
        assert b"\x1b[2KJinja directory not found" in display
        assert b"\x1b[?25h" in display
