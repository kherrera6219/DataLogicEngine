"""Exercise durable SQL state, dispatch recovery and sanitized worker context."""

from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import AsyncMock, Mock
import uuid

import pytest

from backend.llm_gateway import api, jobs
from backend.llm_gateway.job_coordination import GatewayJobCoordinatorUnavailable
from backend.llm_gateway.payload_cipher import encrypt_payload
from backend.observability.context import (
    bound_observation_context,
    current_correlation_id,
    current_job_id,
    current_run_id,
)
from backend.security.egress_audit_context import resolve_model_egress_audit
from backend.runtime import APP_SERVICE_KEYS, ApplicationRuntime, RuntimePhase
from extensions import db
from models import (
    GatewayAsyncRun,
    CrossStoreOutboxEvent,
    CrossStoreMaterializationState,
)
from tests.conftest import create_test_user


def _queue(request_id="gateway-fixture", *, corrupt=False):
    encryption, ciphertext = encrypt_payload({"request_id": request_id})
    job = GatewayAsyncRun(
        request_id=request_id,
        idempotency_key=request_id,
        request_sha256="a" * 64,
        user_id=create_test_user(),
        status="queued",
        virtual_model="dle-standard",
        request_encryption=encryption,
        request_ciphertext="private-broken-marker" if corrupt else ciphertext,
        expires_at=datetime.now(UTC) + timedelta(hours=2),
    )
    db.session.add(job)
    db.session.commit()
    uid = job.id
    db.session.remove()
    return uid


@pytest.fixture
def runner(app, monkeypatch):
    monkeypatch.setitem(app.config, "DLE_GATEWAY_OBJECT_RESULT_THRESHOLD", 65536)
    worker = jobs.GatewayJobRunner(app, max_workers=2)
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "podman")
    try:
        yield worker
    finally:
        worker.stop()


def test_worker_overflow_stays_durable_until_reconciliation(runner, monkeypatch):
    ids = [_queue(f"overflow-{n}") for n in range(6)]
    provider = AsyncMock(return_value=({"response": "ok"}, 200))
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    pending = []

    def hold(call, identifier):
        future = Future()
        pending.append((call, identifier, future))
        return future

    def drain():
        while pending:
            call, identifier, future = pending.pop(0)
            future.set_result(call(identifier))

    monkeypatch.setattr(runner._executor, "submit", hold)
    for uid in ids:
        runner.submit(str(uid))
    runner._reconcile_queued_once()
    assert len(pending) == 4  # Two workers with one batch waiting.
    drain()
    assert provider.await_count == 4
    assert runner._reconcile_wake.is_set(), (
        "The backlog must not wait for a polling tick"
    )
    for uid in ids[4:]:
        record = db.session.get(GatewayAsyncRun, uid)
        assert record.status == "queued" and record.attempt_count == 0
    db.session.remove()
    runner._reconcile_queued_once()
    assert {identifier for _, identifier, _ in pending} == {str(uid) for uid in ids[4:]}
    drain()
    runner._reconcile_queued_once()
    assert not pending
    assert provider.await_count == 6
    assert (
        GatewayAsyncRun.query.filter_by(status="completed", attempt_count=1).count()
        == 6
    )


def test_new_submission_cannot_take_a_slot_from_older_overflow(runner, monkeypatch):
    ids = [_queue(f"backlog-{n}") for n in range(5)]
    pending = {}

    def hold(call, identifier):
        pending[identifier] = Future()
        return pending[identifier]

    monkeypatch.setattr(runner._executor, "submit", hold)
    for uid in ids:
        runner.submit(str(uid))
    assert len(pending) == 4
    # Simulate finishing the first item between reconciliation ticks.
    first = db.session.get(GatewayAsyncRun, ids[0])
    first.status = "completed"
    db.session.commit()
    db.session.remove()
    pending.pop(str(ids[0])).set_result(None)
    latest = str(_queue("new-arrival"))
    runner.submit(latest)
    assert latest not in pending
    runner._reconcile_queued_once()
    assert str(ids[4]) in pending
    assert latest not in pending


def test_full_batch_without_coordination_does_not_spin(runner, monkeypatch):
    for index in range(5):
        _queue(f"lease-unavailable-{index}")
    coordinator = Mock()
    coordinator.acquire.side_effect = GatewayJobCoordinatorUnavailable()
    runner._coordinator = coordinator
    provider = AsyncMock()
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)

    def immediate(call, identifier):
        future = Future()
        future.set_result(call(identifier))
        return future

    monkeypatch.setattr(runner._executor, "submit", immediate)
    runner._reconcile_queued_once()
    assert coordinator.acquire.call_count == 4
    assert not runner._reconcile_wake.is_set()
    provider.assert_not_awaited()
    assert (
        GatewayAsyncRun.query.filter_by(status="queued", attempt_count=0).count() == 5
    )


