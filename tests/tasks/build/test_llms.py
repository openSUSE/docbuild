"""Tests for the LLMs integration module."""

import json
from pathlib import Path
import re
from types import SimpleNamespace

from justhtml import JustHTML
from justhtml.dom import Element, Text
from lxml import etree  # type: ignore
from pydantic import HttpUrl, ValidationError
import pytest
import yaml

from docbuild.models.deliverable import Deliverable
from docbuild.models.json_ld import (
    JsonLD,
    JsonLDAgent,
    JsonLDImage,
    JsonLDSoftwareApplication,
    JsonLDWork,
)
from docbuild.tasks.build.llms.cleaners import (
    AntoraHTMLCleaner,
    DocBookHTMLCleaner,
    HTMLCleaner,
)
from docbuild.tasks.build.llms.core import (
    clean_and_convert,
    collect_link_fragments,
    detect_generator,
    get_cleaner,
    gfm_heading_slug,
    inject_llms_links,
    is_main_html_doc,
)
from docbuild.tasks.build.llms.dom import (
    get_attrs,
    get_classes,
    replace_node,
)
from docbuild.tasks.build.llms.generator import (
    extract_json_ld,
    generate_llmstxt,
    process_single_html_file,
    resolve_document_title,
)

DATA_DIR = Path(__file__).parent / "data"


@pytest.fixture
def strict_json_ld_data() -> dict[str, object]:
    """Return the minimum complete metadata for strict validation."""
    return {
        "name": "Article",
        "headline": "Article headline",
        "description": "Article summary",
        "inLanguage": "en",
        "dateModified": "2026-12-10",
    }


def test_json_ld_strict_accepts_required_fields(
    strict_json_ld_data: dict[str, object],
) -> None:
    """Accept only the five required fields without requiring other metadata."""
    metadata = JsonLD.validate_metadata(strict_json_ld_data, strict=True)

    assert metadata.model_dump(by_alias=True, exclude_none=True) == {
        "@context": "https://schema.org",
        **strict_json_ld_data,
    }


@pytest.mark.parametrize("field", ["inLanguage", "dateModified"])
@pytest.mark.parametrize("use_null", [False, True], ids=["missing", "null"])
def test_json_ld_strict_requires_fields(
    strict_json_ld_data: dict[str, object], field: str, use_null: bool,
) -> None:
    """Report each required field when it is absent or null."""
    if use_null:
        strict_json_ld_data[field] = None
    else:
        del strict_json_ld_data[field]

    with pytest.raises(ValidationError, match=field):
        JsonLD.validate_metadata(strict_json_ld_data, strict=True)


@pytest.mark.parametrize(
    "title_field", ["name", "headline"], ids=["name-only", "headline-only"]
)
def test_json_ld_strict_accepts_either_title_field(title_field: str) -> None:
    """Require one title field, while allowing either Schema.org title form."""
    data: dict[str, object] = {
        "name": "Article",
        "headline": "Article headline",
        "inLanguage": "en",
        "dateModified": "2026-12-10",
    }
    del data[title_field]

    JsonLD.validate_metadata(data, strict=True)


def test_json_ld_strict_allows_missing_description(
    strict_json_ld_data: dict[str, object],
) -> None:
    """Do not require a description in strict mode."""
    del strict_json_ld_data["description"]

    JsonLD.validate_metadata(strict_json_ld_data, strict=True)


def test_json_ld_strict_reports_all_missing_fields() -> None:
    """Identify all missing fields when strict input is empty."""
    with pytest.raises(ValidationError) as error:
        JsonLD.validate_metadata({}, strict=True)

    for field in ("inLanguage", "dateModified", "name or headline"):
        assert field in str(error.value)


@pytest.mark.parametrize(
    "extension",
    [
        {"customProperty": "extra"},
        {"author": {"name": "Team", "customProperty": "extra"}},
        {"publisher": {"logo": {"url": "https://example.com/logo", "urll": "typo"}}},
    ],
    ids=["top-level", "nested", "nested-image"],
)
def test_json_ld_profiles_handle_extensions(
    strict_json_ld_data: dict[str, object], extension: dict[str, object],
) -> None:
    """Allow extensions in relaxed mode and reject them in strict mode."""
    data = strict_json_ld_data | extension

    assert JsonLD.validate_metadata(data).model_dump(
        by_alias=True, exclude_none=True, mode="json"
    ).items() >= extension.items()
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        JsonLD.validate_metadata(data, strict=True)


def test_json_ld_relaxed_allows_partial_metadata() -> None:
    """The default profile permits missing core fields and extensions."""
    metadata = JsonLD.validate_metadata({"name": "Article", "customProperty": "extra"})

    assert metadata.name == "Article"
    assert metadata.model_extra == {"customProperty": "extra"}


def test_json_ld_strict_revalidates_existing_model(
    strict_json_ld_data: dict[str, object],
) -> None:
    """Strict validation checks nested extensions in existing model instances."""
    strict_json_ld_data["author"] = {"name": "Team", "customProperty": "extra"}
    existing = JsonLD.validate_metadata(strict_json_ld_data)

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        JsonLD.validate_metadata(existing, strict=True)

    assert isinstance(existing.author, JsonLDAgent)
    assert existing.author.model_extra == {"customProperty": "extra"}


def test_json_ld_strict_accepts_existing_valid_model(
    strict_json_ld_data: dict[str, object],
) -> None:
    """Strict validation accepts an existing model containing typed URLs."""
    strict_json_ld_data["author"] = {"url": "https://example.com/team"}
    existing = JsonLD.validate_metadata(strict_json_ld_data)

    metadata = JsonLD.validate_metadata(existing, strict=True)

    assert isinstance(metadata.author, JsonLDAgent)
    assert str(metadata.author.url) == "https://example.com/team"


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
def test_json_ld_profiles_validate_present_fields(
    strict_json_ld_data: dict[str, object], strict: bool,
) -> None:
    """Both profiles validate dates when a date is present."""
    strict_json_ld_data["dateModified"] = "20261210"

    with pytest.raises(ValidationError):
        JsonLD.validate_metadata(strict_json_ld_data, strict=strict)


def test_json_ld_url_fields_are_optional() -> None:
    """Allow URL fields to be absent or null."""
    assert JsonLDAgent().url is None
    assert JsonLDImage.model_validate({"url": None}).url is None
    metadata = JsonLD.model_validate({"image": None, "sameAs": None})
    assert metadata.image is None
    assert metadata.same_as is None


