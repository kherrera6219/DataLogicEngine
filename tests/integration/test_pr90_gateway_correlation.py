"""OBS-01. Follow real worker identities through the ledger, trace and audit journal."""

from concurrent.futures import ThreadPoolExecutor
from functools import partial
import json
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock

import httpx
import pytest
from sqlalchemy import event

from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import EvidenceRecord
from backend.llm_gateway import api
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.observability.context import (
    bound_observation_context,
    current_correlation_id,
    current_job_id,
    current_run_id,
)
from backend.security.audit_logger import AuditLogger
from backend.security.egress_audit_context import resolve_model_egress_audit
from core.security.egress_guard import EgressPolicy, model_async_client
from extensions import db
from models import GatewayAsyncRun, LLMProviderUsage, TraceRun
from tests.governed_execution.test_orchestrator import (
    _DMRF,
    _DSQP,
    _Gateway,
    _TruthCore,
)

ROOT = "/api/v1/gateway"
MODEL = "http://127.0.0.1:12345"
REQUESTS = ("obs-first", "obs-outage", "obs-recovered")
PRIVATE = "private-model-fixture"


class _AuditedGateway(_Gateway, LLMGateway):
    """Replace the model with an in-memory responder below the real audit transport."""

    _record_usage = LLMGateway._record_usage
    _create_trace_run = LLMGateway._create_trace_run
    _public_error_message = staticmethod(LLMGateway._public_error_message)

    def __init__(self, db_session):
        super().__init__()
        self.db = db_session

    async def _direct_llm_call(self, provider, model, messages, *args, **kwargs):
        async with model_async_client(
            EgressPolicy.for_endpoint(MODEL),
            timeout=5,
            audit_resolver=resolve_model_egress_audit,
        ) as client:
            reply = await client.post(MODEL, json=messages)
        if reply.status_code == 503:
            return {"ok": False, "error": reply.text}
        return await super()._direct_llm_call(
            provider, model, messages, *args, **kwargs
        )


@pytest.fixture
def provider(app, monkeypatch, tmp_path):
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", Mock()
    )
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda app: Mock())
    monkeypatch.setattr(api, "LLMGateway", _AuditedGateway)
    evidence = EvidenceRecord(
        source_id="fixture", citation_label="S1", text="alpha evidence"
    )
    monkeypatch.setattr(
        orchestrator, "retrieve_evidence", lambda *a, **kw: ([evidence], [])
    )
    monkeypatch.setattr(
        orchestrator,
        "GovernedExecutionOrchestrator",
        partial(
            orchestrator.GovernedExecutionOrchestrator,
            dmrf_factory=lambda **kw: _DMRF(ok=True),
            dsqp_factory=lambda **kw: _DSQP(),
            truthcore=_TruthCore(),
        ),
    )
    audit = AuditLogger(
        {
            "log_dir": str(tmp_path / "ordinary"),
            "immutable_replica_dir": str(tmp_path / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "fixture-key",
        },
        auto_start=False,
    )
    monkeypatch.setitem(app.config, "DLE_EXPERIMENTAL_EGRESS_AUDIT", True)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)

    observed = []
    overlap = Barrier(2, timeout=10)

    async def respond(_transport, request):
        body = b"".join([chunk async for chunk in request.stream])
        (marker,) = [key for key in REQUESTS if key.encode() in body]
        observed.append(
            (marker, current_correlation_id(), current_job_id(), current_run_id())
        )
        if marker != "obs-recovered":
            overlap.wait()
        if marker == "obs-outage":
            return httpx.Response(503, text=f"service unavailable {PRIVATE}")
        return httpx.Response(200, text=PRIVATE)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    return observed, audit


def _run_jobs(worker, jobs, monkeypatch):
    def run(job_id):
        with bound_observation_context("outer", job_id="prior-job", run_id="prior-run"):
            worker._run(job_id)
            assert current_correlation_id() == "outer"
            assert current_job_id() == "prior-job" and current_run_id() == "prior-run"

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(run, [jobs[key]["job_id"] for key in REQUESTS[:2]]))
    # Delivery of the third job was lost after SQL committed the request.
    monkeypatch.setattr(worker, "submit", run)
    worker._reconcile_queued_once()
    worker._reconcile_queued_once()


