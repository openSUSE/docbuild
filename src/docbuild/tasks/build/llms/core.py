"""Core orchestration for HTML to Markdown conversion."""

from html import escape
import re
from typing import Final

from justhtml import JustHTML
from justhtml.dom import Element

from docbuild.tasks.build.llms.cleaners import (
    AntoraHTMLCleaner,
    DocBookHTMLCleaner,
    HTMLCleaner,
)
from docbuild.tasks.build.llms.dom import get_attrs, replace_node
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


def clean_and_convert(html_content: str, *, keep_toc: bool = False) -> str:
    """Parse HTML into a DOM tree, clean it, and convert to Markdown."""
    doc = JustHTML(html_content, sanitize=False)
    cleaner = get_cleaner(doc, keep_toc=keep_toc)

    # Mutate the DOM tree in place
    cleaner.clean(doc.root)
    placeholders = replace_tables_and_images(doc.root)

    md: str = doc.to_markdown()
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
