"""Data models for build run state and outcome tracking.

Each :command:`docbuild build run` creates one
:class:`~docbuild.models.run.BuildRunState`. During the build, the
tasks record the result of each deliverable in it. At the end, the
state gets an overall outcome and is saved as :file:`run_state.json`
in the directory of the build run.

This module has these parts:

* :class:`~docbuild.models.run.DeliverableStatus` is the status of one
  deliverable.
* :class:`~docbuild.models.run.RunOutcome` is the outcome of the whole
  build run.
* :class:`~docbuild.models.run.DeliverableResult` stores the result of
  one deliverable in one format.
* :class:`~docbuild.models.run.BuildRunState` collects all results of
  a build run and saves them to a JSON file.
"""

from datetime import UTC, datetime
from enum import StrEnum
import os
from pathlib import Path
import tempfile
import threading
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr


class DeliverableStatus(StrEnum):
    """Execution status for a single deliverable.

    >>> DeliverableStatus("failed")
    <DeliverableStatus.FAILED: 'failed'>
    """

    SUCCESS = "success"
    """The deliverable was built."""

    FAILED = "failed"
    """The build of the deliverable failed."""

    SKIPPED = "skipped"
    """The deliverable was not built on purpose."""

    UNSTARTED = "unstarted"
    """The build of the deliverable has not started yet."""


class RunOutcome(StrEnum):
    """Overall outcome of an entire build run."""

    SUCCESS = "success"
    """No deliverable failed."""

    FAILED = "failed"
    """At least one deliverable failed, or the build run itself failed."""

    CANCELLED = "cancelled"
    """The build run was stopped before it finished."""


class DeliverableResult(BaseModel):
    """Structured result of building an individual deliverable.

    One result belongs to one deliverable in one format, for example the
    HTML output of ``DC-SLES-admin``. Unknown fields are not allowed.

    >>> result = DeliverableResult(
    ...     product="sles", docset="16.0", lang="en-us", format="html"
    ... )
    >>> result.status
    <DeliverableStatus.UNSTARTED: 'unstarted'>
    """

    model_config = ConfigDict(extra="forbid")

    product: str = Field(..., description="Product acronym or identifier.")
    docset: str = Field(..., description="Docset or version identifier.")
    lang: str = Field(..., description="Language code (e.g. en-us).")
    format: str | None = Field(
        default=None, description="Output format (e.g. html, pdf, single-html, epub)."
    )
    status: DeliverableStatus = Field(
        default=DeliverableStatus.UNSTARTED, description="Execution outcome."
    )
    deliverable_id: str | None = Field(
        default=None, description="Unique deliverable identifier (xml:id or linkend)."
    )
    dcfile: str | None = Field(default=None, description="DC filename.")
    title: str | None = Field(default=None, description="Document title if known.")
    stage: str | None = Field(
        default=None, description="Pipeline stage where outcome was recorded."
    )
    error: str | None = Field(
        default=None, description="Error message or stderr snippet."
    )
    log_file: str | None = Field(
        default=None, description="Path to diagnostic log file if published."
    )
    repo_url: str | None = Field(default=None, description="Git repository URL.")
    branch: str | None = Field(default=None, description="Git branch.")
    commit: str | None = Field(default=None, description="Git commit hash.")
    start_time: datetime | None = Field(
        default=None, description="Timestamp when building this deliverable began."
    )
    end_time: datetime | None = Field(
        default=None, description="Timestamp when building this deliverable completed."
    )
    duration_seconds: float | None = Field(
        default=None, description="Duration in seconds."
    )


