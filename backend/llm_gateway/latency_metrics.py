"""
Low-cardinality AI latency and reliability metrics for gateway requests.
"""

from __future__ import annotations

import re
from collections import deque
from threading import Lock
from typing import Any, Dict, Optional

KNOWN_PROVIDER_LABELS = {
    "openai",
    "google",
    "anthropic",
    "unknown",
    "none",
}

KNOWN_MODE_PROFILES = {
    "standard",
    "enhanced",
    "reasoning",
}


def _new_bucket_state(*, maxlen: int = 2048) -> Dict[str, Any]:
    return {
        "calls": 0,
        "errors": 0,
        "total_latency_ms": 0.0,
        "max_latency_ms": 0.0,
        "latencies_ms": deque(maxlen=maxlen),
        "attempt_latencies_ms": deque(maxlen=maxlen),
        "total_request_latencies_ms": deque(maxlen=maxlen),
        "attempt_latency_sum_ms": 0.0,
        "total_request_latency_sum_ms": 0.0,
        "total_request_calls": 0,
        "max_total_request_latency_ms": 0.0,
        "retry_backoff_ms_total": 0.0,
        "retry_backoff_ms_max": 0.0,
    }


_LOCK = Lock()
_GLOBAL_METRICS: Dict[str, Any] = _new_bucket_state(maxlen=4096)
_PROVIDER_METRICS: Dict[str, Dict[str, Any]] = {}
_PROFILE_METRICS: Dict[str, Dict[str, Any]] = {}


def _normalize_profile_label(mode: Optional[str]) -> str:
    raw = str(mode or "standard").strip().lower()
    if raw in KNOWN_MODE_PROFILES:
        return raw
    return "standard"


def record_ai_request(
    *,
    provider: Optional[str],
    duration_ms: float,
    success: bool,
    attempt_latency_ms: Optional[float] = None,
    total_latency_ms: Optional[float] = None,
    retry_backoff_ms: float = 0.0,
    mode: Optional[str] = None,
) -> None:
    """Record a gateway provider attempt with separated attempt/total/backoff metrics."""
    provider_label = _normalize_provider_label(provider)
    profile_label = _normalize_profile_label(mode)
    latency_ms = max(0.0, float(duration_ms))
    attempt_ms = (
        latency_ms
        if attempt_latency_ms is None
        else max(0.0, float(attempt_latency_ms))
    )
    total_ms = None if total_latency_ms is None else max(0.0, float(total_latency_ms))
    backoff_ms = max(0.0, float(retry_backoff_ms))
    with _LOCK:
        _record(
            _GLOBAL_METRICS,
            latency_ms,
            success,
            attempt_ms=attempt_ms,
            total_ms=total_ms,
            backoff_ms=backoff_ms,
        )
        provider_state = _PROVIDER_METRICS.get(provider_label)
        if provider_state is None:
            provider_state = _new_bucket_state(maxlen=2048)
            _PROVIDER_METRICS[provider_label] = provider_state
        _record(
            provider_state,
            latency_ms,
            success,
            attempt_ms=attempt_ms,
            total_ms=total_ms,
            backoff_ms=backoff_ms,
        )
        profile_state = _PROFILE_METRICS.get(profile_label)
        if profile_state is None:
            profile_state = _new_bucket_state(maxlen=2048)
            _PROFILE_METRICS[profile_label] = profile_state
        _record(
            profile_state,
            latency_ms,
            success,
            attempt_ms=attempt_ms,
            total_ms=total_ms,
            backoff_ms=backoff_ms,
        )


def record_ai_retry_backoff(
    *,
    provider: Optional[str],
    backoff_ms: float,
    mode: Optional[str] = None,
) -> None:
    """Record retry backoff delay separately from provider execution latency."""
    provider_label = _normalize_provider_label(provider)
    profile_label = _normalize_profile_label(mode)
    delay_ms = max(0.0, float(backoff_ms))
    with _LOCK:
        for state in (
            _GLOBAL_METRICS,
            _PROVIDER_METRICS.setdefault(
                provider_label, _new_bucket_state(maxlen=2048)
            ),
            _PROFILE_METRICS.setdefault(profile_label, _new_bucket_state(maxlen=2048)),
        ):
            state["retry_backoff_ms_total"] = (
                float(state["retry_backoff_ms_total"]) + delay_ms
            )
            state["retry_backoff_ms_max"] = max(
                float(state["retry_backoff_ms_max"]), delay_ms
            )


