"""CLI command to retroactively generate Markdown and llms.txt files."""

import asyncio
from itertools import product
import logging
from pathlib import Path
import sys
from types import SimpleNamespace

import click

from ...config.app import normalize_runtime_placeholders
from ...models.doctype import Doctype
from ...tasks.build.llms.generator import generate_llmstxt
from ..callback import validate_doctypes
from ..completion import complete_doctypes
from ..context import DocBuildContext

log = logging.getLogger(__name__)


class _DummyPaths:
    """Minimal paths stub for retroactive directory LLMs generation."""

    html = None


class _DummyMeta:
    """Minimal metadata stub for retroactive directory LLMs generation."""

    rootid = None


class _DummyXML:
    """Minimal XML view stub for retroactive directory LLMs generation."""

    categoryid: str | None = None
    product_id = "unknown"
    docset_version = "unknown"
    docset_path = "unknown"
    lang = "unknown"
    subdeliverables: tuple[str, ...] = ()
    resolved_prebuilt_html_url: str | None = None
    basefile: str | None = None
    dcfile: str | None = None
    target_id: str | None = None

    def __init__(self, target_dest: Path) -> None:
        self.title = f"Documentation Index for {target_dest.name}"

    def category_titles(self, lang: str | None = None) -> list[str]:
        """Return empty titles for retroactive directory runs."""
        return []


class _DummyDeliverable:
    """Minimal deliverable stub expected by generate_llmstxt."""

    subdir = ""
    paths = _DummyPaths()
    meta = _DummyMeta()

    def __init__(self, target_dest: Path) -> None:
        self.full_id = f"retroactive_build_{target_dest.name}"
        self.xml = _DummyXML(target_dest)


def resolve_targets(target_base: Path, target_dir_dyn: str, doctypes: tuple[Doctype, ...]) -> set[Path]:
    """Resolve specific directories to process based on doctypes or --all flag."""
    if not doctypes:
        return {target_base}

    targets_to_process: set[Path] = set()

    # Prepare the template string to correctly construct directory paths
    dyn_template = normalize_runtime_placeholders(target_dir_dyn)

    for dt in doctypes:
        found_match = False

        # Fallback to single wildcard if docset or langs are omitted to ensure product() executes
        docsets = dt.docset if dt.docset else ["*"]
        langs = dt.langs if dt.langs else ["*"]

        for ds, lang in product(docsets, langs):
            # Support both object and string representations robustly
            lang_str = lang.language if hasattr(lang, "language") else str(lang)
            prod_str = dt.product.acronym if dt.product else "*"

            # Provide both common template aliases for safety across configs
            target_suffix = dyn_template.format(
                product=prod_str,
                docset=ds,
                version=ds,
                lang=lang_str,
                language=lang_str,
            )

            target_pattern = str(Path(target_suffix) / "html")

            for match in target_base.glob(target_pattern):
                found_match = True
                if not match.is_dir():
                    log.warning("Skipping non-directory match: %s", match)
                    continue

                targets_to_process.add(match)
                log.debug("Adding target directory: %s", match)

        if not found_match:
            log.warning("No matching directories found for doctype: %s", dt)

    return targets_to_process


def _run_llmstxt_for_target(
    context: DocBuildContext,
    target_base: Path,
    target_dest: Path,
    build_llmstxt: bool,
    only_md: bool,
) -> None:
    """Run generate_llmstxt for a single resolved target directory."""
    envconfig = context.envconfig
    assert envconfig is not None
    asyncio.run(
        generate_llmstxt(
            deliverable=_DummyDeliverable(target_dest),  # type: ignore[arg-type]
            target_base_dir=target_base,
            build_llmstxt=build_llmstxt,
            llmstxt_dir=envconfig.paths.llmstxt_dir,
            llms_exclude=envconfig.llms.exclude,
            llms_exclude_extra=envconfig.llms.exclude_extra,
            only_md=only_md,
            html_dir=target_dest,
            llms_result_dir_dyn=envconfig.paths.llms_result_dir_dyn,
            target_dir_dyn=envconfig.paths.target.target_dir_dyn,
            catalog=envconfig.product_catalog,
        )
    )


