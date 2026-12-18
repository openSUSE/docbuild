"""Build a documentation deliverables from source.

See :ref:`concept-doctype-syntax`
"""

import asyncio
from datetime import UTC, datetime
from functools import partial
import logging
import math
from pathlib import Path

import click

from ...models.doctype import Doctype
from ...models.run import BuildRunState, DeliverableStatus, RunOutcome
from ...notifications import BuildNotifications
from ...tasks.build.runner import process as build_process
from ...tasks.metadata.runner import BuildMetadata, process as metadata_process
from ...tasks.portal import find_unmatched_doctypes, report_unmatched_doctypes
from ...utils.concurrency import run_named
from ...utils.contextmgr import make_timer
from ...utils.display import ACTIVE_LIVE_MANAGER, LiveProgressManager
from ...utils.run_id import get_next_run_id
from ..callback import validate_doctypes
from ..completion import complete_doctypes
from ..console import console, console_err
from ..context import DocBuildContext
from ..decorators import requires_valid_portal
from .cmd_sitemap import generate_sitemap_with_progress

log = logging.getLogger(__name__)

CANCELLED_EXIT_CODE = 130


def finalize_run_state(run_state: BuildRunState, exit_code: int) -> None:
    """Set the final outcome and persist a completed build run."""
    if (
        run_state.overall_outcome == RunOutcome.CANCELLED
        or exit_code == CANCELLED_EXIT_CODE
    ):
        outcome = RunOutcome.CANCELLED
    elif exit_code == 0:
        outcome = RunOutcome.SUCCESS
    else:
        outcome = RunOutcome.FAILED

    run_state.finish(outcome=outcome)
    run_state.save()


