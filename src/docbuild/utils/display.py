"""Reusable Live UI components for DocBuild.

The :class:`~docbuild.utils.display.LiveProgressManager` shows one progress
bar for each stage of a command. Each stage is a
:class:`~docbuild.utils.display.Stage`. It counts the outcome of each
:class:`~docbuild.utils.display.Item` as an
:class:`~docbuild.utils.display.ItemState`.
Use :func:`~docbuild.utils.display.get_live_manager` to get the active
manager.
"""

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager, suppress
import contextvars
from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from rich.console import Console, RenderableType
from rich.markup import escape
from rich.progress import (
    BarColumn,
    Progress,
    ProgressColumn,
    SpinnerColumn,
    Task,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
)
from rich.table import Column
from rich.text import Text

ACTIVE_LIVE_MANAGER = contextvars.ContextVar("ACTIVE_LIVE_MANAGER", default=None)


def get_live_manager() -> "LiveProgressManager | None":
    """Get the active live progress manager.

    :return: The :class:`~docbuild.utils.display.LiveProgressManager` that
        is entered at the moment, or ``None`` if no manager is active.

    >>> get_live_manager() is None
    True
    >>> with LiveProgressManager(disable=True) as manager:
    ...     get_live_manager() is manager
    True
    """
    return ACTIVE_LIVE_MANAGER.get()


class ItemState(StrEnum):
    """Final outcome of a single item, storing its Rich markup prefix.

    Each value is a Rich style tag, followed by a symbol.
    :func:`~docbuild.utils.display.format_status` closes the style tag.

    >>> ItemState.SUCCEEDED.value
    '[succeeded]✔'
    """

    SUCCEEDED = "[succeeded]✔"
    """The item finished without an error."""
    SKIPPED = "[skipped]↷"
    """The item was skipped."""
    FAILED = "[failed]✘"
    """The item failed."""


def format_status(counts: Counter[ItemState]) -> str:
    """Render outcome counts with fixed-width numbers to avoid jitter.

    Each count is right-aligned in three characters, so the status keeps
    its width while the numbers grow.

    :param counts: The number of items for each
        :class:`~docbuild.utils.display.ItemState`.
        A missing state counts as zero.
    :return: The Rich markup with one entry for each state, separated
        by ``|``.

    >>> format_status(Counter({ItemState.SUCCEEDED: 12, ItemState.FAILED: 1}))
    '[succeeded]✔  12[/]| [skipped]↷   0[/]| [failed]✘   1[/]'
    """
    return "| ".join(f"{s} {counts[s]:>3}[/]" for s in ItemState)


class MofNColumn(ProgressColumn):
    """Show 'completed/total' with the slash at a fixed position.

    The completed count is right-aligned and the total is left-aligned,
    each in ``digits`` characters. An unknown total is shown as ``?``.

    :param digits: The width of the completed count and of the total.

    >>> progress = Progress()
    >>> task_id = progress.add_task("Build", total=12, completed=5)
    >>> MofNColumn().render(progress.tasks[task_id]).plain
    '  5/12 '
    """

    def __init__(self, digits: int = 3) -> None:
        """Initialize the column.

        :param digits: The width of the completed count and of the total.
        """
        super().__init__()
        self.digits = digits

    def render(self, task: Task) -> Text:
        """Render right-aligned completed and left-aligned total.

        :param task: The progress task to render.
        :return: The text ``completed/total`` in the ``progress.download``
            style.
        """
        total = "?" if task.total is None else str(int(task.total))
        return Text(
            f"{int(task.completed):>{self.digits}}/{total:<{self.digits}}",
            style="progress.download",
        )


class StageProgress(Progress):
    """Progress that renders the current item on a line below each stage.

    The line is only shown when the ``item`` field of the task is not
    empty.
    """

    def get_renderables(self) -> Iterator[RenderableType]:
        """Yield each stage row followed by its running items.

        :yield: The table row of each task and, if the task has running
            items, a dim line with their names.
        """
        for task in self.tasks:
            yield self.make_tasks_table([task])
            if item := task.fields.get("item"):
                yield Text(f"  {item}", style="dim")


@dataclass(slots=True)
class Item:
    """Handle for one item; it succeeds unless skipped, failed, or raising.

    :param state: The outcome of the item. It is ``None`` while the item
        is running.

    >>> item = Item()
    >>> item.skip()
    >>> item.state
    <ItemState.SKIPPED: '[skipped]↷'>
    """

    state: ItemState | None = None
    """The outcome of the item, or ``None`` while it is running."""

    def skip(self) -> None:
        """Mark the item as skipped."""
        self.state = ItemState.SKIPPED

    def fail(self) -> None:
        """Mark the item as failed without raising."""
        self.state = ItemState.FAILED


