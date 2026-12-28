"""Coordinate in-process job dispatch, completion and backup admission."""

from __future__ import annotations

from concurrent.futures import Future
from contextlib import contextmanager
import logging
from threading import Lock
from time import monotonic
from typing import Iterator

logger = logging.getLogger(__name__)


class DurableWorkerRegistry:
    """One registry per runner. Register and cancel callbacks outside its lock."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._futures: dict[str, Future] = {}
        self._maintenance = Lock()
        self._backup_paused = False

    def _check_admission(self) -> None:
        if self._backup_paused:
            raise RuntimeError("worker_paused_for_backup")

    def _forget(self, job_id: str, done: Future) -> None:
        with self._lock:
            if self._futures.get(job_id) is done:
                self._futures.pop(job_id)
                self._forget_resources(job_id)
        if not done.cancelled() and done.exception() is not None:
            logger.error(
                "Unhandled %s worker failure for %s", type(self).__name__, job_id
            )

    def _forget_resources(self, job_id: str) -> None:
        """Release resources belonging to the completed generation under lock."""

    @contextmanager
    def pause_for_backup(self, timeout_seconds: float) -> Iterator[None]:
        """Exclude dispatch and background reconciliation. Never pause active work."""
        deadline = monotonic() + max(0.0, timeout_seconds)
        if not self._maintenance.acquire(timeout=max(0.0, deadline - monotonic())):
            raise RuntimeError("backup_worker_maintenance_busy")
        try:
            if not self._lock.acquire(timeout=max(0.0, deadline - monotonic())):
                raise RuntimeError("backup_worker_admission_busy")
            try:
                if any(not item.done() for item in self._futures.values()):
                    raise RuntimeError("backup_worker_jobs_active")
                self._backup_paused = True
            finally:
                self._lock.release()
            try:
                yield
            finally:
                with self._lock:
                    self._backup_paused = False
        finally:
            self._maintenance.release()
