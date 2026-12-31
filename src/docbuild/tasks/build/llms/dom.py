"""DOM manipulation utilities for LLM Markdown conversion.

The functions in this module prepare a parsed HTML page for the conversion to
Markdown. Most of them change the nodes of the page in place.

* :func:`~docbuild.tasks.build.llms.dom.normalize_node` is called for every node
  that a cleaner keeps
  (see :meth:`HTMLCleaner.clean() <docbuild.tasks.build.llms.cleaners.HTMLCleaner.clean>`).
  It unifies headings, list items, spaces, and admonitions.
* :func:`~docbuild.tasks.build.llms.dom.preserve_id_anchors` keeps the IDs that
  are the target of a link. Markdown has no syntax for them.
* :func:`~docbuild.tasks.build.llms.dom.replace_node` and
  :func:`~docbuild.tasks.build.llms.dom.unwrap_node` replace or remove a single
  node.
"""

from html import escape
import re

from justhtml.dom import Element, Node, NodeType, Text

GFM_ADMONITION_TYPES = {"note", "tip", "important", "warning", "caution"}
BLOCK_ELEMENTS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "div",
        "dl",
        "dt",
        "dd",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hr",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)


def get_attrs(node: NodeType) -> dict[str, str]:
    """Extract attributes from a DOM node as a string dictionary.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML('<input id="name" disabled>', sanitize=False)
    >>> get_attrs(doc.query_one("input"))
    {'id': 'name', 'disabled': ''}

    :param node: The node to read. It can also be a text node.
    :return: The attribute names and their values. An attribute without a value
        has an empty string. The dictionary is empty for a text node.
    """
    if not isinstance(node, Node) or node.attrs is None:
        return {}
    return {key: value or "" for key, value in node.attrs.items()}


def get_classes(node: NodeType) -> list[str]:
    """Return the list of CSS classes on a DOM node.

    :param node: The node to read. It can also be a text node.
    :return: The CSS classes in the order of the ``class`` attribute. The list is
        empty if the node has no classes.
    """
    return get_attrs(node).get("class", "").split()


def is_empty_removable(node: NodeType) -> bool:
    """Check if an anchor or list item is empty and should be removed.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML('<a></a><a id="intro"></a><a>Text</a>', sanitize=False)
    >>> [is_empty_removable(anchor) for anchor in doc.query("a")]
    [True, False, False]

    :param node: The node to check.
    :return: ``True`` if the node is an ``<a>`` or ``<li>`` element without an ID,
        text, image, and table. Otherwise ``False``.
    """
    if not isinstance(node, Node) or node.name.lower() not in {"a", "li"}:
        return False
    if get_attrs(node).get("id"):
        return False
    if node.to_text(strip=True):
        return False
    return not (node.query("img") or node.query("table"))


def is_empty_anchor(node: Node) -> bool:
    """Check whether an anchor has no visible text or embedded content.

    In contrast to :func:`~docbuild.tasks.build.llms.dom.is_empty_removable`, an
    anchor with an ID can also be empty.

    :param node: The node to check.
    :return: ``True`` if the node is an ``<a>`` element without text, image, and
        table. Otherwise ``False``.
    """
    return (
        node.name.lower() == "a"
        and not node.to_text(strip=True)
        and not node.query("img")
        and not node.query("table")
    )


def preserve_node_id_anchor(
    parent: Node,
    children: list[NodeType],
    child: Node,
    target_ids: set[str],
    placeholders: dict[str, str],
    counter: int,
) -> int:
    """Preserve a referenced ID and remove an otherwise empty anchor.

    If the ID of the child is in ``target_ids``, a placeholder text is inserted
    before the child and the ID is removed from the child. For a block element,
    the placeholder is a separate paragraph.

    An empty anchor with an ID is always removed, even if no link points to it.
    A child without an ID is not changed.

    :param parent: The parent node of the child.
    :param children: The list of child nodes of the parent. It is changed in place.
    :param child: The node whose ID is checked.
    :param target_ids: The IDs that are the target of a link.
    :param placeholders: The placeholders and their HTML anchors. A new
        placeholder is added to this dictionary.
    :param counter: The number for the next placeholder.
    :return: The number for the next placeholder. It is one higher if a placeholder
        was added.
    """
    node_id = get_attrs(child).get("id")
    if not node_id:
        return counter

    if node_id in target_ids:
        key = f"DOCBUILDMDANCHOR{counter}END"
        counter += 1
        if child.name.lower() in BLOCK_ELEMENTS:
            marker = Element("p", {}, "html")
            marker.append_child(Text(key))
        else:
            marker = Text(key)
        marker.parent = parent
        children.insert(children.index(child), marker)
        placeholders[key] = f'<a id="{escape(node_id, quote=True)}"></a>'
        if child.attrs is not None:
            child.attrs.pop("id", None)

    if is_empty_anchor(child):
        children.remove(child)
        child.parent = None

    return counter