def test_json_ld_parses_and_serializes_url_fields() -> None:
    """Validate nested and list URLs as URL objects and serialize to JSON."""
    data = {
        "image": ["https://example.com/image.jpg", {"url": "https://example.com/logo"}],
        "sameAs": ["https://example.com/article", "https://example.org/article"],
        "author": {"url": "https://example.com/author"},
        "publisher": {"logo": {"url": "https://example.com/publisher.svg"}},
    }
    metadata = JsonLD.model_validate(data)

    assert isinstance(metadata.image, list)
    assert isinstance(metadata.image[0], HttpUrl)
    assert isinstance(metadata.image[1], JsonLDImage)
    assert isinstance(metadata.image[1].url, HttpUrl)
    assert isinstance(metadata.same_as, list)
    assert all(isinstance(url, HttpUrl) for url in metadata.same_as)
    assert isinstance(metadata.author, JsonLDAgent)
    assert isinstance(metadata.author.url, HttpUrl)
    assert metadata.model_dump(by_alias=True, exclude_none=True, mode="json") == {
        "@context": "https://schema.org",
        **data,
    }


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
def test_json_ld_profiles_accept_allowed_url_schemes(
    strict_json_ld_data: dict[str, object], strict: bool,
) -> None:
    """Accept HTTP and HTTPS URLs in both profiles and nested fields."""
    strict_json_ld_data.update({
        "image": ["https://example.com/image.jpg", "http://example.com/image.png"],
        "sameAs": ["https://example.com/article", "http://example.com/article"],
        "publisher": {"logo": {"url": "http://example.com/logo.svg"}},
    })

    metadata = JsonLD.validate_metadata(strict_json_ld_data, strict=strict)

    assert metadata.model_dump(
        by_alias=True, exclude_none=True, mode="json"
    ) == {"@context": "https://schema.org", **strict_json_ld_data}


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
def test_json_ld_profiles_reject_unsupported_url_schemes(
    strict_json_ld_data: dict[str, object], strict: bool,
) -> None:
    """Reject unsupported URL schemes in either validation profile."""
    strict_json_ld_data["publisher"] = {"logo": {"url": "file:///tmp/logo.svg"}}

    with pytest.raises(ValidationError, match="URL scheme should be"):
        JsonLD.validate_metadata(strict_json_ld_data, strict=strict)


@pytest.mark.parametrize(
    "value",
    [
        "", "not-a-url", "/relative/path", "https://",
        "file:///tmp/image.png", "file:relative.txt",
        "ftp://example.com/file", "httpsplus://example.com",
    ],
)
@pytest.mark.parametrize("field", ["entity", "image-object", "image", "sameAs", "sameAs-list"])
def test_json_ld_rejects_invalid_urls(field: str, value: str) -> None:
    """Reject empty, malformed and relative URLs in URL-bearing fields."""
    with pytest.raises(ValidationError):
        if field == "entity":
            JsonLDAgent.model_validate({"url": value})
        elif field == "image-object":
            JsonLDImage.model_validate({"url": value})
        else:
            key = "sameAs" if field == "sameAs-list" else field
            JsonLD.model_validate({key: [value] if field == "sameAs-list" else value})


def test_json_ld_rejects_overlong_http_url() -> None:
    """Enforce Pydantic's HTTP URL length limit."""
    with pytest.raises(ValidationError):
        JsonLDImage.model_validate({"url": "https://example.com/" + "a" * 2083})


def test_json_ld_field_descriptions_and_titles() -> None:
    """Expose titles and descriptions for all article metadata fields."""
    schema = JsonLD.model_json_schema()["properties"]
    titles = {
        "@context": "Context", "@type": "Type", "image": "Image", "name": "Name",
        "isPartOf": "Part Of", "inLanguage": "Language", "headline": "Headline",
        "description": "Description", "author": "Authors", "dateCreated": "Creation Date",
        "dateModified": "Modification Date", "datePublished": "Publication Date",
        "articleSection": "Article Sections", "about": "Topics", "mentions": "Mentions",
        "sameAs": "Same As", "publisher": "Publisher",
    }

    for field, title in titles.items():
        assert schema[field]["title"] == title
        assert schema[field]["description"]


@pytest.mark.parametrize("field", ["dateCreated", "dateModified", "datePublished"])
@pytest.mark.parametrize(
    "value",
    [
        None,
        "2024-02-29",
        "2026-12-10T07:44",
        "2026-12-10T07:44:23",
        "2026-12-10T07:44Z",
        "2026-12-10T07:44:23Z",
        "2026-12-10T07:44+02:00",
        "2026-12-10T07:44:23-05:30",
        "2026-12-10T23:59:59+23:59",
    ],
)
def test_json_ld_accepts_supported_dates(field: str, value: str | None) -> None:
    """Preserve supported optional date and datetime strings."""
    metadata = JsonLD.model_validate({field: value})

    assert metadata.model_dump(by_alias=True)[field] == value


def test_json_ld_dates_are_optional() -> None:
    """Allow all date fields to be omitted."""
    metadata = JsonLD()

    assert metadata.date_created is None
    assert metadata.date_modified is None
    assert metadata.date_published is None


@pytest.mark.parametrize(
    "dates",
    [
        {
            "dateCreated": "2026-05-07T00:00+02:00",
            "dateModified": "2026-08-07T00:00+02:00",
            "datePublished": "2026-12-10T09:22+02:00",
        },
        {"dateCreated": "2026-01-01", "datePublished": "2026-01-02"},
        {"dateModified": "2026-01-01", "datePublished": "2026-01-02"},
        {
            "dateCreated": "2026-01-01T23:59-12:00",
            "dateModified": "2026-01-01T00:00+14:00",
            "datePublished": "2026-01-01",
        },
    ],
    ids=["example", "without-modified", "without-created", "same-calendar-day"],
)
def test_json_ld_accepts_ordered_dates(dates: dict[str, str]) -> None:
    """Accept ordered or equal calendar dates without changing their values."""
    metadata = JsonLD.model_validate(dates)

    assert metadata.model_dump(by_alias=True, exclude_none=True) == {
        "@context": "https://schema.org",
        **dates,
    }


@pytest.mark.parametrize(
    ("dates", "message"),
    [
        (
            {"dateCreated": "2026-01-02", "dateModified": "2026-01-01"},
            "dateCreated must be on or before dateModified",
        ),
        (
            {"dateCreated": "2026-01-02", "datePublished": "2026-01-01"},
            "dateCreated must be on or before datePublished",
        ),
        (
            {"dateModified": "2026-01-02", "datePublished": "2026-01-01"},
            "dateModified must be on or before datePublished",
        ),
        (
            {
                "dateCreated": "2026-01-02T00:01+14:00",
                "dateModified": "2026-01-01T23:59-12:00",
            },
            "dateCreated must be on or before dateModified",
        ),
    ],
    ids=["created-modified", "created-published", "modified-published", "offsets"],
)
def test_json_ld_rejects_unordered_dates(
    dates: dict[str, str], message: str
) -> None:
    """Reject dates that violate the order using their stated calendar days."""
    with pytest.raises(ValidationError, match=message):
        JsonLD.model_validate(dates)


