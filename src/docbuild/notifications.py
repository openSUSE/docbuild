"""Collect details of failed build operations and deliver product and admin digests.

The command :command:`docbuild build run` uses this module to send an email when a
build fails:

#. :class:`~docbuild.notifications.BuildNotifications` turns on the collection for
   one build.
#. The build tasks call :func:`~docbuild.notifications.record_failure` for each
   problem.
#. At the end of a failed build, :func:`~docbuild.notifications.notify` sends one
   email for each product and one email with all failures to the administrators.

Nothing is collected or sent if ``enable_mail`` is not set in the ``[general]``
section of the environment configuration.
"""

from collections import defaultdict
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
import logging
import os
from pathlib import Path
import re
import smtplib
import ssl
from types import TracebackType
from typing import Self

from jinja2 import Environment, PackageLoader

from .logging import active_log_path
from .models.config.env import EnvConfig, EnvMail, validate_mailbox
from .models.deliverable import Deliverable

log = logging.getLogger(__name__)


@dataclass
class Failure:
    """Details retained alongside the pipeline's existing failure result.

    The template of the email shows these fields for each failure.
    """

    stage: str
    """The part of the build that failed, for example ``Metadata generation``."""

    summary: str
    """The last lines of the error message, at most 500 characters."""

    deliverable: Deliverable | None = None
    """The deliverable that failed, or ``None`` for a failure of the whole run."""

    format: str | None = None
    """The output format that failed, for example ``html``."""


_failures: ContextVar[dict[object, Failure] | None] = ContextVar(
    "build_failures", default=None
)
"""The failures of the current build, or ``None`` if they are not collected."""


def record_failure(
    stage: str,
    error: object,
    deliverable: Deliverable | None = None,
    fmt: str | None = None,
    *,
    worktree: Path | None = None,
) -> None:
    """Keep a short diagnostic only while a mail-enabled build is running.

    Only the last two lines of the error are kept, with at most 500 characters. User
    names and passwords in URLs are removed. An exception group is split, so each of
    its exceptions becomes a separate failure.

    The same failure of a deliverable is recorded only once.

    >>> from docbuild.models.config.env import EnvConfig
    >>> env = EnvConfig.from_dict({"general": {"enable_mail": True}})
    >>> with BuildNotifications(env) as notifications:
    ...     record_failure("Build", "Cannot clone https://tux:secret@example.org/doc")
    >>> notifications.failures[0].summary
    'Cannot clone https://example.org/doc'

    :param stage: The part of the build that failed, for example ``Build``.
    :param error: The exception or the error output of a command.
    :param deliverable: The deliverable that failed. Leave it out if the failure
        does not belong to a single deliverable.
    :param fmt: The output format that failed, for example ``html``.
    :param worktree: The path of the temporary worktree. It is replaced with
        ``<worktree>`` in the error message.
    """
    failures = _failures.get()
    if failures is not None:
        if isinstance(error, BaseExceptionGroup):
            for cause in error.exceptions:
                record_failure(stage, cause, deliverable, fmt, worktree=worktree)
            return
        if (
            deliverable is not None
            and next(deliverable.xml.node.iterancestors("product"), None) is None
        ):
            deliverable = None
        summary = (
            " ".join(str(error).splitlines()[-2:]).strip() or "No diagnostic output."
        )
        if worktree is not None:
            # A shared checkout directory can contain a different product's ID.
            summary = summary.replace(str(worktree), "<worktree>").replace(
                worktree.name, "<worktree>"
            )
        summary = re.sub(r"(://)[^/\s]+@", r"\1", summary)
        # The same cache entry can be visited directly and through a product xref.
        key = (
            (deliverable.xml.node, stage, fmt, summary)
            if deliverable is not None
            else object()
        )
        failures.setdefault(key, Failure(stage, summary[:500], deliverable, fmt))


