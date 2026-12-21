"""Tasks for portal XML processing and validation."""

import asyncio
from dataclasses import dataclass
import inspect
import logging
from pathlib import Path
from subprocess import CompletedProcess

from lxml import etree  # type: ignore
from rich.markup import escape

from ..cli.console import console_err, console_out
from ..config.xml.checks import CheckResult, register_check
from ..config.xml.xinclude import parse_xml_with_xinclude_base
from ..constants import XML_NS
from ..models.doctype import Doctype
from ..models.product import ProductCatalog
from ..utils.decorators import RegistryDecorator
from ..utils.shell import run_command, subprocess_env

# Cast to help with type checking
registry: RegistryDecorator = register_check  # type: ignore[assignment]

# Set up logging
log = logging.getLogger(__name__)


XINCLUDE_PROP = (
    "-D"
    "org.apache.xerces.xni.parser.XMLParserConfiguration="
    "org.apache.xerces.parsers.XIncludeParserConfiguration"
)

XML_BASE_ATTR = f"{{{XML_NS}}}base"


def filename_from_xml_base(
    tree: etree._ElementTree,
    xpath: str,
) -> str | None:
    """Resolve nearest ancestor ``xml:base`` filename for a matched XPath node."""
    try:
        matches = tree.xpath(xpath)
    except (etree.XPathError, TypeError):
        return None

    if not matches:
        return None

    node = matches[0]
    if not isinstance(node, etree._Element):
        return None

    current: etree._Element | None = node
    while current is not None:
        xml_base = current.get(XML_BASE_ATTR)
        if xml_base:
            return xml_base
        current = current.getparent()

    return None


def display_results(
    check_results: list[tuple[str, CheckResult]],
    summary_line: str | None = None,
    tree: etree._ElementTree | None = None,
) -> None:
    """Display Stage 2 (Python checks) results using rich.

    Errors are always printed regardless of verbosity.

    :param check_results: List of tuples containing check names and their results.
    :param summary_line: Optional preformatted stage summary line.
    :param tree: Optional parsed XML tree used to resolve ``xml:base`` filenames.
    """
    if summary_line:
        console_out.print(summary_line)

    # Always print error details, independent of verbosity
    for idx, (check_name, result) in enumerate(check_results, start=1):
        if idx > 1:
            console_err.print("")
        console_err.print(f"[error]{idx}. ✗ {check_name}:[/]")
        console_err.print(result.message)
        if result.xpath:
            console_err.print(f"  XPath: {escape(result.xpath)}")
        if result.filename:
            console_err.print(f"  File: {result.filename}")
        elif result.xpath and tree is not None:
            filename = filename_from_xml_base(tree, result.xpath)
            if filename:
                console_err.print(f"  File: {filename}")


async def validate_rng(
    xmlfile: Path,
    rng_schema_path: Path,
    *,
    xinclude: bool = True,
    idcheck: bool = True,
) -> CompletedProcess:
    """Validate an XML file against a RELAX NG schema using jing.

    If `xinclude` is True (the default), this function resolves XIncludes by
    running `xmllint --xinclude` and piping its output to `jing`. This is
    more robust for complex XInclude statements, including those with XPointer.

    :param xmlfile: The path to the XML file to validate.
    :param rng_schema_path: The path to the RELAX NG schema file.
        It supports both RNC and RNG formats.
    :param xinclude: If True, resolve XIncludes with `xmllint` before validation.
    :param idcheck: If True, perform ID uniqueness checks.
    :return: A tuple containing a boolean success status and any output message.
    """
    jing_cmd = ["jing"]
    if not idcheck:
        # The logic is that "-i" disables ID uniqueness checks in jing
        # By default jing performs ID/IDREF/IDREFS checks
        jing_cmd.append("-i")
    if rng_schema_path.suffix == ".rnc":
        jing_cmd.append("-c")
    jing_cmd.append(str(rng_schema_path))

    # Use XInclude resolution through Xerces when xinclude is True
    jing_environment = {
        **subprocess_env(),
        # openSUSE
        "ADDITIONAL_FLAGS": XINCLUDE_PROP,
        # Fedora
        "JAVA_OPTS": XINCLUDE_PROP,
        # Debian/Ubuntu
        "JAVA_ARGS": XINCLUDE_PROP,
    }

    try:
        jing_cmd.append(str(xmlfile))
        if xinclude:
            return await run_command(jing_cmd, env=jing_environment)
        return await run_command(jing_cmd)

    except FileNotFoundError as e:
        tool = e.filename or "xmllint/jing"
        return CompletedProcess(
            args=[tool],
            returncode=1,
            # env=jing_environment,
            stdout="",
            stderr=f"{tool} command not found. Please install it to run validation.",
        )


