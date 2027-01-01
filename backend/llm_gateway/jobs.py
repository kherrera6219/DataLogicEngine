"""Bounded durable execution for Phase 8 gateway jobs."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import hashlib
import logging
import os
from threading import Event, Thread
from typing import Any
import uuid

from backend.middleware.correlation_id import normalize_correlation_id
from backend.observability.context import bound_observation_context

from backend.worker_registry import DurableWorkerRegistry
from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.llm_gateway.payload_cipher import decrypt_payload, encrypt_payload
from backend.llm_gateway.job_coordination import (
    GatewayJobCoordinatorUnavailable,
    LeaseRenewalHeartbeat,
    RedisGatewayJobCoordinator,
)


logger = logging.getLogger(__name__)

_default_job_executor: Callable[..., Any] | None = None


def register_gateway_job_executor(executor: Callable[..., Any]) -> None:
    """Register the async gateway job executor without a circular import."""
    global _default_job_executor
    _default_job_executor = executor


class GatewayJobRunner(DurableWorkerRegistry):
    """Own a bounded worker pool and reconcile durable jobs on application start."""

    def __init__(
        self,
        app,
        *,
        max_workers: int = 4,
        job_executor: Callable[..., Any] | None = None,
    ) -> None:
        super().__init__()
        self.app = app
        self._job_executor = job_executor
        self._executor = ThreadPoolExecutor(
            max_workers=max(1, min(16, int(max_workers))),
            thread_name_prefix="dle-gateway-job",
        )
        self._stopping = False
        self._stopped = False
        self._reconcile_stop = Event()
        self._reconcile_wake = Event()
        self._reconcile_thread: Thread | None = None
        self._reconcile_limit = max(1, min(16, int(max_workers))) * 2
        self._backlogged = False
        self._scan_ids: set[str] = set()
        self._finished: set[str] = set()
        self._coordination_retention = max(
            3600,
            int(app.config.get("DLE_GATEWAY_JOB_RETENTION_HOURS", 24)) * 3600,
        )
        self._coordination_lease_seconds = max(
            60,
            min(3600, int(app.config.get("DLE_GATEWAY_JOB_LEASE_SECONDS", 300))),
        )
        self._coordinator = None
        if app.config.get("DLE_USE_REDIS") or app.config.get("DLE_PRODUCTION_MODE"):
            redis_url = app.config.get("DLE_REDIS_URL") or os.environ.get(
                "REDIS_URL", "redis://127.0.0.1:6379/0"
            )
            self._coordinator = RedisGatewayJobCoordinator.from_url(redis_url)

    def _record_coordination_state(self, job_id: str, state: str) -> None:
        if state in {"completed", "cancelled", "expired", "failed"}:
            with self._lock:
                if job_id in self._futures:
                    self._finished.add(job_id)
        if self._coordinator is None:
            return
        try:
            self._coordinator.record_state(
                job_id,
                state,
                retention_seconds=self._coordination_retention,
            )
        except GatewayJobCoordinatorUnavailable:
            # The SQL state is durable. The separate lease is still mandatory.
            logger.error("Gateway job coordination status unavailable for %s", job_id)

    def start(self) -> None:
        """Reconcile interrupted work without risking duplicate provider spend."""
        from extensions import db
        from models import GatewayAsyncRun

        with self.app.app_context():
            now = datetime.now(UTC)
            interrupted = GatewayAsyncRun.query.filter_by(status="running").all()
            for job in interrupted:
                job.status = "failed"
                job.error_code = "JOB_INTERRUPTED_RETRY_UNSAFE"
                job.error_message = (
                    "The application stopped while this job was running. "
                    "It was not replayed because provider spend may already have occurred."
                )
                job.completed_at = now
            interrupted_ids = [str(job.id) for job in interrupted]
            db.session.commit()
        for job_id in interrupted_ids:
            self._record_coordination_state(job_id, "failed")
        self._reconcile_queued_once()
        if self._reconcile_thread is None:
            self._reconcile_thread = Thread(
                target=self._reconcile_loop, name="dle-gateway-reconciler", daemon=True
            )
            self._reconcile_thread.start()

    def _forget_resources(self, job_id: str) -> None:
        # The registry has just freed a slot under its lock. Refill after
        # durable progress, but keep the normal poll interval on lease failure.
        if job_id in self._finished:
            self._finished.remove(job_id)
            if self._backlogged:
                self._reconcile_wake.set()

    def _reconcile_loop(self) -> None:
        while not self._reconcile_stop.is_set():
            self._reconcile_wake.wait(5.0)
            self._reconcile_wake.clear()
            if not self._maintenance.acquire(blocking=False):
                continue
            try:
                if not self._reconcile_stop.is_set():
                    self._reconcile_queued_once()
            except Exception:
                logger.error("Gateway queued job reconciliation failed")
            finally:
                self._maintenance.release()

    def _can_dispatch(self) -> bool:
        """Apply the same admission rule as a newly submitted gateway run."""
        return not self._stopping and self.app.extensions["dle_runtime"].admits_request(
            "POST", "/api/v1/gateway/runs"
        )

    def _reconcile_queued_once(self) -> None:
        """Recover committed dispatch intent only. Never replay started jobs."""
        from models import GatewayAsyncRun

        if not self._can_dispatch():
            return
        with self._lock:
            available = self._reconcile_limit - len(self._futures)
        if available <= 0:
            return
        with self.app.app_context():
            queued = (
                GatewayAsyncRun.query.with_entities(GatewayAsyncRun.id)
                .filter_by(status="queued", attempt_count=0, started_at=None)
                .order_by(GatewayAsyncRun.created_at, GatewayAsyncRun.id)
                .limit(self._reconcile_limit)
                .all()
            )
        batch = [str(job_id) for (job_id,) in queued]
        with self._lock:
            # Reserve newly free slots for the oldest waiting rows. A full
            # page can have successors beyond this bounded SQL selection.
            self._scan_ids = set(batch)
            self._backlogged = len(batch) == self._reconcile_limit
        try:
            for job_id in batch:
                if not self._can_dispatch():
                    break
                self.submit(job_id)
        finally:
            with self._lock:
                self._scan_ids.clear()

    def submit(self, job_id: str) -> None:
        normalized = str(uuid.UUID(str(job_id)))
        with self._lock:
            self._check_admission()
            if self._stopping:
                raise RuntimeError("Gateway job runner is stopping")
            existing = self._futures.get(normalized)
            if existing is not None and not existing.done():
                return
            # Cancellation releases SQL admission before an executor thread
            # can drain the old work item. Bound both paths under this lock.
            # Overflow stays in SQL for the oldest-first queued-job scan.
            if len(self._futures) >= self._reconcile_limit or (
                (self._backlogged or self._scan_ids)
                and normalized not in self._scan_ids
            ):
                self._backlogged = True
                return
            future = self._executor.submit(self._run, normalized)
            self._futures[normalized] = future
        # Completed futures invoke their callback inline. Never hold the registry
        # lock during registration or cancellation.
        future.add_done_callback(lambda done: self._forget(normalized, done))

    def _run(self, job_id: str) -> None:
        # A future can wait in the pool across a shutdown or service failure.
        if not self._can_dispatch():
            return
        with bound_observation_context(job_id, job_id=job_id):
            worker_id = str(uuid.uuid4())
            if self._coordinator is not None:
                try:
                    if not self._coordinator.acquire(
                        job_id,
                        worker_id=worker_id,
                        lease_seconds=self._coordination_lease_seconds,
                    ):
                        return
                except GatewayJobCoordinatorUnavailable:
                    # No model work was admitted. The bounded poller retries the
                    # durable queued row once coordination becomes available.
                    logger.error("Gateway job lease unavailable for %s", job_id)
                    return
            heartbeat: LeaseRenewalHeartbeat | None = None
            lease_lost = Event()
            if self._coordinator is not None:

                def _abort_on_lease_loss() -> None:
                    lease_lost.set()
                    CANCELLATION_REGISTRY.cancel(job_id)

                heartbeat = LeaseRenewalHeartbeat(
                    self._coordinator,
                    job_id=job_id,
                    worker_id=worker_id,
                    lease_seconds=self._coordination_lease_seconds,
                    on_lease_lost=_abort_on_lease_loss,
                ).start()
            try:
                self._run_acquired(job_id, lease_lost=lease_lost)
            finally:
                if heartbeat is not None:
                    heartbeat.stop()
                if self._coordinator is not None and not lease_lost.is_set():
                    try:
                        self._coordinator.release(job_id, worker_id=worker_id)
                    except GatewayJobCoordinatorUnavailable:
                        logger.error(
                            "Gateway job coordination lease release failed for %s",
                            job_id,
                        )

    def _fail_job(self, job_id: str, code: str, message: str) -> None:
        """Re-read SQL after rollback, including ambiguous commit acknowledgements."""
        from extensions import db
        from models import GatewayAsyncRun

        db.session.rollback()
        job = db.session.get(GatewayAsyncRun, uuid.UUID(job_id), with_for_update=True)
        if job is None or job.status not in {"queued", "running"}:
            return
        job.status = "failed"
        job.error_code = code
        job.error_message = message
        job.completed_at = datetime.now(UTC)
        db.session.commit()
        logger.error("Gateway job %s failed with %s", job_id, code)
        self._record_coordination_state(job_id, "failed")

    def _run_acquired(self, job_id: str, *, lease_lost: Event | None = None) -> None:
        from extensions import db
        from models import GatewayAsyncRun

        with self.app.app_context():
            job = db.session.get(
                GatewayAsyncRun, uuid.UUID(job_id), with_for_update=True
            )
            if job is None or job.status != "queued":
                return
            correlation = normalize_correlation_id(job.request_id)
            if correlation in {None, "startup", "unknown"}:
                correlation = job_id
            with bound_observation_context(
                correlation or job_id, job_id=job_id, run_id=job.run_id
            ):
                self._execute_claimed(job_id, job, lease_lost=lease_lost)

    def _execute_claimed(
        self, job_id: str, job, *, lease_lost: Event | None = None
    ) -> None:
        from extensions import db
        from models import GatewayAsyncRun

        if job.attempt_count or job.started_at is not None:
            self._fail_job(
                job_id,
                "JOB_INTERRUPTED_RETRY_UNSAFE",
                "Previously started job cannot safely be replayed.",
            )
            return
        now = datetime.now(UTC)
        try:
            redis_cancelled = (
                self._coordinator.is_cancel_requested(job_id)
                if self._coordinator is not None
                else False
            )
        except GatewayJobCoordinatorUnavailable:
            db.session.rollback()
            logger.error("Gateway job cancellation state unavailable for %s", job_id)
            return
        if job.cancellation_requested or redis_cancelled:
            job.status = "cancelled"
            job.completed_at = now
            db.session.commit()
            self._record_coordination_state(job_id, "cancelled")
            return
        expiry_now = now.replace(tzinfo=None) if job.expires_at.tzinfo is None else now
        if job.expires_at <= expiry_now:
            job.status = "expired"
            job.error_code = "JOB_EXPIRED"
            job.error_message = "The gateway job expired before execution."
            job.completed_at = now
            db.session.commit()
            self._record_coordination_state(job_id, "expired")
            return
        try:
            payload = decrypt_payload(job.request_encryption, job.request_ciphertext)
        except Exception:
            self._fail_job(
                job_id,
                "GATEWAY_JOB_REQUEST_UNREADABLE",
                "Gateway job request could not be decoded safely.",
            )
            return
        # Lease acquisition and payload recovery can outlive readiness. Leave
        # untouched work eligible for the next healthy reconciliation pass.
        if not self._can_dispatch():
            db.session.rollback()
            return
        job.status = "running"
        job.started_at = now
        job.attempt_count = 1
        user_id = job.user_id
        api_key_id = str(job.api_key_id) if job.api_key_id else None
        request_id = job.request_id
        try:
            db.session.commit()
        except Exception:
            self._fail_job(
                job_id,
                "GATEWAY_JOB_CLAIM_FAILED",
                "Gateway job start could not be persisted.",
            )
            return
        self._record_coordination_state(job_id, "running")
        if not self._can_dispatch():
            # Never reset a durable attempt to queued, even when admission
            # closed while the coordination acknowledgement was in flight.
            self._fail_job(
                job_id,
                "JOB_INTERRUPTED_RETRY_UNSAFE",
                "Gateway execution was interrupted after the job was claimed.",
            )
            return
        try:
            executor = self._job_executor or _default_job_executor
            if executor is None:
                raise RuntimeError("gateway_job_executor_not_registered")

            result_payload, response_status = asyncio.run(
                executor(payload, user_id=user_id, api_key_id=api_key_id)
            )
        except Exception:
            db.session.rollback()
            logger.error("Durable gateway job execution failed for %s", job_id)
            result_payload = {
                "error": "Gateway job execution failed",
                "code": "GATEWAY_JOB_INTERNAL_ERROR",
                "request_id": request_id,
            }
            response_status = 500

        with bound_observation_context(
            normalize_correlation_id(request_id) or job_id,
            job_id=job_id,
            run_id=normalize_correlation_id(result_payload.get("run_id")),
        ):
            try:
                job = db.session.get(
                    GatewayAsyncRun,
                    uuid.UUID(job_id),
                    populate_existing=True,
                    with_for_update=True,
                )
                if job is None or job.status != "running":
                    return
                if lease_lost is not None and lease_lost.is_set():
                    db.session.rollback()
                    logger.error(
                        "Gateway job %s aborted commit after losing Redis lease",
                        job_id,
                    )
                    return
                encryption, ciphertext = encrypt_payload(result_payload)
                encoded_result = ciphertext.encode("utf-8")
                result_hash = hashlib.sha256(encoded_result).hexdigest()
                threshold = max(
                    65_536,
                    min(
                        16_777_216,
                        int(
                            self.app.config.get(
                                "DLE_GATEWAY_OBJECT_RESULT_THRESHOLD", 262_144
                            )
                        ),
                    ),
                )
                job.response_encryption = encryption
                job.response_sha256 = result_hash
                job.response_size_bytes = len(encoded_result)
                if len(encoded_result) >= threshold:
                    from backend.storage.artifact_materialization import (
                        persist_object_artifact,
                    )

                    object_key = f"jobs/{job.id}/result.enc"
                    reference = persist_object_artifact(
                        commit=False,
                        entity_type="gateway_async_run_result",
                        entity_id=str(job.id),
                        bucket="gateway-results",
                        key=object_key,
                        body=encoded_result,
                        schema_version="gateway-job-result.v1",
                        content_type="application/octet-stream",
                        metadata={
                            "encryption": encryption,
                            "request_id": job.request_id,
                        },
                    )
                    job.response_storage = "minio_ciphertext"
                    job.response_ciphertext = None
                    job.response_object_bucket = reference["bucket"]
                    job.response_object_key = reference["key"]
                else:
                    job.response_storage = "postgresql_ciphertext"
                    job.response_ciphertext = ciphertext
                    job.response_object_bucket = None
                    job.response_object_key = None
                job.response_status = int(response_status)
                job.run_id = str(result_payload.get("run_id") or "") or None
                job.error_code = str(result_payload.get("code") or "")[:100] or None
                job.error_message = str(result_payload.get("error") or "")[:500] or None
                job.completed_at = datetime.now(UTC)
                cancelled = (
                    job.cancellation_requested or job.error_code == "REQUEST_CANCELLED"
                )
                job.status = (
                    "cancelled"
                    if cancelled
                    else (
                        "completed" if 200 <= int(response_status) < 300 else "failed"
                    )
                )
                db.session.commit()
            except Exception:
                self._fail_job(
                    job_id,
                    "GATEWAY_JOB_RESULT_PERSISTENCE_FAILED",
                    "Gateway job result could not be persisted safely.",
                )
                return
            self._record_coordination_state(job_id, job.status)

    def cancel(self, job) -> bool:
        job.cancellation_requested = True
        if self._coordinator is not None:
            self._coordinator.request_cancel(
                str(job.id),
                retention_seconds=self._coordination_retention,
            )
            self._record_coordination_state(str(job.id), "cancellation_requested")
        signalled = CANCELLATION_REGISTRY.cancel(job.request_id)
        if job.run_id:
            signalled = CANCELLATION_REGISTRY.cancel(job.run_id) or signalled
        return signalled

    def stop(self) -> None:
        """Cancel admitted work and wait for cooperative governed cancellation."""
        from extensions import db
        from models import GatewayAsyncRun

        with self._lock:
            self._stopping = True
            futures = list(self._futures.values())
        self._reconcile_stop.set()
        self._reconcile_wake.set()
        if self._reconcile_thread is not None:
            self._reconcile_thread.join(timeout=5)
        with self.app.app_context():
            running = GatewayAsyncRun.query.filter(
                GatewayAsyncRun.status.in_(("queued", "running"))
            ).all()
            for job in running:
                job.cancellation_requested = True
                if self._coordinator is not None:
                    self._coordinator.request_cancel(
                        str(job.id),
                        retention_seconds=self._coordination_retention,
                    )
                CANCELLATION_REGISTRY.cancel(job.request_id)
            db.session.commit()
        for future in futures:
            future.cancel()
        self._executor.shutdown(wait=True, cancel_futures=True)
        self._stopped = True


def get_gateway_job_runner(app) -> GatewayJobRunner:
    from backend.runtime.models import RuntimePhase

    runner = app.extensions.get("dle_gateway_job_runner")
    # A runtime can restart on the same Flask instance. Replace a fully
    # stopped pool only during startup or lazy initialization after readiness.
    if runner is None or (
        runner._stopped
        and app.extensions["dle_runtime"].phase
        in {RuntimePhase.ROUTES_AND_WORKERS, RuntimePhase.READY}
    ):
        runner = GatewayJobRunner(
            app,
            max_workers=int(app.config.get("DLE_GATEWAY_JOB_WORKERS", 4)),
        )
        app.extensions["dle_gateway_job_runner"] = runner
        runner.start()
    return runner
