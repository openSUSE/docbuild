"""Tests for the retroactive LLMs generation CLI command."""

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

from click.testing import CliRunner
import pytest
import yaml

from docbuild.cli.cmd_cli import docbuild as cli


def test_llms_disabled() -> None:
    """Test the llms command exits safely when disabled in config."""
    runner = CliRunner()
    # Add --all so it doesn't fail the early bounds check
    result = runner.invoke(cli, ["-C", "build.build_llmstxt=false", "build", "llms", "--all"])

    assert result.exit_code == 0
    assert "LLMs generation is disabled" in result.output


def test_llms_missing_target_dir(tmp_path: Path) -> None:
    """Test the llms command fails if target directory does not exist."""
    runner = CliRunner()
    fake_dir = tmp_path / "does_not_exist"

    result = runner.invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={fake_dir}",
            "build",
            "llms",
            "--all",  # <-- Added
        ],
    )

    assert result.exit_code == 1
    assert "is not a directory" in result.output


@patch("docbuild.cli.cmd_build.cmd_llms.generate_llmstxt", new_callable=AsyncMock)
def test_llms_success_mocked(mock_generate, tmp_path: Path) -> None:
    """Test the llms command runs successfully with a valid directory."""
    runner = CliRunner()
    valid_dir = tmp_path / "valid_builds"
    valid_dir.mkdir()

    result = runner.invoke(
        cli,
        ["-C", "build.build_llmstxt=true", "-C", f"paths.target.target_base_dir={valid_dir}", "build", "llms", "--all"],
    )

    assert result.exit_code == 0
    assert "Retroactive LLMs generation completed" in result.output


def test_llms_end_to_end_execution(tmp_path: Path) -> None:
    """Test retroactive LLMs generation against real HTML files in target_base_dir."""
    runner = CliRunner()
    target_dir = tmp_path / "target_base"
    target_dir.mkdir()

    # Create dummy HTML file
    sample_html = """<!DOCTYPE html>
<html>
<head>
    <meta name="generator" content="DAPS 3.3.0">
    <title>Sample Guide</title>
</head>
<body>
    <nav class="navbar">Menu</nav>
    <main><h1>Introduction</h1><p>Core doc content.</p></main>
</body>
</html>"""
    html_file = target_dir / "unknown" / "unknown" / "unknown" / "html" / "index.html"
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(sample_html, encoding="utf-8")

    result = runner.invoke(
        cli,
        [
            "-C", "build.build_llmstxt=true",
            "-C", f"paths.target.target_base_dir={target_dir}",
            "-C", "paths.llmstxt_dir=docs",
            "build", "llms", "--all",  # <-- Added
        ],
    )

    assert result.exit_code == 0
    assert "Retroactive LLMs generation completed successfully" in result.output

    # Verify Markdown file was created (uses the strict "unknown" fallback route)
    md_file = target_dir / "docs" / "unknown" / "unknown" / "unknown" / "html" / "index.md"
    assert md_file.exists()
    assert "# Introduction" in md_file.read_text(encoding="utf-8")
    assert "Core doc content." in md_file.read_text(encoding="utf-8")

    # Verify link injection in HTML
    updated_html = html_file.read_text(encoding="utf-8")
    assert '<link rel="alternate" type="text/markdown"' in updated_html

    # Verify llms.txt index was written (inside llmstxt_dir)
    index_file = target_dir / "docs" / "llms.txt"
    assert index_file.exists()


def test_build_group_help_lists_llms() -> None:
    """Verify that 'docbuild build --help' lists the llms command."""
    runner = CliRunner()
    result = runner.invoke(cli, ["build", "--help"])
    assert result.exit_code == 0
    assert "llms" in result.output


def test_llms_with_llms_result_dir_dyn(tmp_path: Path) -> None:
    """Test retroactive LLMs generation respects paths.llms_result_dir_dyn."""
    runner = CliRunner()
    target_dir = tmp_path / "target_base"
    html_file = (
        target_dir / "en-us" / "sles" / "16.1" / "html" / "SLES-compose" / "index.html"
    )
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<head>
    <meta name="generator" content="DAPS 4.0">
    <title>SLES Compose</title>
</head>
<body>
    <main><h1>SLES Compose</h1><p>Content.</p></main>
