"""Deliverable collection helpers for metadata processing."""

from collections.abc import Collection, Iterable, Iterator, Sequence
import logging

from lxml import etree

from docbuild.constants import DEFAULT_LANG, XML_ID
from docbuild.models.deliverable import Deliverable
from docbuild.models.doctype import Doctype

log = logging.getLogger(__name__)


def matched_deliverable_selectors(
    deliverable: Deliverable,
    selectors: Collection[str],
) -> set[str]:
    """Return the subset of ``selectors`` matching ``deliverable``.

    DAPS (DC) deliverables (and xrefs targeting them) match by ``xml:id``,
    ``target_id`` (xref ``linkend``), or ``dcfile``. Prebuilt deliverables
    match by ``xml:id`` or ``target_id`` only.

    :param deliverable: Deliverable to inspect.
    :param selectors: Requested deliverable IDs or DC filenames.
    :return: Selectors that match ``deliverable``.
    """
    if not selectors:
        return set()
    candidates: set[str] = set()
    if deliverable.xml.xml_id:
        candidates.add(deliverable.xml.xml_id)
    if deliverable.xml.target_id:
        candidates.add(deliverable.xml.target_id)
    if not deliverable.xml.is_prebuilt and deliverable.xml.dcfile:
        candidates.add(deliverable.xml.dcfile)
    return candidates.intersection(selectors)


def deliverable_matches_selectors(
    deliverable: Deliverable,
    selectors: Collection[str],
) -> bool:
    """Return True if ``selectors`` is empty or matches ``deliverable``."""
    return not selectors or bool(matched_deliverable_selectors(deliverable, selectors))


def find_missing_deliverables(
    deliverables: Iterable[Deliverable],
    selectors: Sequence[str],
) -> list[str]:
    """Return requested deliverable selectors not matched by ``deliverables``.

    :param deliverables: Candidate deliverables in the matched scope.
    :param selectors: Requested deliverable IDs or DC filenames.
    :return: Unmatched selectors in input order.
    """
    if not selectors:
        return []
    matched: set[str] = set()
    for deliverable in deliverables:
        matched.update(matched_deliverable_selectors(deliverable, selectors))
    return [selector for selector in selectors if selector not in matched]


def get_deliverable_from_doctype(
    root: etree._ElementTree,
    doctype: Doctype,
) -> Iterator[Deliverable]:
    """Get deliverable from doctype.

    Each locale that defines ``<deliverable>`` elements uses its own list. A
    non-default locale without any inherits the default-language blueprint
    instead. Inherited entries are added to the locale element in ``root`` as
    synthetic ``<deliverable>`` nodes, which is a side effect on ``root``.

    When ``doctype.deliverables`` is non-empty, only matching deliverables are
    yielded.

    :param root: The stitched XML node containing configuration.
    :param doctype: The Doctype object to process.
    :return: An iterator of deliverables for the given doctype.
    """
    languages = root.getroot().xpath(f"./{doctype.xpath()}")
    selectors = set(doctype.deliverables)

    for language in languages:
        nodes = language.findall("deliverable")
        if nodes:
            deliverables: Iterator[Deliverable] = (Deliverable(node) for node in nodes)
        elif not is_default_lang(language):
            deliverables = inherit_default_blueprint(language)
        else:
            continue

        for deliverable in deliverables:
            if deliverable_matches_selectors(deliverable, selectors):
                yield deliverable


def is_default_lang(language: etree._Element) -> bool:
    """Return True if the locale element is for a default language."""
    return language.attrib.get("lang") == DEFAULT_LANG


def inherit_default_blueprint(language: etree._Element) -> Iterator[Deliverable]:
    """Create deliverables for ``language`` from the default-language blueprint.

    Each blueprint deliverable becomes a synthetic ``<deliverable>`` with an
    ``<xref>`` to it, appended to ``language`` so that the docset and product
    ancestors resolve.

    :param language: The non-default locale element with no deliverables.
    :return: The synthetic deliverables, or an empty list if there is no blueprint.
    """
    lang_code = language.get("lang")
    default_lang = DEFAULT_LANG
    default_locale = language.getparent().find(f"locale[@lang='{default_lang}']")
    if default_locale is None:
        return

    for blueprint in default_locale.findall("deliverable"):
        blueprint_id = blueprint.get(XML_ID)
        if not blueprint_id:
            # Make the warning actionable for the user
            dc_node = blueprint.find("dc")
            dc_file = dc_node.get("file") if dc_node is not None else "Unknown"
            line_no = blueprint.sourceline or "unknown"
            log.info(
                "Skipping blueprint deliverable without xml:id (dc file: '%s', line: %s)",
                dc_file,
                line_no,
            )
            continue

        synth_node = etree.Element("deliverable")
        synth_node.append(etree.Element("xref", linkend=blueprint_id))
        language.append(synth_node)

        log.info(
            "Inherited blueprint deliverable '%s' for empty locale '%s'",
            blueprint_id,
            lang_code,
        )
        yield Deliverable(synth_node)