def test_bad_payload_stays_terminal_across_restart(runner, monkeypatch, caplog):
    uid = _queue(corrupt=True)
    provider = AsyncMock()
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    runner._run(str(uid))
    runner.start()
    record = db.session.get(GatewayAsyncRun, uid)
    assert record.status == "failed"
    assert record.error_code == "GATEWAY_JOB_REQUEST_UNREADABLE"
    assert "private-broken-marker" not in caplog.text + record.error_message
    assert str(uid) in caplog.text
    provider.assert_not_awaited()


@pytest.mark.parametrize("interruption", ["none", "before", "after"])
def test_object_outbox_and_result_share_commit(runner, monkeypatch, interruption):
    uid = _queue()
    provider = AsyncMock(
        return_value=({"response": "x" * 100_000, "run_id": str(uuid.uuid4())}, 200)
    )
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    commit = db.session.commit
    commits = []

    def commit_or_interrupt():
        commits.append(len(commits) + 1)
        if len(commits) == 2 and interruption == "before":
            raise RuntimeError("lost before commit")
        commit()
        if len(commits) == 2 and interruption == "after":
            raise RuntimeError("lost commit acknowledgment")

    monkeypatch.setattr(db.session, "commit", commit_or_interrupt)
    runner._run(str(uid))
    runner._run(str(uid))
    provider.assert_awaited_once()
    job = db.session.get(GatewayAsyncRun, uid)
    if interruption == "before":
        assert job.status == "failed"
        assert job.error_code == "GATEWAY_JOB_RESULT_PERSISTENCE_FAILED"
        assert job.response_object_key is None and job.response_sha256 is None
        assert CrossStoreOutboxEvent.query.count() == 0
        assert CrossStoreMaterializationState.query.count() == 0
    else:
        assert len(commits) == 2
        event = CrossStoreOutboxEvent.query.one()
        assert job.status == "completed" and event.status == "pending"
        assert event.payload["key"] == job.response_object_key
        assert event.payload["body_sha256"] == job.response_sha256
        assert CrossStoreMaterializationState.query.one().state == "pending"


def test_recover_only_never_started_dispatch_after_coordination_outage(
    runner, monkeypatch
):
    uid = _queue()
    unsafe = _queue("spent-job")
    row = db.session.get(GatewayAsyncRun, unsafe)
    row.status = "running"
    row.attempt_count = 1
    db.session.commit()
    db.session.remove()
    provider = AsyncMock(return_value=({"response": "ok"}, 200))
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    redis = Mock()
    redis.is_cancel_requested.return_value = False
    redis.acquire.side_effect = [GatewayJobCoordinatorUnavailable(), True]
    runner._coordinator = redis
    runner._run(str(uid))
    provider.assert_not_awaited()
    monkeypatch.setattr(runner, "submit", runner._run)
    runner._reconcile_queued_once()
    runner._reconcile_queued_once()
    provider.assert_awaited_once()
    assert db.session.get(GatewayAsyncRun, uid).status == "completed"
    assert db.session.get(GatewayAsyncRun, unsafe).status == "running"


def test_interleaved_worker_context_and_egress_recovery(runner, monkeypatch):
    app = runner.app
    audit = Mock(immutable_replica_enabled=True)
    monkeypatch.setitem(app.config, "DLE_EXPERIMENTAL_EGRESS_AUDIT", True)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    values = {name: str(_queue(name)) for name in ("request-one", "request-two")}
    meet = Barrier(2, timeout=5)
    seen = []

    async def interleaved(payload, **kwargs):
        meet.wait()
        seen.append(
            (
                payload["request_id"],
                current_correlation_id(),
                current_job_id(),
                resolve_model_egress_audit()[1],
            )
        )
        return {"response": "ok", "run_id": str(uuid.uuid4())}, 200

    monkeypatch.setattr(api, "execute_gateway_job_payload", interleaved)

    def probe(job_id):
        with bound_observation_context("outer", run_id="prior"):
            runner._run(job_id)
            assert current_correlation_id() == "outer"
            assert current_run_id() == "prior" and current_job_id() is None

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(probe, values.values()))
    assert sorted(seen) == sorted(
        (name, name, job, name) for name, job in values.items()
    )
    assert GatewayAsyncRun.query.filter_by(status="completed").count() == 2
    uid = _queue("recovered-request")
    observed = []

    async def provider(*args, **kwargs):
        observed.append(
            (
                current_correlation_id(),
                current_job_id(),
                resolve_model_egress_audit()[1],
            )
        )
        return {"response": "ok"}, 200

    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    monkeypatch.setattr(runner, "submit", runner._run)
    with bound_observation_context("outer", run_id="prior"):
        runner._reconcile_queued_once()
        assert current_correlation_id() == "outer"
        assert current_job_id() is None and current_run_id() == "prior"
    assert observed == [("recovered-request", str(uid), "recovered-request")]


