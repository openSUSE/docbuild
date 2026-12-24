"""HTML cleaner classes for stripping unwanted DOM nodes.

Before an HTML page is converted to Markdown, a cleaner removes the parts that
do not belong to the content, for example navigation, scripts and buttons.
The function :func:`~docbuild.tasks.build.llms.core.get_cleaner` selects the
cleaner for a page:

* :class:`~docbuild.tasks.build.llms.cleaners.DocBookHTMLCleaner` is for pages
  that were built with DAPS or DocBook.
* :class:`~docbuild.tasks.build.llms.cleaners.AntoraHTMLCleaner` is for pages
  that were built with Antora.
* :class:`~docbuild.tasks.build.llms.cleaners.HTMLCleaner` is the base class.
  It is also used for all other pages.
"""

from typing import Final

from justhtml.dom import Node, NodeType

from docbuild.tasks.build.llms.dom import get_attrs, is_empty_removable, normalize_node


class HTMLCleaner:
    """Base class to strip specific tags, IDs, and classes using DOM traversal.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML(
    ...     '<nav>Menu</nav><div id="ad">Ad</div><p class="tip">Tip</p><p>Text</p>',
    ...     sanitize=False,
    ... )
    >>> cleaner = HTMLCleaner(
    ...     tags_to_strip=["nav"], ids_to_strip=["ad"], classes_to_strip=["tip"]
    ... )
    >>> cleaner.clean(doc.root)
    >>> doc.query_one("body").to_html(pretty=False)
    '<body><p>Text</p></body>'
    """

    VOID_ELEMENTS: Final[frozenset[str]] = frozenset(
        {
            "area",
            "base",
            "br",
            "col",
            "embed",
            "hr",
            "img",
            "input",
            "link",
            "meta",
            "param",
            "source",
            "track",
            "wbr",
        }
    )
    """The HTML elements that have no content and no end tag."""

    def __init__(
        self,
        tags_to_strip: list[str] | None,
        ids_to_strip: list[str] | None,
        classes_to_strip: list[str] | None,
    ) -> None:
        """Initialize the HTML stripper with target elements to remove.

        :param tags_to_strip: The tag names to remove, in lowercase. The tags
            ``script``, ``style``, ``noscript``, ``button``, ``svg`` and
            ``shared-header`` are always removed.
        :param ids_to_strip: The values of the ``id`` attribute to remove.
        :param classes_to_strip: The CSS classes to remove.
        """
        base_tags = {"script", "style", "noscript", "button", "svg", "shared-header"}
        self.tags_to_strip = frozenset(base_tags | set(tags_to_strip or []))
        self.ids_to_strip = frozenset(ids_to_strip or [])
        self.classes_to_strip = frozenset(classes_to_strip or [])

    def should_strip(self, node: NodeType) -> bool:
        """Determine if a DOM node should be stripped.

        :param node: The node to check.
        :return: ``True`` if the tag name, the ID or one of the CSS classes of
            the node is in the lists of this cleaner, ``False`` otherwise. It
            is always ``False`` for text nodes.
        """
        if not isinstance(node, Node):
            return False

        tag = node.name.lower()
        attrs = get_attrs(node)
        node_id = attrs.get("id", "")
        node_classes = attrs.get("class", "").split()

        return (
            tag in self.tags_to_strip
            or node_id in self.ids_to_strip
            or any(cls in self.classes_to_strip for cls in node_classes)
        )

    def clean(self, node: NodeType) -> None:
        """Recursively clean and normalize the DOM tree in place.

        A child node is removed with all its content if :meth:`should_strip`
        returns ``True``. Links and list items without an ID that are empty after
        the cleaning are removed too. The given node itself is never removed.

        :param node: The node to clean, usually the root of the document.
        """
        children = getattr(node, "children", None)
        if children:
            for i in range(len(children) - 1, -1, -1):
                child = children[i]
                if self.should_strip(child):
                    children.pop(i)
                    child.parent = None
                else:
                    self.clean(child)
                    if is_empty_removable(child):
                        children.pop(i)
                        child.parent = None

        normalize_node(node)


