"""UP-7.8 local-only W3C trace propagation, offline OTLP-JSON export, and burn-rate SLOs.

Guarantees ZERO outbound network/OTLP egress while propagating local W3C
(trace_id, span_id, parent_span_id) across Flask -> L1-L10 -> MCP -> stores.
"""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
import socket
import uuid

import pytest

from backend.logging_config import CustomJsonFormatter
from backend.mcp_server.live_state import RedisMCPLiveState
from backend.observability.context import (
    bound_observation_context,
    bound_trace_span,
    correlation_headers,
    current_parent_span_id,
    current_span_id,
    current_trace_id,
    format_traceparent,
    is_valid_span_id,
    is_valid_trace_id,
    parse_traceparent,
)
from backend.observability.latency_slo import (
    burn_rate_prometheus_lines,
    evaluate_burn_rate_alerts,
)
from backend.runtime.metrics import GatewayPrometheusMetrics
from backend.tracing import api as tracing_api
from core.mcp.mcp_protocol import MCPMessage, MCPMethod
from core.mcp.mcp_server import MCPServer


class _RecordingPipeline:
    def __init__(self, owner: "_RecordingRedis") -> None:
        self.owner = owner

    def set(self, key: str, value: str, **kwargs: object) -> "_RecordingPipeline":
        self.owner.events.append(json.loads(value))
        return self

    def xadd(
        self, key: str, value: dict[str, str], **kwargs: object
    ) -> "_RecordingPipeline":
        self.owner.xadds.append(dict(value))
        return self

    def execute(self) -> None:
        return None


class _RecordingRedis:
    def __init__(self) -> None:
        self.events: list[dict[str, str]] = []
        self.xadds: list[dict[str, str]] = []

    def pipeline(self, **kwargs: object) -> _RecordingPipeline:
        return _RecordingPipeline(self)


def test_parse_and_format_traceparent_strict_validation() -> None:
    trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    span_id = "00f067aa0ba902b7"
    header = format_traceparent(trace_id, span_id, "01")
    assert header == f"00-{trace_id}-{span_id}-01"
    assert parse_traceparent(header) == (trace_id, span_id, "01")

    assert parse_traceparent(f"00-{'0' * 32}-{span_id}-01") is None
    assert parse_traceparent(f"00-{trace_id}-{'0' * 16}-01") is None
    assert parse_traceparent("01-" + trace_id + "-" + span_id + "-01") is None
    assert parse_traceparent("invalid") is None


