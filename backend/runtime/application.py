"""Application-instance runtime state and deterministic startup phases."""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from pathlib import Path

from flask import Flask, current_app, has_request_context

from backend.product_version import PRODUCT_VERSION

from .metrics import RequestMetrics
from .models import RuntimePhase, ShutdownResult
from .ownership import RuntimeOwnership
from .supervisor import ServiceSupervisor

PhaseCallback = Callable[["ApplicationRuntime"], None]
logger = logging.getLogger(__name__)


class ApplicationRuntime:
    """Own lifecycle state for exactly one Flask application instance."""

    STARTUP_ORDER = (
        RuntimePhase.CONFIGURATION,
        RuntimePhase.PATHS_AND_ACL,
        RuntimePhase.RUNTIME_LOCK,
        RuntimePhase.SERVICE_SUPERVISOR,
        RuntimePhase.SERVICE_VERIFICATION,
        RuntimePhase.MIGRATIONS,
        RuntimePhase.STORES,
        RuntimePhase.ROUTES_AND_WORKERS,
        RuntimePhase.READINESS,
    )

    def __init__(
        self,
        app: Flask,
        *,
        runtime_root: str | Path,
        required_services: tuple[str, ...] = (),
    ) -> None:
        self.app = app
        self.instance_id = uuid.uuid4().hex
        self.runtime_root = Path(runtime_root).resolve()
        self.metrics = RequestMetrics()
        self.supervisor = ServiceSupervisor(required_services=required_services)
        self.ownership = RuntimeOwnership(
            self.runtime_root,
            version=str(app.config.get("APP_VERSION", PRODUCT_VERSION)),
        )
        self.phase = RuntimePhase.CREATED
        self.phase_history: list[str] = [self.phase.value]
        self.failure_reason: str | None = None
        self.failure_detail: str | None = None
        self._callbacks: dict[RuntimePhase, list[PhaseCallback]] = {
            phase: [] for phase in self.STARTUP_ORDER
        }
        self._shutdown_callbacks: list[PhaseCallback] = []
        self._started_threads: set[threading.Thread] = set()
        self._bound_ports: set[int] = set()
        self._lock = threading.RLock()
        self._operation_lock = threading.Lock()
        self._shutdown_lock = threading.Lock()
        self._shutdown_deadline: float | None = None
        self._shutdown_result: ShutdownResult | None = None
        self._shutdown_errors: list[str] = []
        self._monitor_stop = threading.Event()
        self._monitor: threading.Thread | None = None
        self.active_operation: str | None = None
        self.system_events: list[str] = []
        self.shutdown_forced = False
        self.drain_timeout_seconds = max(
            0.0,
            float(app.config.get("DLE_DRAIN_TIMEOUT_SECONDS", 5.0)),
        )

    @property
    def started_threads(self) -> tuple[threading.Thread, ...]:
        with self._lock:
            return tuple(
                thread for thread in self._started_threads if thread.is_alive()
            )

    @property
    def bound_ports(self) -> tuple[int, ...]:
        with self._lock:
            return tuple(sorted(self._bound_ports))

    def on_phase(self, phase: RuntimePhase, callback: PhaseCallback) -> None:
        if phase not in self._callbacks:
            raise ValueError(f"Unsupported startup phase: {phase}")
        self._callbacks[phase].append(callback)

    def on_shutdown(self, callback: PhaseCallback) -> None:
        self._shutdown_callbacks.append(callback)

    def track_thread(self, thread: threading.Thread) -> None:
        with self._lock:
            self._started_threads.add(thread)

    def track_port(self, port: int) -> None:
        with self._lock:
            self._bound_ports.add(int(port))

    def start(self) -> None:
        with self._lock:
            if self.phase == RuntimePhase.READY:
                return
            if self.phase not in {
                RuntimePhase.CREATED,
                RuntimePhase.STOPPED,
                RuntimePhase.FAILED,
            }:
                raise RuntimeError(
                    f"Runtime cannot start from phase {self.phase.value}"
                )
            self.failure_reason = None
            self.failure_detail = None
            self.shutdown_forced = False
            self._shutdown_result = None
            self._shutdown_errors.clear()
            self._shutdown_deadline = None

        inject_failure = str(self.app.config.get("DLE_FAIL_STARTUP_PHASE", "")).strip()
        try:
            for phase in self.STARTUP_ORDER:
                self._set_phase(phase)
                if inject_failure == phase.value:
                    raise RuntimeError(f"Injected startup failure at {phase.value}")
                for callback in self._callbacks[phase]:
                    callback(self)
            self._reconcile_shutdown()
            self._start_monitor()
            self._set_phase(RuntimePhase.READY)
        except Exception as exc:
            self.failure_reason = f"startup_failed:{self.phase.value}"
            message = str(exc).strip()
            self.failure_detail = (
                message[:120]
                if re.fullmatch(r"[a-z0-9_:,=.-]{1,120}", message)
                else "startup_phase_failed"
            )
            self.shutdown()
            self._set_phase(RuntimePhase.FAILED)
            raise RuntimeError(self.failure_reason) from exc

    def _start_monitor(self) -> None:
        if not self.app.config.get("DLE_PRODUCTION_MODE"):
            return
        services = self.supervisor.monitored_services()
        if not services:
            return
        self.supervisor.enable_freshness(45.0)
        self._monitor_stop.clear()

        def monitor() -> None:
            with self.app.app_context():
                while not self._monitor_stop.wait(5.0):
                    for service in services:
                        if self._monitor_stop.is_set():
                            return
                        self.supervisor.probe(service)
                    with self._lock:
                        if (
                            self.phase == RuntimePhase.FAILED
                            and self.failure_reason == "resume_reconciliation_failed"
                            and self.supervisor.required_ready()
                        ):
                            self.failure_reason = None
                            self._set_phase(RuntimePhase.READY)

        self._monitor = threading.Thread(
            target=monitor, name="dle-store-health", daemon=True
        )
        self.track_thread(self._monitor)
        self._monitor.start()

    @property
    def _pending_shutdown(self) -> Path:
        return self.runtime_root / "shutdown-pending.json"

    def _reconcile_shutdown(self) -> None:
        # Leave the receipt in place on any failed boot. Only an installation
        # owner that completed migrations, worker recovery and probes may archive it.
        if not self.ownership.lock or not self.ownership.lock.acquired:
            return
        if self._pending_shutdown.exists():
            if self.supervisor.required_blockers():
                raise RuntimeError("shutdown_reconciliation_incomplete")
            logger.warning(
                "Prior shutdown incomplete. Startup checks passed. Review the local shutdown receipt."
            )
            self._pending_shutdown.replace(
                self.runtime_root / "shutdown-interrupted.json"
            )

    def _write_shutdown_receipt(self) -> None:
        receipt = self._pending_shutdown
        temporary = receipt.with_suffix(".tmp")
        with temporary.open("w", encoding="utf-8") as stream:
            json.dump(
                {
                    "instance_id": self.instance_id,
                    "failures": self._shutdown_errors,
                    "forced": self.shutdown_forced,
                },
                stream,
            )
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(receipt)

    def remaining_shutdown_time(self, maximum: float) -> float:
        if self._shutdown_deadline is None:
            return maximum
        return max(0.0, min(maximum, self._shutdown_deadline - time.monotonic()))

    def record_shutdown_failure(self, reason: str) -> None:
        self._shutdown_errors.append(reason)
        logger.error("Shutdown cleanup failed: %s", reason)

    def shutdown(self) -> ShutdownResult:
        with self._shutdown_lock:
            if self._shutdown_result is not None:
                return self._shutdown_result
            try:
                self._shutdown_result = self._shutdown_once()
            finally:
                self.ownership.release()
            return self._shutdown_result

    def _shutdown_once(self) -> ShutdownResult:
        stop_timeout = float(
            self.app.config.get("DLE_SERVICE_STOP_TIMEOUT_SECONDS", 15.0)
        )
        self._shutdown_deadline = (
            time.monotonic() + self.drain_timeout_seconds + 10 + 5 * stop_timeout
        )
        owns_runtime = bool(self.ownership.lock and self.ownership.lock.acquired)
        # Never overwrite an earlier receipt while unwinding a failed restart.
        write_receipt = owns_runtime and not self._pending_shutdown.exists()
        if write_receipt:
            try:
                self._write_shutdown_receipt()
            except OSError:
                self.record_shutdown_failure("shutdown_receipt_write_failed")
        self._set_phase(RuntimePhase.DRAINING)
        self._monitor_stop.set()
        # A lifecycle request is itself counted as in flight and must be allowed
        # to return the acknowledgement that Electron is waiting for.
        drain_floor = 1 if has_request_context() else 0
        self.shutdown_forced = not self.metrics.wait_for_inflight_at_most(
            drain_floor,
            self.remaining_shutdown_time(self.drain_timeout_seconds),
        )
        if self._monitor is not None:
            self._monitor.join(self.remaining_shutdown_time(5.0))
            if self._monitor.is_alive():
                self.record_shutdown_failure("health_monitor_stop_timeout")
        for callback in reversed(self._shutdown_callbacks):
            try:
                callback(self)
            except Exception:
                self.record_shutdown_failure("callback_failed")
        try:
            for name, result in self.supervisor.stop_all().items():
                if not result.success:
                    self.record_shutdown_failure(f"service_stop_failed:{name}")
        except Exception:
            self.record_shutdown_failure("service_shutdown_failed")
        if self.remaining_shutdown_time(1.0) == 0:
            self.record_shutdown_failure("shutdown_deadline_exceeded")
        if write_receipt:
            try:
                if self._shutdown_errors or self.shutdown_forced:
                    self._write_shutdown_receipt()
                else:
                    self._pending_shutdown.unlink()
            except OSError:
                self.record_shutdown_failure("shutdown_receipt_update_failed")
        if self._shutdown_errors:
            self.failure_reason = self.failure_reason or self._shutdown_errors[0]
            self._set_phase(RuntimePhase.FAILED)
        else:
            self._set_phase(RuntimePhase.STOPPED)
        return ShutdownResult(tuple(self._shutdown_errors), self.shutdown_forced)

    @contextmanager
    def exclusive_operation(self, name: str):
        """Drain new mutations while one lifecycle-sensitive operation runs."""
        if not self._operation_lock.acquire(blocking=False):
            raise RuntimeError(
                f"lifecycle_operation_busy:{self.active_operation or 'unknown'}"
            )
        with self._lock:
            if self._shutdown_deadline is not None:
                self._operation_lock.release()
                raise RuntimeError("lifecycle_shutdown_in_progress")
            previous_phase = self.phase
            self.active_operation = name
            self._set_phase(RuntimePhase.DRAINING)
        try:
            deadline = time.monotonic() + self.drain_timeout_seconds
            if not self.metrics.wait_for_inflight_at_most(
                1 if has_request_context() else 0, self.drain_timeout_seconds
            ):
                raise RuntimeError("lifecycle_writer_drain_timeout")
            with ExitStack() as pauses:
                for key in (
                    "dle_gateway_job_runner",
                    "dle_ingestion_job_runner",
                    "dle_simulation_job_runner",
                    "dle_ka_product_runner",
                ):
                    runner = self.app.extensions.get(key)
                    if runner is not None:
                        pauses.enter_context(
                            runner.pause_for_backup(
                                timeout_seconds=max(0, deadline - time.monotonic())
                            )
                        )
                for thread in self.started_threads:
                    if thread.name == "db-c-index-knowledge-nodes":
                        thread.join(max(0, deadline - time.monotonic()))
                        if thread.is_alive():
                            raise RuntimeError("lifecycle_index_drain_timeout")
                yield
        finally:
            with self._lock:
                self.active_operation = None
                if (
                    self.phase == RuntimePhase.DRAINING
                    and self._shutdown_deadline is None
                ):
                    self._set_phase(previous_phase)
            self._operation_lock.release()

    def handle_system_event(self, event: str) -> None:
        """Apply the supported Windows power/session/time lifecycle contract."""
        normalized = str(event).strip().lower()
        supported = {
            "suspend",
            "hibernate",
            "resume",
            "logoff",
            "shutdown",
            "time_changed",
            "forced_termination",
        }
        if normalized not in supported:
            raise ValueError(f"unsupported_system_event:{normalized}")
        self.system_events.append(normalized)
        if normalized in {"suspend", "hibernate"}:
            if self.phase == RuntimePhase.READY:
                self._set_phase(RuntimePhase.DRAINING)
            return
        if normalized == "resume":
            if self._shutdown_deadline is not None or self.active_operation:
                raise RuntimeError("lifecycle_operation_busy")
            for service in self.supervisor.names():
                self.supervisor.probe(service)
            if self.supervisor.required_ready():
                self._set_phase(RuntimePhase.READY)
            else:
                self.failure_reason = "resume_reconciliation_failed"
                self._set_phase(RuntimePhase.FAILED)
            return
        if normalized == "time_changed":
            return
        result = self.shutdown()
        if result.failures:
            raise RuntimeError("shutdown_incomplete")

    def admits_request(self, method: str, path: str) -> bool:
        if path in {"/live", "/ready", "/health", "/api/v1/system/lifecycle/event"}:
            return True
        if method.upper() in {"GET", "HEAD", "OPTIONS", "TRACE"}:
            return True
        return (
            self.phase == RuntimePhase.READY
            and self.active_operation is None
            and self.supervisor.required_ready()
        )

    def readiness(self) -> tuple[dict, int]:
        service_snapshot = self.supervisor.snapshot()
        blockers = [
            name
            for name, status in service_snapshot.items()
            if status["required"] and status["state"] != "ready"
        ]
        blocker_details = {
            name: service_snapshot[name].get("safe_reason")
            or service_snapshot[name]["state"]
            for name in blockers
        }
        if self.phase != RuntimePhase.READY:
            blockers = [f"runtime:{self.phase.value}", *blockers]
            blocker_details[f"runtime:{self.phase.value}"] = (
                self.failure_detail or self.failure_reason or self.phase.value
            )
        ready = not blockers
        return {
            "status": "ready" if ready else "not_ready",
            "phase": self.phase.value,
            "blockers": blockers,
            "blocker_details": blocker_details,
            "instance_id": self.instance_id,
        }, 200 if ready else 503

    def capabilities(self) -> dict:
        return {
            "instance_id": self.instance_id,
            "installation_id": (
                self.ownership.identity.installation_id
                if self.ownership.identity is not None
                else None
            ),
            "phase": self.phase.value,
            "services": self.supervisor.snapshot(),
            "active_operation": self.active_operation,
            "failure_detail": self.failure_detail,
            "system_events": list(self.system_events[-10:]),
            "shutdown_forced": self.shutdown_forced,
            "ready": self.phase == RuntimePhase.READY
            and self.supervisor.required_ready(),
        }

    def _set_phase(self, phase: RuntimePhase) -> None:
        with self._lock:
            self.phase = phase
            self.phase_history.append(phase.value)


def get_application_runtime(app: Flask | None = None) -> ApplicationRuntime:
    target = app or current_app
    runtime = target.extensions.get("dle_runtime")
    if not isinstance(runtime, ApplicationRuntime):
        raise RuntimeError("DataLogicEngine application runtime is not initialized")
    return runtime


def default_runtime_root(app: Flask) -> Path:
    configured = app.config.get("DLE_RUNTIME_ROOT") or os.environ.get(
        "DLE_RUNTIME_ROOT"
    )
    return Path(configured or app.instance_path).resolve()