def ai_latency_metrics_snapshot() -> Dict[str, Any]:
    """Return aggregate, provider-level, and SLO-profile AI latency metrics."""
    with _LOCK:
        return {
            "all": _summarize(_GLOBAL_METRICS),
            "providers": {
                provider: _summarize(state)
                for provider, state in _PROVIDER_METRICS.items()
            },
            "profiles": {
                profile: _summarize(state)
                for profile, state in _PROFILE_METRICS.items()
            },
        }


def reset_ai_latency_metrics() -> None:
    """Reset in-memory AI latency metrics (used by deterministic tests)."""
    with _LOCK:
        _GLOBAL_METRICS.clear()
        _GLOBAL_METRICS.update(_new_bucket_state(maxlen=4096))
        _PROVIDER_METRICS.clear()
        _PROFILE_METRICS.clear()


def ai_latency_metrics_prometheus_lines(prefix: str = "datalogicengine") -> list[str]:
    """Render AI latency metrics as Prometheus exposition lines."""
    snapshot = ai_latency_metrics_snapshot()
    aggregate = snapshot["all"]
    providers = snapshot["providers"]

    lines = [
        f"# HELP {prefix}_ai_requests_total Total AI provider requests.",
        f"# TYPE {prefix}_ai_requests_total counter",
        f"# HELP {prefix}_ai_errors_total Total AI provider request failures.",
        f"# TYPE {prefix}_ai_errors_total counter",
        f"# HELP {prefix}_ai_latency_ms_avg Average AI request latency in milliseconds.",
        f"# TYPE {prefix}_ai_latency_ms_avg gauge",
        f"# HELP {prefix}_ai_latency_ms_p50 P50 AI request latency in milliseconds.",
        f"# TYPE {prefix}_ai_latency_ms_p50 gauge",
        f"# HELP {prefix}_ai_latency_ms_p95 P95 AI request latency in milliseconds.",
        f"# TYPE {prefix}_ai_latency_ms_p95 gauge",
        f"# HELP {prefix}_ai_latency_ms_p99 P99 AI request latency in milliseconds.",
        f"# TYPE {prefix}_ai_latency_ms_p99 gauge",
        f"# HELP {prefix}_ai_latency_ms_max Maximum AI request latency in milliseconds.",
        f"# TYPE {prefix}_ai_latency_ms_max gauge",
        f"# HELP {prefix}_provider_attempt_latency_ms_p95 P95 single provider attempt latency in milliseconds.",
        f"# TYPE {prefix}_provider_attempt_latency_ms_p95 gauge",
        f"# HELP {prefix}_provider_total_latency_ms_p95 P95 total provider operation latency including retries in milliseconds.",
        f"# TYPE {prefix}_provider_total_latency_ms_p95 gauge",
        f"# HELP {prefix}_retry_backoff_ms_total Cumulative retry backoff wait time in milliseconds.",
        f"# TYPE {prefix}_retry_backoff_ms_total counter",
    ]

    lines.extend(_render_prometheus_row(prefix, "all", aggregate))
    for provider in sorted(providers):
        lines.extend(_render_prometheus_row(prefix, provider, providers[provider]))
    return lines


def _record(
    state: Dict[str, Any],
    latency_ms: float,
    success: bool,
    *,
    attempt_ms: float,
    total_ms: Optional[float],
    backoff_ms: float,
) -> None:
    state["calls"] += 1
    if not success:
        state["errors"] += 1
    state["total_latency_ms"] += latency_ms
    state["max_latency_ms"] = max(float(state["max_latency_ms"]), latency_ms)
    state["latencies_ms"].append(latency_ms)
    state["attempt_latencies_ms"].append(attempt_ms)
    state["attempt_latency_sum_ms"] += attempt_ms
    if total_ms is not None:
        state["total_request_calls"] += 1
        state["total_request_latency_sum_ms"] += total_ms
        state["max_total_request_latency_ms"] = max(
            float(state["max_total_request_latency_ms"]), total_ms
        )
        state["total_request_latencies_ms"].append(total_ms)
    if backoff_ms > 0:
        state["retry_backoff_ms_total"] = (
            float(state["retry_backoff_ms_total"]) + backoff_ms
        )
        state["retry_backoff_ms_max"] = max(
            float(state["retry_backoff_ms_max"]), backoff_ms
        )