@pytest.fixture
def terminal_contexts():
    observed = []

    def record(_mapper, _connection, job):
        if job.completed_at is not None:
            observed.append(
                (
                    str(job.id),
                    current_job_id(),
                    current_correlation_id(),
                    current_run_id(),
                )
            )

    event.listen(GatewayAsyncRun, "after_update", record)
    try:
        yield observed
    finally:
        event.remove(GatewayAsyncRun, "after_update", record)


def test_worker_receipts_match_public_results_and_traces(
    app, authenticated_client, provider, monkeypatch, terminal_contexts
):
    observed, audit = provider
    jobs = {}
    for key in REQUESTS:
        response = authenticated_client.post(
            ROOT + "/runs",
            json={
                "messages": [{"role": "user", "content": f"Assess evidence {key}"}],
                "virtual_model": "dle-standard",
                "request_id": key,
                "idempotency_key": f"fixture-{key}",
                "max_tokens": 128,
            },
        )
        assert response.status_code == 202
        jobs[key] = response.get_json()
    # Release the caller transaction while keeping the fixture's login attached.
    db.session.rollback()
    worker = GatewayJobRunner(app, max_workers=2)
    try:
        _run_jobs(worker, jobs, monkeypatch)
    finally:
        worker.stop()
    db.session.expire_all()
    assert sorted(observed) == sorted(
        (key, key, job["job_id"], None) for key, job in jobs.items()
    )
    assert audit.verify_immutable_replica_integrity()["verified"] is True
    assert audit.pending_egress_attempts() == []
    journal = Path(audit._immutable_log_file_path()).read_text(encoding="utf-8")
    assert PRIVATE not in journal and "Assess evidence" not in journal
    records = [json.loads(line)["event"] for line in journal.splitlines()]
    events = [
        item for item in records if item["event_type"] in {"egress_start", "egress"}
    ]
    assert len(events) == 6
    assert LLMProviderUsage.query.count() == TraceRun.query.count() == 3
    assert len(terminal_contexts) == 3
    for key, accepted in jobs.items():
        start, end = [event for event in events if event["request_id"] == key]
        assert (start["event_type"], start["status"]) == ("egress_start", "pending")
        assert (end["event_type"], end["status"]) == ("egress", "allow")
        assert end["details"]["attempt_id"] == start["id"]
        assert end["details"]["bytes_out"] > 0 and end["details"]["bytes_in"] > 0

        failed = key == "obs-outage"
        result = authenticated_client.get(accepted["result_url"])
        assert result.status_code == (503 if failed else 200)
        assert PRIVATE not in result.get_data(as_text=True)
        body = result.get_json()
        job = body["job"]
        assert job["attempt_count"] == 1 and job["job_id"] == accepted["job_id"]
        assert job["request_id"] == body["request_id"] == key
        assert job["status"] == ("failed" if failed else "completed")
        if failed:
            assert job["error_code"] == body["code"] == "PROVIDER_OUTAGE"
        saved = TraceRun.query.filter_by(correlation_id=key).one()
        run = str(saved.run_id)
        assert run == job["run_id"] == body["run_id"]
        assert (job["job_id"], job["job_id"], key, run) in terminal_contexts
        assert body["audit_trail"]["decision_path"] == f"/api/v1/trace/runs/{run}"
        usage = LLMProviderUsage.query.filter_by(run_id=saved.run_id).one()
        assert usage.idempotency_key.startswith(f"{key}:")
        assert usage.status == job["status"] and PRIVATE not in (
            usage.error_message or ""
        )
        trace = authenticated_client.get(f"{ROOT}/traces/{run}")
        assert trace.status_code == 200 and trace.get_json()["run_id"] == run
        assert trace.get_json()["status"] == (
            "provider_failure" if failed else "completed"
        )
        assert PRIVATE not in trace.get_data(as_text=True)
