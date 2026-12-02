"""Deliverable path generation tests."""

import pytest

from docbuild.models.deliverable import Deliverable
from docbuild.models.metadata import Metadata


def test_relpath(first_deliverable: Deliverable) -> None:
    assert first_deliverable.paths.relpath == "en-us/sles/15-SP6"


def test_zip_path(first_deliverable: Deliverable) -> None:
    assert first_deliverable.paths.zip_path == "en-us/sles/15-SP6/sles-15-SP6-en-us.zip"


def test_html_path(first_deliverable: Deliverable) -> None:
    assert first_deliverable.paths.html_path == "/sles/15-SP6/html/SLES-administration/"


def test_singlehtml_path(first_deliverable: Deliverable) -> None:
    assert (
        first_deliverable.paths.singlehtml_path
        == "/sles/15-SP6/single-html/SLES-administration/"
    )


@pytest.mark.parametrize(
    ("lang", "expected_path"),
    [
        ("en-us", "/sles/15-SP6/pdf/SLES-administration_en.pdf"),
        ("de-de", "/de-de/sles/15-SP6/pdf/SLES-administration_de.pdf"),
        ("pt-br", "/pt-br/sles/15-SP6/pdf/SLES-administration_pt_br.pdf"),
        ("zh-cn", "/zh-cn/sles/15-SP6/pdf/SLES-administration_zh_cn.pdf"),
    ],
)
def test_pdf_path(lang, expected_path, deliverable_from_xml_factory):
    """Verify the generated PDF path conforms to the language suffix rules."""
    deliverable = deliverable_from_xml_factory(
        '<deliverable><dc file="DC-SLES-administration"/></deliverable>',
        lang=lang,
    )
    assert deliverable.paths.pdf_path == expected_path


@pytest.mark.parametrize(
    ("dcfile", "name"),
    [
        ("DC-SLES-administration", "SLES-administration"),
        ("DC-Container-guide", "Container-guide"),
        ("DC-Deployment", "Deployment"),
    ],
)
def test_paths_remove_only_dc_prefix(dcfile, name, deliverable_from_xml_factory):
    """Only the ``DC-`` prefix is removed, not the next C or D (issue #841)."""
    deliverable = deliverable_from_xml_factory(
        f'<deliverable><dc file="{dcfile}"/></deliverable>',
        lang="en-us",
    )
    assert deliverable.xml.basefile == name
    assert deliverable.paths.html_path == f"/sles/15-SP6/html/{name}/"
    assert deliverable.paths.pdf_path == f"/sles/15-SP6/pdf/{name}_en.pdf"


def test_html_path_with_meta_rootid(first_de_deliverable: Deliverable) -> None:
    first_de_deliverable.meta = Metadata(rootid="foo")
    assert first_de_deliverable.paths.html_path == "/de-de/sles/15-SP6/html/foo/"


def test_base_format_path_missing_dcfile_raises(
    first_prebuilt_deliverable: Deliverable,
) -> None:
    """Test that a ValueError is raised when trying to generate a path without a DC file."""
    with pytest.raises(ValueError, match="No DC filename found for path generation"):
        _ = first_prebuilt_deliverable.paths.base_format_path("html")


def test_base_format_path_with_meta_missing_rootid(
    first_deliverable: Deliverable, meta_without_rootid: Metadata
) -> None:
    """Test path fallback when meta is present but missing a rootid."""
    first_deliverable.meta = meta_without_rootid
    assert first_deliverable.paths.html_path == "/sles/15-SP6/html/SLES-administration/"


def test_pdf_path_missing_dcfile_raises(
    first_prebuilt_deliverable: Deliverable,
) -> None:
    """Test that a ValueError is raised when trying to generate a PDF path without a DC file."""
    with pytest.raises(ValueError, match="No DC filename found for PDF path generation"):
        _ = first_prebuilt_deliverable.paths.pdf_path


def test_paths_repr(
    first_deliverable: Deliverable, meta_without_rootid: Metadata
) -> None:
    """Test the string representation of DeliverablePaths."""
    first_deliverable.meta = meta_without_rootid
    representation = repr(first_deliverable.paths)
    assert representation.startswith("DeliverablePaths(xml=(")
    assert "meta=" in representation
