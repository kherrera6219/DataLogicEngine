"""Exercise durable SQL state, dispatch recovery and sanitized worker context."""

from concurrent.futures import ThreadPoolExecutor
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
