"""ARC-02. Public answer, usage, trace and replay through the native transports."""

import asyncio
from functools import partial
import json
from unittest.mock import Mock, call
from uuid import UUID

import pytest
from sqlalchemy import event

from backend.dataset_exporter.runtime_capture import (
    build_capture_row,
    capture_payload_from_run,
)
from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import EvidenceRecord
from backend.llm_gateway import api
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.jobs import GatewayJobRunner
from extensions import db
from models import GatewayAsyncRun, LLMProviderUsage, TraceRun, UserAIPreferences
from tests.governed_execution.test_orchestrator import (
    _DMRF,
    _DSQP,
    _Gateway,
    _TruthCore,
)

ROOT = "/api/v1/gateway"
PRIVATE = "fixture-internal-error"
ANSWER = "Answer from alpha evidence [S1]"


@pytest.fixture
def caller(authenticated_client, app):
    issued = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={
            "name": "fixture",
            "scopes": ["chat", "stream", "run:create", "run:read"],
        },
    )
    assert issued.status_code == 201
    client = app.test_client(use_cookies=False)
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + issued.get_json()["api_key"]
    return client


@pytest.fixture
def stages(monkeypatch, app, fault):
    """Use real orchestration, admission, accounting, trace and job transactions."""
    calls = Mock()
    capture = Mock()
    if fault == "capture":
        capture.side_effect = RuntimeError(PRIVATE)
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", capture
    )
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(api, "get_offline_queue_enabled", lambda: False)
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    if fault == "unknown_price":
        monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "true")
        monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "10")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    evidence = EvidenceRecord(
        source_id="test-source", citation_label="S1", text="alpha evidence"
    )
    monkeypatch.setattr(
        orchestrator, "retrieve_evidence", lambda *a, **kw: ([evidence], [])
    )
    factory = partial(
        orchestrator.GovernedExecutionOrchestrator,
        dmrf_factory=lambda **kw: _DMRF(ok=fault != "policy"),
        dsqp_factory=lambda **kw: _DSQP(),
        truthcore=_TruthCore(),
    )
    monkeypatch.setattr(orchestrator, "GovernedExecutionOrchestrator", factory)

    class FixtureGateway(_Gateway, LLMGateway):
        # Reuse the deterministic provider from the orchestrator suite. Retain
        # the SQL writers and the same public error mapping as a real provider.
        _record_usage = LLMGateway._record_usage
        _create_trace_run = LLMGateway._create_trace_run
        _public_error_message = staticmethod(LLMGateway._public_error_message)

        def __init__(self, db_session):
            super().__init__()
            self.db = db_session

        async def _direct_llm_call(self, *args, **kwargs):
            calls()
            if fault in {"credentials", "outage"}:
                reason = (
                    "invalid api key"
                    if fault == "credentials"
                    else "service unavailable"
                )
                return {
                    "ok": False,
                    "error": f"{reason} {PRIVATE}",
                    "usage": {"prompt_tokens": 21, "completion_tokens": 2},
                }
            return await super()._direct_llm_call(*args, **kwargs)

    monkeypatch.setattr(api, "LLMGateway", FixtureGateway)
    statement = {
        "reservation": "insert into llm_provider_usage",
        "settlement": "update llm_provider_usage",
        "trace": "insert into trace_runs",
    }.get(fault)

    def interrupt(conn, cursor, sql, params, context, many):
        if statement and sql.lower().startswith(statement):
            raise OSError(PRIVATE)

    engine = db.engine
    event.listen(engine, "before_cursor_execute", interrupt)
    try:
        yield calls, capture
    finally:
        event.remove(engine, "before_cursor_execute", interrupt)


def _job(app, caller, monkeypatch, payload, success):
    runner = Mock()
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda app: runner)
    url = ROOT + "/runs"
    accepted = caller.post(url, json=payload)
    assert accepted.status_code == 202
    job_id = accepted.get_json()["job_id"]
    result_url = accepted.get_json()["result_url"]
    pending = caller.get(result_url)
    assert pending.status_code == 202 and int(pending.headers["Retry-After"]) > 0
    db.session.remove()
    worker = GatewayJobRunner(app, max_workers=1)
    try:
        worker._run(job_id)
    finally:
        worker.stop()
    db.session.remove()
    result = caller.get(result_url)
    job = result.get_json()["job"]
    assert job["status"] == ("completed" if success else "failed")
    assert job["attempt_count"] == 1 and job["job_id"] == job_id
    assert job["run_id"] == result.get_json()["run_id"]
    replay = caller.post(url, json=payload)
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert replay.get_json()["job_id"] == job_id
    assert caller.get(result_url).get_json() == result.get_json()
    runner.submit.assert_called_once_with(job_id)
    assert GatewayAsyncRun.query.one().attempt_count == 1
    return result