class BuildRunState(BaseModel):
    """Structured data model capturing metadata and deliverable results for a build run.

    All methods that read or change ``deliverables`` use a lock, so
    several threads can record results at the same time.

    >>> from datetime import UTC, datetime
    >>> state = BuildRunState(
    ...     run_id=7,
    ...     run_id_str="build-7",
    ...     environment="Production",
    ...     role="production",
    ...     start_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
    ... )
    >>> _ = state.record_deliverable(
    ...     product="sles", docset="16.0", lang="en-us", format="html",
    ...     status=DeliverableStatus.SUCCESS,
    ... )
    >>> _ = state.record_deliverable(
    ...     product="sles", docset="16.0", lang="en-us", format="pdf",
    ...     status=DeliverableStatus.FAILED, error="daps failed",
    ... )
    >>> state.total_count, state.success_count, state.failed_count
    (2, 1, 1)
    >>> state.skipped_count, state.unstarted_count
    (0, 0)
    """

    model_config = ConfigDict(extra="forbid")

    run_id: int = Field(..., description="Monotonic sequential build run ID.")
    run_id_str: str = Field(
        ..., description="Formatted string representation of run ID (e.g. build-123)."
    )
    environment: str = Field(..., description="Descriptive environment name.")
    role: str = Field(
        ..., description="Environment role (e.g. production, staging, testing)."
    )
    start_time: datetime = Field(
        ..., description="Timestamp when the build run started."
    )
    end_time: datetime | None = Field(
        default=None, description="Timestamp when the build run completed."
    )
    duration_seconds: float | None = Field(
        default=None, description="Total duration in seconds."
    )
    overall_outcome: RunOutcome = Field(
        default=RunOutcome.SUCCESS, description="Overall outcome of the build run."
    )
    run_dir: Path | None = Field(
        default=None, description="Filesystem directory allocated for this build run."
    )
    deliverables: list[DeliverableResult] = Field(
        default_factory=list, description="Per-deliverable results."
    )

    _lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)

    @property
    def total_count(self) -> int:
        """Return the total number of deliverables tracked.

        :return: The number of entries in ``deliverables``.
        """
        with self._lock:
            return len(self.deliverables)

    @property
    def success_count(self) -> int:
        """Return the number of successfully built deliverables.

        :return: The number of entries with the status
            :attr:`DeliverableStatus.SUCCESS`.
        """
        with self._lock:
            return sum(
                1 for d in self.deliverables if d.status == DeliverableStatus.SUCCESS
            )

    @property
    def failed_count(self) -> int:
        """Return the number of failed deliverables.

        :return: The number of entries with the status
            :attr:`DeliverableStatus.FAILED`.
        """
        with self._lock:
            return sum(
                1 for d in self.deliverables if d.status == DeliverableStatus.FAILED
            )

    @property
    def skipped_count(self) -> int:
        """Return the number of skipped deliverables.

        :return: The number of entries with the status
            :attr:`DeliverableStatus.SKIPPED`.
        """
        with self._lock:
            return sum(
                1 for d in self.deliverables if d.status == DeliverableStatus.SKIPPED
            )

    @property
    def unstarted_count(self) -> int:
        """Return the number of unstarted deliverables.

        :return: The number of entries with the status
            :attr:`DeliverableStatus.UNSTARTED`.
        """
        with self._lock:
            return sum(
                1 for d in self.deliverables if d.status == DeliverableStatus.UNSTARTED
            )

    @staticmethod
    def _matches_result(
        existing: DeliverableResult, incoming: DeliverableResult
    ) -> bool:
        """Return True if an existing deliverable entry corresponds to incoming.

        Both entries must have the same product, docset, language and
        format. If both have a ``deliverable_id``, it decides. Otherwise
        the DC files must be the same. If ``incoming`` has a format and
        one of the two entries has no DC file, they match too.

        :param existing: An entry that is already in the run state.
        :param incoming: The new result.
        :return: ``True`` if ``incoming`` is an update of ``existing``.
        """
        if (
            existing.product != incoming.product
            or existing.docset != incoming.docset
            or existing.lang != incoming.lang
            or existing.format != incoming.format
        ):
            return False
        if (
            incoming.deliverable_id is not None
            and existing.deliverable_id is not None
        ):
            return existing.deliverable_id == incoming.deliverable_id
        return existing.dcfile == incoming.dcfile or (
            incoming.format is not None
            and (existing.dcfile is None or incoming.dcfile is None)
        )

    @staticmethod
    def _inherit_metadata(
        existing: DeliverableResult, incoming: DeliverableResult
    ) -> None:
        """Carry forward previously recorded metadata fields when absent on update.

        The fields are ``deliverable_id``, ``dcfile``, ``title``,
        ``repo_url``, ``branch``, ``commit`` and ``start_time``. Only the
        fields that are ``None`` in ``incoming`` are copied.

        :param existing: The entry that is already in the run state.
        :param incoming: The new result. It is changed in place.
        """
        for attr in (
            "deliverable_id",
            "dcfile",
            "title",
            "repo_url",
            "branch",
            "commit",
            "start_time",
        ):
            if getattr(incoming, attr) is None:
                setattr(incoming, attr, getattr(existing, attr))

    def record_deliverable(
        self,
        *,
        product: str,
        docset: str,
        lang: str,
        format: str | None = None,  # noqa: A002
        status: DeliverableStatus = DeliverableStatus.UNSTARTED,
        deliverable_id: str | None = None,
        dcfile: str | None = None,
        title: str | None = None,
        stage: str | None = None,
        error: str | None = None,
        log_file: str | None = None,
        repo_url: str | None = None,
        branch: str | None = None,
        commit: str | None = None,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
        duration_seconds: float | None = None,
        preserve_terminal: bool = False,
    ) -> DeliverableResult:
        """Thread-safely record or update a deliverable result in the run state.

        If an entry for the same deliverable and format exists already,
        it is replaced by the new result. Metadata like the DC file or
        the Git branch is kept from the old entry when the new call does
        not give it. Otherwise, the result is added as a new entry.

        If ``duration_seconds`` is not given but ``start_time`` and
        ``end_time`` are, the duration is calculated from them.

        :param product: The product acronym, for example ``sles``.
        :param docset: The docset, for example ``16.0``.
        :param lang: The language, for example ``en-us``.
        :param format: The output format, for example ``html``.
        :param status: The status of the deliverable.
        :param deliverable_id: The unique ID of the deliverable.
        :param dcfile: The name of the DC file.
        :param title: The title of the document.
        :param stage: The pipeline stage where the status was recorded.
        :param error: An error message, if the build failed.
        :param log_file: The path to the log file.
        :param repo_url: The URL of the Git repository.
        :param branch: The Git branch.
        :param commit: The Git commit hash.
        :param start_time: When the build of the deliverable started.
        :param end_time: When the build of the deliverable ended.
        :param duration_seconds: How long the build took, in seconds.
        :param preserve_terminal: If ``True`` and the existing entry has
            a status other than :attr:`DeliverableStatus.UNSTARTED`, the
            existing entry is kept and nothing is changed.
        :return: The entry that is now in the run state.

        >>> from datetime import UTC, datetime
        >>> state = BuildRunState(
        ...     run_id=7,
        ...     run_id_str="build-7",
        ...     environment="Production",
        ...     role="production",
        ...     start_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        ... )
        >>> _ = state.record_deliverable(
        ...     product="sles", docset="16.0", lang="en-us", format="html",
        ...     dcfile="DC-SLES-admin", branch="main",
        ... )
        >>> result = state.record_deliverable(
        ...     product="sles", docset="16.0", lang="en-us", format="html",
        ...     status=DeliverableStatus.SUCCESS,
        ...     start_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        ...     end_time=datetime(2026, 12, 1, 10, 1, 30, tzinfo=UTC),
        ... )
        >>> state.total_count
        1
        >>> result.status, result.dcfile, result.branch, result.duration_seconds
        (<DeliverableStatus.SUCCESS: 'success'>, 'DC-SLES-admin', 'main', 90.0)
        """
        if duration_seconds is None and start_time and end_time:
            duration_seconds = round((end_time - start_time).total_seconds(), 2)

        result = DeliverableResult(
            product=product,
            docset=docset,
            lang=lang,
            format=format,
            status=status,
            deliverable_id=deliverable_id,
            dcfile=dcfile,
            title=title,
            stage=stage,
            error=error,
            log_file=log_file,
            repo_url=repo_url,
            branch=branch,
            commit=commit,
            start_time=start_time,
            end_time=end_time,
            duration_seconds=duration_seconds,
        )

        with self._lock:
            for idx, existing in enumerate(self.deliverables):
                if self._matches_result(existing, result):
                    if preserve_terminal and existing.status != DeliverableStatus.UNSTARTED:
                        return existing
                    self._inherit_metadata(existing, result)
                    self.deliverables[idx] = result
                    return result

            self.deliverables.append(result)
            return result

    def finish(self, outcome: RunOutcome | None = None) -> None:
        """Finalize the build run state, recording end timestamp and overall outcome.

        If ``outcome`` is not given, the outcome is
        :attr:`RunOutcome.FAILED` when at least one deliverable failed,
        otherwise :attr:`RunOutcome.SUCCESS`. The end time and the
        duration are only set if they are not set yet.

        :param outcome: The outcome to set, or ``None`` to derive it from
            the deliverables.

        >>> from datetime import UTC, datetime
        >>> state = BuildRunState(
        ...     run_id=7,
        ...     run_id_str="build-7",
        ...     environment="Production",
        ...     role="production",
        ...     start_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        ... )
        >>> _ = state.record_deliverable(
        ...     product="sles", docset="16.0", lang="en-us", format="pdf",
        ...     status=DeliverableStatus.FAILED,
        ... )
        >>> state.finish()
        >>> state.overall_outcome
        <RunOutcome.FAILED: 'failed'>
        >>> state.end_time is not None
        True
        """
        with self._lock:
            if outcome is not None:
                self.overall_outcome = outcome
            elif any(d.status == DeliverableStatus.FAILED for d in self.deliverables):
                self.overall_outcome = RunOutcome.FAILED
            else:
                self.overall_outcome = RunOutcome.SUCCESS

            if self.end_time is None:
                self.end_time = datetime.now(UTC)
            if self.duration_seconds is None and self.start_time:
                self.duration_seconds = round(
                    (self.end_time - self.start_time).total_seconds(), 2
                )

    def to_json(self, indent: int = 2) -> str:
        """Serialize state model to JSON formatted string.

        :param indent: The number of spaces for each indentation level.
        :return: The run state as a JSON string.
        """
        with self._lock:
            return self.model_dump_json(indent=indent)

    def save(self, destination: Path | None = None) -> Path:
        """Atomically persist the build run state to a JSON file.

        The JSON is first written to a temporary file in the same
        directory. Then this file replaces the target file. A reader never
        sees a half-written file. Missing parent directories are created.

        :param destination: The path of the JSON file. If it is ``None``,
            the file is :file:`run_state.json` in ``run_dir``, or in
            the current directory if ``run_dir`` is not set.
        :return: The path of the written file.
        :raises OSError: If the file cannot be written.

        >>> import tempfile
        >>> from datetime import UTC, datetime
        >>> from pathlib import Path
        >>> state = BuildRunState(
        ...     run_id=7,
        ...     run_id_str="build-7",
        ...     environment="Production",
        ...     role="production",
        ...     start_time=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        ... )
        >>> with tempfile.TemporaryDirectory() as tmpdir:
        ...     path = state.save(Path(tmpdir) / "run_state.json")
        ...     BuildRunState.load(path).run_id_str
        'build-7'
        """
        target_path = destination or (
            self.run_dir / "run_state.json" if self.run_dir else Path("run_state.json")
        )
        target_path.parent.mkdir(parents=True, exist_ok=True)
        payload = self.to_json()
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_path.parent,
                prefix=f".{target_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as tmp_file:
                tmp_path = Path(tmp_file.name)
                tmp_file.write(payload)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            tmp_path.replace(target_path)
        except BaseException:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            raise
        return target_path

    @classmethod
    def load(cls, source: Path) -> Self:
        """Deserialize a build run state from a JSON file.

        :param source: The path of a JSON file written by :meth:`save`.
        :return: The run state from the file.
        :raises pydantic.ValidationError: If the JSON does not match the
            model.
        """
        return cls.model_validate_json(source.read_text(encoding="utf-8"))
