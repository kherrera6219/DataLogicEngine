"""PR90 QUA-03. Exercise all four runners with real executor threads."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend.ingestion.jobs import IngestionJobRunner
from backend.knowledge_algorithms.product_workflow import KAProductRunRunner
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.simulation.jobs import SimulationJobRunner
from extensions import db
from models import GatewayAsyncRun, IngestionJob, KAProductRun, SimulationSession
from tests.conftest import create_test_user


pytestmark = pytest.mark.parametrize(
    "runner_type",
    [GatewayJobRunner, IngestionJobRunner, SimulationJobRunner, KAProductRunRunner],
)


def test_concurrent_duplicate_admission_dispatches_once(app, runner_type, monkeypatch):
    runner = runner_type(app, max_workers=1)
    job_id = str(uuid4())
    entered, release = Event(), Event()
    calls = []

    def hold(identifier):
        calls.append(identifier)
        entered.set()
        release.wait(20)

    simultaneous = Barrier(4, timeout=10)

    def submit(identifier):
        simultaneous.wait()
        runner.submit(identifier)

    monkeypatch.setattr(runner, "_run", hold)
    try:
        with ThreadPoolExecutor(max_workers=4) as callers:
            list(callers.map(submit, [job_id, job_id.upper()] * 2))
        assert entered.wait(10)
        with pytest.raises(RuntimeError, match="backup_worker_jobs_active"):
            with runner.pause_for_backup(1):
                pytest.fail("The first worker is still running")
        release.set()
        # One worker makes this a barrier after all dispatches and callbacks.
        runner._executor.submit(lambda: None).result(timeout=10)
        assert calls == [job_id]
        with runner.pause_for_backup(1):
            with pytest.raises(RuntimeError, match="worker_paused_for_backup"):
                runner.submit(job_id)
        runner.submit(job_id)
        runner._executor.submit(lambda: None).result(timeout=10)
        assert calls == [job_id, job_id]
    finally:
        release.set()
        runner.stop()


def _pending_job(runner_type, tmp_path):
    owner = create_test_user(password=None)
    if runner_type is SimulationJobRunner:
        return SimulationSession(
            session_id=str(uuid4()), user_id=owner, status="queued"
        )
    if runner_type is IngestionJobRunner:
        return IngestionJob(
            user_id=owner,
            source_path=str(tmp_path / "unread.txt"),
            source_digest="a" * 64,
            chunk_size=128,
            max_file_bytes=1024,
            max_total_bytes=1024,
            max_files=1,
        )
    # Cancelled requests must never advance to payload decoding.
    request = dict(
        request_id=str(uuid4()),
        idempotency_key=str(uuid4()),
        request_sha256="b" * 64,
        request_encryption="fixture",
        request_ciphertext="must-stay-unread",
        user_id=owner,
        status="queued",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )
    if runner_type is GatewayJobRunner:
        return GatewayAsyncRun(virtual_model="dle-standard", **request)
    return KAProductRun(
        canonical_id="KA-001",
        manifest_version="fixture",
        principal_key="fixture",
        plan_payload={},
        **request,
    )


def test_stop_during_dispatch_preserves_restart_policy(
    app, runner_type, monkeypatch, tmp_path
):
    row = _pending_job(runner_type, tmp_path)
    db.session.add(row)
    db.session.commit()
    key = row.session_id if isinstance(row, SimulationSession) else str(row.id)
    db.session.remove()
    runner = runner_type(app, max_workers=1)
    entered, draining, release = Event(), Event(), Event()
    run, shutdown = runner._run, runner._executor.shutdown

    def hold_first(identifier):
        if identifier == key:
            return run(identifier)
        entered.set()
        release.wait(20)

    def drain(*args, **kwargs):
        draining.set()
        return shutdown(*args, **kwargs)

    monkeypatch.setattr(runner, "_run", hold_first)
    monkeypatch.setattr(runner._executor, "shutdown", drain)
    with ThreadPoolExecutor(max_workers=1) as control:
        try:
            runner.submit(str(uuid4()))
            assert entered.wait(10)
            runner.submit(key)
            stopped = control.submit(runner.stop)
            assert draining.wait(10)
            assert not stopped.done()
            with pytest.raises(RuntimeError, match="stopping"):
                runner.submit(str(uuid4()))
            release.set()
            stopped.result(timeout=10)
        finally:
            release.set()
            shutdown(wait=True, cancel_futures=True)

    stored = type(row).query.one()
    if isinstance(row, IngestionJob):
        assert stored.status == stored.current_checkpoint == "paused"
        assert stored.completed_at is None
    elif isinstance(row, SimulationSession):
        assert stored.status == "queued"
    else:
        assert stored.status == "queued" and stored.cancellation_requested
        assert stored.started_at is None
    db.session.remove()

    restarted = runner_type(app, max_workers=1)
    dispatch = Mock(wraps=restarted._run)
    monkeypatch.setattr(restarted, "_run", dispatch)
    if isinstance(row, SimulationSession):
        simulation = Mock()
        monkeypatch.setattr(restarted, "_execute", simulation)
    try:
        restarted.start()
        restarted._executor.submit(lambda: None).result(timeout=10)
        if isinstance(row, IngestionJob):
            dispatch.assert_not_called()
        else:
            dispatch.assert_called_once_with(key)
            if isinstance(row, SimulationSession):
                simulation.assert_called_once_with(key)
            else:
                stored = type(row).query.one()
                assert stored.status == "cancelled" and stored.completed_at is not None
                assert stored.started_at is None and stored.error_code is None
    finally:
        db.session.remove()
        restarted.stop()