def test_end_to_end_local_w3c_trace_propagation_and_offline_otlp_export(
    app,
    authenticated_client,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from backend.llm_gateway.gateway import LLMGateway
    from extensions import db
    from models import TraceRun, TraceSpan, User

    # Fail loudly if any code in this flow attempts an outbound socket connection.
    def _forbid_socket(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Unexpected outbound network/OTLP socket attempt")

    monkeypatch.setattr(socket, "create_connection", _forbid_socket)

    root_trace_id = "4bf92f3577b34da6a3ce929d0e0e4736"
    root_span_id = "1111222233334444"
    run_id = uuid.uuid4()
    formatter = CustomJsonFormatter()
    user = User.query.first()
    assert user is not None

    with bound_observation_context(
        "corr-up78",
        run_id=str(run_id),
        trace_id=root_trace_id,
        span_id=root_span_id,
    ):
        headers = correlation_headers()
        assert headers["traceparent"] == f"00-{root_trace_id}-{root_span_id}-01"

        # 1. Structured logging carries W3C IDs (including all-digit hex span IDs).
        log_record = logging.LogRecord(
            name="up78.test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="stage executed",
            args=(),
            exc_info=None,
        )
        parsed_log = json.loads(formatter.format(log_record))
        assert parsed_log["trace_id"] == root_trace_id
        assert parsed_log["span_id"] == root_span_id
        assert parsed_log["correlation_id"] == "corr-up78"

        # 2. L1 -> L2 trace persistence records W3C trace/span/parent chain locally.
        payload = {
            "contract_version": "governed.v1",
            "ok": True,
            "status": "completed",
            "answer": "Verified locally.",
            "trace": [
                {
                    "stage_name": "layer_1_normalize_route",
                    "stage_type": "reasoning_layer",
                    "status": "completed",
                    "start_time": "2026-12-31T10:00:00+00:00",
                    "end_time": "2026-12-31T10:00:00.010000+00:00",
                    "duration_ms": 10,
                    "input": {"layer_id": "L1"},
                    "output": {"route": "standard"},
                    "metrics": {},
                },
                {
                    "stage_name": "layer_2_retrieve_context",
                    "stage_type": "reasoning_layer",
                    "status": "completed",
                    "start_time": "2026-12-31T10:00:00.010000+00:00",
                    "end_time": "2026-12-31T10:00:00.025000+00:00",
                    "duration_ms": 15,
                    "input": {"layer_id": "L2"},
                    "output": {"evidence_ids": []},
                    "metrics": {},
                },
            ],
            "evidence": [],
            "claims": [],
            "citations": [],
            "usage": {},
            "metadata": {},
        }
        gateway = LLMGateway(db_session=db.session)
        assert (
            asyncio.run(
                gateway._create_trace_run(
                    payload,
                    "Check trace propagation",
                    str(run_id),
                    str(user.id),
                    None,
                    "test-model",
                )
            )
            is True
        )

        # 3. MCP tool execution creates a child local W3C span and forwards to live state.
        redis_stub = _RecordingRedis()
        live_state = RedisMCPLiveState(redis_stub)
        observed_mcp: dict[str, str | None] = {}

        def _tool_handler(_args: dict[str, object]) -> str:
            observed_mcp["trace_id"] = current_trace_id()
            observed_mcp["span_id"] = current_span_id()
            observed_mcp["parent_span_id"] = current_parent_span_id()
            live_state.record_execution("mcp-local", "exec-up78", "completed")
            return "ok"

        server = MCPServer("local-trace-test")
        server.register_tool(
            name="echo_trace",
            description="Echo local W3C trace context",
            input_schema={"type": "object", "properties": {}},
            handler=_tool_handler,
            metadata={"required_scopes": ["read"]},
        )
        msg = MCPMessage(
            id="1",
            method=MCPMethod.TOOLS_CALL.value,
            params={"name": "echo_trace", "arguments": {}},
        )
        reply = asyncio.run(
            server.handle_request(
                msg,
                execution_context={"user_id": "1", "scopes": ["read"]},
            )
        )
        assert reply.error is None
        assert observed_mcp["trace_id"] == root_trace_id
        assert observed_mcp["parent_span_id"] == root_span_id
        assert is_valid_span_id(observed_mcp["span_id"])
        assert observed_mcp["span_id"] != root_span_id
        assert redis_stub.events[-1]["trace_id"] == root_trace_id
        assert redis_stub.events[-1]["span_id"] == observed_mcp["span_id"]
        assert redis_stub.events[-1]["parent_span_id"] == root_span_id

        # Restored outer context after MCP call completes.
        assert current_span_id() == root_span_id

    # 4. Stored TraceRun / TraceSpan carry the exact W3C chain with otlp_exported=False.
    run = db.session.get(TraceRun, run_id)
    assert run is not None
    assert run.data_snapshot["w3c_trace_id"] == root_trace_id
    assert run.data_snapshot["w3c_parent_span_id"] == root_span_id

    spans = (
        TraceSpan.query.filter_by(run_id=run_id).order_by(TraceSpan.start_time).all()
    )
    assert len(spans) == 2
    assert spans[0].tags["trace_id"] == root_trace_id
    assert spans[0].tags["parent_span_id"] == root_span_id
    assert is_valid_span_id(spans[0].tags["w3c_span_id"])
    assert spans[0].tags["otlp_exported"] is False
    assert spans[1].tags["trace_id"] == root_trace_id
    assert spans[1].tags["parent_span_id"] == spans[0].tags["w3c_span_id"]

    # 5. Flask spans endpoint exposes W3C trace fields and echoes traceparent.
    spans_resp = authenticated_client.get(
        f"/api/v1/trace/runs/{run_id}/spans",
        headers={"traceparent": f"00-{root_trace_id}-{root_span_id}-01"},
    )
    assert spans_resp.status_code == 200
    assert spans_resp.headers["traceparent"] == f"00-{root_trace_id}-{root_span_id}-01"
    spans_json = spans_resp.get_json()
    assert spans_json["trace_id"] == root_trace_id
    assert spans_json["spans"][0]["parent_span_id"] == root_span_id

    # 6. Owner-initiated offline OTLP-JSON file download (zero egress).
    export_resp = authenticated_client.post(
        f"/api/v1/trace/runs/{run_id}/export/otlp-json"
    )
    assert export_resp.status_code == 200
    assert export_resp.headers["X-DLE-Egress"] == "none"
    otlp_doc = json.loads(export_resp.get_data(as_text=True))
    assert otlp_doc["outbound_egress"] is False
    assert otlp_doc["export_mode"] == "offline_file"
    exported_spans = otlp_doc["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert len(exported_spans) == 2
    assert exported_spans[0]["traceId"] == root_trace_id
    assert exported_spans[0]["parentSpanId"] == root_span_id
    assert exported_spans[1]["parentSpanId"] == exported_spans[0]["spanId"]

    # Local file writer accepts local paths and rejects URL destinations.
    local_target = tmp_path / "offline" / "trace_otlp.json"
    written = tracing_api.export_otlp_json_file(run, spans, local_target)
    assert written == local_target.resolve()
    assert json.loads(written.read_text(encoding="utf-8"))["outbound_egress"] is False
    with pytest.raises(ValueError, match="offline_otlp_destination_must_be_local_path"):
        tracing_api.export_otlp_json_file(
            run, spans, "https://collector.example/v1/traces"
        )


def test_bound_trace_span_generates_valid_ids_and_restores_context() -> None:
    assert current_trace_id() is None
    with bound_trace_span() as outer:
        assert is_valid_trace_id(outer["trace_id"])
        assert is_valid_span_id(outer["span_id"])
        assert outer["parent_span_id"] is None
        with bound_trace_span() as inner:
            assert inner["trace_id"] == outer["trace_id"]
            assert inner["parent_span_id"] == outer["span_id"]
            assert inner["span_id"] != outer["span_id"]
        assert current_span_id() == outer["span_id"]
    assert current_trace_id() is None
    assert current_span_id() is None


def test_multi_window_burn_rate_alerts_require_both_windows() -> None:
    collector = GatewayPrometheusMetrics()
    now = 10_000.0

    # 20 samples in long window (1h) with 5% error rate -> burn rate 50x at 99.9% SLO.
    # 0 samples in short window (5m) -> fast_burn must NOT fire.
    for i in range(20):
        collector.record_outcome("openai", is_error=(i == 0), now=now - 1200.0 - i)

    initial = evaluate_burn_rate_alerts(
        error_budget_rate=0.001, now=now, metrics=collector, min_samples=10
    )
    assert initial["tiers"]["fast_burn"]["firing"] is False
    assert initial["tiers"]["fast_burn"]["status"] == "insufficient_samples"

    # Now add 10 samples in the last 5m with 2 errors (20% error rate -> 200x burn).
    for i in range(10):
        collector.record_outcome("openai", is_error=(i < 2), now=now - 10.0 - i)

    alert = evaluate_burn_rate_alerts(
        error_budget_rate=0.001, now=now, metrics=collector, min_samples=10
    )
    assert alert["any_firing"] is True
    assert alert["tiers"]["fast_burn"]["firing"] is True
    assert alert["tiers"]["fast_burn"]["severity"] == "page"
    assert alert["tiers"]["slow_burn"]["firing"] is True
    assert alert["tiers"]["slow_burn"]["severity"] == "ticket"

    lines = burn_rate_prometheus_lines(
        prefix="dle_test",
        error_budget_rate=0.001,
        now=now,
        metrics=collector,
        min_samples=10,
    )
    assert 'dle_test_slo_burn_rate_alert{tier="fast_burn",severity="page"} 1' in lines
    assert 'dle_test_slo_burn_rate_alert{tier="slow_burn",severity="ticket"} 1' in lines
