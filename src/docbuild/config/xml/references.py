"""Check <ref/> links on a stitched XML configuration file.

A ``<ref/>`` element in a docset points to another part of the
configuration: a product, a docset, a deliverable, a subdeliverable
or an external link. After stitching, all these targets are in one
XML tree, so each reference can be checked with an XPath expression.

The main entry point is
:func:`docbuild.config.xml.references.check_stitched_references`.
It decides which kind of target a ``<ref/>`` points to and calls
one of these helpers:

* :func:`docbuild.config.xml.references.check_ref_to_subdeliverable`
* :func:`docbuild.config.xml.references.check_ref_to_deliverable`
* :func:`docbuild.config.xml.references.check_ref_to_link`
* :func:`docbuild.config.xml.references.check_ref_to_docset`
* :func:`docbuild.config.xml.references.check_ref_to_product`

Each helper returns ``None`` for a valid reference and an error
message for a broken one.
"""

from lxml import etree


def check_ref_to_subdeliverable(
    ref: etree._Element,
    attrs: dict[str, str],
) -> str | None:
    """Check reference to a subdeliverable.

    The reference is valid if the deliverable with the given DC file
    in the default language of the docset has the given subdeliverable.

    :param ref: The ``<ref/>`` element. It is used to find the root of
        the tree and the product and docset that contain the reference.
    :param attrs: The attributes of the ``<ref/>`` element. It must
        contain the keys ``product``, ``docset``, ``dc`` and
        ``subdeliverable``.
    :return: ``None`` if the reference is valid, otherwise an
        error message.

    >>> from lxml import etree
    >>> root = etree.fromstring(
    ...     '<docservconfig><product productid="sles"><docset setid="16.0">'
    ...     '<builddocs><language lang="en-us" default="1"><deliverable>'
    ...     '<dc>DC-SLES-all</dc><subdeliverable>book-admin</subdeliverable>'
    ...     '</deliverable></language></builddocs>'
    ...     '<internal><ref product="sles" docset="16.0" dc="DC-SLES-all"'
    ...     ' subdeliverable="book-admin"/></internal>'
    ...     '</docset></product></docservconfig>'
    ... )
    >>> ref = root.find(".//ref")
    >>> check_ref_to_subdeliverable(ref, dict(ref.attrib)) is None
    True
    >>> attrs = dict(ref.attrib, subdeliverable="book-missing")
    >>> print(check_ref_to_subdeliverable(ref, attrs))
    Failed reference from 'sles/16.0' to sles/16.0:DC-SLES-all#book-missing:
    Referenced subdeliverable does not exist.
    """
    product = attrs.get("product")
    docset = attrs.get("docset")
    dc = attrs.get("dc")
    subdeliverable = attrs.get("subdeliverable")
    # Build the XPath
    xpath = (  # Use // to be more robust against nesting
        f"//product[@productid = {product!r}]/docset[@setid = {docset!r}]"
        f"/builddocs/language[@default = 'true' or @default = 1]"
        f"/deliverable[dc = '{dc}'][subdeliverable = '{subdeliverable}']"
    )

    if not ref.getroottree().xpath(xpath):
        origin = ref.xpath(
            'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
        )
        return (
            f"Failed reference from {origin!r} to "
            f"{product}/{docset}:{dc}#{subdeliverable}: "
            "Referenced subdeliverable does not exist."
        )


def check_ref_to_deliverable(ref: etree._Element, attrs: dict[str, str]) -> str | None:
    """Check reference to a deliverable.

    The reference is valid if the default language of the docset has a
    deliverable with the given DC file and this deliverable has no
    subdeliverables. If it has subdeliverables, the reference must
    name one of them.

    :param ref: The ``<ref/>`` element. It is used to find the root of
        the tree and the product and docset that contain the reference.
    :param attrs: The attributes of the ``<ref/>`` element. It must
        contain the keys ``product``, ``docset`` and ``dc``.
    :return: ``None`` if the reference is valid, otherwise an
        error message.

    >>> from lxml import etree
    >>> root = etree.fromstring(
    ...     '<docservconfig><product productid="sles"><docset setid="16.0">'
    ...     '<builddocs><language lang="en-us" default="1">'
    ...     '<deliverable><dc>DC-SLES-admin</dc></deliverable>'
    ...     '</language></builddocs>'
    ...     '<internal><ref product="sles" docset="16.0" dc="DC-SLES-admin"/>'
    ...     '</internal></docset></product></docservconfig>'
    ... )
    >>> ref = root.find(".//ref")
    >>> check_ref_to_deliverable(ref, dict(ref.attrib)) is None
    True
    >>> attrs = dict(ref.attrib, dc="DC-SLES-missing")
    >>> print(check_ref_to_deliverable(ref, attrs))
    Failed reference from 'sles/16.0' to sles/16.0:DC-SLES-missing:
    Referenced deliverable does not exist.
    """
    product = attrs.get("product")
    docset = attrs.get("docset")
    dc = attrs.get("dc")

    # Build the XPath
    base_xpath = (  # Use // to be more robust against nesting
        f"//product[@productid = {product!r}]/docset[@setid = {docset!r}]"
        f"/builddocs/language[@default = 'true' or @default = 1]"
        f"/deliverable[dc = '{dc}']"
    )
    xpath_has_sub = f"{base_xpath}[subdeliverable]"
    xpath_hasnot_sub = f"{base_xpath}[not(subdeliverable)]"
    tree = ref.getroottree()

    origin = ref.xpath(
        'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
    )
    # A reference to a deliverable is only valid if it exists and
    # has no subdeliverables.
    if tree.xpath(xpath_hasnot_sub):
        return None  # Valid reference found

    # If we are here, it's an invalid reference. We need to find out why.
    if tree.xpath(xpath_has_sub):
        return (
            f"Failed reference from {origin!r} to {product}/{docset}:{dc}: "
            "Referenced deliverable has subdeliverables, "
            "you must choose a subdeliverable in your reference."
        )
    else:
        return (
            f"Failed reference from {origin!r} to {product}/{docset}:{dc}: "
            "Referenced deliverable does not exist."
        )


