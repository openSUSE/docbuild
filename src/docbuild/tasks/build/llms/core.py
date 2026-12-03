"""Core orchestration for HTML to Markdown conversion."""

from html import escape
from pathlib import Path
import posixpath
import re
from typing import Final
from urllib.parse import quote, unquote, urlsplit, urlunsplit

from justhtml import JustHTML
from justhtml.dom import Element, Node, NodeType

from docbuild.tasks.build.llms.cleaners import (
    AntoraHTMLCleaner,
    DocBookHTMLCleaner,
    HTMLCleaner,
)
from docbuild.tasks.build.llms.dom import (
    get_attrs,
    preserve_id_anchors,
    replace_node,
    unwrap_node,
)
from docbuild.tasks.build.llms.markdown import replace_tables_and_images

DOCBOOK_MAIN_SELECTORS: Final[str] = ", ".join(
    (
        "article.documentation > section.set",
        "article.documentation > section.book",
        "article.documentation > section.article",
        "article.documentation > div.set",
        "article.documentation > div.book",
        "article.documentation > div.article",
    )
)

_FENCED_CODE_BLOCK_RE = re.compile(
    r"(^```[^\n]*\n.*?^```[ \t]*$|^~~~[^\n]*\n.*?^~~~[ \t]*$)",
    re.DOTALL | re.MULTILINE,
)


def detect_generator(doc: JustHTML) -> str | None:
    """Detect the HTML type from the <meta name="generator"> tag."""
    target_generators: Final[tuple[str, ...]] = ("daps", "docbook", "antora")

    for meta in doc.query("meta"):
        attrs = get_attrs(meta)
        name = attrs.get("name", "").lower()

        if name == "generator":
            content = attrs.get("content", "").lower()
            for gen in target_generators:
                if gen in content:
                    return gen
    return None


def is_main_html_doc(doc: JustHTML) -> bool:
    """Detect from the DOM whether an HTML document is a main entry page."""
    generator = detect_generator(doc)

    if generator == "antora":
        for meta in doc.query("meta"):
            attrs = get_attrs(meta)
            if (
                attrs.get("name", "").lower() == "page-role"
                and "home" in attrs.get("content", "").lower().split()
            ):
                return True
        body = doc.query_one("body")
        return body is not None and "home" in get_attrs(body).get("class", "").split()

    if generator in {"daps", "docbook"} or (
        doc.query_one("main#_content article.documentation") is not None
    ):
        return doc.query_one(DOCBOOK_MAIN_SELECTORS) is not None

    return False


def get_cleaner(doc: JustHTML, *, keep_toc: bool = False) -> HTMLCleaner:
    """Return the appropriate HTMLCleaner instance based on the document type."""
    generator = detect_generator(doc)

    match generator:
        case "antora":
            return AntoraHTMLCleaner(keep_toc=keep_toc)
        case "daps" | "docbook":
            return DocBookHTMLCleaner(keep_toc=keep_toc)
        case None if doc.query_one("main#_content article.documentation") is not None:
            return DocBookHTMLCleaner(keep_toc=keep_toc)
        case _:
            return HTMLCleaner(None, None, None)


def resolve_link_markdown_path(
    target_path: Path,
    html_dir: Path,
    generated_html_files: set[Path],
    generated_markdown_paths: dict[Path, Path],
) -> Path | None:
    """Resolve a linked HTML file to its generated Markdown output path."""
    target_md_path = generated_markdown_paths.get(target_path)
    if target_md_path is not None or target_path not in generated_html_files:
        return target_md_path

    try:
        target_rel_path = target_path.relative_to(html_dir.resolve())
    except ValueError:
        return None
    return target_rel_path.with_suffix(".md")


