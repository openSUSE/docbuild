"""Utility functions for merging Doctype instances."""

from collections.abc import Sequence
from itertools import chain

from ..models.doctype import Doctype
from ..models.language import LanguageCode


def merge_docsets(ds1: Sequence[str], ds2: Sequence[str]) -> list[str]:
    """Merge two docset lists, ensuring no duplicates and sorted order.

    :param ds1: First list of docsets.
    :param ds2: Second list of docsets.
    :return: Merged list of docsets.
    """
    return sorted(set(chain(ds1, ds2)))  # sorted(set(ds1 + ds2))


def merge_langs(
    langs1: Sequence[LanguageCode],
    langs2: Sequence[LanguageCode],
) -> list[LanguageCode]:
    """Merge two lists of LanguageCode objects.

    Ensuring no duplicates and sorted order.

    :param langs1: First list of LanguageCode objects.
    :param langs2: Second list of LanguageCode objects.
    :return: Merged sorted list of LanguageCode objects.
    """
    if "*" in langs1 or "*" in langs2:
        return [LanguageCode(language="*")]
    return sorted(set(chain(langs1, langs2)))  # sorted(set(langs1 + langs2))


def merge_deliverables(d1: Sequence[str], d2: Sequence[str]) -> list[str]:
    """Merge two deliverable selector lists.

    An empty list means all deliverables, so combining it with any other list
    yields an empty (unfiltered) list.

    :param d1: First list of deliverable selectors.
    :param d2: Second list of deliverable selectors.
    :return: Sorted unique deliverable selectors, or ``[]`` when unfiltered.
    """
    if not d1 or not d2:
        return []
    return sorted(set(chain(d1, d2)))


def dedup_doctypes(doctypes: Sequence[Doctype]) -> list[Doctype]:
    """Remove duplicate Doctype objects from a list, preserving order.

    :param doctypes: List of Doctype objects to deduplicate.
    :return: Deduplicated list of Doctype objects or an empty list if input is empty.
    """
    # Use explicit equality to force coverage tool to see this branch
    if doctypes == []:
        return []
    deduped = []
    for d in doctypes:
        if d not in deduped:
            deduped.append(d)
    return deduped


def split_wildcard_docset(dt1: Doctype, dt2: Doctype) -> list[Doctype] | None:
    """Merge a wildcard docset with a specific docset if product and lifecycle match.

    Returns a list of merged Doctypes if applicable, otherwise None.

    :param dt1: First Doctype instance.
    :param dt2: Second Doctype instance.
    :return: List of merged Doctypes or None if no merging is possible.
    """
    if ("*" in dt1.docset and "*" not in dt2.docset) or (
        "*" in dt2.docset and "*" not in dt1.docset
    ):
        wildcard, specific = (dt1, dt2) if "*" in dt1.docset else (dt2, dt1)
        if wildcard.deliverables and (
            not specific.deliverables
            or not set(specific.deliverables).issubset(wildcard.deliverables)
        ):
            return None
        wildcard_langs = set(wildcard.langs)
        specific_langs = set(specific.langs)
        common_langs = wildcard_langs & specific_langs
        extra_langs = specific_langs - wildcard_langs
        if common_langs:
            merged = [
                Doctype(
                    product=wildcard.product,
                    docset=["*"],
                    lifecycle=wildcard.lifecycle,
                    langs=sorted(wildcard_langs),
                    deliverables=wildcard.deliverables,
                ),
            ]
            if extra_langs:
                merged.append(
                    Doctype(
                        product=specific.product,
                        docset=[d for d in specific.docset if d != "*"],
                        lifecycle=specific.lifecycle,
                        langs=sorted(extra_langs),
                        deliverables=specific.deliverables,
                    ),
                )
            return merged
    return None


def _merge_pair(existing: Doctype, dt: Doctype) -> list[Doctype] | None:
    """Merge two Doctype instances if compatible, else return ``None``."""
    if dt.product != existing.product or dt.lifecycle != existing.lifecycle:
        return None

    if dt in existing:
        return [existing]

    if existing in dt:
        return [dt]

    if existing.docset == dt.docset and existing.langs == dt.langs:
        return [
            Doctype(
                product=existing.product,
                docset=existing.docset,
                lifecycle=existing.lifecycle,
                langs=existing.langs,
                deliverables=merge_deliverables(existing.deliverables, dt.deliverables),
            ),
        ]

    split = split_wildcard_docset(existing, dt)
    if split is not None:
        return split

    if existing.deliverables == dt.deliverables:
        if existing.docset == dt.docset:
            return [
                Doctype(
                    product=existing.product,
                    docset=existing.docset,
                    lifecycle=existing.lifecycle,
                    langs=merge_langs(existing.langs, dt.langs),
                    deliverables=existing.deliverables,
                ),
            ]

        if existing.langs == dt.langs:
            return [
                Doctype(
                    product=existing.product,
                    docset=merge_docsets(existing.docset, dt.docset),
                    lifecycle=existing.lifecycle,
                    langs=existing.langs,
                    deliverables=existing.deliverables,
                ),
            ]

    return None


def merge_doctypes(*doctypes: Doctype) -> list[Doctype]:
    """Merge a list of Doctype instances into a minimal set of non-redundant entries.

    Strategy:
        - If one Doctype contains another, keep the broader one.
        - If two Doctypes share the exact same scope (product, lifecycle,
          docset, langs), union their ``deliverables`` (with an empty list
          representing all deliverables).
        - If two Doctypes share the same ``deliverables`` filter, merge their
          ``docset`` or ``langs`` when possible.
        - Wildcards ("*") are treated as "contains all" and will cause merging
          if overlap exists.
        - Repeat until a fixed point is reached so transitive merges (for
          example after combining deliverables on each language) collapse.
        - ``docset``, ``langs``, and ``deliverables`` are always sorted lists.

    Examples:
        - ``foo/1,2/en-us + foo/*/en-us`` => ``foo/*/en-us``
        - ``foo/1,2/* + foo/1/en-us`` => ``foo/1,2/*``
        - ``foo/1,2/en-us + bar/1,2/en-us`` => ``foo/1,2/en-us, bar/1,2/en-us``
        - ``foo/1/en-us + foo/2/*`` => ``foo/1/en-us', 'foo/2/*``
        - ``foo/1/en-us,de-de + foo/2/*`` => ``foo/1/en-us,de-de, foo/2/*``
        - ``foo/1/en-us:DC-a + foo/1/en-us:DC-b`` => ``foo/1/en-us:DC-a,DC-b``
        - ``foo/1/en-us + foo/1/en-us:DC-a`` => ``foo/1/en-us``

    """
    result = dedup_doctypes(list(doctypes))
    changed = True
    while changed:
        changed = False
        for i in range(len(result)):
            for j in range(i + 1, len(result)):
                merged_pair = _merge_pair(result[i], result[j])
                if merged_pair is not None:
                    new_result = (
                        result[:i] + merged_pair + result[i + 1 : j] + result[j + 1 :]
                    )
                    result = dedup_doctypes(new_result)
                    changed = True
                    break
            if changed:
                break

    return result


def merge_and_deduplicate_lists(*lists: list[str] | None) -> list[str]:
    """Merge multiple lists into a single list, removing duplicates while preserving order.

    :param lists: Variable number of lists (or None) to merge.
    :return: A single merged and deduplicated list.
    """
    merged: list[str] = []
    for lst in lists:
        if lst:
            merged.extend(lst)

    return list(dict.fromkeys(merged))