class Stage:
    """Tracks outcomes and running items of one stage in a progress task.

    Create a stage with
    :meth:`~docbuild.utils.display.LiveProgressManager.stage`.
    Below the stage, at most :attr:`~docbuild.utils.display.Stage.MAX_SHOWN`
    running items are shown by name. The others are counted as ``+N``.

    :param name: The name of the stage, shown in the progress bar.
    :param progress: The progress display that holds the task.
    :param task_id: The ID of the progress task of this stage.
    :param total: The number of items, or ``None`` if it is not known.

    >>> manager = LiveProgressManager(disable=True)
    >>> with manager, manager.stage("Build", total=2) as stage:
    ...     with stage.item("sles/16.0/en-us"):
    ...         pass
    ...     with stage.item("sles/15-SP7/en-us") as item:
    ...         item.skip()
    >>> stage.counts[ItemState.SUCCEEDED], stage.counts[ItemState.SKIPPED]
    (1, 1)
    """

    MAX_SHOWN = 3
    """The maximum number of running items that are shown by name."""

    def __init__(
        self,
        name: str,
        progress: Progress,
        task_id: TaskID,
        total: int | None = None,
    ) -> None:
        """Initialize the stage.

        :param name: The name of the stage, shown in the progress bar.
        :param progress: The progress display that holds the task.
        :param task_id: The ID of the progress task of this stage.
        :param total: The number of items, or ``None`` if it is not known.
        """
        self.name = name
        self.counts: Counter[ItemState] = Counter()
        self.running: dict[int, str] = {}
        self._progress = progress
        self._task_id = task_id
        self._total = total

    @property
    def failed(self) -> bool:
        """Return True if at least one item failed.

        :return: ``True`` if the count of
            :attr:`~docbuild.utils.display.ItemState.FAILED` is not zero.
        """
        return self.counts[ItemState.FAILED] > 0

    def set_total(self, total: int | None) -> None:
        """Update the stage's total item count.

        :param total: The new number of items, or ``None`` if it is not
            known.
        """
        self._total = total
        self._progress.update(self._task_id, total=total)

    @contextmanager
    def item(self, name: str) -> Iterator[Item]:
        """Track one item; an exception marks it FAILED and propagates.

        The item is shown as running while the block runs. At the end, its
        state is counted and the progress advances by one. An item without
        a state counts as :attr:`~docbuild.utils.display.ItemState.SUCCEEDED`.
        A :class:`BaseException` that is not an :class:`Exception`, for
        example :class:`KeyboardInterrupt`, is not counted.

        :param name: The name of the item, for example a doctype.
        :yield: The :class:`~docbuild.utils.display.Item` to skip or fail
            the item.
        :raises Exception: Any exception from the block, after the item is
            counted as failed.

        >>> manager = LiveProgressManager(disable=True)
        >>> with manager.stage("Build") as stage:
        ...     with stage.item("sles/16.0/en-us"):
        ...         raise ValueError("build failed")
        Traceback (most recent call last):
            ...
        ValueError: build failed
        >>> stage.failed
        True
        """
        item = Item()
        self.running[id(item)] = name
        self.refresh(render=True)
        try:
            yield item
            if item.state is None:
                item.state = ItemState.SUCCEEDED
        except Exception:
            item.state = ItemState.FAILED
            raise
        except BaseException:
            item.state = None
            raise
        finally:
            self.running.pop(id(item), None)
            if item.state is not None:
                self.counts[item.state] += 1
            self.refresh(advance=int(item.state is not None))

    def rename_item(self, item: Item, name: str) -> None:
        """Update a running item's label without advancing progress.

        :param item: The running item, as given by
            :meth:`~docbuild.utils.display.Stage.item`.
        :param name: The new label of the item.
        """
        self.running[id(item)] = name
        self.refresh(render=True)

    def refresh(self, advance: int = 0, *, render: bool = False) -> None:
        """Push current counts and running items to the progress task.

        :param advance: The number of finished items to add to the
            progress.
        :param render: Redraw the display now, not at the next refresh.
        """
        shown = ", ".join(list(self.running.values())[: self.MAX_SHOWN])
        if (hidden := len(self.running) - self.MAX_SHOWN) > 0:
            shown += f" +{hidden}"
        self._progress.update(
            self._task_id,
            advance=advance,
            status=format_status(self.counts),
            item=shown,
            refresh=render,
        )

    def close(self, *, aborted: bool = False) -> None:
        """Finalize the stage row in the progress display.

        The name is shown in red if the stage was aborted or an item failed,
        otherwise in green. A finished stage ends with the number of counted
        items as its total. An aborted stage with a known total keeps it, so
        the bar shows how far the stage got.

        :param aborted: ``True`` if the stage stopped because of an
            exception.
        """
        done = self.counts.total()
        total = done if self._total is None or not aborted else self._total
        style = "red" if aborted or self.failed else "green"
        self._progress.update(
            self._task_id,
            total=total,
            completed=done,
            item="",
            description=f"[{style}]{escape(self.name)}",
        )
        self._progress.stop_task(self._task_id)
        task = self._progress.tasks[self._task_id]
        if task.finished_time is None:
            task.finished_time = task.elapsed


