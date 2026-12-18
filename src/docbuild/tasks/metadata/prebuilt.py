"""Extractor for prebuilt (Antora) deliverable metadata.

A prebuilt deliverable has ``type="prebuilt"`` in the portal config. It is
built outside of docbuild, for example with Antora, so the metadata step
cannot run DAPS for it. Instead, it reads the JSON-LD block from the
prebuilt HTML file and fills the same metadata structure as for a DAPS
deliverable.

The main function is
:func:`~docbuild.tasks.metadata.prebuilt.extract_prebuilt_metadata`.
It uses these helpers:

* :func:`~docbuild.tasks.metadata.prebuilt.find_html_path` finds the HTML
  file in the prebuilt directory.
* :func:`~docbuild.tasks.metadata.prebuilt.read_json_ld` reads the JSON-LD
  block from the HTML.
* :func:`~docbuild.tasks.metadata.prebuilt.extract_entities` gets the tasks
  and products from the JSON-LD.
"""

import datetime
import json
import logging
from pathlib import Path
import re
from typing import Any

from pydantic import ValidationError

from docbuild.models.deliverable import Deliverable
from docbuild.models.json_ld import (
    JsonLD,
    JsonLDSoftwareApplication,
    JsonLDThing,
    likely_misspelled_json_ld_fields,
)
from docbuild.models.language import LanguageCode
from docbuild.utils.pydantic import valid_model_fields

log = logging.getLogger(__name__)


def find_html_path(prebuilt_dir: Path, deliverable: Deliverable, html_url: str) -> Path | None:
    """Attempt to find the prebuilt HTML file in multiple candidate paths.

    The relative path is tried directly below ``prebuilt_dir``, then below
    the language directories of the deliverable, for example ``de-de`` and
    ``de``, and at last below ``en`` and ``en-us``. The first path that
    exists is used.

    :param prebuilt_dir: The directory that holds the prebuilt files.
    :param deliverable: The prebuilt deliverable. Its language selects the
        language directories.
    :param html_url: The relative path of the HTML file from the
        ``<url format="html">`` element in the portal config, for example
        ``/suma/5.0/en/suse-manager/retail/retail-overview.html``.
        The leading ``/`` is removed, so the path is relative to
        ``prebuilt_dir``.
    :return: The first candidate path that exists, or ``None`` if
        ``html_url`` is empty or no candidate path exists.
    """
    if not html_url:
        return None

    clean_url = html_url.lstrip("/")

    # Use LanguageCode object and wrap in str() - Pylance type-checking
    lang_str: str = deliverable.xml.lang.language
    short_lang: str = deliverable.xml.lang.lang

    # Create raw list, then deduplicate while preserving order using dict.fromkeys()
    raw_candidates = [
        prebuilt_dir / clean_url,
        prebuilt_dir / lang_str / clean_url,
        prebuilt_dir / short_lang / clean_url,
        prebuilt_dir / "en" / clean_url,
        prebuilt_dir / "en-us" / clean_url,
    ]
    candidates = list(dict.fromkeys(raw_candidates))

    for candidate in candidates:
        if candidate.exists():
            return candidate

    log.warning(
        "Prebuilt HTML file not found in any candidate path for %s; tried: %s",
        html_url,
        ", ".join(str(c) for c in candidates),
    )
    return None


