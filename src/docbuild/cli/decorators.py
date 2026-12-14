"""Reusable Click decorators for docbuild CLI commands."""

import asyncio
from collections.abc import Callable
from functools import wraps

import click
from lxml import etree

from ..exceptions import PortalConfigError
from ..models.product import ProductCatalog
from ..tasks.portal import validate_portal_config
from ..utils.errors import format_xml_syntax_error
from .context import DocBuildContext


def requires_valid_portal[**P, R](command: Callable[P, R]) -> Callable[P, R]:
    """Validate the configured Portal Config before running a CLI command."""

    @wraps(command)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        ctx = click.get_current_context()
        context = ctx.find_object(DocBuildContext)
        if context is None or context.envconfig is None:
            raise click.ClickException("Environment configuration is missing.")

        env = context.envconfig
        raw_catalog = getattr(env, "product_catalog", None)
        catalog = raw_catalog if isinstance(raw_catalog, ProductCatalog) else None

        try:
            try:
                result = asyncio.run(
                    validate_portal_config(
                        env.paths.main_portal_config,
                        env.paths.portal_rncschema,
                        verbose=context.verbose,
                        catalog=catalog,
                    )
                )
            except (ValueError, etree.XIncludeError) as err:
                raise PortalConfigError(str(err)) from err
        except OSError as err:
            raise click.ClickException(f"Cannot validate Portal Config: {err}") from err
        except PortalConfigError as err:
            raise click.ClickException(str(err)) from err
        except etree.XMLSyntaxError as err:
            format_xml_syntax_error(err, env.paths.main_portal_config)
            ctx.exit(1)

        if result:
            ctx.exit(result)

        return command(*args, **kwargs)

    return wrapper