def _stream(caller, payload, success):
    with caller.post(ROOT + "/chat/stream", json=payload, buffered=True) as response:
        assert response.status_code == 200 and response.mimetype == "text/event-stream"
        text = response.get_data(as_text=True)
        assert PRIVATE not in text
        events = [
            json.loads(line[6:])
            for line in text.splitlines()
            if line.startswith("data: ")
        ]
    end = events[-1]
    assert [e["type"] for e in events if e["type"] in {"error", "done"}] == [
        "done" if success else "error"
    ]
    if success:
        assert "".join(e["content"] for e in events if e["type"] == "chunk") == ANSWER
    else:
        assert end["code"] and end["error"]
        assert all(e["type"] != "chunk" for e in events)
        assert ANSWER not in text
    return end


@pytest.mark.parametrize("transport", ["chat", "stream", "job"])
@pytest.mark.parametrize(
    "fault,status,code,usage,trace",
    [
        ("policy", 403, "TRUTH_GATE_BLOCK", None, "policy_block"),
        ("reservation", 403, "BUDGET_LEDGER_UNAVAILABLE", None, "provider_failure"),
        (
            "unknown_price",
            403,
            "MONTHLY_SPEND_USD_PRICE_UNKNOWN",
            None,
            "provider_failure",
        ),
        ("credentials", 401, "INVALID_API_KEY", "failed", "provider_failure"),
        ("outage", 503, "PROVIDER_OUTAGE", "failed", "provider_failure"),
        ("settlement", 500, "PERSISTENCE_FAILED", "reserved", "provider_failure"),
        ("trace", 500, "TRACE_PERSISTENCE_FAILURE", "completed", None),
        ("capture", 200, None, "completed", "completed"),
    ],
    ids=[
        "policy",
        "reservation",
        "unknown_price",
        "credentials",
        "outage",
        "settlement",
        "trace",
        "capture",
    ],
)
def test_stage_failure_across_transports(
    app, caller, monkeypatch, stages, transport, fault, status, code, usage, trace
):
    calls, capture = stages
    success = fault == "capture"
    payload = {
        "messages": [{"role": "user", "content": "Assess the evidence"}],
        "virtual_model": "dle-standard",
        "request_id": "single-fixture-request",
        "max_tokens": 128,
    }
    if transport == "stream":
        result = _stream(caller, payload, success)
        if not success:
            assert result["code"] == "GATEWAY_STREAM_FAILED"
            assert result["failure_code"] == code
    else:
        payload["idempotency_key"] = "single-fixture-retry"
        if transport == "job":
            reply = _job(app, caller, monkeypatch, payload, success)
        else:
            url = ROOT + "/chat"
            reply = caller.post(url, json=payload)
            replay = caller.post(url, json=payload)
            assert replay.status_code == reply.status_code
            assert replay.headers["Idempotent-Replay"] == "true"
            assert replay.get_json() == reply.get_json()
            changed = caller.post(url, json={**payload, "max_tokens": 64})
            assert changed.status_code == 409
            assert changed.get_json()["code"] == "IDEMPOTENCY_CONFLICT"
        assert reply.status_code == status
        assert PRIVATE not in reply.get_data(as_text=True)
        body = reply.get_json()
        result = body["data"] if transport == "chat" and success else body
        assert result["request_id"] == payload["request_id"]
        if success:
            assert result["response"] == ANSWER
        else:
            assert result["code"] == code and result["error"]
            assert "response" not in result and ANSWER not in reply.get_data(
                as_text=True
            )
            if fault != "reservation":
                assert result["failure"]["retryable"] is (fault == "outage")

    run_id = result["run_id"]
    assert result["audit_trail"]["decision_path"] == f"/api/v1/trace/runs/{run_id}"
    db.session.remove()
    if trace is None:
        assert TraceRun.query.count() == 0
        capture.assert_not_called()
    else:
        saved = TraceRun.query.one()
        assert str(saved.run_id) == run_id and saved.status == trace
        assert saved.final_answer == (ANSWER if success else "")
        if success:
            capture.assert_called_once_with(run_id)
    if usage is None:
        calls.assert_not_called()
        assert LLMProviderUsage.query.count() == 0
    else:
        calls.assert_called_once()
        row = LLMProviderUsage.query.one()
        assert str(row.run_id) == run_id and row.status == usage
        if usage == "failed":
            assert not row.success and (row.tokens_in, row.tokens_out) == (21, 2)
            assert PRIVATE not in row.error_message
        elif usage == "completed":
            assert row.success and (row.tokens_in, row.tokens_out) == (10, 5)
        else:
            assert row.pricing_status == "reserved"


