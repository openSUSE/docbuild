"""Path calculation helper for deliverables.

The :class:`DeliverablePaths` class builds the paths of a deliverable from
its XML data: the relative directory, the ZIP archive and the paths of the
HTML, single-HTML and PDF output.
"""

from dataclasses import dataclass
from functools import cached_property

from ...constants import DEFAULT_LANG
from ..metadata import Metadata
from .view import DeliverableXMLView


@dataclass
class DeliverablePaths:
    """Path-related properties for a deliverable.

    All paths are built from the product, docset, language and DC file of
    :attr:`xml`. The HTML, single-HTML and PDF paths leave out the language
    for the default language (``en-us``).

    >>> from types import SimpleNamespace
    >>> from docbuild.models.language import LanguageCode
    >>> xml = SimpleNamespace(
    ...     product_id="sles",
    ...     docset_path="16.0",
    ...     lang=LanguageCode(language="en-us"),
    ...     dcfile="DC-SLES-admin",
    ... )
    >>> paths = DeliverablePaths(xml=xml)
    >>> paths.relpath
    'en-us/sles/16.0'
    >>> paths.zip_path
    'en-us/sles/16.0/sles-16.0-en-us.zip'
    >>> paths.html_path
    '/sles/16.0/html/SLES-admin/'
    >>> paths.pdf_path
    '/sles/16.0/pdf/SLES-admin_en.pdf'
    """

    xml: DeliverableXMLView
    """The XML data of the deliverable."""

    # git: Repo
    meta: Metadata | None = None  # TODO: Remove it?
    """The metadata of the deliverable, used for its root ID."""

    @cached_property
    def product_docset(self) -> str:
        """Return product and docset joined by a slash.

        :return: The path ``PRODUCT/DOCSET``, for example ``sles/16.0``.
        """
        return f"{self.xml.product_id}/{self.xml.docset_path}"

    @cached_property
    def relpath(self) -> str:
        """Return the relative path of the deliverable.

        :return: The path ``LANG/PRODUCT/DOCSET``, for example
            ``en-us/sles/16.0``.
        """
        return f"{self.xml.lang}/{self.product_docset}"

    @cached_property
    def zip_path(self) -> str:
        """Return the path to the ZIP file.

        :return: The path ``LANG/PRODUCT/DOCSET/PRODUCT-DOCSET-LANG.zip``,
            for example ``en-us/sles/16.0/sles-16.0-en-us.zip``.
        """
        product_id = self.xml.product_id
        docset_path = self.xml.docset_path
        lang = self.xml.lang
        return f"{lang}/{product_id}/{docset_path}/{product_id}-{docset_path}-{lang}.zip"

    def base_format_path(self, fmt: str) -> str:
        """Return the base path for a given format.

        The root ID comes from :attr:`meta`. If there is no metadata or no
        root ID, it is derived from the DC file name. The language is only
        part of the path if it is not the default language.

        :param fmt: The output format, for example ``html`` or ``single-html``.
        :return: The path ``/[LANG/]PRODUCT/DOCSET/FORMAT/ROOTID/``.
        :raises ValueError: If the deliverable has no DC file.

        >>> from types import SimpleNamespace
        >>> from docbuild.models.language import LanguageCode
        >>> xml = SimpleNamespace(
        ...     product_id="sles",
        ...     docset_path="16.0",
        ...     lang=LanguageCode(language="de-de"),
        ...     dcfile="DC-SLES-admin",
        ... )
        >>> DeliverablePaths(xml=xml).base_format_path("html")
        '/de-de/sles/16.0/html/SLES-admin/'
        """
        path = "/"
        dcfile = self.xml.dcfile
        if dcfile is None:
            raise ValueError("No DC filename found for path generation")

        fallback_rootid = dcfile.removeprefix("DC-")
        if self.meta is not None:
            if (rootid := self.meta.rootid) is None:
                # Derive rootid from the DC file
                rootid = fallback_rootid
        else:
            rootid = fallback_rootid

        # Suppress English
        if self.xml.lang != DEFAULT_LANG:
            path += f"{self.xml.lang}/"

        path += f"{self.xml.product_id}/{self.xml.docset_path}/{fmt}/{rootid}/"
        return path

    @cached_property
    def html_path(self) -> str:
        """Return the path to the HTML directory.

        :return: The result of :meth:`base_format_path` for ``html``.
        :raises ValueError: If the deliverable has no DC file.
        """
        return self.base_format_path("html")

    @cached_property
    def singlehtml_path(self) -> str:
        """Return the path to the single-HTML directory.

        :return: The result of :meth:`base_format_path` for ``single-html``.
        :raises ValueError: If the deliverable has no DC file.
        """
        return self.base_format_path("single-html")

    @cached_property
    def pdf_path(self) -> str:
        """Return the path to the PDF file.

        The file name is built from the DC file name and the PDF language tag,
        for example ``SLES-admin_en.pdf``. The language is only part of the
        path if it is not the default language.

        :return: The path ``/[LANG/]PRODUCT/DOCSET/pdf/NAME_TAG.pdf``.
        :raises ValueError: If the deliverable has no DC file.
        """
        path = "/"
        draft = ""  # TODO
        dcfile = self.xml.dcfile
        if dcfile is None:
            raise ValueError("No DC filename found for PDF path generation")
        name = dcfile.removeprefix("DC-")
        if self.xml.lang != DEFAULT_LANG:
            path += f"{self.xml.lang}/"

        path += f"{self.product_docset}/pdf/{name}{draft}_{self.xml.lang.pdf_tag}.pdf"
        return path

    def __repr__(self) -> str:
        """Return a string representation of the deliverable paths.

        :return: The class name with the :attr:`xml` and :attr:`meta` values.
        """
        return f"{self.__class__.__name__}(xml=({self.xml!s}), meta={self.meta!s})"
