"""Cancellation-safe timeout async-to-sync bridge helper."""

from __future__ import annotations

import asyncio
import math
import threading
from typing import Any, Coroutine, TypeVar

T = TypeVar("T")

_CLEANUP_GRACE_SECONDS = 5.0


def _bridge_timeout(seconds: float) -> TimeoutError:
    return TimeoutError(f"Coroutine exceeded timeout of {seconds:.3f}s")


def _cancel_and_drain(loop: asyncio.AbstractEventLoop) -> None:
    """Cancel every pending task on ``loop`` and drain them before closing."""
    pending = [task for task in asyncio.all_tasks(loop) if not task.done()]
    for task in pending:
        task.cancel()
    if pending:
        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))


def _run_on_new_loop(
    coro: Coroutine[Any, Any, T],
    timeout_seconds: float,
    *,
    state: dict[str, Any] | None = None,
) -> T:
    """Execute ``coro`` on a dedicated loop with strict cancellation on exit."""
    loop = asyncio.new_event_loop()
    task: asyncio.Task[T] | None = None
    try:
        asyncio.set_event_loop(loop)
        task = loop.create_task(coro)
        if state is not None:
            state["loop"] = loop
            state["task"] = task
            if state.get("cancel_requested"):
                task.cancel()
        try:
            return loop.run_until_complete(
                asyncio.wait_for(task, timeout=timeout_seconds)
            )
        except TimeoutError as exc:
            # The loop deadline can win the race with the caller's thread
            # deadline. Preserve a TimeoutError raised by the coroutine itself.
            if not task.cancelled():
                raise
            raise _bridge_timeout(timeout_seconds) from exc
    except BaseException:
        if task is not None and not task.done():
            task.cancel()
        _cancel_and_drain(loop)
        raise
    finally:
        try:
            _cancel_and_drain(loop)
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
        finally:
            asyncio.set_event_loop(None)
            loop.close()


def run_coro_sync_with_timeout(
    coro: Coroutine[Any, Any, T],
    *,
    timeout_seconds: float,
) -> T:
    """Run ``coro`` synchronously with a bounded timeout and guaranteed cancellation.

    When called with no active event loop on the current thread, executes on a
    fresh loop in-place. When called from inside a running event loop, runs on
    a dedicated worker thread and signals cooperative task cancellation if the
    timeout expires.
    """
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        coro.close()
        raise ValueError("timeout_seconds must be a finite positive number")

    try:
        asyncio.get_running_loop()
        loop_running = True
    except RuntimeError:
        loop_running = False

    if not loop_running:
        return _run_on_new_loop(coro, float(timeout_seconds))

    done = threading.Event()
    result_box: dict[str, Any] = {}
    state: dict[str, Any] = {"cancel_requested": False}

    def _worker() -> None:
        try:
            result_box["value"] = _run_on_new_loop(
                coro, float(timeout_seconds), state=state
            )
        except BaseException as exc:  # noqa: BLE001 - re-raised on calling thread
            result_box["error"] = exc
        finally:
            done.set()

    thread = threading.Thread(target=_worker, name="dle-async-bridge", daemon=True)
    thread.start()
    finished = done.wait(timeout=float(timeout_seconds))
    if not finished:
        state["cancel_requested"] = True
        worker_loop: asyncio.AbstractEventLoop | None = state.get("loop")
        worker_task: asyncio.Task[T] | None = state.get("task")
        if (
            worker_loop is not None
            and worker_task is not None
            and not worker_loop.is_closed()
        ):
            try:
                worker_loop.call_soon_threadsafe(worker_task.cancel)
            except RuntimeError:
                pass
        thread.join(timeout=_CLEANUP_GRACE_SECONDS)
        raise _bridge_timeout(float(timeout_seconds))

    if "error" in result_box:
        raise result_box["error"]
    return result_box["value"]
