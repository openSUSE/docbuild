"""Pydantic models for the Portal Homepage JSON.

The metadata step creates a :class:`~docbuild.models.homepage.Homepage` from
the portal config with :meth:`~docbuild.models.homepage.Homepage.from_portal`
and writes it to :file:`homepage.json` with
:meth:`~docbuild.models.homepage.Homepage.save`. This file holds the data for
the homepage of the documentation portal: the product families, the products
with their docsets, the SBP, TRD and Smart Docs categories, and the spotlight.

The other classes are the parts of this file:

* :class:`~docbuild.models.homepage.ProductFamily` for a product family.
* :class:`~docbuild.models.homepage.ProductItem` for a product, with its
  :class:`~docbuild.models.homepage.ProductDescription` and
  :class:`~docbuild.models.homepage.DocsetLink` items.
* :class:`~docbuild.models.homepage.CategoryItem` for an item in the SBP, TRD
  and Smart Docs lists.
"""

from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field

from ..config.xml.portal import PortalConfig


class ProductFamily(BaseModel):
    """Represents a product family on the homepage.

    A product family groups products, for example all Linux products.
    The data comes from an ``<item>`` in ``<productfamilies>`` of the
    portal config.

    >>> ProductFamily(name="Linux", rank="1", path="/linux")
    ProductFamily(name='Linux', rank='1', path='/linux')
    >>> ProductFamily(name="Linux")
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 1 validation error for ProductFamily
    """

    name: str
    """The name of the product family, for example ``Linux``."""

    rank: str
    """The sort position on the homepage.

    If the portal config has no rank, it is the position of the family in
    the list, starting at ``1``.
    """

    path: str = ""
    """The ``path`` attribute of the family in the portal config."""


class ProductDescription(BaseModel):
    """Represents a localized description for a product.

    It holds the title of one ``<desc>`` element of a product in the
    portal config.

    >>> ProductDescription(lang="en-us", default=True, description="Linux for servers")
    ProductDescription(lang='en-us', default=True, description='Linux for servers')
    >>> ProductDescription(lang="en-us")
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 1 validation error for ProductDescription
    """

    lang: str
    """The language code of the description, for example ``en-us``."""

    default: bool = False
    """Whether the description is in the default language ``en-us``."""

    description: str
    """The title of the description."""


class DocsetLink(BaseModel):
    """Represents a link to a docset.

    >>> DocsetLink(name="16.0", path="/sles/16.0/")
    DocsetLink(name='16.0', path='/sles/16.0/')
    >>> DocsetLink(name="16.0")
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 1 validation error for DocsetLink
    """

    name: str
    """The version of the docset, for example ``16.0``.

    If the docset has no ``<version>``, it is the ``xml:id`` of the docset.
    """

    path: str
    """The relative path of the docset, ``/PRODUCT/DOCSET/``."""


class ProductItem(BaseModel):
    """Represents an individual product listing on the homepage.

    The docsets of the product are split into two lists by their lifecycle.
    Docsets with the lifecycle ``unpublished`` are left out.
    In the JSON output, :attr:`product_family` is called ``productFamily``.

    >>> item = ProductItem(name="SUSE Linux Enterprise Server", product_family="Linux", rank="1")
    >>> item.model_dump(by_alias=True)["productFamily"]
    'Linux'
    >>> ProductItem(name="SUSE Linux Enterprise Server")
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 2 validation errors for ProductItem
    """

    name: str
    """The name of the product."""

    acronym: str = Field(default="", serialization_alias="acronym")
    """The ID of the product in the portal config, for example ``sles``."""

    product_family: str = Field(serialization_alias="productFamily")
    """The name of the product family of the product.

    If no product family has the ID from the ``family`` attribute, it is
    the value of this attribute.
    """

    description: list[ProductDescription] = Field(default_factory=list)
    """The descriptions of the product, one for each language."""

    rank: str
    """The sort position of the product on the homepage."""

    supported: list[DocsetLink] = Field(default_factory=list)
    """The docsets with the lifecycle ``supported`` or ``beta``."""

    unsupported: list[DocsetLink] = Field(default_factory=list)
    """The docsets with any other lifecycle, for example ``unsupported``."""


