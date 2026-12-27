"""Deliverable model facade.

.. warning::

    The deliverable model assumes that the XML node has already been successfully
    validated against the schema. As such, the model does NOT have defensive checks
    for missing or malformed XML data.
    If the XML is invalid, behavior is undefined and may raise exceptions.

This module has the class :class:`~docbuild.models.deliverable.Deliverable`.
It uses two helper classes:

* :class:`~docbuild.models.deliverable.view.DeliverableXMLView` reads the
  values from the XML node.
* :class:`~docbuild.models.deliverable.paths.DeliverablePaths` builds the
  output paths.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cached_property, total_ordering
from typing import ClassVar, Literal, Self

from lxml import etree  # type: ignore[import]

from ...constants import DEFAULT_LANG
from ...utils.convert import convert2bool
from ..lifecycle import LifecycleFlag
from ..metadata import Metadata
from ..repo import Repo
from .paths import DeliverablePaths
from .view import DeliverableXMLView


@total_ordering
@dataclass
class Deliverable:
    """Deliverable model class operated on a validated config.

    * DeliverableXMLView owns facts you can derive from the XML node alone.
    * DeliverablePaths owns path construction.
    * Deliverable owns orchestration and non-XML domain objects.

    Deliverables are compared, sorted and hashed by their :attr:`full_id`.

    >>> from lxml import etree
    >>> portal = etree.fromstring('''
    ... <portal>
    ...   <product xml:id="sles">
    ...     <docset xml:id="sles.16.0" path="16.0" lifecycle="supported">
    ...       <resources>
    ...         <git remote="https://github.com/SUSE/doc-sle.git"/>
    ...         <locale lang="en-us">
    ...           <branch>maintenance/16.0</branch>
    ...           <deliverable xml:id="sles.admin">
    ...             <dc file="DC-SLES-admin">
    ...               <format html="1" pdf="0"/>
    ...             </dc>
    ...           </deliverable>
    ...         </locale>
    ...       </resources>
    ...     </docset>
    ...   </product>
    ... </portal>''')
    >>> deliverable = Deliverable(portal.find(".//deliverable"))
    >>> deliverable.pdlang
    'sles/16.0/en-us'
    >>> deliverable.full_id
    'sles/16.0/maintenance_16.0/en-us:DC-SLES-admin'
    >>> deliverable.format
    {'html': True, 'single-html': False, 'pdf': False, 'epub': False}
    >>> deliverable.lifecycle
    <LifecycleFlag.supported: 1>
    >>> deliverable.paths.html_path
    '/sles/16.0/html/SLES-admin/'
    """

    # -- Instance variables
    _node: etree._Element = field(repr=False)
    """The ``<deliverable>`` element."""

    _metafile: str | None = field(repr=False, default=None)
    """The path of the metadata file, see :attr:`metafile`."""

    # TODO: Is that still needed?
    _meta: Metadata | None = None
    """The parsed metadata, see :attr:`meta`."""

    # -- "Private" methods for internal use in properties
    #def _base_format_path(self, fmt: str) -> str:
    #    """Return the base path for a specific output format."""
    #    return self.paths.base_format_path(fmt)

    def _append_id_deliverable(self, identifier: str) -> str:
        """Append the DC filename (or target ID) suffix to an identifier when present.

        :param identifier: The identifier without a suffix, for example
            ``sles/16.0/en-us``.
        :return: The identifier, a colon and the DC filename. Without a DC
            filename, the target ID is used. If both are missing, the result
            ends with the colon.
        """
        suffix = self.xml.dcfile or self.xml.target_id
        if suffix:
            return f"{identifier}:{suffix}"
        return f"{identifier}:"

    # -- XML-derived properties
    @cached_property
    def xml(self) -> DeliverableXMLView:
        """Return the XML view of this deliverable.

        :return: The view that reads all values from the ``<deliverable>`` element.
        """
        return DeliverableXMLView(self._node)

    @cached_property
    def paths(self) -> DeliverablePaths:
        """Return the path helper for this deliverable.

        The helper gets the value that :attr:`meta` has on the first access.
        Set the metadata before you use this property.

        :return: The helper that builds the relative directory, the ZIP path and
            the output paths.
        """
        return DeliverablePaths(self.xml, self.meta)

    @cached_property
    def pdlang(self) -> str:
        """Return product/docset/language identifier.

        :return: The identifier ``PRODUCT/DOCSET/LANG``, for example
            ``sles/16.0/en-us``.
        """
        return f"{self.xml.product_docset}/{self.xml.lang}"

    @cached_property
    def pdlangdc(self) -> str:
        """Return product/docset/language plus DC filename identifier.

        :return: The identifier ``PRODUCT/DOCSET/LANG:DCFILE``, for example
            ``sles/16.0/en-us:DC-SLES-admin``. Without a DC filename, the
            target ID is used after the colon.
        """
        # TODO: what to do for a pre-built deliverable?
        return self._append_id_deliverable(self.pdlang)

    @cached_property
    def full_id(self) -> str:
        """Return the canonical unique identifier for this deliverable.

        In contrast to :attr:`pdlangdc`, it also contains the branch. The branch
        name is changed with :meth:`make_safe_name`.

        :return: The identifier ``PRODUCT/DOCSET/BRANCH/LANG:DCFILE``, for example
            ``sles/16.0/maintenance_16.0/en-us:DC-SLES-admin``. Without a DC
            filename, the target ID is used after the colon.
        :raises ValueError: If no branch is found.
        """
        branch = self.make_safe_name(self.branch)
        identifier = f"{self.xml.product_docset}/{branch}/{self.xml.lang}"
        return self._append_id_deliverable(identifier)

    @cached_property
    def docsuite(self) -> str:
        """Return docsuite identifier in ``product/docset/lang:dc`` format.

        :return: The same value as :attr:`pdlangdc`.
        """
        # TODO: what to do for a pre-built deliverable?
        return self._append_id_deliverable(self.pdlang)

    @cached_property
    def lang_is_default(self) -> bool:
        """Return ``True`` when the language node is marked as default.

        :return: ``True`` if the language is ``en-us``, ``False`` otherwise.
        """
        return self.xml.lang == DEFAULT_LANG

    @property
    def default_deliverables(self) -> Iterator[Self]:
        """Yield all deliverables defined in the docset's default locale.

        The default locale is ``en-us``. For a translated deliverable, these are
        the English deliverables of the same docset.

        :return: An iterator with a new
            :class:`~docbuild.models.deliverable.Deliverable` for each
            ``<deliverable>`` element. It is empty if the docset has no default
            locale.
        """
        return (type(self)(node) for node in self.xml.default_deliverable_nodes())

    @cached_property
    def branch(self) -> str:
        """Return the branch for this deliverable, with fallback lookup.

        The branch comes from the locale of the deliverable. If this locale has no
        branch, the first branch of a locale other than ``en-us`` in the same
        docset is used.

        :return: The branch name, for example ``maintenance/16.0``.
        :raises ValueError: If no branch is found.
        """
        if branch := self.xml.branch():
            return branch
        if fallback_branch := self.xml.branch_from_fallback_locale():
            return fallback_branch
        # This shouldn't happen if the XML is valid,
        # but we want to be sure to fail loudly if it does
        raise ValueError(f"No branch found for this deliverable {self.pdlangdc}")

    @cached_property
    def subdir(self) -> str:
        """Return configured subdirectory or an empty string.

        :return: The subdirectories of the locale and the deliverable, joined by a
            slash, for example ``l10n/sles/de-de``. The string is empty if there
            is no ``<subdir>`` element.
        """
        return self.xml.subdir()

    @cached_property
    def git(self) -> Repo | None:
        """Return the Git repository configuration for this deliverable.

        :return: The repository from the ``<git>`` element of the docset, or
            ``None`` if there is no such element.
        """
        if repo := self.xml.git_remote():
            return repo
        return None

    @property
    def has_git_repo(self) -> bool:
        """Check if the deliverable has a git repository.

        :return: ``True`` if the docset has a ``<git>`` element with a remote,
            ``False`` otherwise.
        """
        # The git_remote() method on the XML view is the source of truth.
        # If it returns a Repo object, then a git repo is configured.
        return self.xml.git_remote() is not None

    @cached_property
    def format(self) -> dict[Literal["html", "single-html", "pdf", "epub"], bool]:
        """Return enabled output formats normalized to booleans.

        :return: A dictionary with the keys ``html``, ``single-html``, ``pdf`` and
            ``epub``. The value is ``True`` if the format is enabled. The
            dictionary is empty if the deliverable has no format information.
        """
        attrs = self.xml.format_attrs()
        if attrs is None:
            return {}

        expected: tuple[Literal["html", "single-html", "pdf", "epub"], ...] = (
            "html",
            "single-html",
            "pdf",
            "epub",
        )
        return {fmt: convert2bool(attrs[fmt]) for fmt in expected if fmt in attrs}

    @cached_property
    def lifecycle(self) -> LifecycleFlag:
        """Return the lifecycle of the containing docset.

        :return: The flag for the ``lifecycle`` attribute of the docset. If the
            attribute is missing, it is ``LifecycleFlag.unknown``.
        :raises ValueError: If the attribute has an unknown lifecycle name.
        """
        return LifecycleFlag.from_str(self.xml.docset_node.get("lifecycle") or "")

    @property
    def metafile(self) -> str | None:
        """Return the metadata file path.

        :return: The path of the metadata file, or ``None`` if it was not set.
        """
        # TODO: Is that still needed?
        return self._metafile

    @metafile.setter
    def metafile(self, value: str) -> None:
        """Set the metadata file path.

        :param value: The path of the metadata file.
        """
        # TODO: Is that still needed?
        self._metafile = value

    @property
    def meta(self) -> Metadata | None:
        """Return parsed metadata for this deliverable.

        :return: The metadata, or ``None`` if it was not set.
        """
        # TODO: Is that still needed?
        return self._meta

    @meta.setter
    def meta(self, value: Metadata) -> None:
        """Set parsed metadata for this deliverable.

        :param value: The parsed metadata.
        :raises TypeError: If the value is not a
            :class:`~docbuild.models.metadata.Metadata` object.
        """
        # TODO: Is that still needed?
        if not isinstance(value, Metadata):
            raise TypeError(f"Expected Metadata, got {type(value)}")
        self._meta = value

    def __eq__(self, other: object) -> bool:
        """Return True if the other deliverable has the same full ID.

        :param other: The object to compare with.
        :return: ``True`` if both have the same :attr:`full_id`, ``False`` if not.
            For an object of another type, it is ``NotImplemented``.
        """
        if not isinstance(other, Deliverable):
            return NotImplemented
        return self.full_id == other.full_id

    def __lt__(self, other: object) -> bool:
        """Compare two Deliverable objects for sorting.

        :param other: The object to compare with.
        :return: ``True`` if the :attr:`full_id` of this deliverable comes first in
            alphabetical order, ``False`` if not. For an object of another type,
            it is ``NotImplemented``.
        """
        if not isinstance(other, Deliverable):
            return NotImplemented
        return self.full_id < other.full_id

    def __hash__(self) -> int:
        """Return a hash based on the stable full identifier.

        :return: The hash of :attr:`full_id`.
        """
        return hash(self.full_id)

    def __repr__(self) -> str:
        """Return a concise debug representation of this deliverable.

        :return: The class name with the product ID, docset path, language, branch
            and DC filename.
        """
        # return (
        #     f"{self.__class__.__name__}(productid={self.productid!r}, "
        #     f"docsetid={self.docsetid!r}, lang={self.lang!r}, "
        #     f"branch={self.branch!r}, dcfile={self.dcfile!r})"
        # )
        return f"{self.__class__.__name__}({self.xml!s})"

    @staticmethod
    def make_safe_name(name: str) -> str:
        """Normalize a string for safe use in filenames and path fragments.

        The characters ``/``, ``*`` and ``?`` become an underscore and ``:``
        becomes a hyphen. The characters ``<``, ``>`` and the backslash are removed.

        :param name: The string to change, for example a branch name.
        :return: The string with these characters replaced or removed.

        >>> Deliverable.make_safe_name("maintenance/16.0")
        'maintenance_16.0'
        >>> Deliverable.make_safe_name("sles:<admin>")
        'sles-admin'
        """
        table = str.maketrans(
            {"/": "_", ":": "-", "*": "_", "?": "_", "<": "", ">": "", "\\": ""}
        )
        return name.translate(table)