@pytest.fixture
def dispatch_runtime(app, monkeypatch, tmp_path):
    runtime = ApplicationRuntime(app, runtime_root=tmp_path)
    monkeypatch.setitem(app.extensions, "dle_runtime", runtime)
    provider = AsyncMock(return_value=({"response": "ok"}, 200))
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    try:
        yield runtime, provider
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("service", APP_SERVICE_KEYS)
def test_dispatch_waits_for_required_service_recovery(
    runner, dispatch_runtime, service, monkeypatch
):
    runtime, provider = dispatch_runtime
    supervisor = runtime.supervisor
    healthy = False
    supervisor.register(service, required=True, probe=lambda: (healthy, "fixture"))
    supervisor.enable_freshness(45)
    runtime.start()
    supervisor.probe(service)
    uid = _queue()
    submit = Mock(side_effect=runner._run)
    monkeypatch.setattr(runner, "submit", submit)
    healthy = True
    for _ in range(2):
        assert not runtime.admits_request("POST", "/api/v1/gateway/runs")
        runner._reconcile_queued_once()
        runner._run(str(uid))  # A previously submitted future can start late.
        provider.assert_not_awaited()
        submit.assert_not_called()
        job = db.session.get(GatewayAsyncRun, uid)
        assert job.status == "queued" and job.attempt_count == 0
        assert job.started_at is None
        db.session.remove()
        supervisor.probe(service)
    assert runtime.admits_request("POST", "/api/v1/gateway/runs")
    runner._reconcile_queued_once()
    runner._reconcile_queued_once()
    provider.assert_awaited_once()
    assert db.session.get(GatewayAsyncRun, uid).status == "completed"


@pytest.mark.parametrize("after_claim", [False, True])
def test_suspension_during_coordination_never_dispatches_or_replays_a_claim(
    runner, dispatch_runtime, monkeypatch, after_claim
):
    runtime, provider = dispatch_runtime
    runtime.start()
    uid = _queue()
    coordinator = Mock()
    coordinator.acquire.return_value = True
    coordinator.is_cancel_requested.return_value = False
    runner._coordinator = coordinator
    monkeypatch.setattr(runner, "submit", runner._run)

    def suspend(*args, **kwargs):
        runtime.handle_system_event("suspend")

    if after_claim:
        coordinator.record_state.side_effect = suspend
    else:
        coordinator.is_cancel_requested.side_effect = suspend
    runner._run(str(uid))
    provider.assert_not_awaited()
    coordinator.release.assert_called_once()
    job = db.session.get(GatewayAsyncRun, uid)
    if after_claim:
        assert job.status == "failed" and job.attempt_count == 1
        assert job.error_code == "JOB_INTERRUPTED_RETRY_UNSAFE"
    else:
        assert job.status == "queued" and job.attempt_count == 0
        assert job.started_at is None
    db.session.remove()
    coordinator.is_cancel_requested.side_effect = None
    coordinator.record_state.side_effect = None
    runtime.handle_system_event("resume")
    runner._reconcile_queued_once()
    runner._reconcile_queued_once()
    assert provider.await_count == (0 if after_claim else 1)


def test_startup_defers_dispatch_until_ready(runner, dispatch_runtime, monkeypatch):
    runtime, provider = dispatch_runtime
    uid = _queue()
    monkeypatch.setattr(runner, "submit", runner._run)
    runtime.on_phase(RuntimePhase.ROUTES_AND_WORKERS, lambda _: runner.start())
    runtime.start()
    provider.assert_not_awaited()
    runner._reconcile_queued_once()
    provider.assert_awaited_once()
    assert db.session.get(GatewayAsyncRun, uid).status == "completed"


def test_shutdown_scan_cannot_claim_new_work(runner, dispatch_runtime, monkeypatch):
    runtime, provider = dispatch_runtime
    monkeypatch.setattr(runner, "submit", runner._run)
    runtime.on_shutdown(lambda _: runner._reconcile_queued_once())
    runtime.start()
    late = _queue("before-drain")
    assert runtime.shutdown().success
    provider.assert_not_awaited()
    assert db.session.get(GatewayAsyncRun, late).attempt_count == 0


def test_graceful_runtime_restart_replaces_stopped_runner_without_replay(
    app, dispatch_runtime, monkeypatch
):
    runtime, provider = dispatch_runtime
    monkeypatch.setitem(app.config, "DLE_GATEWAY_JOB_WORKERS", 1)
    runtime.on_phase(
        RuntimePhase.ROUTES_AND_WORKERS, lambda _: jobs.get_gateway_job_runner(app)
    )
    runtime.on_shutdown(lambda _: app.extensions["dle_gateway_job_runner"].stop())
    runtime.start()
    cancelled = _queue("cancel-on-stop")
    assert runtime.shutdown().success
    runtime.start()
    runner = jobs.get_gateway_job_runner(app)
    fresh = _queue("new-session")
    runner._reconcile_queued_once()
    # One worker makes this a barrier behind all previously submitted jobs.
    runner._executor.submit(lambda: None).result(timeout=5)
    assert db.session.get(GatewayAsyncRun, cancelled).status == "cancelled"
    assert db.session.get(GatewayAsyncRun, fresh).status == "completed"
    provider.assert_awaited_once()
    assert provider.await_args.args[0]["request_id"] == "new-session"