</body>
</html>""",
        encoding="utf-8",
    )

    result = runner.invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={target_dir}",
            "-C",
            "paths.llmstxt_dir=docs",
            "-C",
            "paths.llms_result_dir_dyn={{lang}}/{{product}}/{{docset}}/{{deliverable}}",
            "build",
            "llms",
            "--all",
        ],
    )

    assert result.exit_code == 0, result.output

    md_file = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "SLES-compose" / "index.md"
    )
    assert md_file.exists()
    assert not (target_dir / "docs" / "en-us" / "sles" / "16.1" / "html").exists()

    expected_href = "/docs/en-us/sles/16.1/SLES-compose/index.md"
    assert (
        f'<link rel="alternate" type="text/markdown" href="{expected_href}">'
        in html_file.read_text(encoding="utf-8")
    )
    assert expected_href in (target_dir / "docs" / "llms.txt").read_text(
        encoding="utf-8"
    )


@patch("docbuild.cli.cmd_build.cmd_llms.generate_llmstxt", new_callable=AsyncMock)
def test_llms_invalid_llms_result_dir_dyn_fails_early(
    mock_generate, tmp_path: Path
) -> None:
    """Reject unknown placeholders in paths.llms_result_dir_dyn during config validation."""
    runner = CliRunner()
    target_dir = tmp_path / "target_base"
    target_dir.mkdir()

    result = runner.invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={target_dir}",
            "-C",
            "paths.llms_result_dir_dyn={{lang}}/{{bogus}}",
            "build",
            "llms",
            "--all",
        ],
    )

    assert result.exit_code != 0
    assert "bogus" in result.output
    mock_generate.assert_not_awaited()


def test_llms_with_doctype_and_custom_target_dir_dyn(tmp_path: Path) -> None:
    """Test 'docbuild build llms <doctype>' with custom target_dir_dyn and llms_result_dir_dyn."""
    runner = CliRunner()
    target_dir = tmp_path / "target_base"
    html_file = (
        target_dir / "sles" / "16.1" / "en-us" / "html" / "SLES-compose" / "index.html"
    )
    html_file.parent.mkdir(parents=True, exist_ok=True)
    html_file.write_text(
        """<!DOCTYPE html>
<html>
<head>
    <meta name="generator" content="DAPS 4.0">
    <title>SLES Compose</title>
</head>
<body>
    <main><h1>SLES Compose</h1><p>Content.</p></main>
</body>
</html>""",
        encoding="utf-8",
    )

    result = runner.invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={target_dir}",
            "-C",
            "paths.target.target_dir_dyn={{product}}/{{docset}}/{{lang}}",
            "-C",
            "paths.llmstxt_dir=docs",
            "-C",
            "paths.llms_result_dir_dyn={{lang}}/{{product}}/{{docset}}/{{deliverable}}",
            "build",
            "llms",
            "sles/16.1/en-us",
        ],
    )

    assert result.exit_code == 0, result.output

    md_file = (
        target_dir / "docs" / "en-us" / "sles" / "16.1" / "SLES-compose" / "index.md"
    )
    assert md_file.exists()
    expected_href = "/docs/en-us/sles/16.1/SLES-compose/index.md"
    assert (
        f'<link rel="alternate" type="text/markdown" href="{expected_href}">'
        in html_file.read_text(encoding="utf-8")
    )
    assert expected_href in (target_dir / "docs" / "llms.txt").read_text(
        encoding="utf-8"
    )


def write_llms_html(
    path: Path,
    title: str,
    heading: str,
) -> None:
    """Create an HTML document with JSON-LD metadata for LLM tests."""
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata = json.dumps(
        {
            "name": title,
            "description": "Sample documentation",
            "dateCreated": "2026-01-01",
            "dateModified": "2026-01-01",
            "datePublished": "2026-01-01",
        }
    )

    path.write_text(
        f"""<!DOCTYPE html>
<html>
<head>
    <meta name="generator" content="DAPS 4.0">
    <title>{title}</title>
    <script type="application/ld+json">{metadata}</script>
</head>
<body>
    <main>
        <h1>{heading}</h1>
        <p>Sample documentation content.</p>
    </main>