def check_ref_to_link(ref: etree._Element, attrs: dict[str, str]) -> str | None:
    """Check ref to an external link.

    The reference is valid if the default language of the docset has an
    external ``<link/>`` with the given ``linkid``.

    :param ref: The ``<ref/>`` element. It is used to find the root of
        the tree and the product and docset that contain the reference.
    :param attrs: The attributes of the ``<ref/>`` element. It must
        contain the keys ``product``, ``docset`` and ``link``.
    :return: ``None`` if the reference is valid, otherwise an
        error message.

    >>> from lxml import etree
    >>> root = etree.fromstring(
    ...     '<docservconfig><product productid="sles"><docset setid="16.0">'
    ...     '<builddocs><language lang="en-us" default="1"><external>'
    ...     '<link linkid="release-notes">https://www.suse.com/releasenotes/</link>'
    ...     '</external></language></builddocs>'
    ...     '<internal><ref product="sles" docset="16.0" link="release-notes"/>'
    ...     '</internal></docset></product></docservconfig>'
    ... )
    >>> ref = root.find(".//ref")
    >>> check_ref_to_link(ref, dict(ref.attrib)) is None
    True
    >>> attrs = dict(ref.attrib, link="missing-link")
    >>> print(check_ref_to_link(ref, attrs))
    Failed reference from 'sles/16.0' to sles/16.0@missing-link:
    Referenced external link does not exist.
    """
    product = attrs.get("product")
    docset = attrs.get("docset")
    link = attrs.get("link")

    xpath = (  # Use // to be more robust against nesting
        f"//product[@productid = {product!r}]/docset[@setid = {docset!r}]"
        f"/builddocs/language[@default = 'true' or @default = 1]"
        f"/external/link[@linkid = '{link}']"
    )

    tree = ref.getroottree()
    if not tree.xpath(xpath):
        origin = ref.xpath(
            'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
        )
        return (
            f"Failed reference from {origin!r} to {product}/{docset}@{link}: "
            "Referenced external link does not exist."
        )


def check_ref_to_docset(ref: etree._Element, attrs: dict[str, str]) -> str | None:
    """Check reference to a docset.

    The reference is valid if the product has a docset with the
    given ``setid``.

    :param ref: The ``<ref/>`` element. It is used to find the root of
        the tree and the product and docset that contain the reference.
    :param attrs: The attributes of the ``<ref/>`` element. It must
        contain the keys ``product`` and ``docset``.
    :return: ``None`` if the reference is valid, otherwise an
        error message.

    >>> from lxml import etree
    >>> root = etree.fromstring(
    ...     '<docservconfig><product productid="sles">'
    ...     '<docset setid="15-SP7"/>'
    ...     '<docset setid="16.0"><internal>'
    ...     '<ref product="sles" docset="15-SP7"/>'
    ...     '</internal></docset></product></docservconfig>'
    ... )
    >>> ref = root.find(".//ref")
    >>> check_ref_to_docset(ref, dict(ref.attrib)) is None
    True
    >>> attrs = dict(ref.attrib, docset="12-SP5")
    >>> print(check_ref_to_docset(ref, attrs))
    Failed reference from 'sles/16.0' to sles/12-SP5:
    Referenced docset does not exist.
    """
    product = attrs.get("product")
    docset = attrs.get("docset")
    xpath = (  # Use // to be more robust against nesting
        f"//product[@productid = {product!r}]/docset[@setid = {docset!r}]"
    )

    tree = ref.getroottree()
    if not tree.xpath(xpath):
        origin = ref.xpath(
            'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
        )
        return (
            f"Failed reference from {origin!r} to {product}/{docset}: "
            "Referenced docset does not exist."
        )


