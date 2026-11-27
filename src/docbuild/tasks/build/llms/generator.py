"""Orchestrator for generating LLMs Markdown from HTML builds."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
import fnmatch
import json
import logging
import os
from pathlib import Path

from aiostream import pipe, stream
from justhtml import JustHTML
from pydantic import ValidationError
from rich.markup import escape as rich_escape
import yaml

from docbuild.cli.console import console_err
from docbuild.cli.message import WARNING
from docbuild.config.app import normalize_runtime_placeholders
from docbuild.models.deliverable import Deliverable
from docbuild.models.json_ld import JsonLD
from docbuild.models.product import Product, ProductCatalog
from docbuild.notifications import record_failure
from docbuild.tasks.build.llms.core import (
    clean_and_convert,
    collect_fragment_targets,
    collect_link_fragments,
    inject_llms_links,
    is_main_html_doc,
)
from docbuild.tasks.build.llms.dom import get_attrs
from docbuild.utils.merge import merge_and_deduplicate_lists

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LinkContext:
    """Cross-source fragments for generated Markdown links."""

    heading_fragments: dict[Path, dict[str, str]]
    anchor_ids: dict[Path, set[str]]


EXPECTED_LD_FIELDS = tuple(
    field.alias or field_name
    for field_name, field in JsonLD.model_fields.items()
)


def warn_metadata(msg: str) -> None:
    """Log a metadata warning and print it with a Rich WARNING label."""
    log.warning(msg)
    console_err.print(WARNING.render(console=console_err), rich_escape(msg))


def extract_json_ld(
    html_content: str | JustHTML,
    html_file: Path,
    fallback_description: str = "",
) -> JsonLD | None:
    """Extract and validate JSON-LD metadata from an HTML document."""
    doc = (
        html_content
        if isinstance(html_content, JustHTML)
        else JustHTML(html_content, sanitize=False)
    )
    ld_script = doc.query_one('script[type="application/ld+json"]')
    raw_json = ld_script.to_text(strip=True) if ld_script else ""
    if not raw_json:
        warn_metadata(f"No JSON-LD block found in {html_file}")
        return None

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        warn_metadata(f"Invalid JSON-LD in {html_file}: {exc}")
        return None

    if not isinstance(parsed, dict):
        warn_metadata(f"JSON-LD block in {html_file} is not a JSON object.")
        return None

    try:
        metadata = JsonLD.model_validate(parsed)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(loc) for loc in err['loc'])}: {err['msg']}"
            for err in exc.errors()
        )
        warn_metadata(f"Invalid JSON-LD fields in {html_file}: {details}")
        return None

    dumped = metadata.model_dump(by_alias=True)
    missing_fields = [
        field
        for field in EXPECTED_LD_FIELDS
        if not dumped.get(field)
        and not (field == "description" and fallback_description)
    ]
    if missing_fields:
        warn_metadata(
            f"Missing JSON-LD field(s) {', '.join(missing_fields)} in {html_file}"
        )

    return metadata


def extract_meta_description(html_content: str | JustHTML) -> str:
    """Return the non-empty HTML meta description, if present."""
    doc = (
        html_content
        if isinstance(html_content, JustHTML)
        else JustHTML(html_content, sanitize=False)
    )
    for meta in doc.query("meta"):
        attrs = get_attrs(meta)
        if attrs.get("name", "").strip().lower() == "description":
            description = attrs.get("content", "").strip()
            if description:
                return description
    return ""


def resolve_document_title(
    html_content: str | JustHTML,
    title: str | None,
    fallback_title: str,
) -> str:
    """Resolve malformed metadata titles while preserving valid titles."""
    if not title or not title.strip():
        return fallback_title

    if not title.strip().startswith("|"):
        return title

    doc = (
        html_content
        if isinstance(html_content, JustHTML)
        else JustHTML(html_content, sanitize=False)
    )

    for selector in ("main h1", "h1"):
        heading = doc.query_one(selector)
        if heading is not None:
            heading_text = heading.to_text(strip=True).strip()
            if heading_text and not heading_text.startswith("|"):
                return heading_text

    return fallback_title


def resolve_product_name(
    acronym: str,
    catalog: ProductCatalog | None = None,
) -> str:
    """Resolve a product acronym (e.g. 'sles') to its full display name."""
    if catalog is not None and (entry := catalog.get(acronym)) is not None:
        return entry.name
    try:
        return str(Product(acronym))
    except ValueError:
        return acronym


def clean_xml_str(value: object) -> str:
    """Return a normalized XML field string, treating ``'unknown'`` as empty.

    :param value: Raw XML attribute or language object.
    :returns: Normalized string value, or an empty string if unset.
    """
    text = getattr(value, "language", value)
    return text if isinstance(text, str) and text != "unknown" else ""


def extract_target_placeholders(
    target_parts: tuple[str, ...], target_dir_dyn: str | None = None
) -> tuple[str, str, str]:
    """Extract language, product, and docset segments from target parts.

    :param target_parts: Path segments corresponding to the target directory.
    :param target_dir_dyn: Target directory template, or ``None`` to assume
        ``{{lang}}/{{product}}/{{docset}}``.
    :returns: Tuple of ``(lang, product, docset)`` values.
    """
    template = (
        "{{lang}}/{{product}}/{{docset}}"
        if target_dir_dyn is None
        else target_dir_dyn
    )
    template_parts = Path(
        normalize_runtime_placeholders(template).strip("/")
    ).parts

    if len(target_parts) != len(template_parts):
        return "", "", ""

    values = dict(zip(template_parts, target_parts, strict=True))
    return (
        values.get("{lang}", ""),
        values.get("{product}", ""),
        values.get("{docset}", ""),
    )


def extract_path_components(
    target_rel_dir: Path,
    html_output_rel_path: Path,
    target_dir_dyn: str | None = None,
    xml_deliverable: str = "",
) -> tuple[str, str, str, str, Path, Path]:
    """Extract path-derived placeholders and page paths from an HTML path.

    :param target_rel_dir: Target directory relative to the configured base
        directory, matching ``target_dir_dyn``.
    :param html_output_rel_path: HTML file path relative to the format directory.
    :param target_dir_dyn: Template used to build the target directory, or
        ``None`` to assume ``{{lang}}/{{product}}/{{docset}}``.
    :param xml_deliverable: Expected deliverable directory name. When empty,
        the first path segment is treated as the deliverable directory if the
        path has at least two segments.
    :returns: Tuple of ``(lang, product, docset, path_deliverable,
        page_with_deliv, page_after_deliv)``.
    """
    lang, product, docset = extract_target_placeholders(
        target_rel_dir.parts, target_dir_dyn
    )
    parts = html_output_rel_path.parts

    if len(parts) >= 2 and (
        not xml_deliverable or parts[0] == xml_deliverable
    ):
        deliv = parts[0]
        remainder = parts[1:]
        # Strip nested prefix when it repeats the deliverable name
        # (e.g. DELIV/html/DELIV/index.html -> DELIV + index.html)
        if len(remainder) >= 2 and remainder[0] == "html" and remainder[1] == deliv:
            remainder = remainder[2:]
        elif len(remainder) >= 1 and remainder[0] == deliv:
            remainder = remainder[1:]

        page_after_deliv = Path(*remainder) if remainder else Path(parts[-1])
        page_with_deliv = Path(deliv) / page_after_deliv
        return (
            lang,
            product,
            docset,
            deliv,
            page_with_deliv,
            page_after_deliv,
        )

    return lang, product, docset, "", html_output_rel_path, html_output_rel_path


def extract_xml_components(deliverable: Deliverable | None) -> tuple[str, str, str, str]:
    """Extract language, product, docset, and deliverable name from XML.

    :param deliverable: Deliverable metadata instance, or ``None``.
    :returns: Tuple of ``(lang, product, docset, deliverable_name)``.
    """
    if deliverable is None:
        return "", "", "", ""

    xml = deliverable.xml
    lang = clean_xml_str(xml.lang)
    product = clean_xml_str(xml.product_id)
    docset = clean_xml_str(xml.docset_path) or clean_xml_str(xml.docset_version)

    dcfile = clean_xml_str(xml.dcfile)
    deliverable_name = (
        dcfile.removeprefix("DC-") if dcfile else clean_xml_str(xml.target_id)
    )

    return lang, product, docset, deliverable_name


def split_html_rel_path(
    source_rel_path: Path, local_rel_path: Path
) -> tuple[Path, Path]:
    """Split a logical HTML path into target dir and format-relative path.

    :param source_rel_path: Logical path relative to ``target_base_dir``.
    :param local_rel_path: Path of the HTML file relative to ``html_dir``.
    :returns: Tuple of ``(target_rel_dir, html_output_rel_path)``.
    """
    parts = source_rel_path.parts
    if "html" not in parts:
        return Path(), local_rel_path

    html_idx = parts.index("html")
    target_rel_dir = Path(*parts[:html_idx]) if html_idx else Path()
    after_html = parts[html_idx + 1 :]
    html_output_rel_path = (
        Path(*after_html) if after_html else Path(local_rel_path.name)
    )
    return target_rel_dir, html_output_rel_path


def resolve_llms_output_rel_path(
    source_rel_path: Path,
    local_rel_path: Path,
    deliverable: Deliverable | None,
    llms_result_dir_dyn: str | None,
    target_dir_dyn: str | None = None,
    *,
    prebuilt: bool = False,
) -> Path:
    """Resolve the relative Markdown output path using ``llms_result_dir_dyn``.

    :param source_rel_path: Logical path relative to ``target_base_dir``.
    :param local_rel_path: Path of the HTML file relative to ``html_dir``.
    :param deliverable: Deliverable metadata associated with the HTML build.
    :param llms_result_dir_dyn: Dynamic output path template, or ``None`` to
        preserve ``source_rel_path``.
    :param target_dir_dyn: Target directory template used for the HTML build.
    :param prebuilt: Whether the source uses the prebuilt directory layout.
    :returns: Resolved relative output path (retaining the ``.html`` suffix).
    """
    if llms_result_dir_dyn is None:
        return source_rel_path

    xml_lang, xml_product, xml_docset, xml_deliverable = extract_xml_components(
        deliverable
    )
    if prebuilt:
        parts = source_rel_path.parts
        if len(parts) < 4:
            raise ValueError(
                f"Prebuilt HTML path must start with LANG/PRODUCT/DOCSET: {source_rel_path}"
            )
        target_rel_dir = Path(*parts[:3])
        html_output_rel_path = Path(*parts[3:])
        target_dir_dyn = "{{lang}}/{{product}}/{{docset}}"
    else:
        target_rel_dir, html_output_rel_path = split_html_rel_path(
            source_rel_path, local_rel_path
        )
    (
        path_lang,
        path_product,
        path_docset,
        path_deliverable,
        page_with_deliv,
        page_after_deliv,
    ) = extract_path_components(
        target_rel_dir,
        html_output_rel_path,
        target_dir_dyn=target_dir_dyn,
        xml_deliverable=xml_deliverable,
    )

    normalized = normalize_runtime_placeholders(llms_result_dir_dyn).replace(
        "{{deliverable}}", "{deliverable}"
    )
    rendered_dir = normalized.format(
        lang=xml_lang or path_lang,
        product=xml_product or path_product,
        docset=xml_docset or path_docset,
        deliverable=path_deliverable or xml_deliverable,
    ).strip("/")

    page_rel_path = (
        page_after_deliv if "{deliverable}" in normalized else page_with_deliv
    )
    return Path(rendered_dir) / page_rel_path if rendered_dir else page_rel_path


def resolve_main_html_files(
    deliverable: Deliverable,
    html_files: Sequence[Path] | None = None,
) -> set[str]:
    """Determine main entry HTML filenames for a deliverable."""
    main_files: set[str] = {"index.html"}

    if html_files is not None and len(html_files) == 1:
        main_files.add(html_files[0].name)

    d_xml = deliverable.xml
    for sub_id in d_xml.subdeliverables:
        main_files.add(f"{sub_id}.html")

    prebuilt_url = d_xml.resolved_prebuilt_html_url
    if prebuilt_url and prebuilt_url.endswith(".html"):
        main_files.add(Path(prebuilt_url).name)

    if d_xml.basefile:
        main_files.add(f"{d_xml.basefile}.html")

    if deliverable.meta is not None and deliverable.meta.rootid:
        main_files.add(f"{deliverable.meta.rootid}.html")

    return main_files


def is_main_html_file(
    html_file: Path,
    html_content: str | JustHTML,
    main_files: set[str] | None = None,
) -> bool:
    """Return True if *html_file* is a main entry HTML page."""
    if html_file.name == "index.html":
        return True
    if main_files is not None and html_file.name in main_files:
        return True
    doc = (
        html_content
        if isinstance(html_content, JustHTML)
        else JustHTML(html_content, sanitize=False)
    )
    return is_main_html_doc(doc)


def preserve_symlink(
    html_file: Path,
    llms_dest: Path,
    output_rel_path: Path,
    generated_markdown_paths: dict[Path, Path],
) -> None:
    """Preserve an HTML symlink as a link to its generated Markdown target."""
    target_markdown_path = generated_markdown_paths.get(html_file.resolve())
    if target_markdown_path is None:
        log.warning("Cannot preserve symlink without generated target: %s", html_file)
        return

    dest_link = llms_dest / output_rel_path
    dest_link.parent.mkdir(parents=True, exist_ok=True)

    stale_md = llms_dest / output_rel_path.with_suffix(".md")
    for path_to_clean in {dest_link, stale_md}:
        if path_to_clean.is_symlink() or path_to_clean.exists():
            path_to_clean.unlink()

    md_target = os.path.relpath(
        llms_dest / target_markdown_path, dest_link.parent
    )
    try:
        dest_link.symlink_to(md_target)
        log.debug("Preserved symlink %s -> %s", dest_link, md_target)
    except OSError as e:
        log.warning("Failed to create symlink %s -> %s: %s", dest_link, md_target, e)


def write_updated_html(html_file: Path, updated_html: str | None) -> None:
    """Write updated HTML when link injection was requested."""
    if updated_html is not None:
        html_file.write_text(updated_html, encoding="utf-8")


def build_frontmatter(
    html_file: Path,
    html_content: str | JustHTML,
    full_rel_path: Path,
    static_title: str,
    categories: list[str] | None = None,
    catalog: ProductCatalog | None = None,
) -> dict[str, object]:
    """Build YAML frontmatter metadata for a generated Markdown document."""
    meta_description = extract_meta_description(html_content)
    ld_data = extract_json_ld(html_content, html_file, meta_description)

    frontmatter: dict[str, object] = {
        "title": static_title,
        "description": meta_description,
    }
    if categories:
        frontmatter["categories"] = categories

    # Dynamically extract product and version from the logical file path
    # (Format: en-us/sles/16.1/html/...)
    path_parts = full_rel_path.parts
    if len(path_parts) > 3 and path_parts[3] == "html":
        frontmatter["product"] = resolve_product_name(path_parts[1], catalog=catalog)
        frontmatter["version"] = path_parts[2]

    if ld_data:
        frontmatter["title"] = resolve_document_title(
            html_content,
            ld_data.name,
            static_title,
        )
        if ld_data.description:
            frontmatter["description"] = ld_data.description
        for key, value in (
            ("dateCreated", ld_data.date_created),
            ("dateModified", ld_data.date_modified),
            ("datePublished", ld_data.date_published),
        ):
            if value:
                frontmatter[key] = value

    return frontmatter


def process_single_html_file(
    html_file: Path,
    html_dir: Path,
    llms_dest: Path,
    llms_route_prefix: str,
    deliverable_route: str,
    static_title: str,
    categories: list[str] | None = None,
    only_md: bool = False,
    deliverable: Deliverable | None = None,
    llms_result_dir_dyn: str | None = None,
    target_dir_dyn: str | None = None,
    catalog: ProductCatalog | None = None,
    main_files: set[str] | None = None,
    anchor_ids: set[str] | None = None,
    generated_markdown_paths: dict[Path, Path] | None = None,
    heading_fragments: dict[Path, dict[str, str]] | None = None,
    prebuilt: bool = False,
) -> str | None:
    """Process an HTML file to generate Markdown and update HTML with link tags."""
    if not (html_file.exists() or html_file.is_symlink()):
        return None

    # Determine exact path inside the deliverable (e.g. index.html or folder/page.html)
    try:
        local_rel_path = html_file.relative_to(html_dir)
    except ValueError:
        local_rel_path = Path(html_file.name)

    # Reconstruct the absolute correct logical path (e.g. en-us/sles/16.1/html/DELIV/index.md)
    full_rel_path = Path(deliverable_route) / local_rel_path
    output_rel_path = resolve_llms_output_rel_path(
        full_rel_path,
        local_rel_path,
        deliverable,
        llms_result_dir_dyn,
        target_dir_dyn=target_dir_dyn,
        prebuilt=prebuilt,
    )

    # Preserve symlinks without re-parsing HTML content or overwriting target files
    if html_file.is_symlink():
        preserve_symlink(
            html_file, llms_dest, output_rel_path, generated_markdown_paths or {}
        )
        return None

    md_file = llms_dest / output_rel_path.with_suffix(".md")
    md_file.parent.mkdir(parents=True, exist_ok=True)

    html_content = html_file.read_text(encoding="utf-8")
    doc = JustHTML(html_content, sanitize=False)
    frontmatter = build_frontmatter(
        html_file,
        doc,
        full_rel_path,
        static_title,
        categories=categories,
        catalog=catalog,
    )

    yaml_block = yaml.safe_dump(
        frontmatter, default_flow_style=False, sort_keys=False, allow_unicode=True, width=float("inf")
    )
    keep_toc = is_main_html_file(html_file, doc, main_files=main_files)
    md_abs_url = f"/{llms_route_prefix}/{output_rel_path.with_suffix('.md').as_posix()}"
    updated_html = None
    if not only_md:
        llmstxt_abs_url = f"/{llms_route_prefix}/llms.txt"
        updated_html = inject_llms_links(doc, md_abs_url, llmstxt_abs_url)

    md_content = clean_and_convert(
        doc,
        keep_toc=keep_toc,
        source_html=html_file,
        anchor_ids=anchor_ids,
        generated_markdown_paths=generated_markdown_paths,
        heading_fragments=heading_fragments,
    )
    full_md = f"---\n{yaml_block}---\n\n{md_content}"
    md_file.write_text(full_md, encoding="utf-8")

    write_updated_html(html_file, updated_html)

    return f"- [{frontmatter.get('title', local_rel_path.stem)}]({md_abs_url})"


def resolve_scan_dir(
    deliverable: Deliverable,
    target_base_dir: Path | str,
    html_dir: Path | str | None,
    fallback_route: str,
) -> Path:
    """Resolve the HTML directory to scan for a deliverable."""
    fallback_dir = Path(target_base_dir) / fallback_route
    if html_dir is not None:
        return Path(html_dir)
    if fallback_dir.exists():
        return fallback_dir
    try:
        return Path(target_base_dir) / deliverable.paths.html_path.lstrip("/")
    except ValueError:
        return fallback_dir


def resolve_generated_markdown_paths(
    html_files: list[Path],
    scan_dir: Path,
    deliverable_route: str,
    deliverable: Deliverable,
    llms_result_dir_dyn: str | None,
    target_dir_dyn: str | None,
    *,
    prebuilt: bool = False,
) -> dict[Path, Path]:
    """Map generated HTML files to their resolved Markdown output paths."""
    markdown_paths = {}
    for html_file in html_files:
        local_rel_path = html_file.relative_to(scan_dir)
        full_rel_path = Path(deliverable_route) / local_rel_path
        markdown_paths[html_file.resolve()] = resolve_llms_output_rel_path(
            full_rel_path,
            local_rel_path,
            deliverable,
            llms_result_dir_dyn,
            target_dir_dyn=target_dir_dyn,
            prebuilt=prebuilt,
        ).with_suffix(".md")
    return markdown_paths


def collect_html_files(scan_dir: Path, exclude_patterns: list[str]) -> list[Path]:
    """Collect HTML files while applying filename exclusions."""
    html_files = []
    for file in scan_dir.rglob("*"):
        if not file.is_file() or file.suffix.lower() not in {".html", ".htm"}:
            continue
        if any(fnmatch.fnmatch(file.name, p) for p in exclude_patterns):
            log.debug("Skipping ignored file during LLM generation: %s", file)
            continue
        html_files.append(file)
    return html_files


def exclude_reserved_outputs(
    html_files: list[Path],
    markdown_paths: dict[Path, Path],
    reserved_paths: set[Path] | None,
) -> list[Path]:
    """Skip target HTML whose Markdown path is reserved by a prebuilt file."""
    if not reserved_paths:
        return html_files
    selected = [
        file for file in html_files
        if markdown_paths[file.resolve()] not in reserved_paths
    ]
    skipped = len(html_files) - len(selected)
    if skipped:
        log.warning(
            "Skipping %d target HTML files with prebuilt Markdown output paths.",
            skipped,
        )
    return selected


def link_reserved_html_files(
    html_files: list[Path],
    markdown_paths: dict[Path, Path],
    reserved_paths: set[Path] | None,
    route_prefix: str,
    only_md: bool,
) -> None:
    """Link target HTML to Markdown generated from a prebuilt source."""
    if only_md or not reserved_paths:
        return
    for html_file in html_files:
        markdown_path = markdown_paths[html_file.resolve()]
        if markdown_path not in reserved_paths:
            continue
        content = html_file.read_text(encoding="utf-8")
        updated = inject_llms_links(
            content,
            f"/{route_prefix}/{markdown_path.as_posix()}",
            f"/{route_prefix}/llms.txt",
        )
        html_file.write_text(updated, encoding="utf-8")


def collect_fragment_data(
    html_files: list[Path],
    generated_markdown_paths: dict[Path, Path],
    main_files: set[str],
    link_context: LinkContext | None = None,
) -> tuple[dict[Path, dict[str, str]], dict[Path, set[str]]]:
    """Collect local and cross-source heading fragments and explicit anchors."""
    referenced_fragments = collect_link_fragments(
        html_files, generated_markdown_paths, main_files=main_files
    )
    heading_fragments, anchor_ids = collect_fragment_targets(
        html_files, referenced_fragments, main_files=main_files
    )
    if link_context is not None:
        heading_fragments.update(link_context.heading_fragments)
        for source_path, target_ids in link_context.anchor_ids.items():
            anchor_ids.setdefault(source_path, set()).update(target_ids)
    return heading_fragments, anchor_ids


async def generate_llmstxt(
    deliverable: Deliverable,
    target_base_dir: Path | str,
    build_llmstxt: bool,
    llmstxt_dir: str | Path,
    llms_exclude: list[str] | None = None,
    llms_exclude_extra: list[str] | None = None,
    only_md: bool = False,
    html_dir: Path | str | None = None,
    llms_result_dir_dyn: str | None = None,
    target_dir_dyn: str | None = None,
    catalog: ProductCatalog | None = None,
    source_base_dir: Path | None = None,
    reserved_output_paths: set[Path] | None = None,
    generated_output_paths: set[Path] | None = None,
    link_context: LinkContext | None = None,
) -> None:
    """Generate Markdown and llms.txt files from the HTML output directory.

    :param source_base_dir: Prebuilt source root, or ``None`` for target HTML.
    :param reserved_output_paths: Markdown paths already produced by prebuilts.
    :param generated_output_paths: Set updated with generated Markdown paths.
    :param link_context: Cross-source links and fragments for retroactive runs.
    """
    if not build_llmstxt:
        log.debug("Skipping llms.txt generation, disabled by configuration.")
        return

    # Securely resolve LLMs destination (Pathlib handles absolute strings automatically)
    llms_dest = Path(target_base_dir) / str(llmstxt_dir)

    llms_route_prefix = llms_dest.name
    llms_dest.mkdir(parents=True, exist_ok=True)
    d_xml = deliverable.xml
    static_title = deliverable.full_id
    language = str(d_xml.lang)
    subdir = deliverable.subdir

    # Resolve actual HTML directory (html_dir overrides deliverable.paths.html_path, which overrides fallback)
    fallback_route = (
        f"{language}/{d_xml.product_id}/{d_xml.docset_version}/html/{subdir}".strip("/")
    )
    scan_dir = resolve_scan_dir(deliverable, target_base_dir, html_dir, fallback_route)

    # Dynamically deduce the route directly from the filesystem path, with a direct string fallback
    source_base = source_base_dir if source_base_dir is not None else Path(target_base_dir)
    deliverable_route = (
        str(scan_dir.relative_to(source_base))
        if scan_dir.is_relative_to(source_base)
        else fallback_route
    )

    if not scan_dir.exists():
        log.warning("HTML directory %s does not exist, skipping.", scan_dir)
        return

    # Resolve category IDs to human-readable titles when available
    categories = d_xml.category_titles(lang=language)

    try:
        index_lines = [
            f"# {static_title}",
            "",
            "> Documentation generated for LLMs.",
            "",
            "## Files",
            "",
        ]

        exclude_patterns = merge_and_deduplicate_lists(llms_exclude, llms_exclude_extra)

        html_files = collect_html_files(scan_dir, exclude_patterns)

        regular_html_files = [file for file in html_files if not file.is_symlink()]
        main_files = resolve_main_html_files(
            deliverable, html_files=regular_html_files
        )
        local_markdown_paths = resolve_generated_markdown_paths(
            html_files,
            scan_dir,
            deliverable_route,
            deliverable,
            llms_result_dir_dyn,
            target_dir_dyn,
            prebuilt=source_base_dir is not None,
        )
        local_markdown_paths.update(
            resolve_generated_markdown_paths(
                regular_html_files,
                scan_dir,
                deliverable_route,
                deliverable,
                llms_result_dir_dyn,
                target_dir_dyn,
                prebuilt=source_base_dir is not None,
            )
        )
        selected_files = exclude_reserved_outputs(
            html_files, local_markdown_paths, reserved_output_paths
        )
        link_reserved_html_files(
            html_files,
            local_markdown_paths,
            reserved_output_paths,
            llms_route_prefix,
            only_md,
        )
        if html_files and not selected_files:
            return
        html_files = selected_files
        regular_html_files = [file for file in html_files if not file.is_symlink()]
        heading_fragments, anchor_ids = await asyncio.to_thread(
            collect_fragment_data,
            regular_html_files,
            local_markdown_paths,
            main_files,
            link_context,
        )

        async def process_file(html_file: Path) -> str | None:
            return await asyncio.to_thread(
                process_single_html_file,
                html_file=html_file,
                html_dir=scan_dir,
                llms_dest=llms_dest,
                llms_route_prefix=llms_route_prefix,
                deliverable_route=deliverable_route,
                static_title=static_title,
                categories=categories,
                only_md=only_md,
                deliverable=deliverable,
                llms_result_dir_dyn=llms_result_dir_dyn,
                target_dir_dyn=target_dir_dyn,
                catalog=catalog,
                main_files=main_files,
                anchor_ids=anchor_ids.get(html_file.resolve(), set()),
                generated_markdown_paths=local_markdown_paths,
                heading_fragments=heading_fragments,
                prebuilt=source_base_dir is not None,
            )

        output_paths = [local_markdown_paths[file.resolve()] for file in html_files]
        task_limit = 1 if len(set(output_paths)) != len(output_paths) else 10
        pipeline = stream.iterate(html_files) | pipe.map(
            process_file, ordered=False, task_limit=task_limit
        )

        async with pipeline.stream() as streamer:
            async for result in streamer:
                if result:
                    index_lines.append(result)

        if generated_output_paths is not None:
            generated_output_paths.update(local_markdown_paths.values())

        global_llms_txt = llms_dest / "llms.txt"
        with open(global_llms_txt, "a", encoding="utf-8") as f:
            f.write("\n".join(index_lines) + "\n")

        log.info("Successfully generated Markdown for %s", deliverable.full_id)
        log.info("LLMS Markdown output directory: %s", llms_dest / deliverable_route)

    except Exception as e:
        record_failure("llms.txt generation", e, deliverable, "html")
        log.error("Failed to generate llms.txt: %s", e)
        if source_base_dir is not None:
            raise