</body>
</html>""",
        encoding="utf-8",
    )


def generate_llms(target_dir: Path) -> None:
    """Run retroactive LLM generation and verify successful execution."""
    result = CliRunner().invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={target_dir}",
            "-C",
            "paths.llmstxt_dir=docs",
            "build",
            "llms",
            "--all",
        ],
    )
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize(
    ("source_title", "expected_title"),
    [
        ("| SUSE Linux", "Installation Guide"),
        ("| SUSE Linux Enterprise Server 16.1", "Installation Guide"),
        ("Installation Guide | SUSE Linux", "Installation Guide | SUSE Linux"),
        ("Installation Guide", "Installation Guide"),
    ],
)
def test_llms_malformed_json_ld_title(
    tmp_path: Path,
    source_title: str,
    expected_title: str,
) -> None:
    """Use fallback titles for malformed metadata and preserve valid titles."""
    target_dir = tmp_path / "target_base"
    relative_dir = Path("en-us/sles/16.1/html/SLES-compose")

    write_llms_html(
        target_dir / relative_dir / "chapter.html",
        source_title,
        "Installation Guide",
    )
    generate_llms(target_dir)

    md_file = target_dir / "docs" / relative_dir / "chapter.md"
    assert md_file.exists()

    content = md_file.read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(content.split("---", 2)[1])

    assert frontmatter["title"] == expected_title
    assert frontmatter["description"] == "Sample documentation"
    assert frontmatter["dateCreated"] == "2026-01-01"
    assert frontmatter["dateModified"] == "2026-01-01"
    assert frontmatter["datePublished"] == "2026-01-01"

    index_content = (target_dir / "docs/llms.txt").read_text(encoding="utf-8")
    assert f"[{expected_title}](" in index_content

    if source_title != expected_title:
        assert f"[{source_title}](" not in index_content


def test_llms_default_file_exclusions(tmp_path: Path) -> None:
    """Exclude revision history and license pages from LLM generation."""
    target_dir = tmp_path / "target_base"
    relative_dir = Path("en-us/sles/16.1/html/SLES-compose")
    html_dir = target_dir / relative_dir

    included_pages = {
        "index.html": "Installation Guide",
        "chapter.html": "Configuration Guide",
    }
    excluded_pages = {
        "rh-installation.html": "Revision History: Installation",
        "rh-configuration.html": "Revision History: Configuration",
        "doc-gfdl-license.html": "GNU Free Documentation License",
    }

    for filename, title in (included_pages | excluded_pages).items():
        write_llms_html(html_dir / filename, title, title)

    generate_llms(target_dir)

    md_dir = target_dir / "docs" / relative_dir
    index_content = (target_dir / "docs/llms.txt").read_text(encoding="utf-8")

    for filename, title in included_pages.items():
        md_name = Path(filename).with_suffix(".md").name
        assert (md_dir / md_name).exists()
        assert f"[{title}](" in index_content

    for filename in excluded_pages:
        md_name = Path(filename).with_suffix(".md").name
        assert not (md_dir / md_name).exists()
        assert md_name not in index_content


def test_llms_preserves_html_symlinks(tmp_path: Path) -> None:
    """Test that symlinks in HTML output are preserved as symlinks in Markdown output."""
    runner = CliRunner()
    target_dir = tmp_path / "target_base"
    html_dir = target_dir / "en-us" / "sles" / "15-SP7" / "html" / "SLES-amd-sev"
    html_dir.mkdir(parents=True, exist_ok=True)

    article_file = html_dir / "article-amd-sev.html"
    article_file.write_text(
        """<!DOCTYPE html>