def test_extract_json_ld_warns_about_unordered_dates(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Report date ordering errors with the affected HTML path."""
    html_file = tmp_path / "article.html"
    payload = {
        "dateCreated": "2026-01-02",
        "dateModified": "2026-01-01",
    }
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        assert extract_json_ld(JustHTML(html, sanitize=False), html_file) is None

    assert str(html_file) in caplog.text
    assert "dateCreated must be on or before dateModified" in caplog.text


@pytest.mark.parametrize("field", ["dateCreated", "dateModified", "datePublished"])
@pytest.mark.parametrize(
    "value",
    [
        "20261210",
        "2026-12-10 07:44",
        "2026-12-10T07:44:23.123Z",
        "2026-12-10T07:44+0200",
        "2026-12-10T07:44+02:60",
        "2026-12-10T07:44+24:00",
        "2026-12-10Z",
        "2026-02-29",
        "2026-12-10T24:00",
        "2026-12-10T07:60",
        "2026-12-10T07:44:60",
    ],
)
def test_json_ld_rejects_unsupported_dates(field: str, value: str) -> None:
    """Reject unsupported shapes and impossible calendar or clock values."""
    with pytest.raises(ValidationError):
        JsonLD.model_validate({field: value})


def test_extract_json_ld_from_daps_article() -> None:
    """Extract typed nested metadata from the DAPS article fixture."""
    html_file = DATA_DIR / "daps_article.html"
    metadata = extract_json_ld(
        JustHTML(html_file.read_text(encoding="utf-8"), sanitize=False),
        html_file,
    )

    assert metadata is not None
    assert metadata.type == ["TechArticle"]
    assert metadata.name == "Identifying Operating Systems | SUSE Linux"
    assert isinstance(metadata.author, list)
    assert isinstance(metadata.author[0], JsonLDAgent)
    assert metadata.author[0].type == "Corporation"
    assert isinstance(metadata.is_part_of, JsonLDWork)
    assert metadata.is_part_of.name == "Products &amp; Solutions"
    assert isinstance(metadata.mentions, list)
    assert isinstance(metadata.mentions[0], JsonLDSoftwareApplication)
    assert metadata.mentions[0].operating_system == "Linux"
    assert metadata.publisher is not None
    assert isinstance(metadata.publisher.logo, JsonLDImage)
    assert metadata.publisher.logo.type == "ImageObject"
    assert metadata.date_published == "2026-09-17T07:21+02:00"


def test_extract_json_ld_from_antora_article() -> None:
    """Extract typed nested metadata from the Antora article fixture."""
    html_file = DATA_DIR / "antora_sample.html"
    metadata = extract_json_ld(
        JustHTML(html_file.read_text(encoding="utf-8"), sanitize=False),
        html_file,
    )

    assert metadata is not None
    assert metadata.type == "TechArticle"
    assert metadata.headline == "Authentication, Permissions and Global Settings"
    assert isinstance(metadata.author, JsonLDAgent)
    assert metadata.author.name == "SUSE Product & Solution Documentation Team"
    assert isinstance(metadata.mentions, list)
    assert isinstance(metadata.mentions[0], JsonLDSoftwareApplication)
    assert metadata.mentions[0].software_version == "v2.15"
    assert metadata.mentions[0].application_category == "Cloud Infrastructure"
    assert metadata.publisher is not None
    assert isinstance(metadata.publisher.logo, JsonLDImage)
    assert str(metadata.publisher.logo.url) == "https://www.suse.com/assets/img/suse-white-logo-green.svg"


def test_extract_json_ld_with_schema_context_and_image(tmp_path: Path) -> None:
    """Accept the Schema.org context and structured image objects."""
    payload = {
        "@context": "https://schema.org",
        "image": {"@type": "ImageObject", "url": "https://example.com/image.jpg"},
    }
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    metadata = extract_json_ld(JustHTML(html, sanitize=False), tmp_path / "article.html")

    assert metadata is not None
    assert metadata.context == "https://schema.org"
    assert isinstance(metadata.image, JsonLDImage)
    assert str(metadata.image.url) == "https://example.com/image.jpg"


def test_json_ld_context_defaults_to_schema_org() -> None:
    """Use the Schema.org context when none is supplied."""
    metadata = JsonLD.validate_metadata({"name": "Article"})

    assert metadata.context == "https://schema.org"
    assert metadata.model_dump(by_alias=True)["@context"] == "https://schema.org"
    assert "@context" not in metadata.model_dump(by_alias=True, exclude_unset=True)


@pytest.mark.parametrize("strict", [False, True], ids=["relaxed", "strict"])
@pytest.mark.parametrize(
    "context",
    [{"@vocab": "https://schema.org/"}, "https://example.com/context", None],
    ids=["inline", "other-url", "null"],
)
def test_json_ld_rejects_other_contexts(
    strict_json_ld_data: dict[str, object], strict: bool, context: object,
) -> None:
    """Reject explicit contexts other than the fixed Schema.org value."""
    strict_json_ld_data["@context"] = context

    with pytest.raises(ValidationError, match="@context"):
        JsonLD.validate_metadata(strict_json_ld_data, strict=strict)


def test_extract_json_ld_warns_about_inline_context(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """Warn on an inline context while retaining usable core metadata."""
    html_file = tmp_path / "article.html"
    payload = {"@context": {"@vocab": "https://schema.org/"}, "name": "Article"}
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        metadata = extract_json_ld(JustHTML(html, sanitize=False), html_file)

    assert metadata is not None
    assert metadata.name == "Article"
    assert metadata.context == "https://schema.org"
    assert str(html_file) in caplog.text
    assert "@context" in caplog.text


@pytest.mark.asyncio
async def test_json_ld_extensions_warn_and_do_not_expand_frontmatter(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep extensions while warning about their paths and limiting YAML fields."""
    html_file = tmp_path / "index.html"
    payload = {
        "name": "Article title",
        "description": "Article description",
        "dateCreated": "2026-01-02",
        "dateModified": "2026-02-03",
        "datePublished": "2026-03-04",
        "image": "https://example.com/image.jpg",
        "sameAs": ["https://example.com/article"],
        "author": {
            "@type": "Organization", "name": "Docs team",
            "url": "https://example.com/team",
        },
        "mentions": [{"@type": "SoftwareApplication", "name": "Product"}],
        "publisher": {
            "@type": "Organization",
            "name": "Publisher",
            "logo": {"@type": "ImageObject", "urll": "https://example.com/logo"},
        },
        "descripton": "Extension value",
    }
    html = (
        '<html><head><script type="application/ld+json">'
        f'{json.dumps(payload)}</script></head><body><h1>Article</h1></body></html>'
    )
    html_file.write_text(html, encoding="utf-8")

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        metadata = extract_json_ld(JustHTML(html, sanitize=False), html_file)
        await process_single_html_file(
            html_file, tmp_path, tmp_path / "docs", "docs", "guides", "Fallback",
            only_md=True,
        )

    assert metadata is not None
    dumped = metadata.model_dump(by_alias=True, exclude_none=True)
    assert dumped["descripton"] == "Extension value"
    assert dumped["publisher"]["logo"]["urll"] == "https://example.com/logo"
    markdown = (tmp_path / "docs/guides/index.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(markdown.split("---")[1])
    assert frontmatter == {
        "title": "Article title",
        "description": "Article description",
        "dateCreated": "2026-01-02",
        "dateModified": "2026-02-03",
        "datePublished": "2026-03-04",
    }
    warnings = [record.getMessage() for record in caplog.records]
    assert any(str(html_file) in message and "descripton" in message for message in warnings)
    assert any(
        str(html_file) in message
        and all(part in message for part in ("publisher", "logo", "urll"))
        for message in warnings
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    (
        "invalid_field",
        "invalid_value",
        "expected_title",
        "expected_description",
        "expected_dates",
    ),
    [
        (
            "author",
            {"@type": "Organization", "name": 42},
            "Article title",
            "Article description",
            ("dateCreated", "dateModified", "datePublished"),
        ),
        (
            "publisher",
            {"logo": {"url": 42}},
            "Article title",
            "Article description",
            ("dateCreated", "dateModified", "datePublished"),
        ),
        (
            "name",
            42,
            "Fallback title",
            "Article description",
            ("dateCreated", "dateModified", "datePublished"),
        ),
        (
            "dateModified",
            "not-a-date",
            "Article title",
            "Article description",
            ("dateCreated", "datePublished"),
        ),
    ],
    ids=["invalid-author", "invalid-logo", "invalid-title", "invalid-date"],
)
async def test_json_ld_invalid_fields_preserve_or_fallback_frontmatter(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    invalid_field: str,
    invalid_value: object,
    expected_title: str,
    expected_description: str,
    expected_dates: tuple[str, ...],
) -> None:
    """Keep independently valid frontmatter values when a field is invalid."""
    payload = {
        "name": "Article title",
        "description": "Article description",
        "dateCreated": "2026-01-02",
        "dateModified": "2026-02-03",
        "datePublished": "2026-03-04",
        invalid_field: invalid_value,
    }
    html_file = tmp_path / "index.html"
    html_file.write_text(
        '<html><head><script type="application/ld+json">'
        f'{json.dumps(payload)}</script></head><body><h1>Article</h1></body></html>',
        encoding="utf-8",
    )

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        await process_single_html_file(
            html_file, tmp_path, tmp_path / "docs", "docs", "guides",
            "Fallback title", only_md=True,
        )

    assert "See: https://opensuse.github.io/docbuild" not in capsys.readouterr().err
    assert any(
        str(html_file) in record.getMessage() and invalid_field in record.getMessage()
        for record in caplog.records
    )
    markdown = (tmp_path / "docs/guides/index.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(markdown.split("---")[1])
    assert frontmatter["title"] == expected_title
    assert frontmatter["description"] == expected_description
    dates = {key: value for key, value in frontmatter.items() if key.startswith("date")}
    assert dates == {field: payload[field] for field in expected_dates}


def test_json_ld_reports_likely_typos_with_invalid_values(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Report likely misspellings even when other properties are invalid."""
    html_file = tmp_path / "article.html"
    payload = {
        "name": 42,
        "descripton": "Typo",
        "publisher": {"logo": {"url": 42, "urll": "Typo"}},
    }
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        assert extract_json_ld(JustHTML(html, sanitize=False), html_file) is None

    assert "descripton" in caplog.text
    assert "publisher.logo.urll" in caplog.text
    assert "did you mean description" in caplog.text
    assert "did you mean url" in caplog.text


def test_json_ld_schema_extensions_do_not_trigger_typo_warnings(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Allow common Schema.org extensions without noisy relaxed-mode warnings."""
    payload = {
        "name": "Article",
        "keywords": ["docs"],
        "license": "https://example.com/license",
        "mainEntityOfPage": "https://example.com/article",
        "contributor": {"name": "Docs team"},
    }
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        assert extract_json_ld(JustHTML(html, sanitize=False), tmp_path / "article.html") is not None

    assert "Possible JSON-LD field typo" not in caplog.text


@pytest.mark.asyncio
async def test_antora_headline_is_used_when_name_is_missing(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Use Antora's headline and emit debug diagnostics without skipping the page."""
    html_file = tmp_path / "index.html"
    payload = {
        "headline": "Antora article",
        "inLanguage": "en",
        "dateModified": "2026-12-10",
    }
    html_file.write_text(
        '<html><head><meta name="generator" content="Antora 3.1">'
        f'<script type="application/ld+json">{json.dumps(payload)}</script>'
        '</head><body><h1>Antora article</h1></body></html>',
        encoding="utf-8",
    )

    with caplog.at_level("DEBUG", logger="docbuild.tasks.build.llms.generator"):
        await process_single_html_file(
            html_file, tmp_path, tmp_path / "docs", "docs", "guides",
            "Fallback title", only_md=True,
        )

    markdown = (tmp_path / "docs/guides/index.md").read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(markdown.split("---")[1])
    assert frontmatter["title"] == "Antora article"
    assert "Detected antora HTML generator" in caplog.text
    assert "Skipping JSON-LD metadata" not in caplog.text
    assert "Missing JSON-LD field(s)" not in caplog.text


def test_json_ld_skip_logs_detected_generator(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Log the source and reason when JSON-LD is skipped, without page skipping."""
    html = '<meta name="generator" content="DAPS 4.0"><h1>Article</h1>'
    html_file = tmp_path / "article.html"

    with caplog.at_level("DEBUG", logger="docbuild.tasks.build.llms.generator"):
        assert extract_json_ld(JustHTML(html, sanitize=False), html_file) is None

    assert "Detected daps HTML generator" in caplog.text
    assert "Skipping JSON-LD metadata" in caplog.text
    assert "no JSON-LD block" in caplog.text


def test_daps_keeps_existing_completeness_warnings(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Apply the existing more-complete metadata expectations to DAPS pages."""
    payload = {
        "headline": "DAPS article",
        "inLanguage": "en",
        "dateModified": "2026-12-10",
    }
    html = (
        '<meta name="generator" content="DAPS 4.0">'
        f'<script type="application/ld+json">{json.dumps(payload)}</script>'
    )

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        assert extract_json_ld(JustHTML(html, sanitize=False), tmp_path / "article.html") is not None

    assert "Missing JSON-LD field(s)" in caplog.text
    assert "name" in caplog.text
    assert "description" in caplog.text


def test_json_ld_invalid_core_field_name_uses_fallback(tmp_path: Path) -> None:
    """Keep valid fields when a supplied Python-name field is invalid."""
    payload = {"name": "Title", "date_modified": "invalid"}
    html = f'<script type="application/ld+json">{json.dumps(payload)}</script>'

    metadata = extract_json_ld(JustHTML(html, sanitize=False), tmp_path / "article.html")

    assert metadata is not None
    assert metadata.name == "Title"
    assert metadata.date_modified is None


@pytest.mark.parametrize(
    "generator_meta",
    ["", '<meta name="generator" content="DAPS 4.0">'],
    ids=["without-generator", "with-generator"],
)
def test_clean_and_convert_daps_page_chrome(generator_meta: str) -> None:
    """Remove DAPS navigation chrome while preserving document content."""
    html = f"""<!DOCTYPE html>
    <html>
        <head>{generator_meta}<title>Introduction to Valkey</title></head>
        <body>
            <div class="bypass-block">
                <a href="#_content">Jump to content</a>
                <a href="#_bottom-pagination">Jump to page navigation</a>
            </div>
            <header id="_mainnav">
                <img src="static/images/logo.svg" alt="Logo">
            </header>
            <div class="crumbs">
                <a class="crumb" href="index.html">Introduction to Valkey</a>
            </div>
            <main id="_content">
                <nav id="_side-toc-overall" class="side-toc">
                    <div class="side-title">Introduction to Valkey</div>
                </nav>
                <article class="documentation">
                    <h1>Introduction to Valkey</h1>
                    <p>Install and configure Valkey.</p>
                    <img src="images/valkey.png" alt="Valkey architecture">
                </article>
            </main>
            <footer>Site footer</footer>
        </body>
    </html>"""

    assert isinstance(get_cleaner(JustHTML(html, sanitize=False)), DocBookHTMLCleaner)
    md = clean_and_convert(JustHTML(html, sanitize=False))

    assert md.lstrip().startswith("# Introduction to Valkey")
    assert md.count("Introduction to Valkey") == 1
    assert "Install and configure Valkey." in md
    assert "![Valkey architecture](images/valkey.png)" in md
    assert "Jump to" not in md
    assert "static/images/logo.svg" not in md
    assert "Site footer" not in md


def test_clean_and_convert_daps_article() -> None:
    """Ensure DAPS article HTML strips navbars and converts tables cleanly."""
    daps_html = (DATA_DIR / "daps_article.html").read_text(encoding="utf-8")
    doc = JustHTML(daps_html, sanitize=False)

    cleaner = DocBookHTMLCleaner()
    cleaner.clean(doc.root)

    assert not doc.query("nav")
    assert not doc.query("header")
    assert not doc.query("footer")
    assert not doc.query("aside")

    md = clean_and_convert(JustHTML(daps_html, sanitize=False))
    assert md.lstrip().startswith("# Identifying Operating Systems")
    assert "<table" not in md
    assert "<img" not in md
    assert "| Attribute | Meaning | Value |" in md
    assert "| `NAME` | Full name of the distribution | SLES |" in md
    assert (
        "> [!NOTE]\n> **Different content for SUSE Linux 16.0 and SUSE Linux Micro 6.2**"
        in md
    )
    assert not re.findall(r"^\s*-\s*$", md, re.M)


def test_clean_and_convert_daps_book() -> None:
    """Ensure DAPS book HTML converts images, tables, and list items cleanly."""
    daps_html = (DATA_DIR / "daps_book.html").read_text(encoding="utf-8")
    doc = JustHTML(daps_html, sanitize=False)

    cleaner = DocBookHTMLCleaner()
    cleaner.clean(doc.root)

    assert not doc.query("nav")
    assert not doc.query("header")
    assert not doc.query("footer")
    assert not doc.query("aside")

    md = clean_and_convert(JustHTML(daps_html, sanitize=False))
    assert md.lstrip().startswith("# 8 Boot parameters")
    assert "<table" not in md
    assert "<img" not in md
    assert (
        "![The Boot Screen on Machines with a Traditional BIOS]"
        "(images/install_boot.png)" in md
    )
    assert not re.findall(r"^\s*-\s*$", md, re.M)


def test_clean_and_convert_antora() -> None:
    """Ensure Antora HTML strips toolbars, anchors, and converts admonitions."""
    antora_html = (DATA_DIR / "antora_sample.html").read_text(encoding="utf-8")
    doc = JustHTML(antora_html, sanitize=False)

    cleaner = AntoraHTMLCleaner()
    cleaner.clean(doc.root)

    assert not doc.query("nav")
    assert not doc.query("header")
    assert not doc.query("footer")
    assert not doc.query("aside")

    md = clean_and_convert(JustHTML(antora_html, sanitize=False))
    assert "<table" not in md
    assert "[](#" not in md
    assert "> [!WARNING]\n> After you set the Rancher Server URL" in md
    assert not re.findall(r"^\s*-\s*$", md, re.M)


def test_heading_number_spacing_and_admonition_fallbacks() -> None:
    """Ensure glued heading numbers, list divs, and admonition fallbacks work."""
    html = """<!DOCTYPE html>
<html>
<head><meta name="generator" content="DAPS 4.0"></head>
<body>
  <h2><span class="title-number">1</span><span class="title-name">What is node fencing?</span></h2>
  <ul>
    <li>   </li>
    <li><div class="paragraph"><p>Nested paragraph item</p></div></li>
  </ul>
  <div class="admonitionblock caution">
    <table><tr><td class="icon"><div class="title">Caution</div></td><td class="content">Plain text content</td></tr></table>
  </div>
  <div class="admonitionblock important">
    <table><tr><td class="icon"></td><td class="content"><p>Important text</p></td></tr></table>
  </div>
  <div class="admonitionblock"></div>
  <table></table>
  <img alt="no-src">
  <table><tr><td>A | B</td><td><img src="img/figure 1.png" alt="icon"></td></tr><tr><td>Only1</td></tr></table>
</body>
</html>"""
    md = clean_and_convert(JustHTML(html, sanitize=False))
    assert "## 1 What is node fencing?" in md
    assert "- Nested paragraph item" in md
    assert "> [!CAUTION]\n> Plain text content" in md
    assert "> [!IMPORTANT]\n> Important text" in md
    assert "|  |  |" in md
    assert r"| A \| B | ![icon](img/figure%201.png) |" in md
    assert "| Only1 |  |" in md


def test_helper_edge_cases() -> None:
    """Test attribute extraction and node replacement edge cases."""
    assert get_attrs(Text("text")) == {}
    assert get_attrs(Element("div", None, "html")) == {}
    assert get_attrs(Element("div", {"id": "main", "disabled": None}, "html")) == {
        "id": "main",
        "disabled": "",
    }
    assert get_classes(Element("div", {"class": "one two"}, "html")) == ["one", "two"]
    cleaner = HTMLCleaner(
        tags_to_strip=["div"], ids_to_strip=None, classes_to_strip=None
    )
    assert not cleaner.should_strip(Text("text"))
    replace_node(Text("orphan"), None)


def test_replace_node_updates_parent_links() -> None:
    """Test replace_node updates parent and children links on replace and remove."""
    parent = Element("div", {}, "html")
    original = Element("span", {}, "html")
    parent.append_child(original)

    replacement = Text("replacement")
    replace_node(original, replacement)

    assert parent.children == [replacement]
    assert original.parent is None
    assert replacement.parent is parent

    replace_node(replacement, None)

    assert parent.children == []
    assert replacement.parent is None


def test_inject_llms_links_with_head() -> None:
    """Test link injection when <head> exists."""
    html = "<html><head><title>Test</title></head><body><h1>Hi</h1></body></html>"
    result = inject_llms_links(html, "docs/index.md", "llms.txt")
    assert '<link rel="alternate" type="text/markdown" href="docs/index.md">' in result
    assert '<link rel="alternate" type="text/markdown" href="llms.txt">' in result
    assert "<title>Test</title>" in result


def test_inject_llms_links_without_head(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test link injection fallback when <head> is missing from DOM."""
    orig_query_one = JustHTML.query_one
    monkeypatch.setattr(
        JustHTML,
        "query_one",
        lambda self, sel: None if sel == "head" else orig_query_one(self, sel),
    )
    html = "<html><body><h1>No Head</h1></body></html>"
    result = inject_llms_links(html, "docs/index.md", "llms.txt")
    assert "<head>" in result
    assert '<link rel="alternate" type="text/markdown" href="docs/index.md">' in result


def test_detect_generator_daps() -> None:
    """Test detect_generator identifies DAPS/DocBook generator meta tags."""
    doc = JustHTML(
        '<html><head><meta name="generator" content="DAPS 3.3.0"></head></html>',
        sanitize=False,
    )
    assert detect_generator(doc) == "daps"


def test_detect_generator_antora() -> None:
    """Test detect_generator identifies Antora generator meta tags."""
    doc = JustHTML(
        '<html><head><meta name="generator" content="Antora 3.1"></head></html>',
        sanitize=False,
    )
    assert detect_generator(doc) == "antora"


def test_detect_generator_unknown() -> None:
    """Test detect_generator returns None for unknown generators."""
    doc = JustHTML(
        '<html><head><meta name="generator" content="Custom Generator"></head></html>',
        sanitize=False,
    )
    assert detect_generator(doc) is None


def test_get_cleaner_fallback() -> None:
    """Test get_cleaner falls back to base HTMLCleaner for unknown generator."""
    doc = JustHTML("<p>Plain HTML</p>")
    cleaner = get_cleaner(doc)
    assert isinstance(cleaner, HTMLCleaner)


def test_clean_and_convert_full_flow() -> None:
    """Test end-to-end clean_and_convert output string."""
    html = """<!DOCTYPE html>
<html>
<head><meta name="generator" content="Antora 3.1"></head>
<body>
    <div class="toolbar">Toolbar</div>
    <main><h1>Title</h1><p>Body paragraph.</p></main>
</body>
</html>"""
    md = clean_and_convert(JustHTML(html, sanitize=False))
    assert "Title" in md
    assert "Body paragraph." in md
    assert "Toolbar" not in md


def test_clean_and_convert_rewrites_html_links_and_preserves_ids(
    tmp_path: Path,
) -> None:
    """Rewrite generated targets and preserve fragment anchors in Markdown."""
    html_dir = tmp_path / "html"
    source_html = html_dir / "guide" / "index.html"
    generated_target = html_dir / "reference" / "example.html"
    html = """<html><body id="body-id">
<p><a href="../reference/example.html?view=full#example-id">Example</a></p>
<p><a href="../ignored/rh-notes.html#license">Release notes</a></p>
<p><a href="./index.html#body-id">Same page</a></p>
<p><a href="https://docs.example.test/other.html#topic">External</a></p>
<p><a href="#body-id">Whole document</a></p>
<section id="section-id"><h2>Section</h2></section>
<div id="example-id"><h2>Example target</h2></div>
<a id="empty-target"></a>
</body></html>"""

    md = clean_and_convert(
        JustHTML(html, sanitize=False),
        source_html=source_html,
        anchor_ids={"body-id", "example-id", "section-id", "empty-target"},
        generated_markdown_paths={
            generated_target.resolve(): Path(
                "en-us/sles/16.0/llms/reference/example.md"
            ),
            source_html.resolve(): Path(
                "en-us/sles/16.0/llms/guide/index.md"
            ),
        },
    )

    assert "[Example](../reference/example.md?view=full#example-id)" in md
    assert "Release notes" in md
    assert "rh-notes.html" not in md
    assert "[Same page](#body-id)" in md
    assert "[External](https://docs.example.test/other.html#topic)" in md
    assert "[Whole document](#body-id)" in md
    assert '<a id="body-id"></a>' in md
    assert '<a id="section-id"></a>' in md
    assert '<a id="example-id"></a>' in md
    assert '<a id="empty-target"></a>' in md


def test_clean_and_convert_keeps_block_anchor_separate() -> None:
    """Keep anchors before block elements from joining Markdown syntax."""
    html = """<html><body>
<section id="section-id"><h2>Section</h2></section>
<div class="table" id="table-id"><table><tr><th>A</th></tr></table></div>
<dl><dt id="term-id">Server</dt><dd>Host</dd></dl>
</body></html>"""

    md = clean_and_convert(
        JustHTML(html, sanitize=False),
        anchor_ids={"section-id", "table-id", "term-id"},
    )

    assert '<a id="section-id"></a>\n\n## Section' in md
    assert '<a id="table-id"></a>\n\n| A |' in md
    assert '<a id="term-id"></a>\n\nServer' in md


def test_collect_link_fragments_ignores_cleaned_navigation(tmp_path: Path) -> None:
    """Do not collect fragments that survive only in removed navigation."""
    source_html = tmp_path / "index.html"
    target_html = tmp_path / "guide.html"
    source_html.write_text(
        """<html><head><meta name="generator" content="DAPS 4.0"></head>
<body><main id="_content"><nav><a href="guide.html#nav-target">Nav</a></nav>
<article class="documentation"><section class="article"><a href="guide.html#real-target">Real</a></section></article></main>
<aside><a href="guide.html#aside-target">Aside</a></aside></body></html>""",
        encoding="utf-8",
    )
    target_html.write_text("<html><body><h2>Guide</h2></body></html>", encoding="utf-8")
    generated_paths = {
        source_html.resolve(): source_html.with_suffix(".md"),
        target_html.resolve(): target_html.with_suffix(".md"),
    }

    fragments = collect_link_fragments(
        [source_html],
        generated_paths,
        main_files={"index.html"},
    )

    assert fragments == {target_html.resolve(): {"real-target"}}


def test_gfm_heading_slug_preserves_consecutive_spaces() -> None:
    """Preserve repeated whitespace as repeated hyphens in GFM slugs."""
    assert gfm_heading_slug("Source: Login & Setup") == "source-login--setup"


def test_main_page_keeps_in_article_toc_and_strips_sidebars() -> None:
    """Keep main-page TOC links for routing while stripping navigation sidebars."""
    html = """<!DOCTYPE html>
    <html>
        <head><meta name="generator" content="DAPS 4.0"><title>Deployment Guide</title></head>
        <body>
            <main id="_content">
                <nav id="_side-toc-overall" class="side-toc">
                    <div class="toc"><ul><li><a href="preface-deployment.html">Sidebar Preface</a></li></ul></div>
                </nav>
                <article class="documentation">
                    <section class="book" id="book-deployment">
                        <h1>Deployment Guide</h1>
                        <div class="toc">
                            <ul>
                                <li><a href="cha-planning.html">1 Planning</a></li>
                                <li><a href="cha-install.html">9 Installation steps</a></li>
                            </ul>
                        </div>
                    </section>
                </article>
                <aside id="_side-toc-page" class="side-toc">
                    <div class="toc"><ul><li><a href="#top">On this page</a></li></ul></div>
                </aside>
            </main>
        </body>
    </html>"""

    main_md = clean_and_convert(JustHTML(html, sanitize=False), keep_toc=True)
    assert "[1 Planning](cha-planning.html)" in main_md
    assert "[9 Installation steps](cha-install.html)" in main_md
    assert "Sidebar Preface" not in main_md
    assert "On this page" not in main_md

    subpage_md = clean_and_convert(JustHTML(html, sanitize=False), keep_toc=False)
    assert "[1 Planning](cha-planning.html)" not in subpage_md
    assert "[9 Installation steps](cha-install.html)" not in subpage_md


def test_is_main_html_doc_distinguishes_book_and_part_pages() -> None:
    """Detect book/set/article root pages as main while excluding part/chapter pages."""
    book_doc = JustHTML(
        """<!DOCTYPE html>
        <html>
            <head><meta name="generator" content="DAPS 4.0"></head>
            <body><main id="_content"><article class="documentation"><section class="book"></section></article></main></body>
        </html>""",
        sanitize=False,
    )
    part_doc = JustHTML(
        """<!DOCTYPE html>
        <html>
            <head><meta name="generator" content="DAPS 4.0"></head>
            <body><main id="_content"><article class="documentation"><div class="part"></div></article></main></body>
        </html>""",
        sanitize=False,
    )

    assert is_main_html_doc(book_doc) is True
    assert is_main_html_doc(part_doc) is False


def test_antora_main_page_keeps_body_toc_and_strips_sidebar() -> None:
    """Keep Antora in-body TOC on home pages while stripping aside.toc.sidebar."""
    html = """<!DOCTYPE html>
    <html>
        <head><meta name="generator" content="Antora 3.2.2"><meta name="page-role" content="home"></head>
        <body>
            <aside class="toc sidebar"><div class="toc-menu"><a href="#nav-only">Sidebar TOC</a></div></aside>
            <article class="doc">
                <h1>Overview</h1>
                <div id="toc" class="toc"><a href="#getting-started">Getting Started</a></div>
                <h2 id="getting-started">Getting Started</h2>
            </article>
        </body>
    </html>"""

    doc = JustHTML(html, sanitize=False)
    assert is_main_html_doc(doc) is True

    md = clean_and_convert(JustHTML(html, sanitize=False), keep_toc=True)
    assert "[Getting Started](#getting-started)" in md
    assert "Sidebar TOC" not in md


@pytest.mark.asyncio
async def test_generate_llmstxt_preserves_toc_on_index_and_subdeliverables(
    tmp_path: Path,
) -> None:
    """Preserve TOCs on index.html and subdeliverable entry files, not part pages."""
    xml_root = etree.fromstring(
        """
        <portal schemaversion="7.0">
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="sles-15-sp7" path="15-SP7">
              <version>15 SP7</version>
              <resources>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="sles-all">
                    <dc file="DC-SLES-all">
                      <format html="1"/>
                      <subdeliverable>book-deployment</subdeliverable>
                    </dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    deliv_node = xml_root.xpath("//deliverable[@xml:id='sles-all']")[0]
    deliverable = Deliverable(_node=deliv_node)
    deliverable._meta = SimpleNamespace(rootid=None)  # type: ignore[assignment]

    html_dir = tmp_path / "en-us/sles/15-SP7/html/SLES-all"
    html_dir.mkdir(parents=True)

    page_tmpl = """<!DOCTYPE html>
    <html>
      <head><meta name="generator" content="DAPS 4.0"></head>
      <body>
        <main id="_content">
          <article class="documentation">
            <{container}>
              <h1>{title}</h1>
              <div class="toc"><ul><li><a href="{target}">{link_label}</a></li></ul></div>
            </{container}>
          </article>
        </main>
      </body>
    </html>"""

    (html_dir / "index.html").write_text(
        page_tmpl.format(
            container="section class='set'",
            title="SLES Docs",
            target="book-deployment.html",
            link_label="Deployment Guide",
        ),
        encoding="utf-8",
    )
    (html_dir / "book-deployment.html").write_text(
        page_tmpl.format(
            container="section class='book'",
            title="Deployment Guide",
            target="cha-install.html",
            link_label="Installation steps",
        ),
        encoding="utf-8",
    )
    (html_dir / "part-prep.html").write_text(
        page_tmpl.format(
            container="div class='part'",
            title="Part I",
            target="cha-planning.html",
            link_label="Planning",
        ),
        encoding="utf-8",
    )

    llms_rel = "docs"
    await generate_llmstxt(
        deliverable=deliverable,
        target_base_dir=tmp_path,
        build_llmstxt=True,
        llmstxt_dir=llms_rel,
        only_md=True,
        html_dir=html_dir,
    )

    md_base = tmp_path / llms_rel / "en-us/sles/15-SP7/html/SLES-all"
    assert "[Deployment Guide](book-deployment.md)" in (
        md_base / "index.md"
    ).read_text(encoding="utf-8")
    assert "Installation steps" in (md_base / "book-deployment.md").read_text(
        encoding="utf-8"
    )
    assert "cha-install.html" not in (md_base / "book-deployment.md").read_text(
        encoding="utf-8"
    )
    assert "[Planning](cha-planning.md)" not in (md_base / "part-prep.md").read_text(encoding="utf-8")
    assert "[Planning](cha-planning.html)" not in (md_base / "part-prep.md").read_text(encoding="utf-8")


def test_category_titles_across_languages_and_fallbacks() -> None:
    """Resolve category IDs across two languages in succession with fallback titles."""
    xml_root = etree.fromstring(
        """
        <portal schemaversion="7.0">
          <categories>
            <category lang="en-us">
              <language xml:id="cat.cloudnative.rancher"><title>Rancher</title></language>
              <language xml:id="cat.cloudnative.ops"><title>Operations</title></language>
            </category>
            <category lang="de-de">
              <language id="cat.cloudnative.rancher"><title>Rancher (DE)</title></language>
            </category>
          </categories>
          <product xml:id="cloudnative">
            <name>Cloud Native</name>
            <docset xml:id="rancher-ai-1-1-0" path="rancher-ai/1.1.0">
              <version>1.1.0</version>
              <resources>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="rancher-ai" category="cat.cloudnative.rancher cat.cloudnative.ops cat.unknown">
                    <dc file="rancher-ai"><format html="1"/></dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    deliv_node = xml_root.xpath("//deliverable[@xml:id='rancher-ai']")[0]
    deliverable = Deliverable(_node=deliv_node)

    en_titles = deliverable.xml.category_titles(lang="en-us")
    de_titles = deliverable.xml.category_titles(lang="de-de")

    assert en_titles == ["Rancher", "Operations"]
    assert de_titles == ["Rancher (DE)", "Operations"]


def test_clean_and_convert_heading_anchors_and_list_spacing() -> None:
    """Strip empty heading anchors, keep linked heading images, and preserve fenced code."""
    html = """<!DOCTYPE html>
    <html lang="en">
      <head><meta name="generator" content="Antora 3.2.2"><title>Architecture</title></head>
      <body>
        <article class="doc">
          <h2 id="_components"><a class="anchor" href="#_components"></a>Components</h2>
          <h2><a href="#link"><img src="img/badge.png" alt="Badge"></a>Linked Icon Heading</h2>
          <ul>
            <li>
              <p><strong>LLM (Reasoning Engine)</strong>:</p>
              <div class="ulist">
                <ul>
                  <li>Interprets natural language inputs.</li>
                  <li>Synthesizes tool outputs.</li>
                </ul>
              </div>
            </li>
          </ul>
          <div class="listingblock">
            <div class="content">
              <pre class="highlight"><code class="language-text">- first

- second</code></pre>
            </div>
          </div>
        </article>
      </body>
    </html>"""

    md = clean_and_convert(JustHTML(html, sanitize=False))

    assert "## Components" in md
    assert "[](#_components)" not in md
    assert "![Badge](img/badge.png)" in md
    assert "Linked Icon Heading" in md
    assert "- **LLM (Reasoning Engine)**:\n  - Interprets natural language inputs." in md
    assert "- first\n\n- second" in md


@pytest.mark.parametrize(
    ("title", "html_content", "expected"),
    [
        (
            None,
            "<main><h1>Installation Guide</h1></main>",
            "Static Title",
        ),
        (
            "",
            "<main><h1>Installation Guide</h1></main>",
            "Static Title",
        ),
        (
            "| SUSE Linux",
            "<main><h1>Installation Guide</h1></main>",
            "Installation Guide",
        ),
        (
            "| SUSE Linux",
            "<h1>Installation Guide</h1>",
            "Installation Guide",
        ),
        (
            "| SUSE Linux",
            "<main><p>Documentation content</p></main>",
            "Static Title",
        ),
        (
            "| SUSE Linux",
            "<main><h1>   </h1></main>",
            "Static Title",
        ),
        (
            "| SUSE Linux",
            "<main><h1>| Invalid Heading</h1></main>",
            "Static Title",
        ),
        (
            "Installation Guide | SUSE Linux",
            "<main><h1>Different Heading</h1></main>",
            "Installation Guide | SUSE Linux",
        ),
        (
            "Installation Guide",
            "<main><h1>Different Heading</h1></main>",
            "Installation Guide",
        ),
    ],
    ids=[
        "missing-title",
        "empty-title",
        "malformed-title-main-heading",
        "malformed-title-standalone-heading",
        "missing-heading",
        "empty-heading",
        "invalid-heading",
        "valid-title-with-suffix",
        "valid-standalone-title",
    ],
)
def test_resolve_document_title(
    title: str | None,
    html_content: str,
    expected: str,
) -> None:
    """Resolve malformed titles and preserve existing fallback behavior."""
    assert resolve_document_title(
        JustHTML(html_content, sanitize=False),
        title,
        "Static Title",
    ) == expected


def test_resolve_document_title_whitespace_only() -> None:
    """Fall back to the static title for whitespace-only metadata."""
    assert (
        resolve_document_title(
            JustHTML("<main><h1>Installation Guide</h1></main>", sanitize=False),
            "   ",
            "Static Title",
        )
        == "Static Title"
    )


@pytest.mark.asyncio
async def test_generate_llmstxt_names_worker_tasks(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Verify LLMs worker tasks emit descriptive build:llms names in log records."""
    xml_root = etree.fromstring(
        """
        <portal schemaversion="7.0">
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="sles-16-0" path="16.0">
              <version>16.0</version>
              <resources>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="admin-guide">
                    <dc file="DC-admin"><format html="1"/></dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    deliv_node = xml_root.xpath("//deliverable[@xml:id='admin-guide']")[0]
    deliverable = Deliverable(_node=deliv_node)

    html_dir = tmp_path / "en-us/sles/16.0/html/admin"
    (html_dir / "nested").mkdir(parents=True)
    html_body = "<!DOCTYPE html><html><body><h1>Admin</h1></body></html>"
    (html_dir / "index.html").write_text(html_body, encoding="utf-8")
    (html_dir / "nested/page.html").write_text(html_body, encoding="utf-8")

    with caplog.at_level("WARNING", logger="docbuild.tasks.build.llms.generator"):
        await generate_llmstxt(
            deliverable=deliverable,
            target_base_dir=tmp_path,
            build_llmstxt=True,
            llmstxt_dir="docs",
            only_md=True,
            html_dir=html_dir,
        )

    task_names = {
        record.taskName
        for record in caplog.records
        if "No JSON-LD block found" in record.getMessage()
    }
    assert task_names == {
        f"build:llms:{deliverable.full_id}:index.html",
        f"build:llms:{deliverable.full_id}:nested/page.html",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("only_md", [True, False])
async def test_process_single_html_file_reuses_dom(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    only_md: bool,
) -> None:
    """Reuse one raw DOM while preserving metadata and original HTML."""
    from docbuild.tasks.build.llms import core, generator

    html = (
        '<html><head>'
        '<meta name="description" content="Article summary">'
        '<script type="application/ld+json">'
        '{"name": "| SUSE Linux"}'
        '</script></head>'
        '<body><main><h1>Article title</h1>'
        '<p>Article content</p>'
        '</main></body></html>'
    )
    html_file = tmp_path / "article.html"
    html_file.write_text(html, encoding="utf-8")

    full_parses = []

    def counting_parser(*args, **kwargs):
        if not kwargs.get("fragment", False):
            full_parses.append(args[0])
        return JustHTML(*args, **kwargs)

    monkeypatch.setattr(generator, "JustHTML", counting_parser)
    monkeypatch.setattr(core, "JustHTML", counting_parser)

    result = await process_single_html_file(
        html_file,
        tmp_path,
        tmp_path / "docs",
        "docs",
        "guides",
        "Fallback title",
        only_md=only_md,
    )

    markdown = (
        tmp_path / "docs/guides/article.md"
    ).read_text(encoding="utf-8")

    frontmatter = yaml.safe_load(markdown.split("---")[1])
    assert frontmatter["title"] == "Article title"
    assert frontmatter["description"] == "Article summary"
    assert "Article content" in markdown
    assert result == "- [Article title](/docs/guides/article.md)"

    updated_html = html_file.read_text(encoding="utf-8")

    if only_md:
        assert full_parses == [html]
        assert updated_html == html
    else:
        assert full_parses == [html, html]
        doc = JustHTML(updated_html, sanitize=False)
        assert doc.query_one(
            'script[type="application/ld+json"]'
        ) is not None
        assert doc.query_one("main h1") is not None
        assert "/docs/guides/article.md" in updated_html
        assert "/docs/llms.txt" in updated_html


@pytest.mark.parametrize(
    "filename",
    ["antora_sample.html", "daps_article.html", "daps_book.html"],
)
def test_build_frontmatter_reuses_dom(
    filename: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Produce identical frontmatter without reparsing an existing DOM."""
    from docbuild.tasks.build.llms import generator

    path = DATA_DIR / filename
    html = path.read_text(encoding="utf-8")
    doc = JustHTML(html, sanitize=False)
    rel_path = Path("en-us/sles/15-SP7/html") / filename

    expected = generator.build_frontmatter(
        path, JustHTML(html, sanitize=False), rel_path, "Fallback title"
    )

    def unexpected_parse(*args, **kwargs):
        pytest.fail("An existing DOM must not be parsed again")

    monkeypatch.setattr(generator, "JustHTML", unexpected_parse)

    assert generator.build_frontmatter(
        path, doc, rel_path, "Fallback title"
    ) == expected


@pytest.mark.parametrize(
    "filename",
    ["antora_sample.html", "daps_article.html", "daps_book.html"],
)
@pytest.mark.parametrize("keep_toc", [False, True])
def test_clean_and_convert_reuses_dom(
    filename: str,
    keep_toc: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Convert an existing DOM without reparsing or changing Markdown."""
    from docbuild.tasks.build.llms import core

    html = (DATA_DIR / filename).read_text(encoding="utf-8")
    doc = JustHTML(html, sanitize=False)
    expected = clean_and_convert(JustHTML(html, sanitize=False), keep_toc=keep_toc)

    def unexpected_parse(*args, **kwargs):
        pytest.fail("An existing DOM must not be parsed again")

    monkeypatch.setattr(core, "JustHTML", unexpected_parse)

    assert clean_and_convert(
        doc, keep_toc=keep_toc
    ) == expected