@click.command(
    name="run",
    help="""Build a documentation deliverables from source.

    A document (or "doctype") consists of the following syntax:

       [PRODUCT]/[DOCSET][@LIFECYCLES]/LANGS

    With the following properties:

    \b
    * (Optional) 'PRODUCT' is the product. To mark "ALL" products, omit the
      product or use '*'
    * (Optional) 'DOCSET' is the docset, usually the version or release of
      a product.
      To mark "ALL" docsets, omit the docset or use '*'.
    * (Optional) ``LIFECYCLES`` marks a list of lifecycles separated by comma
      or pipe symbol.
      A lifecycle can be one of the values 'supported', 'unsupported', 'beta',
      or 'unpublished'.
    * 'LANGS' marks a list of languages separated by comma. Every single
      language contains a LANGUAGE-COUNTRY syntax, for example 'en-us', 'de-de' etc.

    \b
    Examples:
    * docbuild build run "//en-us"
      Builds all supported deliverables for English

    \b
    * docbuild build run "sles/*/en-us"
      Builds only SLES deliverables which are supported and in English

    \b
    * docbuild build run "sles/*@unsupported/en-us,de-de"
      Builds all English and German SLES releases which are unsupported

    \b
    * docbuild build run "sles/@beta,supported/de-de"
      Same as the previous one, but with comma as the separator between
      the lifecycle states.
    """
)
@click.argument(
    "doctypes",
    nargs=-1,
    callback=partial(validate_doctypes, preserve_selectors=True),
    shell_complete=complete_doctypes,
)
@click.option(
    "-S", "--skip-repo-update", is_flag=True, default=False, show_default=True,
    help="Skip updating git repositories before processing.",
)
@click.option(
    "-M", "--skip-metadata", is_flag=True, default=False, show_default=True,
    help="Skip generating metadata (runs before build by default).",
)
@click.option(
    "-l", "--skip-llms", is_flag=True, default=False, show_default=True,
    help="Skip generating Markdown files and llms.txt.",
)
@click.option(
    "--sitemap/--no-sitemap", is_flag=True, default=True, show_default=True,
    help="Generate a sitemap.xml in the target root after building.",
)
@click.option(
    "--strict",
    is_flag=True,
    help="Abort the build on the first reported metadata failure.",
)
@click.option("-L", "--live", is_flag=True, default=False, help="Enable live progress view.")
@requires_valid_portal
@click.pass_context
#@requires_system_tools()
def run(  # noqa: C901
    ctx: click.Context,
    doctypes: tuple[Doctype, ...],
    skip_repo_update: bool,
    skip_metadata: bool,
    skip_llms: bool,
    sitemap: bool,
    live: bool,
    strict: bool,
) -> None:
    """Run the build pipeline for deliverables.

    \f

    :param ctx: Click context holding environment and app configuration.
    :param doctypes: Tuple of parsed Doctype specifications.
    :param skip_repo_update: If True, do not pull or update git remotes.
    :param skip_metadata: If True, bypass metadata generation phase.
    :param skip_llms: If True, skip generating Markdown files and llms.txt.
    :param sitemap: If True, generate sitemap.xml after build.
    """  # noqa: D301
    ctx.ensure_object(DocBuildContext)
    context: DocBuildContext = ctx.obj

    assert context.envconfig is not None
    env = context.envconfig

    role_str = str(
        env.general.role.value if hasattr(env.general.role, "value") else env.general.role
    )
    run_id, run_dir = get_next_run_id(env_name=env.general.name)
    run_state = BuildRunState(
        run_id=run_id,
        run_id_str=f"build-{run_id}",
        environment=env.general.name,
        role=role_str,
        start_time=datetime.now(UTC),
        run_dir=run_dir,
    )
    console.print(
        f"[header]Build Run ID:[/] [bold cyan]{run_state.run_id_str}[/] [dim]({run_dir})[/]"
    )

    timer = make_timer("build")
    result: int = 1  # Default exit code for interruption or error

    # Paths for Metadata & Build
    main_portal_config = env.paths.main_portal_config
    repo_dir = env.paths.repo_dir
    tmp_repo_dir = env.paths.tmp_repo_dir
    tmp_metadata_dir = env.paths.tmp.tmp_metadata_dir
    meta_cache_dir = env.paths.meta_cache_dir
    json_cache_dir = env.paths.json_cache_dir
    tmp_build_base_dir = env.paths.tmp.tmp_build_base_dir
    target_base_dir = Path(env.paths.target.target_base_dir)
    target_dir_dyn = env.paths.target.target_dir_dyn

    dapsmetatmpl = str(env.build.daps.meta)
    daps_list_srcfiles_tmpl = str(env.build.daps.list_srcfiles)
    daps_tmpls = {
        "html": getattr(env.build.daps, "html", "daps -d {{dcfile}} --builddir {{builddir}} html"),
        "pdf": getattr(env.build.daps, "pdf", "daps -d {{dcfile}} --builddir {{builddir}} pdf"),
        "single-html": getattr(env.build.daps, "single_html", "daps -d {{dcfile}} --builddir {{builddir}} single-html"),
        "epub": getattr(env.build.daps, "epub", "daps -d {{dcfile}} --builddir {{builddir}} epub"),
    }

    max_workers = context.appconfig.max_workers if context.appconfig else 1
    # console.print(f"Config path: {env.paths.config_dir}")

    notifications = BuildNotifications(env)

    metadata = BuildMetadata(selectors=ctx.meta.get("docbuild.build_selectors"))

    async def run_pipeline() -> int:
        unmatched = await find_unmatched_doctypes(main_portal_config, doctypes)
        if unmatched:
            report_unmatched_doctypes(unmatched)
            return 1

        manager = ACTIVE_LIVE_MANAGER.get(None)
        build_skip_repo = skip_repo_update

        if skip_metadata:
            if skip_repo_update:
                if manager:
                    with manager.stage("1/4 Clone repos… (skipped)", total=0):
                        pass
            if manager:
                with manager.stage("2/4 Metadata Validation… (skipped)", total=0):
                    pass
        else:
            notifications.stage = "Metadata generation"
            try:
                meta_result = await metadata_process(
                    main_portal_config=main_portal_config,
                    tmp_metadata_dir=tmp_metadata_dir,
                    repo_dir=repo_dir,
                    tmp_repo_dir=tmp_repo_dir,
                    meta_cache_dir=meta_cache_dir,
                    json_cache_dir=json_cache_dir,
                    prebuilt_dir=env.paths.prebuilt_dir,
                    dapsmetatmpl=dapsmetatmpl,
                    daps_list_srcfiles_tmpl=daps_list_srcfiles_tmpl,
                    max_workers=max_workers,
                    doctypes=list(doctypes),
                    exitfirst=strict,
                    build_metadata=metadata,
                    skip_repo_update=skip_repo_update,
                )
            finally:
                for deliverable, error in metadata.failures.values():
                    console_err.print(
                        f"Warning: {deliverable.full_id}: {error}", markup=False
                    )
                    run_state.record_deliverable(
                        product=deliverable.xml.product_id,
                        docset=deliverable.xml.docset_path,
                        lang=str(deliverable.xml.lang),
                        deliverable_id=deliverable.full_id,
                        dcfile=deliverable.xml.dcfile,
                        status=DeliverableStatus.FAILED,
                        stage="Metadata generation",
                        error=error,
                    )
            if meta_result != 0:
                console_err.print("[error]Metadata generation failed. Aborting build.[/]")
                return meta_result

            build_skip_repo = True

        notifications.stage = "Build"

        if skip_llms:
            log.info("Skipped LLMS generation")

        build_result = await build_process(
            main_portal_config=main_portal_config,
            repo_dir=repo_dir,
            tmp_repo_dir=tmp_repo_dir,
            tmp_build_base_dir=tmp_build_base_dir,
            target_base_dir=target_base_dir,
            target_dir_dyn=target_dir_dyn,
            max_workers=max_workers,
            doctypes=doctypes,
            daps_tmpls=daps_tmpls,
            skip_repo_update=build_skip_repo,
            rsync_options=env.rsync.to_options(),
            build_llmstxt=env.build.build_llmstxt and not skip_llms,
            llmstxt_dir=env.paths.llmstxt_dir,
            llms_result_dir_dyn=env.paths.llms_result_dir_dyn,
            llms_exclude=env.llms.exclude,
            llms_exclude_extra=env.llms.exclude_extra,
            run_state=run_state,
            eligible=None
            if skip_metadata
            else (metadata.documents.keys() | metadata.unsupported.keys())
            - metadata.failures.keys(),
        )

        if metadata.failures and not any(d.format for d in run_state.deliverables):
            console_err.print(
                "No eligible deliverables remain after metadata failures."
            )
            return 1
        return build_result

    t = None
    try:
        with timer() as t:
            async def main() -> int:
                res = await run_pipeline()
                if res == 0 and sitemap:
                    notifications.stage = "Sitemap"
                    base_url = str(env.general.canonical_url_domain)
                    await generate_sitemap_with_progress(
                        target_base_dir, base_url, verbose=context.verbose
                    )
                return res

            manager_ctx = LiveProgressManager(console=console, disable=not live)
            with notifications, manager_ctx as mgr:
                try:
                    result = run_named(main(), name="build:run")
                except (KeyboardInterrupt, asyncio.CancelledError):
                    if mgr and hasattr(mgr, "stop"):
                        mgr.stop()
                    console.print("\n[yellow]Build cancelled by user.[/]")
                    result = CANCELLED_EXIT_CODE
                notifications.result = result
    except (KeyboardInterrupt, asyncio.CancelledError):
        console.print("\n[yellow]Build cancelled by user.[/]")
        result = CANCELLED_EXIT_CODE
    finally:
        finalize_run_state(run_state, result)
        if t and not math.isnan(t.elapsed):
            console.print(f"Elapsed time {t.elapsed:0.2f}s")

    ctx.exit(result)