<html>
<head><title>AMD SEV Article</title></head>
<body><main><h1>AMD SEV Article</h1><p>Content.</p></main></body>
</html>""",
        encoding="utf-8",
    )

    symlink_file = html_dir / "index.html"
    try:
        symlink_file.symlink_to("article-amd-sev.html")
    except OSError:
        pytest.skip("Creating symlinks is not supported/permitted on this platform")

    result = runner.invoke(
        cli,
        [
            "-C",
            "build.build_llmstxt=true",
            "-C",
            f"paths.target.target_base_dir={target_dir}",
            "-C",
            "paths.llmstxt_dir=docs",
            "build",
            "llms",
            "--all",
        ],
    )

    assert result.exit_code == 0

    # 1. Target markdown file was generated
    md_file = (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "15-SP7"
        / "html"
        / "SLES-amd-sev"
        / "article-amd-sev.md"
    )
    assert md_file.exists()
    assert "# AMD SEV Article" in md_file.read_text(encoding="utf-8")

    # 2. Symlink was preserved in markdown directory pointing to the .md target
    dest_symlink = (
        target_dir
        / "docs"
        / "en-us"
        / "sles"
        / "15-SP7"
        / "html"
        / "SLES-amd-sev"
        / "index.html"
    )
    assert dest_symlink.is_symlink()
    assert os.readlink(dest_symlink) == "article-amd-sev.md"

    # 3. Target HTML file got alternate markdown link
    assert "/docs/en-us/sles/15-SP7/html/SLES-amd-sev/article-amd-sev.md" in (
        article_file.read_text(encoding="utf-8")
    )

    # 4. llms.txt has only canonical entry, no duplicate index entry
    llms_txt = (target_dir / "docs" / "llms.txt").read_text(encoding="utf-8")
    assert "/docs/en-us/sles/15-SP7/html/SLES-amd-sev/article-amd-sev.md" in llms_txt
    assert "index.md" not in llms_txt


def test_llms_doctype_processes_target_and_prebuilt(tmp_path: Path) -> None:
    """Generate Markdown from both sources without selecting other doctypes."""
    target = tmp_path / "target"
    prebuilt = tmp_path / "prebuilt"
    target_html = target / "en-us/cloudnative/rancher-ai/html/guide/index.html"
    prebuilt_html = (
        prebuilt / "en-us/cloudnative/rancher-ai/latest/en/introduction.html"
    )
    excluded = prebuilt_html.with_name("rh-ignore.html")
    other = prebuilt / "en-us/cloudnative/rancher-manager/latest/en/index.html"
    html = "<html><body><main><h1>Selected</h1></main></body></html>"
    for path in (target_html, prebuilt_html, excluded, other):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(html, encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={prebuilt}",
            "-C", "llms.exclude_extra=['rh-*.html']",
            "build", "llms", "-m", "cloudnative/rancher-ai/en-us",
        ],
    )

    assert result.exit_code == 0, result.output
    assert (target / "docs/en-us/cloudnative/rancher-ai/html/guide/index.md").exists()
    md_file = target / "docs/en-us/cloudnative/rancher-ai/latest/en/introduction.md"
    assert "# Selected" in md_file.read_text(encoding="utf-8")
    assert not md_file.with_name("rh-ignore.md").exists()
    assert not (target / "docs/en-us/cloudnative/rancher-manager").exists()
    assert prebuilt_html.read_text(encoding="utf-8") == html
    index = (target / "docs/llms.txt").read_text(encoding="utf-8")
    assert "/docs/en-us/cloudnative/rancher-ai/latest/en/introduction.md" in index
    assert "No matching directories found" not in result.output


@pytest.mark.parametrize("only_md", [False, True])
def test_llms_all_includes_prebuilt_with_dynamic_output(
    tmp_path: Path, only_md: bool
) -> None:
    """Prefer prebuilts when both sources resolve to the same Markdown path."""
    target = tmp_path / "target"
    duplicate = target / "en-us/cloudnative/rancher-ai/latest/en/index.html"
    duplicate.parent.mkdir(parents=True)
    duplicate.write_text(
        "<html><body><main><h1>Target copy</h1></main></body></html>",
        encoding="utf-8",
    )
    target_only = target / "en-us/sles/16.1/html/guide/index.html"
    target_only.parent.mkdir(parents=True)
    target_only.write_text(
        "<html><body><main><h1>Target only</h1></main></body></html>",
        encoding="utf-8",
    )
    prebuilt_html = (
        tmp_path / "prebuilt/en-us/cloudnative/rancher-ai/latest/en/index.html"
    )
    prebuilt_html.parent.mkdir(parents=True)
    prebuilt_html.write_text(
        '<html><body><main><h1>Prebuilt</h1><a href="other.html">Other</a>'
        "</main></body></html>",
        encoding="utf-8",
    )
    prebuilt_html.with_name("other.html").write_text(
        "<html><body><main><h1>Other</h1></main></body></html>",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={tmp_path / 'prebuilt'}",
            "-C", "paths.llms_result_dir_dyn={{lang}}/{{product}}/{{docset}}",
            "build", "llms", *(["-m"] if only_md else []), "--all",
        ],
    )

    assert result.exit_code == 0, result.output
    md_file = target / "docs/en-us/cloudnative/rancher-ai/latest/en/index.md"
    markdown = md_file.read_text(encoding="utf-8")
    assert "# Prebuilt" in markdown
    assert "# Target copy" not in markdown
    assert "other.md" in markdown
    alternate_link = (
        '<link rel="alternate" type="text/markdown" '
        'href="/docs/en-us/cloudnative/rancher-ai/latest/en/index.md">'
    )
    assert (alternate_link in duplicate.read_text(encoding="utf-8")) is not only_md
    assert (target / "docs/en-us/sles/16.1/guide/index.md").exists()
    index = (target / "docs/llms.txt").read_text(encoding="utf-8")
    assert index.count("/docs/en-us/cloudnative/rancher-ai/latest/en/index.md") == 1


def test_llms_all_resolves_fragments_across_prebuilt_and_target(
    tmp_path: Path,
) -> None:
    """Resolve target references using the colliding prebuilt page's fragments."""
    target = tmp_path / "target"
    target_collision = target / "en-us/cloudnative/rancher-ai/latest/en/index.html"
    target_collision.parent.mkdir(parents=True)
    target_collision.write_text(
        "<html><body><main><h1>Target copy</h1></main></body></html>",
        encoding="utf-8",
    )
    target_only = target / "en-us/sles/16.1/html/guide/index.html"
    target_only.parent.mkdir(parents=True)
    target_only.write_text(
        """<html><body><main><h1>Target guide</h1>
        <p><a href="../../../../cloudnative/rancher-ai/latest/en/index.html#old-section">Section</a></p>
        <p><a href="../../../../cloudnative/rancher-ai/latest/en/index.html#explicit-anchor">Anchor</a></p>
        </main></body></html>""",
        encoding="utf-8",
    )
    prebuilt = tmp_path / "prebuilt/en-us/cloudnative/rancher-ai/latest/en/index.html"
    prebuilt.parent.mkdir(parents=True)
    prebuilt.write_text(
        """<html><body><main>
        <section id="old-section"><h2>Canonical Section</h2></section>
        <div id="explicit-anchor"><p>Anchor target.</p></div>
        </main></body></html>""",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={tmp_path / 'prebuilt'}",
            "-C", "paths.llms_result_dir_dyn={{lang}}/{{product}}/{{docset}}",
            "build", "llms", "--all",
        ],
    )

    assert result.exit_code == 0, result.output
    target_markdown = (target / "docs/en-us/sles/16.1/guide/index.md").read_text(
        encoding="utf-8"
    )
    assert (
        "[Section](../../../cloudnative/rancher-ai/latest/en/index.md"
        "#canonical-section)" in target_markdown
    )
    assert (
        "[Anchor](../../../cloudnative/rancher-ai/latest/en/index.md"
        "#explicit-anchor)" in target_markdown
    )
    prebuilt_markdown = (
        target / "docs/en-us/cloudnative/rancher-ai/latest/en/index.md"
    ).read_text(encoding="utf-8")
    assert '<a id="explicit-anchor"></a>' in prebuilt_markdown
    assert "# Target copy" not in prebuilt_markdown


