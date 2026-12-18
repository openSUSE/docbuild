"""Tests for the prebuilt (Antora) metadata extractor."""

import json
from pathlib import Path

from lxml import etree  # type: ignore
import pytest

from docbuild.models.deliverable import Deliverable
from docbuild.tasks.metadata.prebuilt import extract_prebuilt_metadata, read_json_ld


@pytest.mark.parametrize("raw_html", [False, True], ids=["file", "raw-html"])
@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("<html><head></head></html>", "No JSON-LD block found in"),
        (
            '<script type="application/ld+json">invalid JSON</script>',
            "Failed to parse JSON-LD from",
        ),
    ],
    ids=["missing", "malformed"],
)
def test_read_json_ld_logs_source_path(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    raw_html: bool,
    content: str,
    message: str,
) -> None:
    """Identify the HTML source in missing and malformed JSON-LD diagnostics."""
    html_file = tmp_path / "index.html"
    if not raw_html:
        html_file.write_text(content, encoding="utf-8")

    with caplog.at_level("DEBUG", logger="docbuild.tasks.metadata.prebuilt"):
        if raw_html:
            result = read_json_ld(content, source_path=html_file)
        else:
            result = read_json_ld(html_file)

    assert result == {}
    assert f"{message} {html_file}" in caplog.text


@pytest.fixture
def mock_deliverable():
    """Create a real Deliverable with a fully populated XML node."""
    xml_content = b"""
    <portal schemaversion="7.0">
        <product id="cloudnative">
            <name>Test Product</name>
            <acronym>TP</acronym>
            <docset lifecycle="supported" id="cloudnative.admission-controller" path="admission-controller">
              <version>1.37</version>
              <resources>
                <locale lang="en-us">
                  <deliverable gated="true" category="cloud-native" id="test-id">
                      <prebuilt>
                          <title>SUSE Security Admission Controller</title>
                          <url format="html" href="/admission-controller/latest/en/index.html"/>
                          <url format="pdf" href="/admission-controller/latest/en/admission-controller.pdf"/>
                          <descriptions>
                            <desc lang="en-us">Test description for admission controller.</desc>
                          </descriptions>
                      </prebuilt>
                  </deliverable>
                </locale>
              </resources>
            </docset>
        </product>
    </portal>
    """
    root = etree.fromstring(xml_content)
    # Instantiate a real Deliverable object from the deeply nested node
    node = root.xpath("//deliverable")[0]
    return Deliverable(node)


def test_extract_prebuilt_metadata_success(tmp_path: Path, mock_deliverable: Deliverable):
    """Test full extraction when XML and HTML JSON-LD are both present."""
    html_dir = tmp_path / "en-us" / "admission-controller" / "latest" / "en"
    html_dir.mkdir(parents=True)
    html_file = html_dir / "index.html"

    # Provide the realistic JSON-LD payload requested in the PR comments
    json_ld_payload = {
        "@context": "https://schema.org",
        "@type": "TechArticle",
        "name": "What is SUSE Rancher Prime? | SUSE Rancher Manager v2.16",
        "headline": "What is SUSE Rancher Prime?",
        "description": "Rancher adds significant value on top of Kubernetes...",
        "inLanguage": "en",
        "dateModified": "2026-06-16T00:00:00Z",
        "author": {
            "@type": "Organization",
            "name": "SUSE Product & Solution Documentation Team"
        },
        "mentions": [
            {
                "@type": "SoftwareApplication",
                "name": "SUSE Rancher Manager",
                "softwareVersion": "v2.16",
                "applicationCategory": "Cloud Infrastructure"
            }
        ]
    }

    html_file.write_text(
        f"""
        <html>
        <head>
            <script type="application/ld+json">
            {json.dumps(json_ld_payload)}
            </script>
        </head>
        <body>Hello</body>
        </html>
        """,
        encoding="utf-8"
    )

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result["isGated"] is True
    assert result["category"] == "cloud-native"

    doc = result["docs"][0]
    assert doc["description"] == "Test description for admission controller."
    assert doc["title"] == "What is SUSE Rancher Prime?"
    assert doc["dateModified"] == "2026-06-16"
    assert doc["lang"] == "en-us"
    assert doc["default"] is True
    assert doc["format"]["html"] == "/admission-controller/latest/en/index.html"

    assert "SUSE Rancher Manager" in result["tasks"]
    assert result["products"][0]["name"] == "SUSE Security Admission Controller"
    assert result["products"][0]["versions"] == ["v2.16"]


