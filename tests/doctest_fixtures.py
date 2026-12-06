"""Pytest plugin with fixtures for the doctests in src/ and docs/.

The ``addopts`` in .pytest.ini load this plugin with ``-p doctest_fixtures``.
Unlike tests/conftest.py, a plugin also applies to the doctests outside of tests/.
"""

import asyncio

import pytest


@pytest.fixture(autouse=True, scope="session")
def add_doctest_namespace(doctest_namespace: dict) -> None:
    """Add common modules to the namespace of every doctest.

    Doctests can use these modules without an import line.
    Keep this list short: only add modules that many doctests need.

    :param doctest_namespace: The namespace that pytest gives to every doctest.
    """
    doctest_namespace["asyncio"] = asyncio
