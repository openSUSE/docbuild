"""Pytest fixtures for all tests, including the doctests in src/ and docs/."""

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
