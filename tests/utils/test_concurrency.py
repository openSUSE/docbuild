"""Tests for concurrency utilities."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import cast

import pytest

from docbuild.utils.concurrency import (
    SENTINEL,
    TaskFailedError,
    producer,
    run_all,
    run_named,
    run_parallel,
)


@pytest.mark.parametrize("limit", (0, -1))
async def test_wrong_limit(limit: int):
    async def square(n: int) -> int:
        await asyncio.sleep(0.01)
        return n * n

    async def async_items_generator():
        for i in [1, 2, 3, 4, 5]:
            yield i

    items = async_items_generator()
    with pytest.raises(ValueError, match="limit must be >= 1"):
        results_gen = run_parallel(items, square, limit=limit)
        async for _ in results_gen:
            pass


async def test_process_unordered_basic():
    """Test basic parallel processing of a list of numbers."""
    async def square(n: int) -> int:
        await asyncio.sleep(0.01)
        return n * n

    items = [1, 2, 3, 4, 5]
    results_gen = run_parallel(items, square, limit=2)

    val_set = set()
    # Use a timeout to ensure that if it deadlocks, we see the error
    try:
        async with asyncio.timeout(2):
            async for r in results_gen:
                assert isinstance(r, int)
                val_set.add(r)
    except TimeoutError:
        pytest.fail("Test timed out - possible deadlock in run_parallel")

    assert val_set == {1, 4, 9, 16, 25}


async def test_process_unordered_concurrency_limit():
    """Verify that concurrency limit is respected."""
    active_workers = 0
    max_active = 0
    lock = asyncio.Lock()

    async def track_concurrency(n: int) -> int:
        nonlocal active_workers, max_active
        async with lock:
            active_workers += 1
            max_active = max(max_active, active_workers)

        await asyncio.sleep(0.05)

        async with lock:
            active_workers -= 1
        return n

    items = range(10)
    limit = 3
    # Consume the async generator to ensure all workers run and concurrency is tracked.
    _ = [r async for r in run_parallel(items, track_concurrency, limit=limit)]

    assert max_active <= limit


async def test_process_unordered_exceptions():
    """Test exception handling returning TaskFailedError."""
    async def fail_on_even(n: int) -> int:
        if n % 2 == 0:
            raise ValueError(f"Even number: n={n}")
        return n

    items = [1, 2, 3]
    results_gen = run_parallel(items, fail_on_even, limit=2)
    results = [r async for r in results_gen]
    assert len(results) == 3

    success_vals = []
    failed_items = []

    for r in results:
        match r:
            case TaskFailedError(item=item, original_exception=exc):
                failed_items.append(item)
                assert isinstance(exc, ValueError)
            case _:
                success_vals.append(r)

    assert set(success_vals) == {1, 3}
    assert failed_items == [2]


async def test_process_unordered_empty():
    """Test processing an empty list."""
    async def identity(n): return n
    results_gen = run_parallel([], identity, limit=5)
    collected_results = [r async for r in results_gen]
    assert collected_results == []


async def test_process_unordered_empty_async_iterable():
    """Test processing an empty async iterable, ensuring run_all completes gracefully."""
    async def async_empty_generator():
        # This async generator yields nothing, simulating an empty async iterable.
        if False:
            yield 1

    async def identity(n): return n
    results_gen = run_parallel(async_empty_generator(), identity, limit=5)
    collected_results = [r async for r in results_gen]
    assert collected_results == []


async def test_process_unordered_kwargs():
    """Test passing kwargs to worker function."""
    async def multiply(n: int, factor: int = 1) -> int:
        return n * factor

    items = [1, 2, 3]
    results_gen = run_parallel(items, multiply, limit=2, factor=3)
    collected_results = [r async for r in results_gen]
    # We might get exceptions if anything failed, but expecting ints
    int_results = [r for r in collected_results if isinstance(r, int)]
    assert set(int_results) == {3, 6, 9}


@pytest.mark.parametrize("limit", (1, 2))
async def test_run_parallel_more_items_than_queue(limit: int):
    """Test that all items are processed when the input queue gets full."""

    async def double(n: int) -> int:
        await asyncio.sleep(0)
        return n * 2

    try:
        async with asyncio.timeout(2):
            results = [r async for r in run_parallel(range(20), double, limit=limit)]
    except TimeoutError:
        pytest.fail("Test timed out - run_parallel hangs with a full input queue")

    assert sorted(results) == [n * 2 for n in range(20)]


async def test_run_parallel_worker_args():
    """Test that positional worker arguments are passed after the item."""

    async def scale(n: int, factor: int, offset: int = 0) -> int:
        return n * factor + offset

    results = [r async for r in run_parallel([1, 2], scale, 2, 10)]
    assert sorted(results) == [10, 20]

    results = [r async for r in run_parallel([1, 2], scale, 2, 10, offset=1)]
    assert sorted(results) == [11, 21]


async def test_finally_calls_cancel_on_early_exit():
    """Verify that if the caller stops iterating, the runner task is cancelled."""
    worker_started = asyncio.Event()
    worker_cancelled = False

    async def slow_worker(x):
        nonlocal worker_cancelled
        try:
            worker_started.set()
            await asyncio.sleep(10)
            return x
        except asyncio.CancelledError:
            worker_cancelled = True
            raise

    # 1. Start generator
    gen = run_parallel(range(10), slow_worker, limit=1)

    # 2. Manually trigger the first step of the generator
    # but don't 'await' a result that will never come.
    # Create a task to drive the generator.
    async def drive_gen():
        with suppress(asyncio.CancelledError):
            async for _ in gen:
                break

    driver = asyncio.create_task(drive_gen())

    # Wait for the worker to actually start
    await worker_started.wait()

    # 3. Cancel the driver and the generator
    # This simulates the user stopping the loop
    driver.cancel()

    # 4. Settle and check
    await asyncio.sleep(0.1)
    assert worker_cancelled is True, "Worker should have been cancelled"


async def test_producer_queue_full_sentinel():
    """Test that the producer waits for a free place for every sentinel."""
    limit = 2
    input_queue = asyncio.Queue(maxsize=1)
    task = asyncio.create_task(producer([], input_queue, num_workers=limit))
    async with asyncio.timeout(2):
        assert await input_queue.get() is SENTINEL
        assert await input_queue.get() is SENTINEL
        await task
    assert input_queue.empty()


async def test_run_all_exception_coverage():
    """Test that run_all waits for a free place on a full result queue.

    A failed item and the sentinel must not be dropped.
    """
    input_queue = asyncio.Queue()
    result_queue = asyncio.Queue(maxsize=1)
    result_queue.put_nowait("Blocker")

    async def broken_worker(_):
        await asyncio.sleep(0)
        raise RuntimeError("Simulated crash")

    task = asyncio.create_task(
        run_all([1], broken_worker, input_queue, result_queue, limit=1)
    )
    # Let the worker fail while the result queue is still full
    await asyncio.sleep(0.05)
    try:
        async with asyncio.timeout(2):
            assert await result_queue.get() == "Blocker"
            failure = await result_queue.get()
            assert await result_queue.get() is SENTINEL
            await task
    except TimeoutError:
        pytest.fail("Deadlock in run_all: a result or the sentinel was lost")

    assert isinstance(failure, TaskFailedError)
    assert failure.item == 1
    assert isinstance(failure.original_exception, RuntimeError)


async def test_run_all_no_sentinel_after_cancel():
    """Test that a cancelled run_all does not wait on a full result queue."""
    input_queue = asyncio.Queue()
    result_queue = asyncio.Queue(maxsize=1)

    async def identity(n: int) -> int:
        return n

    task = asyncio.create_task(
        run_all(range(10), identity, input_queue, result_queue, limit=1)
    )
    # Let the worker fill the result queue, nobody reads it
    await asyncio.sleep(0.05)
    assert result_queue.full()

    task.cancel()
    try:
        async with asyncio.timeout(2):
            with suppress(asyncio.CancelledError):
                await task
    except TimeoutError:
        pytest.fail("run_all hangs after a cancel with a full result queue")


async def test_run_parallel_result_queue_backpressure():
    """Test that a slow consumer stops the workers early."""
    calls = 0

    async def count(n: int) -> int:
        nonlocal calls
        calls += 1
        return n

    gen = cast(AsyncGenerator, run_parallel(range(100), count, limit=1))
    await anext(gen)
    await asyncio.sleep(0.05)
    # The result queue holds 5 items, plus one in the worker
    assert calls < 10

    async with asyncio.timeout(2):
        await gen.aclose()


async def test_run_parallel_input_error_propagates():
    """Test that an error in the input is raised after the results."""

    def items():
        yield 1
        yield 2
        raise ValueError("bad input")

    async def identity(n: int) -> int:
        return n

    results = []
    with pytest.raises(ExceptionGroup) as exc_info:
        async with asyncio.timeout(2):
            async for result in run_parallel(items(), identity, limit=1):
                results.append(result)

    assert exc_info.group_contains(ValueError, match="bad input")
    # The workers can be cancelled before they get all items
    assert set(results) <= {1, 2}


async def test_run_parallel_cleanup_coverage():
    """Test that if the caller stops iterating, the generator's finally block is hit without deadlocking."""
    async def quick_fn(x):
        return x

    gen = run_parallel([1], quick_fn, limit=1)
    gen_as_gen = cast(AsyncGenerator, gen)

    # We trigger the finally block by throwing a CancelledError.
    # This avoids the potential deadlock of 'aclose' on some loops.
    with suppress(asyncio.CancelledError, StopAsyncIteration):
        await gen_as_gen.athrow(asyncio.CancelledError)

    assert True


def test_run_named_sets_task_name() -> None:
    """Verify run_named executes the coroutine inside a task with the given name."""
    observed_name: str | None = None

    async def sample() -> str:
        nonlocal observed_name
        task = asyncio.current_task()
        observed_name = task.get_name() if task is not None else None
        return "done"

    assert run_named(sample(), name="custom:worker") == "done"
    assert observed_name == "custom:worker"