def test_llms_prebuilt_only_doctype_with_wildcard(tmp_path: Path) -> None:
    """Match wildcard docsets and do not warn when only prebuilts exist."""
    target = tmp_path / "target"
    target.mkdir()
    html_file = tmp_path / "prebuilt/en-us/cloudnative/rancher-ai/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    html_file.write_text(
        "<html><head></head><body><main><h1>Prebuilt</h1></main></body></html>",
        encoding="utf-8",
    )

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={tmp_path / 'prebuilt'}",
            "build", "llms", "cloudnative/*/en-us",
        ],
    )

    assert result.exit_code == 0, result.output
    assert (target / "docs/en-us/cloudnative/rancher-ai/latest/en/index.md").exists()
    assert "No matching directories found" not in result.output
    assert '<link rel="alternate" type="text/markdown"' in html_file.read_text(
        encoding="utf-8"
    )


def test_llms_all_rejects_overlapping_source_directories(tmp_path: Path) -> None:
    """Avoid scanning the same source tree twice with different output paths."""
    target = tmp_path / "target"
    prebuilt = target / "prebuilt"
    prebuilt.mkdir(parents=True)

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={prebuilt}",
            "build", "llms", "-m", "--all",
        ],
    )

    assert result.exit_code == 1
    assert "must not overlap" in result.output


def test_llms_prebuilt_invalid_dynamic_path_fails(tmp_path: Path) -> None:
    """Report malformed prebuilt paths rather than generating ambiguous output."""
    target = tmp_path / "target"
    target.mkdir()
    prebuilt = tmp_path / "prebuilt"
    prebuilt.mkdir()
    (prebuilt / "index.html").write_text("<html></html>", encoding="utf-8")

    result = CliRunner().invoke(
        cli,
        [
            "-C", f"paths.target.target_base_dir={target}",
            "-C", f"paths.prebuilt_dir={prebuilt}",
            "-C", "paths.llms_result_dir_dyn={{lang}}/{{product}}/{{docset}}",
            "build", "llms", "-m", "--all",
        ],
    )

    assert result.exit_code == 1
    assert "must start with LANG/PRODUCT/DOCSET" in result.output