def preserve_id_anchors(
    root: NodeType, target_ids: set[str] | None = None
) -> dict[str, str]:
    """Add Markdown placeholders for IDs referenced by generated links.

    The placeholders are plain text, so the Markdown conversion does not change
    them. The caller replaces them with the HTML anchors after the conversion.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML('<p>See <a id="tip"></a>this tip.</p>', sanitize=False)
    >>> preserve_id_anchors(doc.root, {"tip"})
    {'DOCBUILDMDANCHOR0END': '<a id="tip"></a>'}
    >>> doc.query_one("p").to_html(pretty=False)
    '<p>See DOCBUILDMDANCHOR0ENDthis tip.</p>'

    :param root: The node to start from, usually the root of the document.
    :param target_ids: The IDs that are the target of a link. All other IDs do not
        get a placeholder.
    :return: The placeholders as keys and their HTML anchors as values.
    """
    placeholders: dict[str, str] = {}
    counter = 0
    target_ids = target_ids or set()

    def visit(parent: NodeType) -> None:
        nonlocal counter
        if not isinstance(parent, Node):
            return
        children = getattr(parent, "children", None)
        if not children:
            return

        for child in list(children):
            if not isinstance(child, Node):
                continue

            if child.name.lower() not in {"html", "head"}:
                counter = preserve_node_id_anchor(
                    parent, children, child, target_ids, placeholders, counter
                )
                if child.parent is None:
                    continue

            visit(child)

    visit(root)
    return placeholders


def unwrap_li_paragraphs(node: Node) -> None:
    """Convert leading paragraph wrappers in list items to inline spans.

    Only the first child of the list item is changed. It can be a paragraph or a
    DocBook ``<div class="para">`` element. Empty text before it is removed.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML("<ul><li><p>One</p><p>Two</p></li></ul>", sanitize=False)
    >>> item = doc.query_one("li")
    >>> unwrap_li_paragraphs(item)
    >>> item.to_html(pretty=False)
    '<li><span>One</span><p>Two</p></li>'

    :param node: The ``<li>`` element to change.
    """
    children = node.children
    if not children:
        return

    while children and getattr(children[0], "name", "") == "#text":
        if not str(getattr(children[0], "data", "")).strip():
            children.pop(0)
        else:
            break

    if not children:
        return

    first = children[0]
    first_tag = str(getattr(first, "name", "")).lower()
    if first_tag == "div" and any(
        c in {"paragraph", "para"} for c in get_classes(first)
    ):
        first.name = "span"
        for sub in getattr(first, "children", None) or []:
            if str(getattr(sub, "name", "")).lower() == "p":
                sub.name = "span"
                break
    elif first_tag == "p":
        first.name = "span"


def resolve_admonition_type(node: Node, fallback: str = "note") -> str:
    """Return the uppercase GitHub alert type for an admonition node.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML('<div class="admonition tip"></div>', sanitize=False)
    >>> resolve_admonition_type(doc.query_one("div"))
    'TIP'

    :param node: The admonition node. The first CSS class that is a GitHub alert
        type is used.
    :param fallback: The type to use if no CSS class matches.
    :return: The alert type in uppercase letters. It is ``NOTE`` if the fallback is
        not a GitHub alert type either.
    """
    for cls in get_classes(node):
        if cls.lower() in GFM_ADMONITION_TYPES:
            return cls.upper()
    return fallback.upper() if fallback.lower() in GFM_ADMONITION_TYPES else "NOTE"


def convert_antora_admonition(node: Node) -> None:
    """Convert Antora table-based admonition blocks into GitHub alert blockquotes.

    If the CSS classes of the block do not contain the type, it is taken from the
    title of the icon. A block without a ``td.content`` cell is not changed.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML(
    ...     '<div class="admonitionblock tip"><table><tr>'
    ...     '<td class="icon"></td><td class="content">Text</td>'
    ...     "</tr></table></div>",
    ...     sanitize=False,
    ... )
    >>> convert_antora_admonition(doc.query_one("div"))
    >>> doc.query_one("blockquote").to_html(pretty=False)
    '<blockquote class="admonitionblock tip"><p>[!TIP]</p>Text</blockquote>'

    :param node: The ``<div class="admonitionblock">`` element to change.
    """
    content_td = node.query_one("td.content")
    if content_td is None:
        return

    fallback = "note"
    icon_el = node.query_one("td.icon i")
    title_el = node.query_one("td.icon .title")
    if icon_el and get_attrs(icon_el).get("title"):
        fallback = get_attrs(icon_el)["title"].strip()
    elif title_el and title_el.to_text(strip=True):
        fallback = title_el.to_text(strip=True)

    alert_type = resolve_admonition_type(node, fallback=fallback)

    node.name = "blockquote"
    marker = Element("p", {}, "html")
    marker.append_child(Text(f"[!{alert_type}]"))

    node.children = [marker, *(content_td.children or [])]
    for child in node.children:
        child.parent = node


