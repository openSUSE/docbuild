"""System dependency validation and version checking.

docbuild calls some external tools, for example :command:`daps`,
:command:`jing` or :command:`rsync`. The tools and their version
requirements are listed in :data:`docbuild.constants.SYSTEM_DEPENDENCIES`.

This module has these parts:

* :func:`~docbuild.utils.sysdeps.get_binary_version` runs a tool and
  reads its version.
* :func:`~docbuild.utils.sysdeps.coerce_semver` turns a loose version
  string into a :class:`semver.Version`.
* :func:`~docbuild.utils.sysdeps.check_dependencies` checks all tools and
  returns a :class:`docbuild.utils.sysdeps.DependencyStatus` for each.
  The :command:`docbuild doctor` command shows this result.
* :func:`~docbuild.utils.sysdeps.requires_system_tools` is a decorator.
  It stops a CLI command early if a tool is missing or too old.
"""

from collections.abc import Callable, Sequence
from functools import wraps
import logging
import re
import shutil
import subprocess
from typing import ParamSpec, TypedDict, TypeVar

import click
import semver

from ..constants import SYSTEM_DEPENDENCIES, DependencySpec
from .shell import subprocess_env

log = logging.getLogger(__name__)

P = ParamSpec("P")
T = TypeVar("T")


class DependencyStatus(TypedDict):
    """Data structure for returning the status of a dependency."""

    name: str
    """The name of the executable, for example ``daps``."""

    required: str | None
    """The version requirement, for example ``>=4``.

    It is ``Any`` if every version is fine.
    """

    found: str | None
    """The version that was found.

    It is ``None`` if the tool is not installed. If the version could
    not be read, it is usually ``Unknown``.
    """

    is_installed: bool
    """``True`` if the tool is in :envvar:`PATH`."""

    is_valid: bool
    """``True`` if the tool can be used.

    If the requirement or the version cannot be read or compared, the
    tool is still seen as valid, and :attr:`message` has a warning.
    """

    message: str
    """A short text for the user, for example ``OK`` or ``Version too old``."""