def rewrite_html_links(
    root: NodeType,
    source_html: Path,
    html_dir: Path,
    generated_html_files: set[Path],
    generated_markdown_paths: dict[Path, Path] | None = None,
    source_markdown_path: Path | None = None,
    heading_fragments: dict[Path, dict[str, str]] | None = None,
) -> None:
    """Rewrite generated HTML links and unwrap omitted page links."""
    if not isinstance(root, Node):
        return

    markdown_paths = generated_markdown_paths or {}
    source_path = source_html.resolve()
    try:
        source_rel_path = source_path.relative_to(html_dir.resolve())
    except ValueError:
        return

    source_md_path = (
        source_markdown_path or markdown_paths.get(source_path)
        or source_rel_path.with_suffix(".md")
    )

    for link in root.query("a"):
        attrs = get_attrs(link)
        href = attrs.get("href", "")
        parsed = urlsplit(href)
        if (
            not href
            or parsed.scheme
            or parsed.netloc
            or parsed.path.startswith("/")
            or (
                parsed.path
                and Path(parsed.path.lower()).suffix not in {".html", ".htm"}
            )
        ):
            continue

        target_path = (
            (source_path.parent / unquote(parsed.path)).resolve()
            if parsed.path
            else source_path
        )
        target_md_path = resolve_link_markdown_path(
            target_path, html_dir, generated_html_files, markdown_paths
        )

        if target_md_path is None:
            unwrap_node(link)
            continue

        fragment = unquote(parsed.fragment)
        if fragment and heading_fragments is not None:
            fragment = heading_fragments.get(target_path, {}).get(fragment, fragment)

        if target_path == source_path:
            rewritten_href = urlunsplit(("", "", "", parsed.query, fragment))
        else:
            relative_md_path = posixpath.relpath(
                target_md_path.as_posix(), start=source_md_path.parent.as_posix()
            )
            rewritten_href = urlunsplit(
                (
                    "",
                    "",
                    quote(relative_md_path, safe="/-._~"),
                    parsed.query,
                    fragment,
                )
            )

        if isinstance(link, Node) and link.attrs is not None:
            link.attrs["href"] = rewritten_href


def collect_link_fragments(
    html_files: list[Path], html_dir: Path, generated_html_files: set[Path]
) -> dict[Path, set[str]]:
    """Collect fragments referenced by relative links to generated HTML pages."""
    html_root = html_dir.resolve()
    fragments: dict[Path, set[str]] = {}

    for source_html in html_files:
        source_path = source_html.resolve()
        doc = JustHTML(source_html.read_text(encoding="utf-8"), sanitize=False)
        for link in doc.query("a"):
            href = get_attrs(link).get("href", "")
            parsed = urlsplit(href)
            if (
                not parsed.fragment
                or parsed.scheme
                or parsed.netloc
                or parsed.path.startswith("/")
                or (
                    parsed.path
                    and Path(parsed.path.lower()).suffix not in {".html", ".htm"}
                )
            ):
                continue

            target_path = (
                (source_path.parent / unquote(parsed.path)).resolve()
                if parsed.path
                else source_path
            )
            if target_path not in generated_html_files:
                continue
            try:
                target_path.relative_to(html_root)
            except ValueError:
                continue
            fragments.setdefault(target_path, set()).add(unquote(parsed.fragment))

    return fragments


def gfm_heading_slug(text: str) -> str:
    """Return the GFM-style slug for a rendered heading."""
    filtered = "".join(
        char
        for char in text.strip().lower()
        if char.isalnum() or char in {"-", "_"} or char.isspace()
    )
    return re.sub(r"\s+", "-", filtered)


def collect_heading_slugs(root: NodeType) -> dict[int, str]:
    """Collect unique GFM slugs for rendered heading nodes."""
    if not isinstance(root, Node):
        return {}

    heading_slugs: dict[int, str] = {}
    slug_counts: dict[str, int] = {}
    for heading in root.query("h1, h2, h3, h4, h5, h6"):
        base_slug = gfm_heading_slug(heading.to_text(strip=True))
        duplicate_index = slug_counts.get(base_slug, 0)
        slug_counts[base_slug] = duplicate_index + 1
        heading_slugs[id(heading)] = (
            base_slug if duplicate_index == 0 else f"{base_slug}-{duplicate_index}"
        )
    return heading_slugs


def classify_fragment_nodes(
    root: NodeType, referenced: set[str], heading_slugs: dict[int, str]
) -> tuple[dict[str, str], set[str]]:
    """Classify referenced IDs as heading fragments or explicit anchors."""
    if not isinstance(root, Node):
        return {}, set()

    heading_fragments: dict[str, str] = {}
    anchor_ids: set[str] = set()
    for node in root.query("[id]"):
        if not isinstance(node, Node):
            continue
        node_id = get_attrs(node).get("id", "")
        if node_id not in referenced:
            continue

        heading_slug = heading_slugs.get(id(node))
        if heading_slug is None and node.name.lower() == "section":
            heading = node.query_one("h1, h2, h3, h4, h5, h6")
            if heading is not None:
                heading_slug = heading_slugs.get(id(heading))

        if heading_slug is None:
            anchor_ids.add(node_id)
        else:
            heading_fragments[node_id] = heading_slug
    return heading_fragments, anchor_ids


