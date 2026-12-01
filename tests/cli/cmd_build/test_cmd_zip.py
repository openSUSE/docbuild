"""Tests for the ``docbuild build zip`` command."""

from pathlib import Path
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner
import pytest

from docbuild.cli.cmd_cli import cli
from docbuild.models.doctype import Doctype
from docbuild.tasks.build.zip import ALL_SUPPORTED, ZipArchiveError


@pytest.fixture(autouse=True)
def mock_find_unmatched():
    """By default, all doctypes match some deliverables."""
    with patch(
        "docbuild.cli.cmd_build.cmd_zip.find_unmatched_doctypes",
        new_callable=AsyncMock,
        return_value=[],
    ) as mock:
        yield mock


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "Give at least one doctype or use --all."),
        (["--all", "sles/16.0"], "Use either DOCTYPES or --all, not both."),
    ],
)
def test_zip_needs_doctypes_or_all(args: list[str], message: str) -> None:
    """Doctypes and --all are mutually exclusive, but one is needed."""
    result = CliRunner().invoke(cli, ["build", "zip", *args])

    assert result.exit_code == 2
    assert message in result.output


def test_zip_success(tmp_path: Path) -> None:
    """The created archives are printed."""
    zip_path = tmp_path / "sles-16.0-en-us.zip"
    with patch(
        "docbuild.cli.cmd_build.cmd_zip.process",
        new_callable=AsyncMock,
        return_value=[zip_path],
    ) as mock_process:
        result = CliRunner().invoke(cli, ["build", "zip", "sles/16.0/en-us"])

    assert result.exit_code == 0, result.output
    assert f"Created {zip_path}" in result.output
    assert mock_process.call_args.kwargs["doctypes"] == [
        Doctype.from_str("sles/16.0/en-us")
    ]


def test_zip_all() -> None:
    """The --all option selects all supported docsets."""
    with patch(
        "docbuild.cli.cmd_build.cmd_zip.process",
        new_callable=AsyncMock,
        return_value=[],
    ) as mock_process:
        result = CliRunner().invoke(cli, ["build", "zip", "--all"])

    assert result.exit_code == 0, result.output
    assert mock_process.call_args.kwargs["doctypes"] == (
        Doctype.from_str(ALL_SUPPORTED),
    )


def test_zip_error() -> None:
    """An archive error is printed and the command fails."""
    with patch(
        "docbuild.cli.cmd_build.cmd_zip.process",
        new_callable=AsyncMock,
        side_effect=ZipArchiveError("Broken symlink a -> b"),
    ):
        result = CliRunner().invoke(cli, ["build", "zip", "sles/16.0"])

    assert result.exit_code == 1
    assert "ERROR: Broken symlink a -> b" in result.output


def test_zip_unmatched_doctype(mock_find_unmatched: AsyncMock) -> None:
    """A doctype without deliverables is reported before any archive is made."""
    unmatched = [Doctype.from_str("sles/16.0/en-us")]
    mock_find_unmatched.return_value = unmatched
    with (
        patch(
            "docbuild.cli.cmd_build.cmd_zip.report_unmatched_doctypes"
        ) as mock_report,
        patch(
            "docbuild.cli.cmd_build.cmd_zip.process", new_callable=AsyncMock
        ) as mock_process,
    ):
        result = CliRunner().invoke(cli, ["build", "zip", "sles/16.0/en-us"])

    assert result.exit_code == 1, result.output
    mock_report.assert_called_once_with(unmatched)
    mock_process.assert_not_awaited()