def check_ref_to_product(ref: etree._Element, attrs: dict[str, str]) -> str | None:
    """Check reference to a product.

    The reference is valid if the configuration has a product with the
    given ``productid``.

    :param ref: The ``<ref/>`` element. It is used to find the root of
        the tree and the product and docset that contain the reference.
    :param attrs: The attributes of the ``<ref/>`` element. It must
        contain the key ``product``.
    :return: ``None`` if the reference is valid, otherwise an
        error message.

    >>> from lxml import etree
    >>> root = etree.fromstring(
    ...     '<docservconfig><product productid="sles"><docset setid="16.0">'
    ...     '<internal><ref product="sled"/></internal>'
    ...     '</docset></product><product productid="sled"/></docservconfig>'
    ... )
    >>> ref = root.find(".//ref")
    >>> check_ref_to_product(ref, dict(ref.attrib)) is None
    True
    >>> attrs = dict(ref.attrib, product="missing-product")
    >>> print(check_ref_to_product(ref, attrs))
    Failed reference from 'sles/16.0' to missing-product:
    Referenced product does not exist.
    """
    product = attrs.get("product")

    xpath = f"//product[@productid = {product!r}]"  # Use // to be more robust
    tree = ref.getroottree()
    if not tree.xpath(xpath):
        origin = ref.xpath(
            'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
        )
        return (
            f"Failed reference from {origin!r} to {product}: "
            "Referenced product does not exist."
        )


def check_stitched_references(tree: etree._ElementTree) -> list[str]:
    """Check <ref> elements for broken references.

    This function is a Python equivalent of the
    ``global-check-ref-list.xsl`` stylesheet.

    The kind of target is taken from the attributes of each ``<ref/>``,
    from the most specific to the least specific:

    #. ``product``, ``docset``, ``dc`` and ``subdeliverable``: see
       :func:`check_ref_to_subdeliverable`
    #. ``product``, ``docset`` and ``dc``: see
       :func:`check_ref_to_deliverable`
    #. ``product``, ``docset`` and ``link``: see
       :func:`check_ref_to_link`
    #. ``product`` and ``docset``: see :func:`check_ref_to_docset`
    #. ``product`` only: see :func:`check_ref_to_product`

    A ``<ref/>`` without a ``product`` attribute is reported as an
    error, too. The RNC validation should catch it before.

    :param tree: The tree of the stitched XML file.
    :returns: A list of error messages for any broken references found.
        The list is empty if all references are valid.

    >>> from lxml import etree
    >>> tree = etree.ElementTree(etree.fromstring(
    ...     '<docservconfig><product productid="sles"><docset setid="16.0">'
    ...     '<internal><ref product="sles" docset="16.0"/>'
    ...     '<ref product="sles" docset="12-SP5"/></internal>'
    ...     '</docset></product></docservconfig>'
    ... ))
    >>> for error in check_stitched_references(tree):
    ...     print(error)
    Failed reference from 'sles/16.0' to sles/12-SP5:
    Referenced docset does not exist.
    """
    errors: list[str] = []

    # TODO: Make it concurrent using Python's `concurrent.futures` module.
    #       Consider using ThreadPoolExecutor or ProcessPoolExecutor to parallelize
    #       the processing of <ref> elements. Ensure thread safety when appending
    #       to the `errors` list, and handle exceptions raised during concurrent
    #       execution to avoid losing error messages.
    for ref in tree.iter("ref"):
        attrs = ref.attrib
        product = attrs.get("product")
        docset = attrs.get("docset")
        dc = attrs.get("dc")
        subdeliverable = attrs.get("subdeliverable")
        link = attrs.get("link")

        result = None
        # Case 1: Reference to a subdeliverable
        if subdeliverable and dc and docset and product:
            result = check_ref_to_subdeliverable(ref, attrs)

        # Case 2: Reference to a deliverable
        elif dc and docset and product:
            result = check_ref_to_deliverable(ref, attrs)

        # Case 3: Reference to an external link
        elif link and docset and product:
            result = check_ref_to_link(ref, attrs)

        # Case 4: Reference to a docset
        elif docset and product:
            result = check_ref_to_docset(ref, attrs)

        # Case 5: Reference to a product
        elif product:
            result = check_ref_to_product(ref, attrs)

        # Case 6: Invalid <ref> element
        else:
            origin = ref.xpath(
                'concat(ancestor::product/@productid, "/",  ancestor::docset/@setid)'
            )
            result = (
                f"Reference failed in {origin!r}. "
                "This issue should have been caught by the RNC validation: "
                "This is a docserv-stitch bug."
            )

        if result:
            errors.append(result)

    return errors