def read_json_ld(
    html_source: Path | str | None,
    *,
    source_path: Path | None = None,
    validate_output: bool = False,
) -> dict[str, Any]:
    """Read and parse the JSON-LD block from an HTML file path or raw HTML string.

    Only the first 5000 characters are searched, so the
    ``<script type="application/ld+json">`` block must be near the start,
    for example in the ``<head>``.

    :param html_source: The path of the HTML file, or the HTML content as
        a string.
    :param source_path: The path that log messages show when
        ``html_source`` is a string.
    :param validate_output: Reject malformed JSON-LD and invalid languages in builds.
    :return: The parsed JSON-LD data. If there is no source, no JSON-LD
        block, or the block is not valid JSON, an empty dictionary.

    >>> read_json_ld('<script type="application/ld+json">{"headline": "Install"}</script>')
    {'headline': 'Install'}
    >>> read_json_ld("<p>No JSON-LD here</p>")
    {}
    """
    if not html_source:
        return {}

    source = html_source if isinstance(html_source, Path) else source_path or "HTML content"
    try:
        if isinstance(html_source, Path):
            with open(html_source, encoding="utf-8") as f:
                content = f.read(5000)
        else:
            content = html_source[:5000]

        match = re.search(
            r'<script\s+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
            content,
            re.IGNORECASE | re.DOTALL,
        )

        if match:
            data = json.loads(match.group(1))
            if validate_output and not isinstance(data, dict):
                raise json.JSONDecodeError(
                    "Expected a JSON-LD object", match.group(1), 0
                )
            if validate_output:
                for key in ("inLanguage", "in_language"):
                    if key in data:
                        LanguageCode(language=data[key])
            return data
        log.debug("No JSON-LD block found in %s", source)

    except (json.JSONDecodeError, UnicodeDecodeError, FileNotFoundError) as e:
        if validate_output and not isinstance(e, FileNotFoundError):
            raise
        log.debug("Failed to parse JSON-LD from %s: %s", source, e)

    return {}


def extract_entities(json_ld: dict[str, Any] | None, prod_title: str) -> tuple[list[str], list[dict[str, Any]]]:
    """Extract tasks and products from the JSON-LD entities.

    The entities are taken from the ``about`` key of the JSON-LD data, or
    from ``mentions`` if ``about`` is missing. Each entity with a ``name``
    becomes a task, and each ``softwareVersion`` becomes a version of the
    product.

    :param json_ld: The parsed JSON-LD data, or ``None``.
    :param prod_title: The title of the product. If it is empty, no
        product is returned.
    :return: A tuple with the list of task names and the list of products.
        A product is a dictionary with ``name`` and ``versions``.

    >>> extract_entities(
    ...     {"about": [{"name": "Install", "softwareVersion": "2.9"}]},
    ...     "SUSE Rancher Prime",
    ... )
    (['Install'], [{'name': 'SUSE Rancher Prime', 'versions': ['2.9']}])
    >>> extract_entities(None, "")
    ([], [])
    """
    if not json_ld or not isinstance(json_ld, dict):
        entities = []
    else:
        entities = json_ld.get("about") or json_ld.get("mentions") or []

    if isinstance(entities, dict):
        entities = [entities]

    tasks = []
    versions = []
    for entity in entities:
        if isinstance(entity, dict):
            if name := entity.get("name"):
                tasks.append(name)
            if version := entity.get("softwareVersion"):
                versions.append(version)

    products = []
    if prod_title:
        products.append({
            "name": prod_title,
            "versions": versions
        })

    return tasks, products


def _prebuilt_projection(data: dict[str, Any]) -> JsonLD:
    fields = valid_model_fields(
        JsonLD, data, ("headline", "in_language", "date_modified")
    )
    names = ("about",) if data.get("about") else ("mentions",)
    for name in names:
        value = data.get(name)
        if isinstance(value, dict):
            entity_model = (
                JsonLDSoftwareApplication
                if "softwareVersion" in value or "software_version" in value
                else JsonLDThing
            )
            entity_fields = (
                ("name", "software_version")
                if entity_model is JsonLDSoftwareApplication
                else ("name",)
            )
            fields[name] = valid_model_fields(
                entity_model, value, entity_fields
            )
        elif isinstance(value, list):
            entities = []
            for item in value:
                if not isinstance(item, dict):
                    continue
                entity_model = (
                    JsonLDSoftwareApplication
                    if "softwareVersion" in item or "software_version" in item
                    else JsonLDThing
                )
                entity_fields = (
                    ("name", "software_version")
                    if entity_model is JsonLDSoftwareApplication
                    else ("name",)
                )
                entities.append(
                    valid_model_fields(entity_model, item, entity_fields)
                )
            fields[name] = entities
    return JsonLD.model_validate(fields)