def _summarize(state: Dict[str, Any]) -> Dict[str, float]:
    calls = int(state.get("calls", 0))
    total_latency = float(state.get("total_latency_ms", 0.0))
    latencies = list(state.get("latencies_ms", []))
    attempt_latencies = list(state.get("attempt_latencies_ms", []))
    total_req_latencies = list(state.get("total_request_latencies_ms", []))
    total_req_calls = int(state.get("total_request_calls", 0))
    avg_latency = (total_latency / calls) if calls > 0 else 0.0
    avg_attempt = (
        (float(state.get("attempt_latency_sum_ms", 0.0)) / calls) if calls > 0 else 0.0
    )
    avg_total = (
        (float(state.get("total_request_latency_sum_ms", 0.0)) / total_req_calls)
        if total_req_calls > 0
        else avg_latency
    )
    return {
        "calls": float(calls),
        "errors": float(int(state.get("errors", 0))),
        "avg_latency_ms": avg_latency,
        "p50_latency_ms": _percentile(latencies, 0.50),
        "p95_latency_ms": _percentile(latencies, 0.95),
        "p99_latency_ms": _percentile(latencies, 0.99),
        "max_latency_ms": float(state.get("max_latency_ms", 0.0)),
        "provider_attempt_latency_ms_avg": avg_attempt,
        "provider_attempt_latency_ms_p95": _percentile(attempt_latencies, 0.95),
        "provider_attempt_latency_ms_p99": _percentile(attempt_latencies, 0.99),
        "provider_total_latency_ms_avg": avg_total,
        "provider_total_latency_ms_p95": _percentile(
            total_req_latencies or latencies, 0.95
        ),
        "provider_total_latency_ms_p99": _percentile(
            total_req_latencies or latencies, 0.99
        ),
        "provider_total_latency_ms_max": float(
            state.get("max_total_request_latency_ms", state.get("max_latency_ms", 0.0))
        ),
        "retry_backoff_ms_total": float(state.get("retry_backoff_ms_total", 0.0)),
        "retry_backoff_ms_max": float(state.get("retry_backoff_ms_max", 0.0)),
    }


def _render_prometheus_row(
    prefix: str, provider: str, data: Dict[str, float]
) -> list[str]:
    labels = f'{{provider="{provider}"}}'
    return [
        f"{prefix}_ai_requests_total{labels} {int(data['calls'])}",
        f"{prefix}_ai_errors_total{labels} {int(data['errors'])}",
        f"{prefix}_ai_latency_ms_avg{labels} {data['avg_latency_ms']:.3f}",
        f"{prefix}_ai_latency_ms_p50{labels} {data['p50_latency_ms']:.3f}",
        f"{prefix}_ai_latency_ms_p95{labels} {data['p95_latency_ms']:.3f}",
        f"{prefix}_ai_latency_ms_p99{labels} {data['p99_latency_ms']:.3f}",
        f"{prefix}_ai_latency_ms_max{labels} {data['max_latency_ms']:.3f}",
        f"{prefix}_provider_attempt_latency_ms_p95{labels} {data['provider_attempt_latency_ms_p95']:.3f}",
        f"{prefix}_provider_total_latency_ms_p95{labels} {data['provider_total_latency_ms_p95']:.3f}",
        f"{prefix}_retry_backoff_ms_total{labels} {data['retry_backoff_ms_total']:.3f}",
    ]


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = int(round((len(ordered) - 1) * quantile))
    index = max(0, min(index, len(ordered) - 1))
    return float(ordered[index])


def _normalize_provider_label(provider: Optional[str]) -> str:
    raw = str(provider or "").strip().lower()
    if not raw:
        return "unknown"
    cleaned = re.sub(r"[^a-z0-9_]+", "_", raw).strip("_")
    if not cleaned:
        return "unknown"
    if cleaned in KNOWN_PROVIDER_LABELS:
        return cleaned
    return "other"