class BuildNotifications:
    """Scope diagnostics to one CLI invocation, including its asynchronous workers.

    Use an instance as a context manager around the build. Failures are collected
    only inside the ``with`` block. The email is sent at the end of the block if
    the build failed.

    >>> from docbuild.models.config.env import EnvConfig
    >>> env = EnvConfig.from_dict({"general": {"enable_mail": True}})
    >>> with BuildNotifications(env) as notifications:
    ...     record_failure("Build", "The file DC-admin does not exist")
    >>> record_failure("Build", "Not recorded outside of the block")
    >>> [(failure.stage, failure.summary) for failure in notifications.failures]
    [('Build', 'The file DC-admin does not exist')]

    The attribute ``stage`` is the name of the current part of the build. The
    attribute ``result`` is the exit code of the build. The caller must set it before
    the block ends, because ``0`` means that no email is needed.
    """

    def __init__(self, env: EnvConfig) -> None:
        """Store the configuration and start with an empty list of failures.

        :param env: The environment configuration with the email settings.
        """
        self.env = env
        self.stage = "Build"
        self.result = 0
        self._records: dict[object, Failure] = {}
        self.token: Token | None = None

    @property
    def failures(self) -> list[Failure]:
        """Return distinct failures in the order they were recorded.

        :return: The failures of this build. The list is empty if nothing failed or
            if sending emails is not enabled.
        """
        return list(self._records.values())

    def __enter__(self) -> Self:
        """Enable collection for the duration of this build.

        :return: This object.
        """
        self.token = _failures.set(
            self._records if self.env.general.enable_mail else None
        )
        return self

    def __exit__(
        self,
        typ: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Preserve the pipeline result even when notification preparation fails.

        The email is sent if the block ends with an exception or if ``result`` is not
        ``0``. No email is sent if the user cancelled the build (exit code 130 or
        :exc:`KeyboardInterrupt`). If the ``[mail]`` section is missing in the
        configuration, only a warning is logged.

        An exception from the block is not suppressed. Problems with the email are only
        logged.

        :param typ: The class of the exception, or ``None``.
        :param exc: The exception that ended the block, or ``None``.
        :param tb: The traceback of the exception, or ``None``.
        """
        try:
            if not self.env.general.enable_mail or self.result == 130:
                return
            if isinstance(exc, Exception):
                record_failure(self.stage, exc)
            elif exc is not None or self.result == 0:
                return
            elif not self._records:
                record_failure(self.stage, f"Stage exited with status {self.result}")
            if self.env.mail is None:
                log.warning(
                    "Build failure email skipped: no [mail] settings configured"
                )
                return
            notify(self.env.mail, self.env.general.name, self.failures)
        except Exception as error:
            # Diagnostic formatting and mail delivery must never mask the build error.
            log.error("Cannot prepare build failure email (%s)", type(error).__name__)
        finally:
            if self.token is not None:
                _failures.reset(self.token)


def send_message(config: EnvMail, message: EmailMessage) -> None:
    """Deliver one digest through the configured relay.

    The connection is always encrypted. The user name and the password are read from
    the environment variables :envvar:`DOCBUILD_SMTP_USERNAME` and
    :envvar:`DOCBUILD_SMTP_PASSWORD`. If only one of them is set, an error is logged
    and the message is not sent. If the server refuses only some of the recipients,
    a warning is logged.

    :param config: The ``[mail]`` section of the environment configuration.
    :param message: The message to send.
    :raises smtplib.SMTPException: If the server does not accept the login or the
        message.
    :raises OSError: If the connection to the server fails.
    """
    username = os.environ.get("DOCBUILD_SMTP_USERNAME")
    password = os.environ.get("DOCBUILD_SMTP_PASSWORD")
    if bool(username) != bool(password):
        log.error(
            "SMTP authentication requires both DOCBUILD_SMTP_USERNAME and DOCBUILD_SMTP_PASSWORD"
        )
        return
    implicit_tls = config.tls == "implicit"
    if implicit_tls:
        connection = smtplib.SMTP_SSL(
            config.smtp_host,
            config.smtp_port,
            timeout=config.timeout,
            context=ssl.create_default_context(),
        )
    else:
        connection = smtplib.SMTP(
            config.smtp_host, config.smtp_port, timeout=config.timeout
        )
    with connection as client:
        if not implicit_tls:
            client.starttls(context=ssl.create_default_context())
        if username and password:
            client.login(username, password)
        refused = client.send_message(message)
        if refused:
            log.warning("SMTP relay refused %d recipient(s)", len(refused))


def notify(config: EnvMail, environment: str, failures: list[Failure]) -> None:
    """Send each product's failures to its contacts and all failures to admins.

    The contacts are the ``<contact>`` elements inside the ``<maintainers>`` element of
    the product. A contact with an invalid email address is skipped, and so is a
    message without recipients. If a message cannot be sent, the error is logged and
    the next message is tried.

    :param config: The ``[mail]`` section of the environment configuration.
    :param environment: The name of the environment. It is shown in the messages.
    :param failures: The failures of the build.
    """
    groups: dict[str, list[Failure]] = defaultdict(list)
    contacts: dict[str, set[str]] = defaultdict(set)
    for failure in failures:
        d = failure.deliverable
        if d is None or not (product := d.xml.product_id):
            continue
        groups[product].append(failure)
        for text in d.xml.product_node.findall("maintainers/contact"):
            try:
                contacts[product].add(validate_mailbox(text.text or ""))
            except ValueError:
                log.warning("Ignoring invalid maintainer email for %s", product)

    template = Environment(
        loader=PackageLoader("docbuild"), trim_blocks=True
    ).get_template("build-failure.txt.jinja")
    finished = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    log_path = active_log_path()
    digests = [
        (f"Build failed: {p}", contacts[p], details) for p, details in groups.items()
    ]
    digests.append(
        (f"Build failure digest: {environment}", set(config.admin_emails), failures)
    )
    for subject, recipients, details in digests:
        if not recipients:
            continue
        try:
            message = EmailMessage()
            message["Subject"] = subject
            message["From"] = config.sender
            message["To"] = ", ".join(sorted(recipients))
            message.set_content(
                template.render(
                    environment=environment,
                    finished=finished,
                    failures=details,
                    log_path=log_path,
                )
            )
            send_message(config, message)
        except Exception as error:
            # A relay response may echo AUTH data. Only report the failure type.
            log.error("Could not send %s (%s)", subject, type(error).__name__)