def extract_prebuilt_metadata(
    deliverable: Deliverable, prebuilt_dir: Path, *, validate_output: bool = False
) -> dict[str, Any]:
    """Extract metadata for a prebuilt (Antora) deliverable.

    The result has the same structure as the metadata of a DAPS
    deliverable. Values from the JSON-LD block of the HTML file come
    first; the portal config fills the rest:

    * The language comes from ``inLanguage``, or from the deliverable.
    * The title comes from ``headline``, or from the prebuilt title.
    * The date comes from ``dateModified``. Only the date part is kept, and
      an invalid date becomes ``None``.
    * The ``html`` format is the relative path of the HTML file. The
      ``pdf`` format is only added if the portal config has a
      ``<url format="pdf">`` for the deliverable.

    :param deliverable: The prebuilt deliverable.
    :param prebuilt_dir: The directory that holds the prebuilt files.
    :param validate_output: Report invalid input to the integrated build worker.
    :return: A dictionary with the keys ``productname``, ``acronym``,
        ``version``, ``docs``, ``tasks``, ``products``, ``docTypes``,
        ``isGated``, ``rank`` and ``category``. The ``docs`` list holds one
        entry with the keys ``lang``, ``default``, ``title``, ``subtitle``,
        ``description``, ``dcfile``, ``rootid``, ``format`` and
        ``dateModified``.
    """
    html_url = deliverable.xml.prebuilt_html_url

    # Pass deliverable so it can search translated directories
    html_path = find_html_path(prebuilt_dir, deliverable, html_url)
    raw_json_ld = read_json_ld(html_path, validate_output=validate_output)
    if not isinstance(raw_json_ld, dict):
        raw_json_ld = {}
    try:
        json_ld = JsonLD.model_validate(raw_json_ld)
    except ValidationError as exc:
        for error in exc.errors():
            location = error["loc"]
            if location and location[0] in {"dateModified", "date_modified"}:
                log.warning(
                    "Invalid date format '%s' in JSON-LD for %s. Falling back to None.",
                    raw_json_ld.get(location[0]),
                    html_url,
                )
            else:
                path = ".".join(str(part) for part in location)
                log.warning(
                    "Invalid JSON-LD field %s in %s: %s",
                    path, html_path, error["msg"],
                )
        json_ld = _prebuilt_projection(raw_json_ld)
    field_typos = likely_misspelled_json_ld_fields(raw_json_ld)
    if field_typos:
        log.warning(
            "Possible JSON-LD field typo(s) %s in %s",
            ", ".join(f"{path} (did you mean {name}?)" for path, name in field_typos),
            html_path,
        )

    in_language = json_ld.in_language or str(deliverable.xml.lang)
    lang_code = LanguageCode(language=in_language).language
    is_default = (lang_code == "en-us")

    date_modified_raw = json_ld.date_modified
    date_modified = date_modified_raw.strip() if date_modified_raw else None

    if date_modified:
        if "T" in date_modified:
            date_modified = date_modified.split("T")[0]

        try:
            # Strictly validate that it matches YYYY-MM-DD
            datetime.date.fromisoformat(date_modified)
        except ValueError:
            log.warning(
                "Invalid date format '%s' in JSON-LD for %s. Falling back to None.",
                date_modified,
                html_url
            )
            date_modified = None

    headline = json_ld.headline
    tasks, products = extract_entities(
        json_ld.model_dump(by_alias=True, exclude_none=True),
        deliverable.xml.prebuilt_title,
    )

    # Extract text from the first valid local description
    desc_text = next(
        (' '.join(node.xpath("string()").split()) for node in deliverable.xml.local_desc()),
        ""
    )

    # Build format dict dynamically so we don't include empty 'pdf' keys
    fmt = {"html": html_url}
    if pdf_url := deliverable.xml.prebuilt_pdf_url:
        fmt["pdf"] = pdf_url

    raw_data = {
        "productname": deliverable.xml.productname or "SUSE Rancher Prime",
        "acronym": deliverable.xml.acronym or "",
        "version": deliverable.xml.docset_version or "",
        "docs": [
            {
                "lang": lang_code,
                "default": is_default,
                "title": headline or deliverable.xml.prebuilt_title,
                "subtitle": "",
                "description": desc_text,
                "dcfile": deliverable.xml.dcfile or deliverable.xml.target_id or "",
                "rootid": deliverable.xml.target_id or "",
                "format": fmt,
                "dateModified": date_modified
            }
        ],
        "tasks": tasks,
        "products": products,
        "docTypes": [],
        "isGated": deliverable.xml.is_gated,
        "rank": "",
        "category": deliverable.xml.categoryid or ""
    }

    return raw_data