def test_extract_prebuilt_warns_about_unordered_dates(
    tmp_path: Path, mock_deliverable: Deliverable, caplog: pytest.LogCaptureFixture
) -> None:
    """Report date ordering errors while keeping usable prebuilt metadata."""
    html_file = tmp_path / "admission-controller/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    payload = {
        "headline": "Rancher guide",
        "dateCreated": "2026-01-02",
        "dateModified": "2026-01-01",
    }
    html_file.write_text(
        f'<script type="application/ld+json">{json.dumps(payload)}</script>',
        encoding="utf-8",
    )

    with caplog.at_level("WARNING", logger="docbuild.tasks.metadata.prebuilt"):
        result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result["docs"][0]["title"] == "Rancher guide"
    assert result["docs"][0]["dateModified"] == "2026-01-01"
    assert str(html_file) in caplog.text
    assert "dateCreated must be on or before dateModified" in caplog.text


@pytest.mark.parametrize(
    ("invalid_field", "invalid_value"),
    [
        ("author", {"@type": "Organization", "name": 42}),
        ("publisher", {"logo": {"@type": "ImageObject", "url": 42}}),
        ("dateCreated", "not-a-date"),
    ],
    ids=["invalid-author", "invalid-logo", "invalid-unrelated-date"],
)
def test_extract_prebuilt_metadata_ignores_invalid_unrelated_fields(
    tmp_path: Path,
    mock_deliverable: Deliverable,
    invalid_field: str,
    invalid_value: object,
) -> None:
    """Keep prebuilt fields when unrelated JSON-LD metadata is invalid."""
    html_file = tmp_path / "admission-controller/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    payload = {
        "@context": "https://schema.org",
        "@type": ["TechArticle"],
        "headline": "Rancher guide",
        "inLanguage": "en",
        "dateModified": "2026-06-16T00:00:00Z",
        "author": [{"@type": "Organization", "name": "Docs team"}],
        "publisher": {"@type": "Organization", "logo": {"url": "https://example.com/logo"}},
        "mentions": [{
            "@type": "SoftwareApplication",
            "name": "SUSE Rancher Manager",
            "softwareVersion": "v2.16",
            "operatingSystem": "Linux",
        }],
        invalid_field: invalid_value,
    }
    html_file.write_text(
        f'<script type="application/ld+json">{json.dumps(payload)}</script>',
        encoding="utf-8",
    )

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    doc = result["docs"][0]
    assert doc["title"] == "Rancher guide"
    assert doc["description"] == "Test description for admission controller."
    assert doc["lang"] == "en-us"
    assert doc["dateModified"] == "2026-06-16"
    assert doc["format"]["html"] == "/admission-controller/latest/en/index.html"
    assert result["tasks"] == ["SUSE Rancher Manager"]
    assert result["products"][0]["versions"] == ["v2.16"]