@pytest.mark.parametrize("fault", ["policy"])
def test_stream_does_not_expose_an_unrecognized_failure_code(
    caller, monkeypatch, stages
):
    original = LLMGateway._gateway_response_from_governed

    def unknown_failure(*args, **kwargs):
        response = original(*args, **kwargs)
        assert not response.ok
        response.failure = {
            "kind": "policy_block",
            "code": "PRIVATE_FIXTURE_HARD_LIMIT",
        }
        return response

    monkeypatch.setattr(
        LLMGateway, "_gateway_response_from_governed", staticmethod(unknown_failure)
    )
    end = _stream(
        caller,
        {"messages": [{"role": "user", "content": "Review the evidence"}]},
        False,
    )
    assert end["failure_code"] == "POLICY_BLOCK"
    assert "PRIVATE_FIXTURE" not in json.dumps(end)


@pytest.mark.parametrize("fault", ["account"])
@pytest.mark.parametrize("transport", ["chat", "job", "stream"])
def test_unreadable_preferences_refuse_all_native_transports(
    app, caller, monkeypatch, stages, transport
):
    calls, _ = stages
    query = Mock()
    query.filter_by.side_effect = OSError(PRIVATE)
    monkeypatch.setattr(UserAIPreferences, "query", query)
    payload = {
        "messages": [{"role": "user", "content": "Assess the evidence"}],
        "virtual_model": "dle-standard",
        "request_id": "account-preferences-fixture",
        "max_tokens": 128,
    }
    if transport == "stream":
        end = _stream(caller, payload, False)
        assert end["code"] == "GATEWAY_STREAM_FAILED"
        assert end["failure_code"] == "GATEWAY_INTERNAL_ERROR"
    else:
        payload["idempotency_key"] = "account-preferences-fixture"
        if transport == "job":
            reply = _job(app, caller, monkeypatch, payload, False)
        else:
            reply = caller.post(ROOT + "/chat", json=payload)
        assert reply.status_code == 500
        assert reply.get_json()["code"] == "GOVERNED_INTERNAL_FAILURE"
        assert PRIVATE not in reply.get_data(as_text=True)
    calls.assert_not_called()
    assert query.filter_by.called
    assert TraceRun.query.one().status == "internal_failure"
    assert LLMProviderUsage.query.count() == 0


@pytest.mark.parametrize("fault", ["disconnect"])
def test_close_live_stream_before_dispatch_then_retry(caller, stages, monkeypatch):
    """UX-04. An interrupted turn must never supply the next turn's answer."""
    calls, eligibility_check = stages
    capture = Mock()

    def check_release(run_id):
        # All committed traces reach the eligibility check. Keep writes mocked.
        row = db.session.get(TraceRun, UUID(run_id))
        if build_capture_row(capture_payload_from_run(row)) is not None:
            capture(run_id)

    eligibility_check.side_effect = check_release
    payload = {
        "messages": [{"role": "user", "content": "Assess the evidence"}],
        "virtual_model": "dle-standard",
        "request_id": "interruption-case",
        "max_tokens": 128,
    }

    async def hold_provider_selection(*args, **kwargs):
        await asyncio.wait_for(asyncio.Event().wait(), timeout=10)
        pytest.fail("Stream closure did not interrupt provider selection")

    interrupted = None
    with monkeypatch.context() as gate:
        gate.setattr(_Gateway, "_get_eligible_providers", hold_provider_selection)
        with caller.post(ROOT + "/chat/stream", json=payload, buffered=False) as reply:
            assert reply.status_code == 200 and reply.mimetype == "text/event-stream"
            for chunk in reply.response:
                event = json.loads(chunk.removeprefix(b"data: "))
                assert event["type"] not in {"error", "done", "chunk"}
                if event.get("stage", {}).get("stage_type") == "provider":
                    assert event["stage"]["status"] == "running"
                    interrupted = event["run_id"]
                    break
    assert interrupted
    db.session.remove()
    saved = TraceRun.query.one()
    assert str(saved.run_id) == interrupted
    assert saved.status == "cancelled" and not saved.final_answer
    assert build_capture_row(capture_payload_from_run(saved)) is None
    eligibility_check.assert_called_once_with(interrupted)
    assert LLMProviderUsage.query.count() == 0
    calls.assert_not_called()
    capture.assert_not_called()

    retry = _stream(caller, {**payload, "request_id": "interruption-resubmit"}, True)
    assert retry["run_id"] != interrupted
    calls.assert_called_once()
    assert eligibility_check.call_args_list == [
        call(interrupted),
        call(retry["run_id"]),
    ]
    capture.assert_called_once_with(retry["run_id"])
    db.session.remove()
    assert {str(row.run_id): row.status for row in TraceRun.query.all()} == {
        interrupted: "cancelled",
        retry["run_id"]: "completed",
    }
    assert str(LLMProviderUsage.query.one().run_id) == retry["run_id"]
