"""Per-application operational metrics and low-cardinality gateway Prometheus counters."""

from __future__ import annotations

from collections import deque
import math
import time
from threading import Condition, Lock
from typing import TypedDict


class _GatewayMetricsSnapshot(TypedDict):
    tokens_in: dict[str, int]
    tokens_out: dict[str, int]
    estimated_cost_usd: dict[str, float]
    retries_total: dict[str, int]
    governance_score_buckets: dict[str, int]
    circuit_breaker_state: dict[str, int]


_KNOWN_PROVIDERS = frozenset(
    {"openai", "google", "anthropic", "unknown", "none", "other"}
)
_GOVERNANCE_SCORE_BUCKETS = (
    "0.0-0.2",
    "0.2-0.4",
    "0.4-0.6",
    "0.6-0.8",
    "0.8-1.0",
    "unmeasured",
)
_BREAKER_STATE_VALUES = {"CLOSED": 0, "HALF_OPEN": 1, "OPEN": 2}


def _provider_label(provider: str | None) -> str:
    raw = str(provider or "").strip().lower()
    if ":" in raw:
        raw = raw.split(":", 1)[0].strip()
    if raw in _KNOWN_PROVIDERS:
        return raw
    if not raw:
        return "unknown"
    return "other"


def governance_score_bucket(score: float | None) -> str:
    """Map a governance score onto a fixed low-cardinality bucket label."""
    if (
        score is None
        or isinstance(score, bool)
        or not isinstance(score, (int, float))
        or not math.isfinite(score)
    ):
        return "unmeasured"
    bounded = max(0.0, min(1.0, float(score)))
    if bounded < 0.2:
        return "0.0-0.2"
    if bounded < 0.4:
        return "0.2-0.4"
    if bounded < 0.6:
        return "0.4-0.6"
    if bounded < 0.8:
        return "0.6-0.8"
    return "0.8-1.0"