async def run_python_checks(
    tree: etree._ElementTree,
    catalog: ProductCatalog | None = None,
) -> list[tuple[str, CheckResult]]:
    """Run all registered Python-based checks against a parsed XML tree.

    :param tree: The parsed XML element tree.
    :param catalog: Optional product catalog used to validate product IDs.
    :return: A list of tuples containing check names and their results.
    """
    check_results = []
    for check in registry.registry:
        try:
            accepts_catalog = "catalog" in inspect.signature(check).parameters
            # Call check which now returns a generator
            if accepts_catalog:
                generator = await asyncio.to_thread(check, tree, catalog)
            else:
                generator = await asyncio.to_thread(check, tree)
            # Collect all results from the generator
            for result in generator:
                check_results.append((check.__name__, result))

        except Exception as e:
            error_result = CheckResult(message=f"error: {e}")
            check_results.append((check.__name__, error_result))
    return check_results


@dataclass
class ValidationResult:
    """Normalized result of RNG validation.

    :ivar success: True when validation passed.
    :ivar exit_code: Exit code to return when validation fails (0 for success).
    :ivar message: Optional human-readable message describing the failure.
    """

    success: bool
    exit_code: int
    message: str = ""


async def run_validation(filepath: Path | str, schema_path: Path) -> ValidationResult:
    """Run RNG validation using the selected method and normalize result.

    :param filepath: Path to the XML file to validate.
    :param schema_path: Path to the RNG schema.
    :returns: A :class:`ValidationResult` describing the outcome.
    """
    path_obj = Path(filepath)

    jing_result = await validate_rng(path_obj, schema_path, idcheck=True)
    if jing_result.returncode != 0:
        output = (jing_result.stdout or "") + (jing_result.stderr or "")
        return ValidationResult(False, 10, output.strip())
    return ValidationResult(True, 0, "")


async def parse_portal_config(filepath: Path | str) -> etree._ElementTree:
    """Parse XML file using lxml in a background thread.

    Exceptions from :func:`lxml.etree.parse` (for example
    :class:`lxml.etree.XMLSyntaxError`) are propagated to the caller.

    :param filepath: Path to the XML file to parse.
    :returns: Parsed :class:`lxml.etree._ElementTree`.
    """
    return await asyncio.to_thread(parse_xml_with_xinclude_base, filepath)


async def find_unmatched_doctypes(
    main_portal_config: Path,
    doctypes: tuple[Doctype, ...] | list[Doctype],
) -> list[Doctype]:
    """Return the doctypes (or missing deliverable selectors) with no DC match.

    :param main_portal_config: Path to the main portal config.
    :param doctypes: The doctypes to check.
    :return: Unmatched doctypes in input order. When a doctype specifies
        ``deliverables`` and only some match buildable (DC) deliverables, a
        copy containing only the missing selectors is returned.
    """
    # Local import: the metadata package imports this module.
    from .metadata.deliverables import (
        find_missing_deliverables,
        get_deliverable_from_doctype,
    )

    if not doctypes:
        return []
    # Own parse: get_deliverable_from_doctype adds synthetic nodes to the tree.
    root = await parse_portal_config(main_portal_config)
    unmatched: list[Doctype] = []
    for dt in doctypes:
        dc_deliverables = [
            d for d in get_deliverable_from_doctype(root, dt) if d.xml.is_dc
        ]
        if not dc_deliverables:
            unmatched.append(dt)
        elif dt.deliverables:
            missing = find_missing_deliverables(dc_deliverables, dt.deliverables)
            if missing:
                unmatched.append(dt.model_copy(update={"deliverables": missing}))
    return unmatched


def report_unmatched_doctypes(unmatched: list[Doctype]) -> None:
    """Print an error for each doctype that matches no DC deliverables."""
    for dt in unmatched:
        console_err.print(
            f"[error]No buildable (DC) deliverables found for doctype:[/] {escape(str(dt))}"
        )


