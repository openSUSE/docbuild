"""CLI command to retroactively generate Markdown and llms.txt files."""

import asyncio
from collections import defaultdict
from collections.abc import Sequence
from itertools import product
import logging
from pathlib import Path
import sys

import click

from ...config.app import normalize_runtime_placeholders
from ...models.doctype import Doctype
from ...tasks.build.llms.core import (
    collect_fragment_targets,
    collect_link_fragments,
)
from ...tasks.build.llms.generator import (
    LinkContext,
    collect_html_files,
    generate_llmstxt,
    resolve_generated_markdown_paths,
    resolve_main_html_files,
)
from ...utils.merge import merge_and_deduplicate_lists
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


def resolve_targets(
    target_base: Path,
    prebuilt_base: Path,
    target_dir_dyn: str,
    doctypes: tuple[Doctype, ...],
) -> tuple[set[Path], set[Path]]:
    """Resolve target and prebuilt directories for doctypes or --all."""
    if not doctypes:
        return {target_base}, {prebuilt_base} if prebuilt_base.is_dir() else set()

    targets_to_process: set[Path] = set()
    prebuilts_to_process: set[Path] = set()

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

            prebuilt_pattern = str(Path(lang_str) / prod_str / ds)
            for base, pattern, destinations in (
                (target_base, target_pattern, targets_to_process),
                (prebuilt_base, prebuilt_pattern, prebuilts_to_process),
            ):
                for match in base.glob(pattern):
                    if not match.is_dir():
                        log.warning("Skipping non-directory match: %s", match)
                        continue

                    found_match = True
                    destinations.add(match)
                    log.debug("Adding source directory: %s", match)

        if not found_match:
            log.warning("No matching directories found for doctype: %s", dt)

    return targets_to_process, prebuilts_to_process


def _run_llmstxt_for_target(
    context: DocBuildContext,
    target_base: Path,
    target_dest: Path,
    build_llmstxt: bool,
    only_md: bool,
    source_base: Path | None = None,
    reserved_output_paths: set[Path] | None = None,
    generated_output_paths: set[Path] | None = None,
    link_context: LinkContext | None = None,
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
            source_base_dir=source_base,
            reserved_output_paths=reserved_output_paths,
            generated_output_paths=generated_output_paths,
            link_context=link_context,
        )
    )


def collect_references_by_winner(
    target_records: Sequence[tuple[list[Path], dict[Path, Path], set[str]]],
    target_markdown_paths: dict[Path, Path],
    prebuilt_by_output: dict[Path, Path],
) -> tuple[defaultdict[Path, set[str]], dict[Path, Path]]:
    """Collect target references to paths whose Markdown output is prebuilt."""
    references_by_winner: defaultdict[Path, set[str]] = defaultdict(set)
    target_aliases: dict[Path, Path] = {}
    for html_files, _, main_files in target_records:
        references = collect_link_fragments(
            html_files, target_markdown_paths, main_files=main_files
        )
        for target_path, fragments in references.items():
            markdown_path = target_markdown_paths[target_path]
            winner = prebuilt_by_output.get(markdown_path)
            if winner is not None:
                references_by_winner[winner].update(fragments)
                target_aliases[target_path] = winner
    return references_by_winner, target_aliases


