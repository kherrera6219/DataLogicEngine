"""
Latency SLO baseline evaluation for AI and connector paths.
"""

from __future__ import annotations

import os
from typing import Any, Dict

from backend.llm_gateway.latency_metrics import ai_latency_metrics_snapshot
from backend.mcp_server.connector_metrics import connector_metrics_snapshot
from backend.runtime.metrics import GATEWAY_PROMETHEUS_METRICS, GatewayPrometheusMetrics


def _float_env(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        return float(default)


def _int_env(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return int(default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        return int(default)


def latency_slo_thresholds() -> Dict[str, float]:
    return {
        "ai_p95_ms": _float_env("AI_LATENCY_SLO_P95_MS", 2000.0),
        "ai_p99_ms": _float_env("AI_LATENCY_SLO_P99_MS", 5000.0),
        "connector_p95_ms": _float_env("CONNECTOR_LATENCY_SLO_P95_MS", 1500.0),
        "connector_p99_ms": _float_env("CONNECTOR_LATENCY_SLO_P99_MS", 4000.0),
        "min_samples": float(_int_env("LATENCY_SLO_MIN_SAMPLES", 20)),
    }


def latency_slo_profiles() -> Dict[str, Dict[str, float]]:
    """Return distinct latency SLO targets for standard, enhanced, and reasoning modes."""
    return {
        "standard": {
            "p95_ms": _float_env(
                "AI_LATENCY_SLO_STANDARD_P95_MS",
                _float_env("AI_LATENCY_SLO_P95_MS", 2000.0),
            ),
            "p99_ms": _float_env(
                "AI_LATENCY_SLO_STANDARD_P99_MS",
                _float_env("AI_LATENCY_SLO_P99_MS", 5000.0),
            ),
        },
        "enhanced": {
            "p95_ms": _float_env("AI_LATENCY_SLO_ENHANCED_P95_MS", 15000.0),
            "p99_ms": _float_env("AI_LATENCY_SLO_ENHANCED_P99_MS", 30000.0),
        },
        "reasoning": {
            "p95_ms": _float_env("AI_LATENCY_SLO_REASONING_P95_MS", 30000.0),
            "p99_ms": _float_env("AI_LATENCY_SLO_REASONING_P99_MS", 90000.0),
        },
    }


def evaluate_latency_slos(
    *,
    ai_snapshot: Dict[str, Any] | None = None,
    connector_snapshot: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    thresholds = latency_slo_thresholds()
    profiles = latency_slo_profiles()
    min_samples = int(thresholds["min_samples"])
    ai = ai_snapshot if ai_snapshot is not None else ai_latency_metrics_snapshot()
    connectors = (
        connector_snapshot
        if connector_snapshot is not None
        else connector_metrics_snapshot()
    )

    ai_results: Dict[str, Dict[str, Any]] = {}
    for provider, metrics in {
        "all": ai.get("all", {}),
        **(ai.get("providers", {}) or {}),
    }.items():
        calls = int(metrics.get("calls", 0))
        p95 = float(metrics.get("p95_latency_ms", 0.0))
        p99 = float(metrics.get("p99_latency_ms", 0.0))
        active = calls >= min_samples
        ai_results[provider] = {
            "calls": calls,
            "active": active,
            "p95_violation": bool(active and p95 > thresholds["ai_p95_ms"]),
            "p99_violation": bool(active and p99 > thresholds["ai_p99_ms"]),
        }

    profile_results: Dict[str, Dict[str, Any]] = {}
    ai_profiles = ai.get("profiles", {}) or {}
    for profile_name, target in profiles.items():
        metrics = ai_profiles.get(profile_name, {})
        calls = int(metrics.get("calls", 0))
        p95 = float(metrics.get("p95_latency_ms", 0.0))
        p99 = float(metrics.get("p99_latency_ms", 0.0))
        active = calls >= min_samples
        profile_results[profile_name] = {
            "calls": calls,
            "active": active,
            "p95_target_ms": target["p95_ms"],
            "p99_target_ms": target["p99_ms"],
            "p95_violation": bool(active and p95 > target["p95_ms"]),
            "p99_violation": bool(active and p99 > target["p99_ms"]),
        }

    connector_results: Dict[str, Dict[str, Any]] = {}
    any_p95 = False
    any_p99 = False
    for connector_id, metrics in (connectors or {}).items():
        calls = int(metrics.get("calls", 0))
        p95 = float(metrics.get("p95_latency_ms", 0.0))
        p99 = float(metrics.get("p99_latency_ms", 0.0))
        active = calls >= min_samples
        p95_violation = bool(active and p95 > thresholds["connector_p95_ms"])
        p99_violation = bool(active and p99 > thresholds["connector_p99_ms"])
        any_p95 = any_p95 or p95_violation
        any_p99 = any_p99 or p99_violation
        connector_results[connector_id] = {
            "calls": calls,
            "active": active,
            "p95_violation": p95_violation,
            "p99_violation": p99_violation,
        }

    connector_results["all"] = {
        "calls": int(
            sum(
                int(item.get("calls", 0))
                for item in connector_results.values()
                if isinstance(item, dict) and "calls" in item
            )
        ),
        "active": any(item["active"] for item in connector_results.values()),
        "p95_violation": any_p95,
        "p99_violation": any_p99,
    }

    return {
        "thresholds": thresholds,
        "profiles": profile_results,
        "ai": ai_results,
        "connectors": connector_results,
    }


def latency_slo_prometheus_lines(prefix: str = "datalogicengine") -> list[str]:
    evaluation = evaluate_latency_slos()
    thresholds = evaluation["thresholds"]
    lines = [
        f"# HELP {prefix}_latency_slo_ai_p95_ms_target Configured AI latency SLO p95 threshold in milliseconds.",
        f"# TYPE {prefix}_latency_slo_ai_p95_ms_target gauge",
        f"{prefix}_latency_slo_ai_p95_ms_target {thresholds['ai_p95_ms']:.3f}",
        f"# HELP {prefix}_latency_slo_ai_p99_ms_target Configured AI latency SLO p99 threshold in milliseconds.",
        f"# TYPE {prefix}_latency_slo_ai_p99_ms_target gauge",
        f"{prefix}_latency_slo_ai_p99_ms_target {thresholds['ai_p99_ms']:.3f}",
        f"# HELP {prefix}_latency_slo_connector_p95_ms_target Configured connector latency SLO p95 threshold in milliseconds.",
        f"# TYPE {prefix}_latency_slo_connector_p95_ms_target gauge",
        f"{prefix}_latency_slo_connector_p95_ms_target {thresholds['connector_p95_ms']:.3f}",
        f"# HELP {prefix}_latency_slo_connector_p99_ms_target Configured connector latency SLO p99 threshold in milliseconds.",
        f"# TYPE {prefix}_latency_slo_connector_p99_ms_target gauge",
        f"{prefix}_latency_slo_connector_p99_ms_target {thresholds['connector_p99_ms']:.3f}",
        f"# HELP {prefix}_ai_latency_slo_violation AI latency SLO violation flag (1=violation, 0=within target, NaN=insufficient samples).",
        f"# TYPE {prefix}_ai_latency_slo_violation gauge",
        f"# HELP {prefix}_connector_latency_slo_violation Connector latency SLO violation flag (1=violation, 0=within target, NaN=insufficient samples).",
        f"# TYPE {prefix}_connector_latency_slo_violation gauge",
        f"# HELP {prefix}_ai_profile_latency_slo_violation Profile-specific AI latency SLO violation flag.",
        f"# TYPE {prefix}_ai_profile_latency_slo_violation gauge",
        f"# HELP {prefix}_latency_slo_ai_profile_p95_ms_target Configured profile AI latency SLO p95 target in milliseconds.",
        f"# TYPE {prefix}_latency_slo_ai_profile_p95_ms_target gauge",
        f"# HELP {prefix}_latency_slo_ai_profile_p99_ms_target Configured profile AI latency SLO p99 target in milliseconds.",
        f"# TYPE {prefix}_latency_slo_ai_profile_p99_ms_target gauge",
    ]

    for profile_name, data in sorted(evaluation["profiles"].items()):
        lines.append(
            f'{prefix}_latency_slo_ai_profile_p95_ms_target{{profile="{profile_name}"}} {data["p95_target_ms"]:.3f}'
        )
        lines.append(
            f'{prefix}_latency_slo_ai_profile_p99_ms_target{{profile="{profile_name}"}} {data["p99_target_ms"]:.3f}'
        )
        lines.append(
            f'{prefix}_ai_profile_latency_slo_violation{{profile="{profile_name}",percentile="p95"}} {int(data["p95_violation"]) if data["active"] else "NaN"}'
        )
        lines.append(
            f'{prefix}_ai_profile_latency_slo_violation{{profile="{profile_name}",percentile="p99"}} {int(data["p99_violation"]) if data["active"] else "NaN"}'
        )

    for provider, data in sorted(evaluation["ai"].items()):
        labels = f'{{provider="{provider}",percentile="p95"}}'
        lines.append(
            f"{prefix}_ai_latency_slo_violation{labels} {int(data['p95_violation']) if data['active'] else 'NaN'}"
        )
        labels = f'{{provider="{provider}",percentile="p99"}}'
        lines.append(
            f"{prefix}_ai_latency_slo_violation{labels} {int(data['p99_violation']) if data['active'] else 'NaN'}"
        )

    for connector, data in sorted(evaluation["connectors"].items()):
        labels = f'{{connector="{connector}",percentile="p95"}}'
        lines.append(
            f"{prefix}_connector_latency_slo_violation{labels} {int(data['p95_violation']) if data['active'] else 'NaN'}"
        )
        labels = f'{{connector="{connector}",percentile="p99"}}'
        lines.append(
            f"{prefix}_connector_latency_slo_violation{labels} {int(data['p99_violation']) if data['active'] else 'NaN'}"
        )

    lines.extend(burn_rate_prometheus_lines(prefix=prefix))
    return lines


def _error_budget_rate() -> float:
    target = _float_env("ERROR_BUDGET_SLO_TARGET", 0.999)
    bounded = max(0.0, min(0.999999, target))
    return max(1e-6, 1.0 - bounded)


def evaluate_burn_rate_alerts(
    *,
    error_budget_rate: float | None = None,
    now: float | None = None,
    metrics: GatewayPrometheusMetrics | None = None,
    min_samples: int | None = None,
    provider: str | None = None,
) -> Dict[str, Any]:
    """Evaluate Google SRE multi-window burn-rate alerts from local outcome counters.

    Tiers require BOTH short and long windows to exceed the burn-rate threshold
    and contain at least ``min_samples`` observations before firing.
    """
    budget = (
        max(1e-6, min(1.0, float(error_budget_rate)))
        if error_budget_rate is not None
        else _error_budget_rate()
    )
    required_samples = (
        max(1, int(min_samples))
        if min_samples is not None
        else max(
            1,
            _int_env("BURN_RATE_MIN_SAMPLES", _int_env("LATENCY_SLO_MIN_SAMPLES", 20)),
        )
    )
    collector = metrics if metrics is not None else GATEWAY_PROMETHEUS_METRICS
    tier_specs: tuple[tuple[str, str, float, float, float], ...] = (
        (
            "fast_burn",
            "page",
            _float_env("SLO_FAST_BURN_SHORT_SECONDS", 300.0),
            _float_env("SLO_FAST_BURN_LONG_SECONDS", 3600.0),
            _float_env("SLO_FAST_BURN_THRESHOLD", 14.4),
        ),
        (
            "slow_burn",
            "ticket",
            _float_env("SLO_SLOW_BURN_SHORT_SECONDS", 1800.0),
            _float_env("SLO_SLOW_BURN_LONG_SECONDS", 21600.0),
            _float_env("SLO_SLOW_BURN_THRESHOLD", 6.0),
        ),
    )

    tiers: Dict[str, Dict[str, Any]] = {}
    any_firing = False
    for tier_name, severity, short_seconds, long_seconds, threshold in tier_specs:
        short_stats = collector.window_error_rate(
            short_seconds, provider=provider, now=now
        )
        long_stats = collector.window_error_rate(
            long_seconds, provider=provider, now=now
        )
        short_total = int(short_stats["total"] or 0)
        long_total = int(long_stats["total"] or 0)
        short_rate = short_stats["error_rate"]
        long_rate = long_stats["error_rate"]
        short_burn = (
            float(short_rate) / budget if isinstance(short_rate, (int, float)) else None
        )
        long_burn = (
            float(long_rate) / budget if isinstance(long_rate, (int, float)) else None
        )
        active = short_total >= required_samples and long_total >= required_samples
        firing = bool(
            active
            and short_burn is not None
            and long_burn is not None
            and short_burn >= threshold
            and long_burn >= threshold
        )
        any_firing = any_firing or firing
        tiers[tier_name] = {
            "severity": severity,
            "threshold": threshold,
            "active": active,
            "firing": firing,
            "status": (
                "insufficient_samples" if not active else ("firing" if firing else "ok")
            ),
            "short_window": {
                **short_stats,
                "burn_rate": round(short_burn, 4) if short_burn is not None else None,
            },
            "long_window": {
                **long_stats,
                "burn_rate": round(long_burn, 4) if long_burn is not None else None,
            },
        }

    return {
        "slo_target": round(1.0 - budget, 6),
        "error_budget_rate": budget,
        "min_samples": required_samples,
        "provider": provider or "all",
        "any_firing": any_firing,
        "tiers": tiers,
    }


def burn_rate_prometheus_lines(
    prefix: str = "datalogicengine",
    *,
    error_budget_rate: float | None = None,
    now: float | None = None,
    metrics: GatewayPrometheusMetrics | None = None,
    min_samples: int | None = None,
    provider: str | None = None,
) -> list[str]:
    """Render local Prometheus gauges for multi-window SLO burn-rate alerts."""
    evaluation = evaluate_burn_rate_alerts(
        error_budget_rate=error_budget_rate,
        now=now,
        metrics=metrics,
        min_samples=min_samples,
        provider=provider,
    )
    lines = [
        f"# HELP {prefix}_slo_error_budget_rate Configured error budget rate (1 - SLO target).",
        f"# TYPE {prefix}_slo_error_budget_rate gauge",
        f"{prefix}_slo_error_budget_rate {evaluation['error_budget_rate']:.6f}",
        f"# HELP {prefix}_slo_burn_rate Observed error-budget burn rate per tier and window.",
        f"# TYPE {prefix}_slo_burn_rate gauge",
        f"# HELP {prefix}_slo_burn_rate_alert Multi-window SLO burn-rate alert state (1=firing, 0=ok, NaN=insufficient samples).",
        f"# TYPE {prefix}_slo_burn_rate_alert gauge",
    ]
    for tier_name, data in sorted(evaluation["tiers"].items()):
        for window_name in ("short", "long"):
            window_data = data[f"{window_name}_window"]
            burn_rate = window_data["burn_rate"]
            rendered_rate = f"{burn_rate:.4f}" if burn_rate is not None else "NaN"
            lines.append(
                f'{prefix}_slo_burn_rate{{tier="{tier_name}",window="{window_name}"}} {rendered_rate}'
            )
        rendered_alert = str(int(data["firing"])) if data["active"] else "NaN"
        lines.append(
            f'{prefix}_slo_burn_rate_alert{{tier="{tier_name}",severity="{data["severity"]}"}} {rendered_alert}'
        )
    return lines
