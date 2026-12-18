"""Module for defining the Doctype model.

A doctype selects deliverables from the portal config, for example
``sles/15-SP6@supported/en-us``. The CLI commands take doctypes as
arguments. :meth:`~docbuild.models.doctype.Doctype.xpath` turns a doctype
into an XPath expression that finds the matching deliverables.

The module contains the :class:`~docbuild.models.doctype.Doctype` model.
"""

from collections.abc import Iterator
from itertools import product
import re
from typing import ClassVar, Self, cast

from lxml import etree  # type: ignore
from pydantic import BaseModel, Field, field_validator

from ..constants import DEFAULT_LANG
from .language import LanguageCode
from .lifecycle import LifecycleFlag
from .product import Product


# --- Models
class Doctype(BaseModel):
    """A "doctype" that comprises of a product, docset, lifecycle, and language.

    The format has the following syntax:

    .. code-block:: text

       [/]?[PRODUCT]/[DOCSET...][@LIFECYCLES...][/[LANGS...]][:DELIVERABLES...]

    The placeholders mean the following:

    * ``PRODUCT``: a lowercase acronym of a SUSE product, e.g. ``sles``
    * ``DOCSETS``: one or more docsets of the mentioned product, separated by comma
    * ``LIFECYCLES``: zero or more lifecycles, separated by comma or pipe.
      Default to ``unknown`` if omitted.
    * ``LANGS``: zero or more languages, separated by comma.
      Default to English (``en-us``) if omitted.
    * ``DELIVERABLES``: zero or more deliverable IDs or DC filenames, separated
      by comma. Omit to select all deliverables.

    :raises pydantic_core.ValidationError: if the input values are invalid.

    >>> doctype = Doctype.from_str("sles/15-SP6@supported/en-us,de-de")
    >>> doctype.product
    <Product.sles: 'SUSE Linux Enterprise Server'>
    >>> doctype.docset
    ['15-SP6']
    >>> doctype.lifecycle.name
    'supported'
    >>> doctype.langs
    [LanguageCode(language='de-de'), LanguageCode(language='en-us')]

    See also: :ref:`build-deliverables`
    """

    product: Product = Field(
        title="A SUSE product",
        description="A SUSE product is a lowercase acronym.",
        examples=["sles", "smart"],
    )
    """A SUSE product is a lowercase acronym"""

    docset: list[str] = Field(
        title="A specific 'docset' of a product",
        description=(
            "A specific release or version of a product. "
            "Values can be combined using commas. "
            "After validation, docsets are sorted."
        ),
        examples=["15-SP6", "systems-management"],
    )
    """A specific 'docset' of a product (usually a release or version)"""

    lifecycle: LifecycleFlag = Field(
        title="The state of the Doctype",
        default=LifecycleFlag.unknown,
        description=(
            "One or more lifecycle states that indicate the "
            "support or development. "
            "Values can be combined using commas or pipes."
        ),
        examples=["supported", "beta", "unsupported"],
    )
    """The state  (supported, beta, etc.) of the Doctype"""

    langs: list[LanguageCode] = Field(
        title="A natural language",
        default=[LanguageCode(language="en-us")],
        description=(
            "The natural language containing language and country. "
            "Values can be combined using commas. "
            "After validation, langs are sorted"
        ),
        examples=["en-us", "de-de"],
    )
    """A natural language containing language and country"""

    deliverables: list[str] = Field(
        title="Specific deliverables to select",
        default_factory=list,
        description=(
            "Optional deliverable IDs or DC filenames, separated by commas. "
            "After validation, deliverables are deduplicated and sorted. "
            "An empty list selects all deliverables."
        ),
        examples=["DC-sles-admin", "sles.16.1.admin"],
    )
    """Optional deliverable IDs or DC filenames (empty means all deliverables)"""

    # Pre-compile regex for efficiency
    # The regex contains non-capturing groups on purpose
    # This leads to None in the result if that group isn't matched
    _DELIVERABLE_ITEM_REGEX: ClassVar[re.Pattern] = re.compile(r"^[\w.+-]+$")
    _DOCTYPE_REGEX: ClassVar[re.Pattern] = re.compile(
        r"^"                                 # start
        r"(?:/?([^/@:]+|\*))?"               # optional product (group 1)
        r"/(?:([^/@:]+|\*))?"                # optional docset (group 2)
        r"(?:@([a-z]+(?:[,|][a-z]+)*))?"     # optional lifecycle (group 3)
        r"(?:/(\*|[\w-]+(?:,[\w-]+)*)?)?"    # optional langs (group 4)
        r"(?::([\w.+-]+(?:,[\w.+-]+)*))?$",  # optional deliverables (group 5)
    )

    # dunder methods
    def __eq__(self: Self, other: object) -> bool:
        """Check equality with another Doctype, ignoring order in docset/langs.

        :param other: The object to compare with.
        :return: ``True`` if the product, the lifecycle, the docsets and the
            languages are equal. ``NotImplemented`` if ``other`` is not a
            :class:`Doctype`.

        >>> a = Doctype.from_str("sles/15-SP6,15-SP7")
        >>> a == Doctype.from_str("sles/15-SP7,15-SP6")
        True
        >>> a == Doctype.from_str("sles/15-SP6,15-SP7@beta")
        False
        """
        if not isinstance(other, Doctype):
            return NotImplemented

        return (
            self.product == other.product
            and self.lifecycle == other.lifecycle
            and set(self.docset) == set(other.docset)
            and set(self.langs) == set(other.langs)
            and set(self.deliverables) == set(other.deliverables)
        )

    def __lt__(self: Self, other: object) -> bool:
        """Check if this Doctype is less than another Doctype.

        The doctypes are compared by product, then lifecycle, then docsets,
        then languages, and then deliverables.

        :param other: The object to compare with.
        :return: ``True`` if this doctype sorts before ``other``.
            ``NotImplemented`` if ``other`` is not a :class:`Doctype`.

        >>> Doctype.from_str("sles/15-SP6") < Doctype.from_str("sles/15-SP7")
        True
        """
        if not isinstance(other, Doctype):
            return NotImplemented

        # Define sort priority: product > lifecycle > docset > langs > deliverables
        return (
            self.product,
            self.lifecycle,
            self.docset,  # we rely on a sorted docset
            self.langs,  # we rely on sorted languages
            self.deliverables,  # we rely on sorted deliverables
        ) < (
            other.product,
            other.lifecycle,
            other.docset,
            other.langs,
            other.deliverables,
        )

    def __str__(self: Self) -> str:
        """Implement str(self).

        :return: The doctype in the format
            ``PRODUCT/DOCSETS@LIFECYCLES/LANGS[:DELIVERABLES]``.

        >>> str(Doctype.from_str("sles/16.0"))
        'sles/16.0@unknown/en-us'
        >>> str(Doctype.from_str("sles/16.0/en-us:DC-foo,DC-bar"))
        'sles/16.0@unknown/en-us:DC-bar,DC-foo'
        """
        langs_str = ",".join(lang.language for lang in self.langs)
        docset_str = ",".join(self.docset)
        base = f"{self.product.acronym}/{docset_str}@{self.lifecycle.name}/{langs_str}"
        if self.deliverables:
            return f"{base}:{','.join(self.deliverables)}"
        return base

    def __repr__(self: Self) -> str:
        """Implement repr(self).

        :return: The class name with the product, the docsets, the lifecycle,
            the languages, and any requested deliverables.

        >>> Doctype.from_str("sles/15-SP6@supported/en-us,de-de")
        Doctype(product='sles', docset=[15-SP6], lifecycle='supported', langs=[de-de,en-us])
        """
        langs_str = ",".join(lang.language for lang in self.langs)
        docset_str = ",".join(self.docset)
        deliv_part = (
            f", deliverables=[{','.join(self.deliverables)}]"
            if self.deliverables
            else ""
        )
        return (
            f"{self.__class__.__name__}(product={self.product.acronym!r}, "
            f"docset=[{docset_str}], "
            f"lifecycle={self.lifecycle.name!r}, "
            f"langs=[{langs_str}]"
            f"{deliv_part}"
            f")"
        )

    def __contains__(self: Self, other: "Doctype") -> bool:
        """Return if bool(other in self).

        Every part of a Doctype is compared element-wise.
        A ``*`` for the product, the docsets or the languages of this doctype
        matches every value. An empty ``deliverables`` list matches every
        deliverable selection.

        :param other: The doctype to look for.
        :return: ``True`` if every part of ``other`` is part of this doctype.
            ``NotImplemented`` if ``other`` is not a :class:`Doctype`.

        >>> wanted = Doctype.from_str("sles/15-SP6@supported/en-us")
        >>> wanted in Doctype.from_str("sles/*@supported/*")
        True
        >>> wanted in Doctype.from_str("sled/*@supported/en-us")
        False
        """
        if not isinstance(other, Doctype):
            return NotImplemented

        return all(
            [
                self.product == other.product or self.product is Product.ALL,
                set(other.docset).issubset(self.docset) or "*" in self.docset,
                other.lifecycle in self.lifecycle,
                set(other.langs).issubset(self.langs) or "*" in self.langs,
                not self.deliverables
                or (
                    bool(other.deliverables)
                    and set(other.deliverables).issubset(self.deliverables)
                ),
            ],
        )

    def __hash__(self: Self) -> int:
        """Implement hash(self).

        :return: The hash of the product, the lifecycle, the docsets, the
            languages, and the deliverables.

        >>> a = Doctype.from_str("sles/16.0@supported")
        >>> hash(a) == hash(Doctype.from_str("sles/16.0@supported"))
        True
        >>> hash(a) == hash(Doctype.from_str("sles/16.0@beta"))
        False
        """
        return hash(
            (
                self.product,
                self.lifecycle,
                tuple(self.docset),
                tuple(self.langs),
                tuple(self.deliverables),
            ),
        )

    def iter_doctypes(self: Self,
                      portal_root: etree._Element | None = None) -> Iterator["Doctype"]:
        """Iterate over all docset and language combinations.

        The iteration order is docset-major: for each docset, iterate all
        languages. This is the Cartesian product of ``docset`` and ``langs``.

        If ``portal_root`` is given, wildcard values (``*``) are expanded from
        the parsed portal XML tree. Without ``portal_root``, wildcards remain
        symbolic.

        >>> doctype = Doctype.from_str("sles/15-SP6,15-SP7/en-us,de-de")
        >>> [
        ...     f"{item.product.acronym}/{item.docset[0]}/{item.langs[0].language}"
        ...     for item in doctype.iter_doctypes()
        ... ]
        ['sles/15-SP6/de-de', 'sles/15-SP6/en-us', 'sles/15-SP7/de-de', 'sles/15-SP7/en-us']

        :param portal_root: The parsed portal config. If it is given, a ``*``
            for the product, the docsets or the languages is replaced by the
            values from the portal config.
        :yield: One doctype for each combination, with one product, one
            docset and one language, sorted by product, docset and language.
        """
        has_product_wildcard = self.product is Product.ALL
        has_docset_wildcard = "*" in self.docset
        has_lang_wildcard = any(lang.language == "*" for lang in self.langs)

        product_values = [self.product]
        if portal_root is not None and has_product_wildcard:
            product_values = [
                self.coerce_product(product_id)
                for product_id in sorted(
                    {
                        product_id
                        for product_id in portal_root.xpath("product/@xml:id")
                        if product_id
                    },
                )
            ]

        combinations: set[tuple[Product, str, LanguageCode]] = set()

        for product_value in product_values:
            docsets = self.docset
            if portal_root is not None and has_docset_wildcard:
                docsets = sorted(
                    {
                        cast(str, docset)
                        for docset in portal_root.xpath(
                            f"product[@xml:id={product_value.acronym!r}]/docset/@path",
                        )
                        if docset
                    },
                )

            docset_lang_pairs = {
                (docset, lang) for docset, lang in product(docsets, self.langs)
            }
            if portal_root is not None and has_lang_wildcard:
                docset_lang_pairs: set[tuple[str, LanguageCode]] = {
                    (docset, LanguageCode(language=lang))
                    for docset in docsets
                    for lang in sorted(
                        {
                            cast(str, lang)
                            for lang in portal_root.xpath(
                                (
                                    f"product[@xml:id={product_value.acronym!r}]"
                                    f"/docset[@path={docset!r}]"
                                    "/resources/locale/@lang"
                                ),
                            )
                            if lang
                        },
                    )
                }

            combinations.update(
                (product_value, docset, lang)
                for docset, lang in docset_lang_pairs
            )

        for product_value, docset, lang in sorted(
            combinations,
            key=lambda item: (item[0].acronym, item[1], item[2].language),
        ):
            yield self.model_copy(
                update={
                    "product": product_value,
                    "docset": [docset],
                    "langs": [lang],
                },
            )

    # Validators
    @field_validator("product", mode="before")
    @classmethod
    def coerce_product(cls, value: str | Product) -> Product:
        """Convert a string into a valid Product.

        :param value: A product acronym like ``sles``, or a
            :class:`~docbuild.models.product.Product`.
        :return: The :class:`~docbuild.models.product.Product`.
        :raises ValueError: If the acronym is not a known product.

        >>> Doctype.coerce_product("sles").acronym
        'sles'
        >>> Doctype.coerce_product("foo")
        Traceback (most recent call last):
        ...
        ValueError: 'foo' is not a valid Product.
        """
        return value if isinstance(value, Product) else Product(value)

    @field_validator("docset", mode="before")
    @classmethod
    def coerce_docset(cls, value: str | list[str]) -> list[str]:
        """Convert a string into a list.

        :param value: The docsets as a comma-separated string or a list.
        :return: The sorted list of docsets.

        >>> Doctype.coerce_docset("15-SP7,15-SP6")
        ['15-SP6', '15-SP7']
        """
        return sorted(value.split(",")) if isinstance(value, str) else sorted(value)

    @field_validator("langs", mode="before")
    @classmethod
    def coerce_langs(cls: type["Doctype"], value: str | list[str | LanguageCode]) -> list[LanguageCode]:
        """Convert a comma-separated string or a list of strings into LanguageCode.

        :param value: The languages as a comma-separated string, or a list
            of strings and :class:`~docbuild.models.language.LanguageCode`
            objects.
        :return: The sorted list of
            :class:`~docbuild.models.language.LanguageCode` objects.

        >>> Doctype.coerce_langs("en-us,de-de")
        [LanguageCode(language='de-de'), LanguageCode(language='en-us')]
        """
        # Allow list of strings or Language enums
        if isinstance(value, str):
            value = sorted(value.split(","))
        return sorted(
            [
                lang if isinstance(lang, LanguageCode) else LanguageCode(language=lang)
                for lang in value
            ]
        )

    @field_validator("deliverables", mode="before")
    @classmethod
    def coerce_deliverables(cls, value: str | list[str] | None) -> list[str]:
        """Convert a comma-separated string or list into sorted unique IDs.

        :param value: Deliverable IDs or DC filenames as a comma-separated
            string, a list, or ``None``.
        :return: The sorted, deduplicated list of deliverable identifiers.
        :raises ValueError: If any deliverable identifier is empty or invalid.

        >>> Doctype.coerce_deliverables("DC-foo,DC-bar,DC-foo")
        ['DC-bar', 'DC-foo']
        """
        if value is None or value == "":
            return []
        raw_items = value.split(",") if isinstance(value, str) else list(value)
        cleaned: list[str] = []
        for item in raw_items:
            if not isinstance(item, str) or not cls._DELIVERABLE_ITEM_REGEX.match(item):
                raise ValueError(f"Invalid deliverable identifier: {item!r}")
            cleaned.append(item)
        return sorted(set(cleaned))

    @classmethod
    def from_str(cls: type["Doctype"],
                 doctype_str: str,
                 *,
                 default_lang: str=DEFAULT_LANG) -> "Doctype":
        """Parse a string that adheres to the doctype format.

        :param doctype_str: A string that adheres to the doctype format.
        :param default_lang: The default language to use if none is specified (by default, "en-us").
        :return: A Doctype object.
        :raise ValueError: If the input string is invalid.

        The language segment is optional: ``sles/16`` and ``sles/16/`` all select
        English (``en-us``) by default, while ``sles/16/*`` and ``sles/16@supported/*``
        are all equivalent and select *all* languages. An optional
        ``:DELIVERABLE[,DELIVERABLE...]`` suffix restricts the selection to
        specific deliverable IDs or DC filenames (and also works when the
        language is omitted, e.g. ``sles/16:DC-foo``).

        >>> str(Doctype.from_str("sles/16.0"))
        'sles/16.0@unknown/en-us'
        >>> str(Doctype.from_str("sles/16.0:DC-foo"))
        'sles/16.0@unknown/en-us:DC-foo'
        >>> Doctype.from_str("sles")
        Traceback (most recent call last):
        ...
        ValueError: Invalid doctype string format: 'sles'
        """
        match = cls._DOCTYPE_REGEX.match(doctype_str)

        if not match:
            raise ValueError(f"Invalid doctype string format: {doctype_str!r}")

        product, docset, lifecycle, langs, deliverables = match.groups()
        product = "*" if not product else product
        docset = "*" if not docset else docset
        lifecycle = "unknown" if lifecycle is None else lifecycle
        langs = default_lang if not langs else langs
        return cls(
            product=cls.coerce_product(product),
            docset=docset,
            lifecycle=lifecycle,
            langs=langs,
            deliverables=[] if deliverables is None else deliverables,
        )

    def xpath(self: Self, absolute:bool=False) -> str:
        """Return an XPath expression for this Doctype to find all deliverables.

        >>> result = Doctype.from_str("sles/15-SP6@supported/en-us,de-de").xpath()
        >>> expected = (
        ...     "product[@xml:id='sles']/docset[@path='15-SP6']"
        ...     "[@lifecycle='supported']"
        ...     "/resources/locale[@lang='de-de' or @lang='en-us']"
        ... )
        >>> result == expected
        True

        :param absolute: Not used at the moment. The expression is always
            relative to the root element of the portal config.
        :return: An XPath expression that can be used to find all
            deliverables that match this Doctype.
        """
        # Example: /sles/15-SP6@supported/en-us,de-de
        product = "product"
        if self.product is not Product.ALL:
            product += f"[@xml:id={self.product.acronym!r}]"

        docset = self.docset_xpath_segment()
        docset += self.lifecycle_xpath_segment()
        locale = self.locale_xpath_segment()
        return f"{product}/{docset}/resources/{locale}"

    def product_xpath_segment(self: Self) -> str:
        """Return the XPath segment for the product node.

        Example: "product[@xml:id='sles']" or "product"

        :return: ``product`` with a predicate for the product, or only
            ``product`` if the product is ``*``.

        >>> Doctype.from_str("sles/16.0").product_xpath_segment()
        "product[@xml:id='sles']"
        >>> Doctype.from_str("*/16.0").product_xpath_segment()
        'product'
        """
        if self.product is not Product.ALL:
            return f"product[@xml:id={self.product.acronym!r}]"
        return "product"

    def docset_xpath_segment(self: Self, docset: str | None = None) -> str:
        """Return the XPath segment for the docset node.

        Example: "docset[@path='15-SP6']" or "docset"

        :param docset: One docset to use instead of the docsets of this
            doctype. ``*`` gives ``docset`` without a predicate.
        :return: ``docset`` with a predicate for the docsets, or only
            ``docset`` if the docsets contain ``*``.

        >>> Doctype.from_str("sles/15-SP6,15-SP7").docset_xpath_segment()
        "docset[@path='15-SP6' or @path='15-SP7']"
        >>> Doctype.from_str("sles/15-SP6").docset_xpath_segment("16.0")
        "docset[@path='16.0']"
        >>> Doctype.from_str("sles/*").docset_xpath_segment()
        'docset'
        """
        if docset is not None:
            if docset != "*":
                return f"docset[@path={docset!r}]"
            return "docset"

        if self.docset and "*" not in self.docset:
            setids = [f"@path={d!r}" for d in self.docset if d != "*"]
            setids_str = " or ".join(setids)
            return f"docset[{setids_str}]"
        return "docset"

    def lifecycle_xpath_segment(self: Self) -> str:
        """Return the XPath segment for the lifecycle node.

        Example: "docset[@lifecycle='supported']" or "docset"

        :return: Only the predicate, for example
            ``[@lifecycle='supported' or @lifecycle='beta']``, without the
            ``docset`` step. An empty string if the lifecycle is ``unknown``.

        >>> Doctype.from_str("sles/16.0@supported,beta").lifecycle_xpath_segment()
        "[@lifecycle='supported' or @lifecycle='beta']"
        >>> Doctype.from_str("sles/16.0").lifecycle_xpath_segment()
        ''
        """
        if self.lifecycle and self.lifecycle != LifecycleFlag.unknown:
            lifecycle = " or ".join(
                [
                    f"@lifecycle={lc.name!r}"
                    for lc in self.lifecycle
                ]
            )
            return f"[{lifecycle}]"
        return ""

    def locale_xpath_segment(self: Self) -> str:
        """Return the XPath segment for the language node.

        Example: "resources/locale[@lang='en-us']" or "resources/locale"

        :return: The ``locale`` step with a predicate for the languages,
            without ``resources/``. Only ``locale`` if the languages contain
            ``*``, and ``locale[@lang='en-us']`` if there are no languages.

        >>> Doctype.from_str("sles/16.0/en-us,de-de").locale_xpath_segment()
        "locale[@lang='de-de' or @lang='en-us']"
        >>> Doctype.from_str("sles/16.0/*").locale_xpath_segment()
        'locale'
        """
        language = "locale"
        has_wildcard = any(lang.language == "*" for lang in self.langs)
        if self.langs and not has_wildcard:
            language = " or ".join([f"@lang={lang.language!r}" for lang in self.langs])
            language = f"locale[{language}]"
        elif not self.langs:
            # Toms' Suggestion: Fallback to English if no language is specified
            language += "[@lang='en-us']"
        return language