async def run_checks_and_display(
    tree: etree._ElementTree,
    verbose: int = 0,
    catalog: ProductCatalog | None = None,
) -> bool:
    """Execute registered Python checks and print formatted results.

    :param tree: Parsed XML tree to check.
    :param verbose: Verbosity level (0=disabled, 1=verbose, 2=debug).
    :param catalog: Optional product catalog used to validate product IDs.
    :returns: True when all checks succeeded (or when no checks are registered).
    """
    check_results = await run_python_checks(tree, catalog=catalog)

    summary_line: str | None = None
    if check_results:
        check_count = len(check_results)
        check_label = "check" if check_count == 1 else "checks"
        stage2_prefix = (
            f"[info]Stage 2 (Python checks, {check_count} {check_label} found):[/]"
        )
        status = "[error]failed[/]"
        if verbose > 1:
            dots = "[error]F[/]" * check_count
            summary_line = f"{stage2_prefix} {dots} => {status}"
        elif verbose >= 1 or check_results:
            # Always show Stage 2 status when checks fail, even in quiet mode.
            summary_line = f"{stage2_prefix} {status}"

    if check_results:
        display_results(check_results, summary_line=summary_line, tree=tree)
    return len(check_results) == 0


async def cache_resolved_portal_config(
    tree: etree._ElementTree,
    main_portal_config: Path,
    base_server_cache_dir: Path | None = None,
) -> Path | None:
    """Write the resolved portal XML to cache when a cache directory is configured.

    :param tree: Parsed portal XML tree, potentially with resolved XIncludes.
    :param main_portal_config: Path of the main portal XML configuration file.
    :param base_server_cache_dir: Directory where the resolved XML should be cached.
    :returns: The cached XML path when written, otherwise ``None``.
    """
    if not base_server_cache_dir:
        return None

    cached_xml_path = Path(base_server_cache_dir) / f"{main_portal_config.stem}.resolved.xml"
    cached_xml_path.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(
        tree.write,
        str(cached_xml_path),
        encoding="utf-8",
        xml_declaration=True,
        pretty_print=True,
    )
    return cached_xml_path


async def validate_portal_config(
    main_portal_config: Path,
    portal_schema: Path,
    verbose: int = 0,
    catalog: ProductCatalog | None = None,
) -> int:
    """Asynchronous function to process validation.

    :param main_portal_config: Path to the main Portal XML configuration file.
    :param portal_schema: Path to the Portal RELAX NG schema file.
    :param verbose: Output verbosity level.
    :param catalog: Optional product catalog used to validate product IDs.
    :return: 0 if validation passed, 1 if any failures occurred.
    """
    log.debug("Starting validation process for Portal XML config %s", main_portal_config)
    console_out.print(
        "[header]Validating[/]\n"
        f" - Portal XML config: [cyan]{main_portal_config}[/cyan]\n"
        f" - Portal schema:     [cyan]{portal_schema}[/cyan]"
    )

    validation_result = await run_validation(main_portal_config, portal_schema)
    if not validation_result.success:
        console_err.print("")
        console_err.print("[header]Stage 1 (RNG schema via jing):[/] [error]failed[/]")
        console_err.print("[error]ERROR: RNG validation failed[/]")
        for idx, line in enumerate(validation_result.message.splitlines(), start=1):
            console_err.print(f"{idx:3d}: {line}")
        console_err.print("[header]Stage 2 (Python checks):[/] [warning]skipped[/]")
        return validation_result.exit_code

    console_out.print("")
    console_out.print("[header]Stage 1 (RNG schema via jing):[/] [success]success[/]")

    # Parse after RNG succeeds so syntax and file errors map to process-specific
    # exit codes expected by callers and tests.
    try:
        tree: etree._ElementTree = await parse_portal_config(main_portal_config)

    except etree.XMLSyntaxError as err:
        console_err.print("[header]Stage 2 (Python checks):[/] [warning]skipped[/]")
        console_err.print("XML Syntax Error => [error]failed[/]")
        console_err.print(f"  [error]Error:[/] {err}")
        return 200

    console_out.print("[header]Stage 2 (Python checks):[/] [success]success[/]")

    # Run custom Python checks only after RNG validation and XML parsing succeeded.
    if catalog is not None:
        checks_passed = await run_checks_and_display(tree, verbose, catalog=catalog)
    else:
        checks_passed = await run_checks_and_display(tree, verbose)

    if verbose > 0:  # pragma: no cover
        status = "successfully validated" if checks_passed else "failed validation"
        color = "success" if checks_passed else "error"
        console_out.print(f"Result: [{color}]Portal XML {status}[/{color}]")

    if checks_passed:
        console_out.print("[success]Portal XML validation successful.[/]")

    return 0 if checks_passed else 1