def test_extract_prebuilt_metadata_fallback_with_invalid_unrelated_field(
    tmp_path: Path, mock_deliverable: Deliverable, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep XML title and date fallback alongside valid nested product data."""
    html_file = tmp_path / "admission-controller/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    payload = {
        "headline": "",
        "inLanguage": "en",
        "dateModified": "not-a-date",
        "author": {"name": 42},
        "about": {"@type": "SoftwareApplication", "name": "Rancher", "softwareVersion": "v2.16"},
    }
    html_file.write_text(
        f'<script type="application/ld+json">{json.dumps(payload)}</script>',
        encoding="utf-8",
    )

    with caplog.at_level("WARNING", logger="docbuild.tasks.metadata.prebuilt"):
        result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    doc = result["docs"][0]
    assert doc["title"] == "SUSE Security Admission Controller"
    assert doc["dateModified"] is None
    assert doc["description"] == "Test description for admission controller."
    assert result["tasks"] == ["Rancher"]
    assert result["products"][0]["versions"] == ["v2.16"]
    assert "Invalid date format" in caplog.text


def test_extract_prebuilt_preserves_valid_nested_fields(
    tmp_path: Path, mock_deliverable: Deliverable
) -> None:
    """An invalid entity property does not discard its name or version."""
    html_file = tmp_path / "admission-controller/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    payload = {
        "mentions": [
            {"name": "Rancher", "softwareVersion": "v2.16", "url": 42},
            {"name": "Other", "softwareVersion": "v1"},
        ]
    }
    html_file.write_text(
        f'<script type="application/ld+json">{json.dumps(payload)}</script>',
        encoding="utf-8",
    )

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result["tasks"] == ["Rancher", "Other"]
    assert result["products"][0]["versions"] == ["v2.16", "v1"]


def test_extract_prebuilt_preserves_entity_precedence_on_invalid_metadata(
    tmp_path: Path, mock_deliverable: Deliverable
) -> None:
    """An unrelated invalid field does not change about/mentions precedence."""
    html_file = tmp_path / "admission-controller/latest/en/index.html"
    html_file.parent.mkdir(parents=True)
    payload = {
        "author": {"name": 42},
        "about": {"@type": "Thing"},
        "mentions": [{"name": "Rancher"}],
    }
    html_file.write_text(
        f'<script type="application/ld+json">{json.dumps(payload)}</script>',
        encoding="utf-8",
    )

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result["tasks"] == []


def test_extract_prebuilt_metadata_missing_html(tmp_path: Path, mock_deliverable: Deliverable):
    """Test extraction gracefully handles missing HTML files."""
    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result["isGated"] is True
    assert result["category"] == "cloud-native"

    doc = result["docs"][0]
    # Should fall back to the XML description since HTML is missing
    assert doc["description"] == "Test description for admission controller."
    assert doc["format"]["html"] == "/admission-controller/latest/en/index.html"
    assert doc["title"] == "SUSE Security Admission Controller"
    assert doc["dateModified"] is None or "T" not in doc["dateModified"]
    assert result["tasks"] == []


def test_extract_prebuilt_metadata_no_json_ld(tmp_path: Path, mock_deliverable: Deliverable):
    """Test extraction gracefully handles HTML files missing the JSON-LD tag."""
    html_dir = tmp_path / "en-us" / "admission-controller" / "latest" / "en"
    html_dir.mkdir(parents=True)
    html_file = html_dir / "index.html"

    html_file.write_text("<html><head><title>Test</title></head></html>", encoding="utf-8")

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    doc = result["docs"][0]
    assert doc["title"] == "SUSE Security Admission Controller"
    assert doc["dateModified"] is None or "T" not in doc["dateModified"]
    assert result["tasks"] == []


def test_extract_prebuilt_metadata_malformed_json_ld(tmp_path: Path, mock_deliverable: Deliverable):
    """Test extraction gracefully handles malformed JSON-LD."""
    html_dir = tmp_path / "en-us" / "admission-controller" / "latest" / "en"
    html_dir.mkdir(parents=True)
    html_file = html_dir / "index.html"

    # Malformed JSON with a trailing comma
    malformed_json_payload = '''
    {
        "@context": "https://schema.org",
        "headline": "This JSON is broken",
    }
    '''

    html_file.write_text(
        f'''
        <html><head>
            <script type="application/ld+json">
            {malformed_json_payload}
            </script>
        </head><body>Test</body></html>
        ''',
        encoding="utf-8"
    )

    result = extract_prebuilt_metadata(mock_deliverable, tmp_path)

    assert result is not None
    doc = result["docs"][0]
    # Check that it safely fell back to XML values
    assert doc["title"] == "SUSE Security Admission Controller"
    assert result["tasks"] == []

def test_extract_prebuilt_description_whitespace_normalization(tmp_path: Path):
    """Test that description text with messy whitespace is normalized."""
    xml_content = b"""
    <portal schemaversion="7.0">
        <product id="cloudnative">
            <name>Test Product</name>
            <docset id="test-docset" path="test-docset">
              <resources>
                <locale lang="en-us">
                  <deliverable id="test-id">
                      <prebuilt>
                          <title>Test Title</title>
                          <url format="html" href="/index.html"/>
                          <descriptions>
                            <desc lang="en-us">
                                <p>Hello troubleshooting!  </p>
                                <p>
                                  Second line
                                    with lots of
                                      whitespace.
                                </p>
                            </desc>
                          </descriptions>
                      </prebuilt>
                  </deliverable>
                </locale>
              </resources>
            </docset>
        </product>
    </portal>
    """
    root = etree.fromstring(xml_content)
    node = root.xpath("//deliverable")[0]
    deliverable = Deliverable(node)

    # We don't need a real HTML file for this test, so pass a dummy path
    result = extract_prebuilt_metadata(deliverable, tmp_path)

    doc = result["docs"][0]
    expected_description = "Hello troubleshooting! Second line with lots of whitespace."
    assert doc["description"] == expected_description


def test_read_json_ld_propagates_filesystem_failure(tmp_path):
    """A broken filesystem read must reach the build failure policy."""
    with pytest.raises(IsADirectoryError):
        read_json_ld(tmp_path)


@pytest.mark.parametrize(
    "payload",
    [
        b'{"inLanguage":"zz-zz"}',
        b'{"inLanguage":42}',
        b'{"headline":"\xff"}',
        b"{",
        b"[]",
    ],
)
async def test_build_rejects_invalid_prebuilt_metadata(
    tmp_path, mock_deliverable, payload
):
    """Malformed input fails one worker without accepting stale metadata."""
    from docbuild.tasks.metadata.runner import (
        BuildMetadata,
        _process_single_deliverable,
    )

    d = mock_deliverable
    etree.SubElement(d.xml.node.getparent(), "branch").text = "main"
    html = tmp_path / d.xml.prebuilt_html_url.lstrip("/")
    html.parent.mkdir(parents=True)
    html.write_bytes(b'<script type="application/ld+json">' + payload + b"</script>")
    metadata = BuildMetadata()
    ok, _ = await _process_single_deliverable(
        d,
        repo_dir=tmp_path,
        tmp_repo_dir=tmp_path,
        meta_cache_dir=tmp_path,
        prebuilt_dir=tmp_path,
        dapsmetatmpl="",
        daps_list_srcfiles_tmpl="",
        skip_repo_update=True,
        env_config_hash="",
        build_metadata=metadata,
    )
    assert not ok
    assert "Invalid prebuilt metadata" in metadata.failures[d.full_id][1]
    assert not metadata.documents


@pytest.mark.parametrize("stale", [False, True])
async def test_prebuilt_htm_uses_manifest_path(tmp_path, mock_deliverable, stale):
    from docbuild.tasks.metadata.manifest import metadata_path
    from docbuild.tasks.metadata.runner import (
        BuildMetadata,
        _process_single_deliverable,
    )

    d = mock_deliverable
    etree.SubElement(d.xml.node.getparent(), "branch").text = "main"
    d.xml.node.find("prebuilt/url").set("href", "/guide.htm")
    (tmp_path / "guide.htm").write_text(
        '<script type="application/ld+json">{"headline":"New guide"}</script>'
    )
    path = metadata_path(d, tmp_path)
    assert path.name == "guide.json"
    if stale:
        path.parent.mkdir(parents=True)
        path.write_text(
            '{"docs":[{"title":"Stale","lang":"en-us","format":{"html":"/old/"}}]}'
        )
    metadata = BuildMetadata()
    ok, _ = await _process_single_deliverable(
        d,
        repo_dir=tmp_path,
        tmp_repo_dir=tmp_path,
        meta_cache_dir=tmp_path,
        prebuilt_dir=tmp_path,
        dapsmetatmpl="",
        daps_list_srcfiles_tmpl="",
        skip_repo_update=True,
        env_config_hash="",
        build_metadata=metadata,
    )
    assert ok
    assert metadata.documents[d.full_id].docs[0].title == "New guide"
    assert json.loads(path.read_text())["docs"][0]["title"] == "New guide"