class DocBookHTMLCleaner(HTMLCleaner):
    """HTML Cleaner tailored for DAPS/DocBook output.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML(
    ...     '<div id="_logo">SUSE</div>'
    ...     '<main id="_content"><div class="toc">Contents</div><p>Text</p></main>',
    ...     sanitize=False,
    ... )
    >>> DocBookHTMLCleaner().clean(doc.root)
    >>> doc.query_one("body").to_html(pretty=False)
    '<body><main id="_content"><p>Text</p></main></body>'
    """

    def __init__(self, *, keep_toc: bool = False) -> None:
        """Initialize cleaner with DAPS/DocBook specific rules.

        :param keep_toc: If ``True``, keep the table of contents.
        """
        ids_to_strip = [
            "_bypass-block",
            "_header",
            "_header-wrap",
            "_logo",
            "_fixed-header-wrap",
            "_fixed-header",
            "_toc-bubble-wrap",
            "_toc-area",
            "_nav-area",
            "_toolbar",
            "_find-area",
            "_footer",
            "_footer-wrap",
            "_bottom-pagination",
            "_side-toc-overall",
            "_side-toc-page",
            "_document-overview",
            "_open-document-overview",
            "navbar",
            "_mainnav",
            "_unfold-side-toc-page",
            "_open-side-toc-overall",
            "_print-button",
            "_share-mail",
            "_share-print",
            "searchUnifyChatbot",
            "qualtrics_container",
        ]
        classes_to_strip = [
            "navbar",
            "bypass-block",
            "crumbs",
            "bottom-pagination",
            "side-toc",
            "side-title",
            "bubble-container",
            "bubble-title",
            "book-title",
            "big-version-info",
            "version-info",
            "permalink",
            "icon-editsource",
            "icon-reportbug",
            "icons",
            "symbol",
            "date",
            "titlepage-revhistory",
            "share",
            "docsurvey-wrapper",
        ]
        if not keep_toc:
            ids_to_strip.append("toc")
            classes_to_strip.extend(["toc", "table-of-contents"])

        super().__init__(
            tags_to_strip=["nav", "header", "footer", "aside"],
            ids_to_strip=ids_to_strip,
            classes_to_strip=classes_to_strip,
        )

    def clean(self, node: NodeType) -> None:
        """Scope body to #_content when present and clean the DOM tree.

        If the ``<body>`` has an element with the ID ``_content``, everything
        outside of this element is removed. After that, the tree is cleaned
        like in :meth:`HTMLCleaner.clean`.

        :param node: The node to clean, usually the root of the document.
        """
        if isinstance(node, Node) and node.name.lower() == "body":
            content = node.query_one("#_content")
            if content is not None:
                node.children = [content]
                content.parent = node
        super().clean(node)


class AntoraHTMLCleaner(HTMLCleaner):
    """HTML Cleaner tailored for Antora output.

    >>> from justhtml import JustHTML
    >>> doc = JustHTML(
    ...     '<div class="toolbar">Edit</div><div class="toc">Contents</div><p>Text</p>',
    ...     sanitize=False,
    ... )
    >>> AntoraHTMLCleaner(keep_toc=True).clean(doc.root)
    >>> doc.query_one("body").to_html(pretty=False)
    '<body><div class="toc">Contents</div><p>Text</p></body>'
    """

    def __init__(self, *, keep_toc: bool = False) -> None:
        """Initialize cleaner with Antora specific rules.

        :param keep_toc: If ``True``, keep the table of contents.
        """
        ids_to_strip = ["topbar-nav"]
        classes_to_strip = [
            "nav-panel-menu",
            "nav-panel-explore",
            "sidebar",
            "nav-container",
            "footer",
            "toolbar",
            "nav-wrapper",
            "breadcrumbs",
            "anchor",
        ]
        if not keep_toc:
            ids_to_strip.append("toc")
            classes_to_strip.append("toc")

        super().__init__(
            tags_to_strip=["nav", "header", "footer", "aside"],
            ids_to_strip=ids_to_strip,
            classes_to_strip=classes_to_strip,
        )