class LiveProgressManager:
    """Live view showing one progress bar per stage; stages run sequentially.

    With ``disable=True`` nothing is rendered, but outcomes are still tracked.

    :param console: The console to render to, or ``None`` for the default
        console of Rich.
    :param disable: Do not render anything, only track the outcomes.
    :param name_width: The width of the stage name column. A longer name
        is cut with an ellipsis.

    >>> with LiveProgressManager(disable=True) as manager:
    ...     with manager.stage("Build", total=1) as stage:
    ...         with stage.item("sles/16.0/en-us") as item:
    ...             item.fail()
    >>> manager.failed
    True
    """

    def __init__(
        self,
        console: Console | None = None,
        *,
        disable: bool = False,
        name_width: int | None = None,
    ) -> None:
        """Initialize the live view.

        :param console: The console to render to, or ``None`` for the
            default console of Rich.
        :param disable: Do not render anything, only track the outcomes.
        :param name_width: The width of the stage name column.
        """
        self.stages: list[Stage] = []
        self._active: Stage | None = None
        self._progress = StageProgress(
            SpinnerColumn(finished_text="•"),
            TextColumn(
                "[bold]{task.description}",
                table_column=Column(
                    width=name_width,
                    ratio=2 if name_width is None else None,
                    overflow="fold",
                ),
            ),
            BarColumn(bar_width=None, table_column=Column(ratio=1)),
            MofNColumn(),
            TextColumn("{task.fields[status]}"),
            TimeElapsedColumn(),
            expand=True,
            console=console,
            disable=disable,
            refresh_per_second=4,
        )
        self.live = self._progress.live

    @property
    def enabled(self) -> bool:
        """Return whether live output is enabled."""
        return not self._progress.disable

    @property
    def failed(self) -> bool:
        """Return True if any stage recorded a failure.

        :return: ``True`` if at least one stage has a failed item.
        """
        return any(stage.failed for stage in self.stages)

    def __enter__(self) -> Self:
        """Start the live view and mute terminal logs.

        The manager becomes the active one for
        :func:`~docbuild.utils.display.get_live_manager`. If the display is
        enabled, the stream handlers of the logging listener are muted
        until the live view stops.

        :return: The manager itself.
        """
        self._token = ACTIVE_LIVE_MANAGER.set(self)
        if self._progress.disable:
            return self

        # Mute standard terminal logging so it doesn't fight rich.Live
        import logging

        with suppress(ImportError):
            from docbuild.logging import _LOGGING_STATE

            self._muted_handlers = []
            if (listener_var := _LOGGING_STATE.get("listener")) and (
                listener := listener_var.get()
            ):
                for h in listener.handlers:
                    if h.__class__.__name__ == "StreamHandler":
                        self._muted_handlers.append((h, h.level))
                        h.setLevel(logging.CRITICAL + 1)

        self.live.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Stop the live view and restore terminal logs.

        :param exc_info: The exception type, value and traceback, or
            ``None`` values if no exception was raised.
        """
        if not self._progress.disable:
            self.live.stop()

        # Restore terminal logging
        for h, lvl in getattr(self, "_muted_handlers", []):
            h.setLevel(lvl)

        if hasattr(self, "_token"):
            ACTIVE_LIVE_MANAGER.reset(self._token)

    async def __aenter__(self) -> Self:
        """Start the live view from an async context.

        :return: The manager itself.
        """
        return self.__enter__()

    async def __aexit__(self, *exc_info: object) -> None:
        """Stop the live view from an async context.

        :param exc_info: The exception type, value and traceback, or
            ``None`` values if no exception was raised.
        """
        self.__exit__(*exc_info)

    @contextmanager
    def stage(self, name: str, total: int | None = None) -> Iterator[Stage]:
        """Open a stage; only one stage may be active at a time.

        The stage is closed when the block ends. If the block raises an
        exception, the stage is closed as aborted.

        :param name: The name of the stage, shown in the progress bar.
        :param total: The number of items, or ``None`` if it is not known.
        :yield: The new :class:`~docbuild.utils.display.Stage`.
        :raises RuntimeError: If another stage is still running.

        >>> manager = LiveProgressManager(disable=True)
        >>> with manager.stage("Build"):
        ...     with manager.stage("Check"):
        ...         pass
        Traceback (most recent call last):
            ...
        RuntimeError: Stage 'Build' is still running
        """
        if self._active is not None:
            raise RuntimeError(f"Stage {self._active.name!r} is still running")
        task_id = self._progress.add_task(
            escape(name), total=total, status=format_status(Counter()), item=""
        )
        stage = self._active = Stage(name, self._progress, task_id, total=total)
        self.stages.append(stage)
        aborted = False
        try:
            yield stage
        except BaseException:
            aborted = True
            raise
        finally:
            self._active = None
            stage.close(aborted=aborted)
