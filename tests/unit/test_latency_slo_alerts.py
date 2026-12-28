from backend.llm_gateway.latency_metrics import (
    record_ai_request,
    reset_ai_latency_metrics,
)
from backend.mcp_server.connector_metrics import (
    connector_metrics_prometheus_lines,
    connector_metrics_snapshot,
    record_connector_execution,
    reset_connector_metrics,
)
from backend.observability.latency_slo import (
    evaluate_latency_slos,
    latency_slo_prometheus_lines,
)


def test_sparse_windows_breach_only_after_twenty_samples_and_reset(monkeypatch):
    monkeypatch.setenv("LATENCY_SLO_MIN_SAMPLES", "20")
    for category in ("AI", "CONNECTOR"):
        for percentile in ("P95", "P99"):
            monkeypatch.setenv(f"{category}_LATENCY_SLO_{percentile}_MS", "100")

    def check(count, expected):
        evaluation = evaluate_latency_slos()
        lines = latency_slo_prometheus_lines(prefix="test")
        for name, group, label in (
            ("ai", "ai", "provider"),
            ("connector", "connectors", "connector"),
        ):
            metrics = evaluation[group]["all"]
            assert metrics["calls"] == count
            assert metrics["active"] is (count >= 20)
            for percentile in ("p95", "p99"):
                assert (
                    f'test_{name}_latency_slo_violation{{{label}="all",'
                    f'percentile="{percentile}"}} {expected}' in lines
                )

    reset_ai_latency_metrics()
    reset_connector_metrics()
    try:
        check(0, "NaN")
        for n in range(1, 21):
            record_ai_request(provider="openai", duration_ms=250, success=True)
            record_connector_execution(
                tool_name="github_search", duration_ms=250, success=True
            )
            if n == 19:
                check(n, "NaN")
        check(20, "1")
    finally:
        reset_ai_latency_metrics()
        reset_connector_metrics()
    check(0, "NaN")


def test_connector_metrics_include_p99_latency():
    reset_connector_metrics()
    record_connector_execution(tool_name="github_search", duration_ms=50, success=True)
    record_connector_execution(tool_name="github_search", duration_ms=200, success=True)

    snapshot = connector_metrics_snapshot()
    assert snapshot["github"]["p99_latency_ms"] >= snapshot["github"]["p95_latency_ms"]

    payload = "\n".join(connector_metrics_prometheus_lines(prefix="datalogicengine"))
    assert 'datalogicengine_connector_latency_ms_p99{connector="github"}' in payload


def test_latency_slo_evaluation_flags_ai_and_connector_violations(monkeypatch):
    reset_ai_latency_metrics()
    reset_connector_metrics()

    monkeypatch.setenv("LATENCY_SLO_MIN_SAMPLES", "2")
    monkeypatch.setenv("AI_LATENCY_SLO_P95_MS", "100")
    monkeypatch.setenv("AI_LATENCY_SLO_P99_MS", "150")
    monkeypatch.setenv("CONNECTOR_LATENCY_SLO_P95_MS", "80")
    monkeypatch.setenv("CONNECTOR_LATENCY_SLO_P99_MS", "120")

    record_ai_request(provider="openai", duration_ms=120, success=True)
    record_ai_request(provider="openai", duration_ms=220, success=True)

    record_connector_execution(tool_name="github_search", duration_ms=90, success=True)
    record_connector_execution(tool_name="github_search", duration_ms=220, success=True)

    evaluation = evaluate_latency_slos()
    assert evaluation["ai"]["openai"]["p95_violation"] is True
    assert evaluation["ai"]["openai"]["p99_violation"] is True
    assert evaluation["connectors"]["github"]["p95_violation"] is True
    assert evaluation["connectors"]["github"]["p99_violation"] is True

    lines = "\n".join(latency_slo_prometheus_lines(prefix="datalogicengine"))
    assert (
        'datalogicengine_ai_latency_slo_violation{provider="openai",percentile="p95"} 1'
        in lines
    )
    assert (
        'datalogicengine_connector_latency_slo_violation{connector="github",percentile="p99"} 1'
        in lines
    )