class GatewayPrometheusMetrics:
    """Thread-safe low-cardinality local Prometheus counters (zero PII/key labels)."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._tokens_in: dict[str, int] = {}
        self._tokens_out: dict[str, int] = {}
        self._estimated_cost_usd: dict[str, float] = {}
        self._retries_total: dict[str, int] = {}
        self._governance_score_buckets: dict[str, int] = {
            bucket: 0 for bucket in _GOVERNANCE_SCORE_BUCKETS
        }
        self._circuit_breaker_state: dict[str, int] = {}
        self._outcome_events: deque[tuple[float, str, bool]] = deque(maxlen=100_000)

    def record_usage(
        self,
        provider: str | None,
        *,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        estimated_cost_usd: float | None = None,
    ) -> None:
        label = _provider_label(provider)
        with self._lock:
            if isinstance(tokens_in, int) and not isinstance(tokens_in, bool):
                self._tokens_in[label] = self._tokens_in.get(label, 0) + max(
                    0, tokens_in
                )
            if isinstance(tokens_out, int) and not isinstance(tokens_out, bool):
                self._tokens_out[label] = self._tokens_out.get(label, 0) + max(
                    0, tokens_out
                )
            if (
                isinstance(estimated_cost_usd, (int, float))
                and not isinstance(estimated_cost_usd, bool)
                and math.isfinite(estimated_cost_usd)
                and estimated_cost_usd >= 0
            ):
                self._estimated_cost_usd[label] = self._estimated_cost_usd.get(
                    label, 0.0
                ) + float(estimated_cost_usd)

    def record_retry(self, provider: str | None) -> None:
        label = _provider_label(provider)
        with self._lock:
            self._retries_total[label] = self._retries_total.get(label, 0) + 1

    def record_governance_score(self, score: float | None) -> str:
        bucket = governance_score_bucket(score)
        with self._lock:
            self._governance_score_buckets[bucket] = (
                self._governance_score_buckets.get(bucket, 0) + 1
            )
        return bucket

    def set_circuit_breaker_state(self, breaker_name: str | None, state: str) -> None:
        label = _provider_label(breaker_name)
        value = _BREAKER_STATE_VALUES.get(str(state or "").strip().upper(), 0)
        with self._lock:
            self._circuit_breaker_state[label] = value

    def record_outcome(
        self,
        provider: str | None,
        *,
        is_error: bool,
        now: float | None = None,
    ) -> None:
        """Record one timestamped request outcome for local burn-rate SLO evaluation."""
        label = _provider_label(provider)
        ts = time.time() if now is None else float(now)
        with self._lock:
            self._outcome_events.append((ts, label, bool(is_error)))

    def window_error_rate(
        self,
        window_seconds: float,
        *,
        provider: str | None = None,
        now: float | None = None,
    ) -> dict[str, float | int | None]:
        """Compute total requests, errors, and error rate over a trailing window."""
        window = max(1.0, float(window_seconds))
        ts = time.time() if now is None else float(now)
        cutoff = ts - window
        target_label = _provider_label(provider) if provider is not None else None
        total = 0
        errors = 0
        with self._lock:
            for event_ts, label, is_error in self._outcome_events:
                if event_ts < cutoff or event_ts > ts:
                    continue
                if target_label is not None and label != target_label:
                    continue
                total += 1
                if is_error:
                    errors += 1
        return {
            "window_seconds": window,
            "total": total,
            "errors": errors,
            "error_rate": (errors / total) if total > 0 else None,
        }

    def reset(self) -> None:
        with self._lock:
            self._tokens_in.clear()
            self._tokens_out.clear()
            self._estimated_cost_usd.clear()
            self._retries_total.clear()
            self._governance_score_buckets = {
                bucket: 0 for bucket in _GOVERNANCE_SCORE_BUCKETS
            }
            self._circuit_breaker_state.clear()
            self._outcome_events.clear()

    def snapshot(self) -> _GatewayMetricsSnapshot:
        with self._lock:
            return {
                "tokens_in": dict(self._tokens_in),
                "tokens_out": dict(self._tokens_out),
                "estimated_cost_usd": dict(self._estimated_cost_usd),
                "retries_total": dict(self._retries_total),
                "governance_score_buckets": dict(self._governance_score_buckets),
                "circuit_breaker_state": dict(self._circuit_breaker_state),
            }

    def prometheus_lines(self, prefix: str = "datalogicengine") -> list[str]:
        snap = self.snapshot()
        lines = [
            f"# HELP {prefix}_tokens_in_total Total reported input tokens by provider.",
            f"# TYPE {prefix}_tokens_in_total counter",
            f"# HELP {prefix}_tokens_out_total Total reported output tokens by provider.",
            f"# TYPE {prefix}_tokens_out_total counter",
            f"# HELP {prefix}_estimated_cost_usd_total Total estimated provider cost in USD.",
            f"# TYPE {prefix}_estimated_cost_usd_total counter",
            f"# HELP {prefix}_retries_total Total provider retry attempts.",
            f"# TYPE {prefix}_retries_total counter",
            f"# HELP {prefix}_governance_score_bucket_total Released responses by governance score bucket.",
            f"# TYPE {prefix}_governance_score_bucket_total counter",
            f"# HELP {prefix}_circuit_breaker_state Circuit breaker state by provider (0=CLOSED, 1=HALF_OPEN, 2=OPEN).",
            f"# TYPE {prefix}_circuit_breaker_state gauge",
        ]
        for provider, val in sorted(snap["tokens_in"].items()):
            lines.append(f'{prefix}_tokens_in_total{{provider="{provider}"}} {val}')
        for provider, val in sorted(snap["tokens_out"].items()):
            lines.append(f'{prefix}_tokens_out_total{{provider="{provider}"}} {val}')
        for provider, cost in sorted(snap["estimated_cost_usd"].items()):
            lines.append(
                f'{prefix}_estimated_cost_usd_total{{provider="{provider}"}} {cost:.6f}'
            )
        for provider, val in sorted(snap["retries_total"].items()):
            lines.append(f'{prefix}_retries_total{{provider="{provider}"}} {val}')
        for bucket in _GOVERNANCE_SCORE_BUCKETS:
            val = snap["governance_score_buckets"].get(bucket, 0)
            lines.append(
                f'{prefix}_governance_score_bucket_total{{bucket="{bucket}"}} {val}'
            )
        for provider, val in sorted(snap["circuit_breaker_state"].items()):
            lines.append(
                f'{prefix}_circuit_breaker_state{{provider="{provider}"}} {val}'
            )
        return lines


GATEWAY_PROMETHEUS_METRICS = GatewayPrometheusMetrics()


class RequestMetrics:
    """Thread-safe counters owned by one Flask application instance."""

    def __init__(self) -> None:
        self.started_at = time.time()
        self.total_requests = 0
        self.inflight_requests = 0
        self.route_status_totals: dict[tuple[str, str, str], int] = {}
        self.route_latency_ms: dict[tuple[str, str], dict[str, float | int]] = {}
        self._condition = Condition()

    def begin_request(self) -> None:
        with self._condition:
            self.total_requests += 1
            self.inflight_requests += 1

    def record_request(
        self, method: str, route: str, status_code: int, duration_ms: float
    ) -> None:
        status_family = f"{status_code // 100}xx"
        with self._condition:
            self.inflight_requests = max(0, self.inflight_requests - 1)
            status_key = (method.upper(), route, status_family)
            self.route_status_totals[status_key] = (
                self.route_status_totals.get(status_key, 0) + 1
            )
            latency_key = (method.upper(), route)
            latency = self.route_latency_ms.setdefault(
                latency_key,
                {"count": 0, "sum_ms": 0.0, "max_ms": 0.0},
            )
            latency["count"] = int(latency["count"]) + 1
            latency["sum_ms"] = float(latency["sum_ms"]) + max(0.0, duration_ms)
            latency["max_ms"] = max(float(latency["max_ms"]), max(0.0, duration_ms))
            self._condition.notify_all()

    def wait_for_inflight_at_most(self, limit: int, timeout_seconds: float) -> bool:
        """Wait for admitted requests to drain within the shutdown budget."""
        deadline = time.monotonic() + max(0.0, float(timeout_seconds))
        with self._condition:
            while self.inflight_requests > max(0, int(limit)):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(timeout=remaining)
            return True

    def snapshot(self) -> dict:
        with self._condition:
            return {
                "started_at": self.started_at,
                "total": self.total_requests,
                "inflight": self.inflight_requests,
                "route_status_totals": dict(self.route_status_totals),
                "route_latency_ms": {
                    key: value.copy() for key, value in self.route_latency_ms.items()
                },
            }
