"""Tests for the Pydantic error formatting utility."""

import tomllib
from typing import Any

from pydantic import BaseModel, Field, IPvAnyAddress, ValidationError, create_model
import pytest
from rich.console import Console

from docbuild.constants import DEFAULT_ERROR_LIMIT
from docbuild.utils.errors import format_pydantic_error


class SubModel(BaseModel):
    """A sub-model for testing nested validation."""

    name: str = Field(title="Sub Name", description="A sub description")


class MockModel(BaseModel):
    """A mock model for testing top-level validation."""

    age: int = Field(title="User Age")
    sub: SubModel


def test_format_pydantic_error_smoke(capsys):
    """Smoke test to ensure the formatter runs without crashing with injected console."""
    invalid_data: dict[str, Any] = {"age": "not-an-int", "sub": {"name": 123}}
    # Create a specific console to test dependency injection
    test_console = Console(stderr=True, force_terminal=False)

    try:
        MockModel(**invalid_data)
    except ValidationError as e:
        format_pydantic_error(
            e, MockModel, "test.toml", verbose=1, console=test_console
        )

    captured = capsys.readouterr()

    assert "Validation error" in captured.err
    assert "User Age" in captured.err
    assert "A sub description" in captured.err


def test_format_pydantic_error_truncation(capsys):
    """Verify truncation message appears based on DEFAULT_ERROR_LIMIT."""

    # Define a dictionary of fields: { 'a': (int, ...), 'b': (int, ...), ... }
    # This creates exactly one more field than the allowed display limit.
    field_definitions: dict[str, Any] = {
        chr(97 + i): (int, ...)
        for i in range(DEFAULT_ERROR_LIMIT + 1)
    }

    # Use create_model with explicit __base__ to satisfy type checkers.
    # Renamed to dynamic_model (lowercase) to satisfy Ruff N806.
    dynamic_model = create_model(
        "DynamicModel",
        __base__=BaseModel,
        **field_definitions
    )

    # Create invalid input for all fields
    invalid_input = {k: "not-an-int" for k in field_definitions.keys()}

    try:
        dynamic_model(**invalid_input)
    except ValidationError as e:
        format_pydantic_error(e, dynamic_model, "test.toml", verbose=0)

    captured = capsys.readouterr()
    # Check that the footer correctly identifies the hidden error
    assert "... and 1 more errors" in captured.err


def test_format_pydantic_error_path_cleaning(capsys):
    """Verify that internal Pydantic tags like [..] are stripped from the path."""

    class UnionModel(BaseModel):
        # A union often causes Pydantic to add tags like 'function-plain[...]'
        host: IPvAnyAddress | str = Field(pattern=r"^[a-z]+$")

    # This will fail both IPvAnyAddress and the string regex
    invalid_data: dict[str, Any] = {"host": "123-invalid-host"}

    try:
        UnionModel(**invalid_data)
    except ValidationError as e:
        format_pydantic_error(e, UnionModel, "test.toml")

    captured = capsys.readouterr()

    # We want to see 'In 'host'', NOT 'In 'host.function-plain...''
    assert "In 'host':" in captured.err
    # Verify no bracketed pydantic internals leaked in the path part
    assert "[" not in captured.err.split("In '")[1].split("':")[0]


def test_format_pydantic_error_html_source_and_list_index(capsys):
    """Display an HTML source and list indices without changing defaults."""

    class ArticleModel(BaseModel):
        authors: list[SubModel]

    with pytest.raises(ValidationError) as error:
        ArticleModel.model_validate({"authors": [{"name": "Valid"}, {"name": 42}]})

    format_pydantic_error(
        error.value, ArticleModel, "article.html", source_type="HTML file",
        include_indices=True,
    )
    output = capsys.readouterr().err
    assert "in HTML file 'article.html'" in output
    assert "authors.1.name" in output

    format_pydantic_error(error.value, ArticleModel, "app.toml")
    output = capsys.readouterr().err
    assert "in config file 'app.toml'" in output
    assert "authors.name" in output


def test_format_toml_error_smoke(capsys):
    """Verify that the TOML syntax error formatter prints correctly."""
    from docbuild.utils.errors import format_toml_error

    # 1. Manually trigger a TOML syntax error
    bad_toml_content = "enable_mail = True"  # Invalid: Capital T
    try:
        tomllib.loads(bad_toml_content)
    except tomllib.TOMLDecodeError as e:
        # 2. Call our new formatter
        format_toml_error(e, "env.devel.toml")

    captured = capsys.readouterr()

    # 3. Assertions to verify the "Rich" output content
    assert "Syntax error in config file 'env.devel.toml'" in captured.err
    assert "Invalid value" in captured.err
    assert "Booleans must be lowercase" in captured.err


def test_format_xml_syntax_error_with_include_file(tmp_path, capsys):
    """Verify XML syntax errors display the offending file, line, and column."""
    from lxml import etree

    from docbuild.config.xml.xinclude import parse_xml_with_xinclude_base
    from docbuild.utils.errors import format_xml_syntax_error

    broken_include = tmp_path / "3.7.xml"
    broken_include.write_text(
        '<product xml:id="suse-edge">\n  <broken tag>\n</product>\n',
        encoding="utf-8",
    )
    root_portal = tmp_path / "portal.xml"
    root_portal.write_text(
        '<portal xmlns:xi="http://www.w3.org/2001/XInclude">\n'
        '  <xi:include href="3.7.xml"/>\n'
        "</portal>\n",
        encoding="utf-8",
    )

    try:
        parse_xml_with_xinclude_base(root_portal)
    except etree.XMLSyntaxError as err:
        format_xml_syntax_error(err, root_portal)

    captured = capsys.readouterr()
    assert "XML syntax error in config file" in captured.err
    assert str(broken_include.resolve()) in captured.err
    assert "line 2" in captured.err
    normalized_err = " ".join(captured.err.split())
    assert (
        "Verify that the XML file is valid. See "
        "https://opensuse.github.io/docbuild/latest/user/portal-config/index.html "
        "for details."
    ) in normalized_err