def convert_docbook_admonition(node: Node) -> None:
    """Convert DocBook admonition divs into GitHub alert blockquotes.

    The alert type is removed from the start of the title. If the title has more
    text, this text is kept in bold.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML(
    ...     '<div class="admonition note">'
    ...     '<div class="admon-title">Note: Backup</div><p>Text</p></div>',
    ...     sanitize=False,
    ... )
    >>> convert_docbook_admonition(doc.query_one("div"))
    >>> print(doc.query_one("blockquote").to_html(pretty=False))
    <blockquote class="admonition note"><p>[!NOTE]</p><p><strong>Backup</strong></p><p>Text</p></blockquote>

    :param node: The ``<div class="admonition">`` element to change.
    """
    alert_type = resolve_admonition_type(node)
    node.name = "blockquote"

    new_children: list[NodeType] = []
    marker = Element("p", {}, "html")
    marker.append_child(Text(f"[!{alert_type}]"))
    new_children.append(marker)

    prefix_pattern = re.compile(rf"^{alert_type}\s*:?\s*", re.IGNORECASE)

    for child in list(node.children or []):
        if "admon-title" in get_classes(child):
            title_text = prefix_pattern.sub("", child.to_text(strip=True)).strip()
            if title_text:
                p_title = Element("p", {}, "html")
                strong = Element("strong", {}, "html")
                strong.append_child(Text(title_text))
                p_title.append_child(strong)
                new_children.append(p_title)
        else:
            new_children.append(child)

    node.children = new_children
    for child in node.children:
        child.parent = node


def strip_heading_anchors(heading: Node) -> None:
    """Remove empty anchor links inside heading elements.

    These are the links that show a permalink symbol next to a heading. An anchor
    that has an ID or that points to another page is kept.

    :param heading: The heading element to change.
    """
    for anchor in list(heading.query("a")):
        href = get_attrs(anchor).get("href", "").strip()
        if is_empty_removable(anchor) and (not href or href.startswith("#")):
            replace_node(anchor, None)


def normalize_node(node: NodeType) -> None:
    """Normalize text spacing, headings, list items, and admonitions.

    The function changes only the given node. It does not visit the child nodes.

    * In a text node, non-breaking spaces become normal spaces.
    * In a heading, empty anchor links are removed.
    * The number of a title gets a space at the end.
    * In a list item, the first paragraph becomes inline text.
    * An Antora or DocBook admonition becomes a GitHub alert.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML('<h2><span class="number">1.2</span>Setup</h2>', sanitize=False)
    >>> normalize_node(doc.query_one("span"))
    >>> doc.query_one("h2").to_html(pretty=False)
    '<h2><span class="number">1.2 </span>Setup</h2>'

    :param node: The node to change. It can also be a text node.
    """
    if isinstance(node, Text):
        if isinstance(node.data, str) and "\xa0" in node.data:
            node.data = node.data.replace("\xa0", " ")
        return

    tag = node.name.lower()
    classes = get_classes(node)

    if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
        strip_heading_anchors(node)
    elif tag == "span" and any(c in {"title-number", "number"} for c in classes):
        text = node.to_text(strip=False)
        if text and not text[-1].isspace():
            node.append_child(Text(" "))
    elif tag == "li":
        unwrap_li_paragraphs(node)
    elif tag == "div":
        if "admonitionblock" in classes:
            convert_antora_admonition(node)
        elif "admonition" in classes:
            convert_docbook_admonition(node)


def replace_node(target: NodeType, replacement: NodeType | None) -> None:
    """Replace or remove a DOM node in its parent's children list.

    Nothing happens if the node has no parent.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML("<p>Use <b>this</b> page<i>!</i></p>", sanitize=False)
    >>> replace_node(doc.query_one("b"), Text("that"))
    >>> replace_node(doc.query_one("i"), None)
    >>> doc.query_one("p").to_html(pretty=False)
    '<p>Use that page</p>'

    :param target: The node to replace.
    :param replacement: The new node, or ``None`` to remove the target.
    """
    parent = target.parent
    children = getattr(parent, "children", None)
    if not children or target not in children:
        return
    idx = children.index(target)
    if replacement is None:
        children.pop(idx)
    else:
        replacement.parent = parent
        children[idx] = replacement

    target.parent = None


def unwrap_node(target: NodeType) -> None:
    """Replace a DOM node with its children.

    Nothing happens if the node is a text node or has no parent.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML("<p>Read <a>the <b>guide</b></a>.</p>", sanitize=False)
    >>> unwrap_node(doc.query_one("a"))
    >>> doc.query_one("p").to_html(pretty=False)
    '<p>Read the <b>guide</b>.</p>'

    :param target: The node to remove. Its children take its place.
    """
    if not isinstance(target, Node):
        return
    parent = target.parent
    children = getattr(parent, "children", None)
    if not isinstance(children, list) or target not in children:
        return

    target_children = target.children or []
    idx = children.index(target)
    for child in target_children:
        child.parent = parent
    children[idx : idx + 1] = target_children
    target.children = []
    target.parent = None