def collect_fragment_targets(
    html_files: list[Path], referenced_fragments: dict[Path, set[str]]
) -> tuple[dict[Path, dict[str, str]], dict[Path, set[str]]]:
    """Classify referenced IDs as GFM heading slugs or explicit anchors."""
    heading_fragments: dict[Path, dict[str, str]] = {}
    anchor_ids: dict[Path, set[str]] = {}

    for html_file in html_files:
        source_path = html_file.resolve()
        referenced = referenced_fragments.get(source_path)
        if not referenced:
            continue

        doc = JustHTML(html_file.read_text(encoding="utf-8"), sanitize=False)
        get_cleaner(doc).clean(doc.root)
        file_heading_fragments, file_anchor_ids = classify_fragment_nodes(
            doc.root, referenced, collect_heading_slugs(doc.root)
        )

        if file_heading_fragments:
            heading_fragments[source_path] = file_heading_fragments
        if file_anchor_ids:
            anchor_ids[source_path] = file_anchor_ids

    return heading_fragments, anchor_ids


def _normalize_list_spacing(markdown: str) -> str:
    """Normalize list item spacing outside fenced code blocks."""
    parts = _FENCED_CODE_BLOCK_RE.split(markdown)
    for idx in range(0, len(parts), 2):
        segment = re.sub(
            r"^([ \t]*(?:[-*+]|\d+\.)[ \t]+)\n+[ \t]*(\S)",
            r"\1\2",
            parts[idx],
            flags=re.MULTILINE,
        )
        parts[idx] = re.sub(
            r"^([ \t]*(?:[-*+]|\d+\.)[ \t]+[^\n]+)\n\n([ \t]*(?:[-*+]|\d+\.)[ \t]+)",
            r"\1\n\2",
            segment,
            flags=re.MULTILINE,
        )
    return "".join(parts)


def clean_and_convert(
    html_content: str,
    *,
    keep_toc: bool = False,
    source_html: Path | None = None,
    html_dir: Path | None = None,
    generated_html_files: set[Path] | None = None,
    anchor_ids: set[str] | None = None,
    generated_markdown_paths: dict[Path, Path] | None = None,
    source_markdown_path: Path | None = None,
    heading_fragments: dict[Path, dict[str, str]] | None = None,
) -> str:
    """Parse HTML into a DOM tree, clean it, and convert to Markdown."""
    doc = JustHTML(html_content, sanitize=False)
    cleaner = get_cleaner(doc, keep_toc=keep_toc)

    # Mutate the DOM tree in place
    cleaner.clean(doc.root)
    if source_html is not None and html_dir is not None:
        rewrite_html_links(
            doc.root,
            source_html,
            html_dir,
            generated_html_files or set(),
            generated_markdown_paths,
            source_markdown_path,
            heading_fragments,
        )
    anchor_placeholders = preserve_id_anchors(doc.root, anchor_ids)
    placeholders = replace_tables_and_images(doc.root)

    md: str = doc.to_markdown()
    for key, value in anchor_placeholders.items():
        md = md.replace(key, value)
    for key, val in placeholders.items():
        md = md.replace(key, val)
    md = re.sub(
        r"^(>[ \t]*)\\\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\\\](?:[ \t]*\n>[ \t]*)*\n",
        r"\1[!\2]\n",
        md,
        flags=re.MULTILINE,
    )
    md = _normalize_list_spacing(md)
    return md


def inject_llms_links(
    html_content: str, md_abs_path: str, llmstxt_abs_path: str
) -> str:
    """Inject alternate markdown link tags into the <head> of an HTML document."""
    doc = JustHTML(html_content, sanitize=False)
    head = doc.query_one("head")

    if head is None:
        target_parent = doc.query_one("html") or doc.root
        head = Element("head", {}, "html")
        head.parent = target_parent
        if target_parent.children is None:
            target_parent.children = []
        target_parent.children.insert(0, head)

    # Clean existing tags to prevent duplicates
    for link in list(head.query("link")):
        attrs = get_attrs(link)
        link_type = attrs.get("type", "")
        link_href = attrs.get("href", "")

        # Remove existing text/markdown links and text/plain llms.txt fallbacks
        if link_type == "text/markdown" or (link_type == "text/plain" and "llms.txt" in link_href):
            replace_node(link, None)

    safe_md_path = escape(md_abs_path, quote=True)
    safe_llms_path = escape(llmstxt_abs_path, quote=True)

    md_markup = f'<link rel="alternate" type="text/markdown" href="{safe_md_path}">'
    llms_markup = f'<link rel="alternate" type="text/markdown" href="{safe_llms_path}">'
    fallback_markup = f'<link rel="index" type="text/plain" href="{safe_llms_path}">'

    parsed_md = JustHTML(md_markup, fragment=True, sanitize=False).root
    parsed_llms = JustHTML(llms_markup, fragment=True, sanitize=False).root
    parsed_fallback = JustHTML(fallback_markup, fragment=True, sanitize=False).root

    if parsed_md.children and parsed_llms.children and parsed_fallback.children:
        head.append_child(parsed_md.children[0])
        head.append_child(parsed_llms.children[0])
        head.append_child(parsed_fallback.children[0])

    return doc.to_html()