def get_binary_version(
    name: str,
    args: Sequence[str] = ("--version",),
    *,
    timeout: float = 5.0,
) -> str | None:
    """Run a tool and attempt to extract its version string using regex.

    :param name: Name or path of the executable.
    :param args: Command line arguments to pass to the tool (defaults to ``["--version"]``).
    :param timeout: Maximum seconds to wait before aborting (default 5.0).
    :return: Extracted version string, or None if unavailable.

    The version is the first group of digits and dots in the output.
    The tool can write it to stdout or stderr.

    >>> get_binary_version("no-such-tool") is None
    True
    """
    try:
        # Most tools respond to --version on either stdout or stderr, but some
        # (like jing or trang) require custom or empty arguments.
        result = subprocess.run(
            [name, *args],
            capture_output=True,
            text=True,
            errors="replace",
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env=subprocess_env(),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Failed to execute '%s' to retrieve version: %s", name, exc)
        return None

    output = result.stdout.strip() or result.stderr.strip()

    # Extract the first sequence of numbers and dots (e.g., "1.2.3" or "20220510")
    match = re.search(r"(\d+(?:\.\d+)*)", output)
    if match:
        return match.group(1)

    return None


def coerce_semver(version_str: str) -> semver.Version:
    """Convert loose version strings to strict SemVer objects.

    Many tools do not use full SemVer versions. A missing minor or patch
    part is set to ``0``. If there are more than three parts, only the
    first three are used.

    :param version_str: The version string, for example ``4``, ``3.4``
        or ``1.2.3.4``.
    :return: The version as a :class:`semver.Version` object.
    :raises ValueError: If the string is not a valid version, even after
        the missing parts are added.

    >>> str(coerce_semver("4"))
    '4.0.0'
    >>> str(coerce_semver("3.4"))
    '3.4.0'
    >>> str(coerce_semver("1.2.3.4"))
    '1.2.3'
    >>> coerce_semver("4.0") >= coerce_semver("3.10")
    True
    """
    # Handle pure integers (e.g., "4") via the native class constructor
    if version_str.isdigit():
        return semver.Version(version_str) # type: ignore

    # Pad incomplete versions (like "3.4") with zeros so they parse strictly
    parts = version_str.split(".")
    while len(parts) < 3:
        parts.append("0")

    # Strictly take the first 3 parts (in case of weird 4-part OS versions)
    return semver.Version.parse(".".join(parts[:3]))


def check_dependencies() -> list[DependencyStatus]:
    """Check all defined system dependencies and return their status.

    For each tool in :data:`docbuild.constants.SYSTEM_DEPENDENCIES`, this
    function checks if the tool is in :envvar:`PATH`, reads its version
    with :func:`get_binary_version` and compares it with the requirement.

    :return: A list with one :class:`DependencyStatus` for each tool, in
        the same order as in
        :data:`docbuild.constants.SYSTEM_DEPENDENCIES`.
    """
    results: list[DependencyStatus] = []

    # Pre-compile regex for performance outside the loop
    req_pattern = re.compile(r"^\s*(>=|<=|==|>|<)\s*(.*)$")

    for name, raw_spec in SYSTEM_DEPENDENCIES.items():
        spec = (
            raw_spec
            if isinstance(raw_spec, DependencySpec)
            else DependencySpec(required=raw_spec)
        )
        is_installed = shutil.which(name) is not None

        if not is_installed:
            results.append({
                "name": name,
                "required": spec.required,
                "found": None,
                "is_installed": False,
                "is_valid": False,
                "message": "Not found in PATH",
            })
            continue

        found_version = get_binary_version(name, args=spec.args)

        if spec.required is None:
            # Tool exists, and any version is fine
            results.append({
                "name": name,
                "required": "Any",
                "found": found_version or "Unknown",
                "is_installed": True,
                "is_valid": True,
                "message": "OK",
            })
            continue

        # Parse requirement using the pre-compiled regex
        req_match = req_pattern.match(spec.required)
        if not req_match:
            results.append({
                "name": name,
                "required": spec.required,
                "found": found_version,
                "is_installed": True,
                "is_valid": True,  # Cannot parse req, assume OK but warn
                "message": f"Cannot parse requirement: {spec.required}",
            })
            continue

        op, min_v = req_match.groups()

        if found_version is None:
            results.append({
                "name": name,
                "required": spec.required,
                "found": "Unknown",
                "is_installed": True,
                "is_valid": True,
                "message": "Warning: Could not determine version",
            })
            continue

        # Compare semantic versions using semver's match expression
        try:
            v_found = coerce_semver(found_version)

            # The right side of the expression also needs to be strictly formatted
            v_min_strict = str(coerce_semver(min_v))

            # Evaluate using semver's match engine (e.g., v_found.match(">=4.0.0"))
            is_valid = v_found.match(f"{op}{v_min_strict}")

            results.append({
                "name": name,
                "required": spec.required,
                "found": found_version,
                "is_installed": True,
                "is_valid": is_valid,
                "message": "OK" if is_valid else "Version too old",
            })
        except (ValueError, TypeError):
            results.append({
                "name": name,
                "required": spec.required,
                "found": found_version,
                "is_installed": True,
                "is_valid": True,
                "message": "Warning: Version comparison failed",
            })

    return results


def requires_system_tools(tools: list[str] | None = None) -> Callable[[Callable[P, T]], Callable[P, T]]:
    """Enforce system dependencies on specific CLI commands.

    :param tools: A list of tool names. Defaults to all SYSTEM_DEPENDENCIES.
    :return: A decorator for a CLI command function.

    Before the command runs, the wrapper calls :func:`check_dependencies`.
    If one of the given tools is missing or too old, it prints an error
    and exits with code 1. The command itself does not run.

    .. code-block:: python

        @click.command()
        @requires_system_tools(["rsync"])
        def run() -> None:
            ...
    """
    if tools is None:
        tools = list(SYSTEM_DEPENDENCIES.keys())

    def decorator(f: Callable[P, T]) -> Callable[P, T]:
        @wraps(f)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> T:
            missing_tools = []

            # Use our central checking engine instead of duplicating complex logic
            statuses = check_dependencies()

            for status in statuses:
                if status["name"] in tools:
                    if not status["is_installed"]:
                        missing_tools.append(f"'{status['name']}' (missing)")
                    elif not status["is_valid"]:
                        missing_tools.append(
                            f"'{status['name']}' (needs {status['required']}, found {status['found']})"
                        )

            if missing_tools:
                click.secho(
                    "Error: This command requires system dependencies that are missing or outdated:\n  " +
                    "\n  ".join(missing_tools) +
                    "\n\nRun 'docbuild doctor' for a complete system check.",
                    fg="red", err=True
                )
                click.get_current_context().exit(1)

            return f(*args, **kwargs)
        return wrapper
    return decorator