@click.command(name="llms")
@click.argument(
    "doctypes", nargs=-1, callback=validate_doctypes, shell_complete=complete_doctypes
)
@click.option(
    "--all", "all_docs", is_flag=True, default=False,
    help="Traverse the complete target directory regardless of doctypes."
)
@click.option(
    "-m", "--only-md", is_flag=True, default=False,
    help="Generate Markdown and llms.txt files without modifying the original HTML files."
)
@click.pass_obj
def llms(context: DocBuildContext, doctypes: tuple[Doctype, ...], all_docs: bool, only_md: bool) -> None:
    """Generate Markdown and llms.txt files for an existing build directory.

    This command scans the target base directory configured in your environment
    (defined as 'paths.target.target_base_dir' in env.toml), cleans the HTML
    files found within, converts them to Markdown, and generates the root
    llms.txt index file.

    You can limit the conversion to specific products or docsets by passing
    doctypes (e.g., sles/15-SP3). Use --all to process the entire target directory.
    """
    if all_docs and doctypes:
        msg = "The --all flag cannot be used alongside specific doctypes."
        log.error(msg)
        click.echo(msg, err=True)
        sys.exit(1)

    if not (doctypes or all_docs):
        msg = "You must provide at least one doctype or use the --all flag to process the entire directory."
        log.error(msg)
        click.echo(msg, err=True)
        sys.exit(1)

    if not context.envconfig:
        msg = "Environment configuration not found."
        log.error(msg)
        click.echo(msg, err=True)
        sys.exit(1)

    target_base = Path(context.envconfig.paths.target.target_base_dir)
    target_dir_dyn = context.envconfig.paths.target.target_dir_dyn
    build_llmstxt = context.envconfig.build.build_llmstxt

    if not build_llmstxt:
        msg = "LLMs generation is disabled in configuration (build.build_llmstxt = false)."
        log.info(msg)
        click.echo(msg)
        click.echo("To run this command, either update your env.toml or pass '-C build.build_llmstxt=true'.")
        sys.exit(0)

    # Note: Pydantic validates target_base exists, but we ensure it's a directory here
    if not target_base.is_dir():
        msg = f"The configured target directory is not a directory: {target_base}"
        log.error(msg)
        click.echo(msg, err=True)
        sys.exit(1)

    targets_to_process = resolve_targets(
        target_base=target_base,
        target_dir_dyn=target_dir_dyn,
        doctypes=() if all_docs else doctypes
    )

    if not targets_to_process:
        sys.exit(0)

    # Dummy deliverable object expected by generate_llmstxt
    class DummyDeliverable:
        subdir = ""

        def __init__(self, target_dest: Path) -> None:
            self.full_id = f"retroactive_build_{target_dest.name}"
            self.xml = SimpleNamespace(
                title=f"Documentation Index for {target_dest.name}",
                categoryid=None,
                category_titles=[],
                product_id="unknown",
                docset_version="unknown",
                docset_path="unknown",
                lang="unknown",
            )

    # Process all resolved targets
    try:
        for target_dest in targets_to_process:
            msg = f"Starting retroactive LLMs generation in: {target_dest}"
            log.info(msg)
            click.echo(msg)

            _run_llmstxt_for_target(
                context=context,
                target_base=target_base,
                target_dest=target_dest,
                build_llmstxt=build_llmstxt,
                only_md=only_md,
            )
            completion_msg = f"Retroactive LLMs generation completed successfully for {target_dest.name}."
            log.info(completion_msg)
            click.echo(completion_msg)

    except Exception as e:
        err_msg = f"Failed to execute retroactive LLMs generation: {e}"
        log.error(err_msg)
        click.echo(err_msg, err=True)
        sys.exit(1)