def prepare_link_context(
    context: DocBuildContext,
    target_base: Path,
    sources: Sequence[tuple[Path, Path | None]],
) -> LinkContext:
    """Collect cross-source links against the page that wins each output path."""
    envconfig = context.envconfig
    assert envconfig is not None
    exclude_patterns = merge_and_deduplicate_lists(
        envconfig.llms.exclude, envconfig.llms.exclude_extra
    )

    prebuilt_records: list[tuple[list[Path], dict[Path, Path], set[str]]] = []
    target_records: list[tuple[list[Path], dict[Path, Path], set[str]]] = []
    for scan_dir, source_base in sources:
        html_files = collect_html_files(scan_dir, exclude_patterns)
        deliverable = _DummyDeliverable(scan_dir)
        source_root = source_base if source_base is not None else target_base
        deliverable_route = str(scan_dir.relative_to(source_root))
        markdown_paths = resolve_generated_markdown_paths(
            html_files,
            scan_dir,
            deliverable_route,
            deliverable,  # type: ignore[arg-type]
            envconfig.paths.llms_result_dir_dyn,
            envconfig.paths.target.target_dir_dyn,
            prebuilt=source_base is not None,
        )
        main_files = resolve_main_html_files(
            deliverable, html_files  # type: ignore[arg-type]
        )
        records = prebuilt_records if source_base is not None else target_records
        records.append((html_files, markdown_paths, main_files))

    prebuilt_by_output: dict[Path, Path] = {}
    target_markdown_paths: dict[Path, Path] = {}
    main_files_by_source: dict[Path, set[str]] = {}
    for _, markdown_paths, main_files in prebuilt_records:
        for source_path, markdown_path in markdown_paths.items():
            main_files_by_source[source_path] = main_files
            prebuilt_by_output[markdown_path] = source_path
    for _, markdown_paths, _ in target_records:
        target_markdown_paths.update(markdown_paths)

    references_by_winner, target_aliases = collect_references_by_winner(
        target_records,
        target_markdown_paths,
        prebuilt_by_output,
    )

    heading_fragments: dict[Path, dict[str, str]] = {}
    anchor_ids: dict[Path, set[str]] = {}
    for winner, references in references_by_winner.items():
        file_headings, file_anchors = collect_fragment_targets(
            [winner],
            {winner: references},
            main_files=main_files_by_source[winner],
        )
        heading_fragments.update(file_headings)
        anchor_ids.update(file_anchors)

    heading_fragments_by_alias = {
        source_path: heading_fragments.get(winner, {})
        for source_path, winner in target_aliases.items()
    }
    return LinkContext(
        heading_fragments=heading_fragments_by_alias,
        anchor_ids=anchor_ids,
    )


def directories_overlap(first: Path, second: Path) -> bool:
    """Return whether either directory contains the other."""
    first = first.resolve()
    second = second.resolve()
    return first.is_relative_to(second) or second.is_relative_to(first)


@click.command(name="llms")
@click.argument(
    "doctypes", nargs=-1, callback=validate_doctypes, shell_complete=complete_doctypes
)
@click.option(
    "--all", "all_docs", is_flag=True, default=False,
    help="Traverse the complete target and prebuilt directories regardless of doctypes."
)
@click.option(
    "-m", "--only-md", is_flag=True, default=False,
    help="Generate Markdown and llms.txt files without modifying the original HTML files."
)
@click.pass_obj
def llms(context: DocBuildContext, doctypes: tuple[Doctype, ...], all_docs: bool, only_md: bool) -> None:
    """Generate Markdown and llms.txt files for an existing build directory.

    This command scans the configured target and prebuilt directories, converts
    their HTML files to Markdown, and generates the root llms.txt index file
    under the target directory.

    You can limit the conversion to specific products or docsets by passing
    doctypes (e.g., sles/15-SP3). Use --all to process both directories.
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
    prebuilt_base = context.envconfig.paths.prebuilt_dir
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

    if all_docs and prebuilt_base.is_dir() and directories_overlap(target_base, prebuilt_base):
        msg = "Target and prebuilt directories must not overlap with --all."
        log.error(msg)
        click.echo(msg, err=True)
        sys.exit(1)

    targets_to_process, prebuilts_to_process = resolve_targets(
        target_base=target_base,
        prebuilt_base=prebuilt_base,
        target_dir_dyn=target_dir_dyn,
        doctypes=() if all_docs else doctypes
    )

    if not targets_to_process and not prebuilts_to_process:
        sys.exit(0)

    try:
        prebuilt_outputs: set[Path] = set()
        sources = (
            [(path, prebuilt_base) for path in sorted(prebuilts_to_process)]
            + [(path, None) for path in sorted(targets_to_process)]
        )
        link_context = (
            prepare_link_context(context, target_base, sources)
            if prebuilts_to_process and targets_to_process
            else None
        )
        for target_dest, source_base in sources:
            msg = f"Starting retroactive LLMs generation in: {target_dest}"
            log.info(msg)
            click.echo(msg)

            _run_llmstxt_for_target(
                context=context,
                target_base=target_base,
                target_dest=target_dest,
                build_llmstxt=build_llmstxt,
                only_md=only_md,
                source_base=source_base,
                reserved_output_paths=prebuilt_outputs if source_base is None else None,
                generated_output_paths=prebuilt_outputs if source_base is not None else None,
                link_context=link_context,
            )
            completion_msg = f"Retroactive LLMs generation completed successfully for {target_dest.name}."
            log.info(completion_msg)
            click.echo(completion_msg)

    except Exception as e:
        err_msg = f"Failed to execute retroactive LLMs generation: {e}"
        log.error(err_msg)
        click.echo(err_msg, err=True)
        sys.exit(1)