class CategoryItem(BaseModel):
    """Represents an item in SBP, TRD, or SmartDocs lists.

    Each docset of the ``sbp``, ``trd`` or ``smart`` product in the portal
    config becomes one item.

    >>> CategoryItem(name="Containerization", path="/smart/container/")
    CategoryItem(name='Containerization', path='/smart/container/')
    >>> CategoryItem(name="Containerization")
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 1 validation error for CategoryItem
    """

    name: str
    """The ``<listingversion>`` of the docset, or its ``<version>``."""

    path: str
    """The relative path of the docset, ``/PRODUCT/DOCSET/``."""


class Homepage(BaseModel):
    """The root model for homepage.json.

    Create it with :meth:`from_portal` and write it with :meth:`save`.
    In the JSON output, the fields use camelCase names, for example
    ``productFamilies`` for :attr:`product_families`.

    >>> homepage = Homepage(spotlight_text="New release")
    >>> homepage.model_dump(by_alias=True)["spotlightText"]
    'New release'
    >>> Homepage(spotlight_text=1)
    Traceback (most recent call last):
    ...
    pydantic_core._pydantic_core.ValidationError: 1 validation error for Homepage
    """

    model_config = ConfigDict(populate_by_name=True)

    product_families: list[ProductFamily] = Field(
        default_factory=list, serialization_alias="productFamilies"
    )
    """The product families, in the order of the portal config."""

    products_list: list[ProductItem] = Field(
        default_factory=list, serialization_alias="productsList"
    )
    """The products, without the ``sbp``, ``trd`` and ``smart`` products."""

    sbp_category_list: list[CategoryItem] = Field(
        default_factory=list, serialization_alias="sbpCategoryList"
    )
    """The docsets of the ``sbp`` product (SUSE Best Practices)."""

    trd_partner_list: list[CategoryItem] = Field(
        default_factory=list, serialization_alias="trdPartnerList"
    )
    """The docsets of the ``trd`` product (Technical Reference Documentation)."""

    smart_doc_category_list: list[CategoryItem] = Field(
        default_factory=list, serialization_alias="smartDocCategoryList"
    )
    """The docsets of the ``smart`` product (Smart Docs)."""

    spotlight_text: str = Field(default="", serialization_alias="spotlightText")
    """The text of the ``<spotlight>`` element, or an empty string."""

    spotlight_link: str = Field(default="", serialization_alias="spotlightLink")
    """The link of the spotlight.

    It is an empty string if the spotlight has no ``linkend`` attribute.
    """

    @classmethod
    def from_portal(cls, portal_config: PortalConfig) -> Self:
        """Extract homepage data from the PortalConfig.

        :param portal_config: The parsed portal config.
        :return: A new homepage with all lists and the spotlight filled in.

        >>> from lxml import etree
        >>> xml = etree.fromstring(
        ...     '<portal><productfamilies>'
        ...     '<item xml:id="f.linux">Linux</item>'
        ...     '</productfamilies></portal>'
        ... )
        >>> Homepage.from_portal(PortalConfig(source=xml)).product_families
        [ProductFamily(name='Linux', rank='1', path='')]
        """
        hp = cls()

        hp.product_families = [
            ProductFamily(**pf) for pf in portal_config.productfamilies
        ]

        hp.sbp_category_list = [
            CategoryItem(**c) for c in portal_config.get_categories("sbp")
        ]
        hp.trd_partner_list = [
            CategoryItem(**c) for c in portal_config.get_categories("trd")
        ]
        hp.smart_doc_category_list = [
            CategoryItem(**c) for c in portal_config.get_categories("smart")
        ]

        hp.products_list = [ProductItem(**p) for p in portal_config.products]

        spotlight = portal_config.spotlight
        hp.spotlight_text = spotlight.get("spotlightText", "")
        hp.spotlight_link = spotlight.get("spotlightLink", "")

        return hp

    def save(self, filepath: str | Path) -> None:
        """Serialize and save the model to a JSON file.

        The JSON keys use the camelCase names, for example
        ``productFamilies``. Missing parent directories are created, and an
        existing file is replaced.

        :param filepath: The path of the JSON file.
        """
        path = Path(filepath)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json(by_alias=True, indent=2))
