"""Compatibility exports and tier metadata derived from the provider manifest."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
import math
from typing import Any

from backend.llm_gateway.provider_manifest import (
    DEFAULT_MODEL_BY_PROVIDER,
    RAW_PROVIDER_MANIFEST,
    SUPPORTED_PROVIDER_TYPES,
    default_model_for_provider,
)

__all__ = [
    "DEFAULT_MODEL_BY_PROVIDER",
    "DEFAULT_SUNSET_WARNING_DAYS",
    "SUPPORTED_PROVIDER_TYPES",
    "default_model_for_provider",
    "ModelTierMetadata",
    "ModelSunsetWarning",
    "ModelEvalCandidate",
    "ParetoTierSelection",
    "MODEL_TIER_METADATA",
    "evaluate_model_sunset_warnings",
    "select_pareto_tier_candidates",
    "OPENAI_LATEST_MODEL",
    "GOOGLE_LATEST_MODEL",
    "OPENAI_PRO_MODEL",
    "OPENAI_STANDARD_MODEL",
    "OPENAI_FAST_MODEL",
    "OPENAI_NANO_MODEL",
    "OPENAI_LONG_CONTEXT_MODEL",
    "OPENAI_RESEARCH_MODEL",
    "GOOGLE_PRIMARY_MODEL",
    "GOOGLE_FAST_MODEL",
]

DEFAULT_SUNSET_WARNING_DAYS = 60
_VALID_TIERS = frozenset({"fast", "standard", "reasoning"})


@dataclass(frozen=True, slots=True)
class ModelTierMetadata:
    """Explicit metadata for logical model tiers without inventing model IDs."""

    tier: str
    intended_workload: str
    latency_slo_profile: str
    openai_alias: str
    google_alias: str
    distinct_model_ids_configured: bool
    note: str


OPENAI_LATEST_MODEL = DEFAULT_MODEL_BY_PROVIDER["openai"]
GOOGLE_LATEST_MODEL = DEFAULT_MODEL_BY_PROVIDER["google"]

# Compatibility aliases currently resolve to each provider's single canonical
# manifest default (`config/provider_manifest.v1.json`); do not invent
# undeclared SKUs here. Use MODEL_TIER_METADATA and manifest `reasoning_effort`
# to distinguish logical tier intent until distinct tier defaults are approved.
OPENAI_PRO_MODEL = OPENAI_LATEST_MODEL
OPENAI_STANDARD_MODEL = OPENAI_LATEST_MODEL
OPENAI_FAST_MODEL = OPENAI_LATEST_MODEL
OPENAI_NANO_MODEL = OPENAI_LATEST_MODEL
OPENAI_LONG_CONTEXT_MODEL = OPENAI_LATEST_MODEL
OPENAI_RESEARCH_MODEL = OPENAI_LATEST_MODEL

GOOGLE_PRIMARY_MODEL = GOOGLE_LATEST_MODEL
GOOGLE_FAST_MODEL = GOOGLE_LATEST_MODEL

MODEL_TIER_METADATA: dict[str, ModelTierMetadata] = {
    "fast": ModelTierMetadata(
        tier="fast",
        intended_workload=(
            "Low-latency classification, routing, and short utility calls"
        ),
        latency_slo_profile="standard",
        openai_alias=OPENAI_FAST_MODEL,
        google_alias=GOOGLE_FAST_MODEL,
        distinct_model_ids_configured=False,
        note=(
            "Currently resolves to each provider's canonical manifest default; "
            "no separate fast-tier default SKU is declared in model_defaults.py."
        ),
    ),
    "standard": ModelTierMetadata(
        tier="standard",
        intended_workload=("General governed synthesis and interactive chat responses"),
        latency_slo_profile="standard",
        openai_alias=OPENAI_STANDARD_MODEL,
        google_alias=GOOGLE_PRIMARY_MODEL,
        distinct_model_ids_configured=False,
        note=(
            "Resolves to each provider's canonical manifest default for standard "
            "single-pass governed workflows."
        ),
    ),
    "reasoning": ModelTierMetadata(
        tier="reasoning",
        intended_workload=(
            "High-stakes multi-step verification, enhanced refinement, "
            "and deep analysis"
        ),
        latency_slo_profile="reasoning",
        openai_alias=OPENAI_PRO_MODEL,
        google_alias=GOOGLE_PRIMARY_MODEL,
        distinct_model_ids_configured=False,
        note=(
            "Currently resolves to each provider's canonical manifest default; "
            "provider adapters apply per-model reasoning_effort from "
            "config/provider_manifest.v1.json."
        ),
    ),
}


@dataclass(frozen=True, slots=True)
class ModelSunsetWarning:
    """Pre-flight lifecycle warning or expiry notice for a manifest model."""

    provider_id: str
    model_id: str
    lifecycle: str
    sunset_at: datetime
    days_remaining: int
    severity: str
    message: str


def _normalize_utc_datetime(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(UTC)
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_sunset_timestamp(value: Any, *, context: str) -> datetime:
    if isinstance(value, datetime):
        return _normalize_utc_datetime(value)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context} sunset_at must be a valid ISO-8601 string")
    raw = value.strip()
    normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{context} sunset_at is invalid ISO-8601: {raw!r}") from exc
    return _normalize_utc_datetime(parsed)


def evaluate_model_sunset_warnings(
    manifest: Mapping[str, Any] | None = None,
    *,
    provider_id: str | None = None,
    model_id: str | None = None,
    now: datetime | None = None,
    warning_window_days: int = DEFAULT_SUNSET_WARNING_DAYS,
) -> list[ModelSunsetWarning]:
    """Return pre-flight warnings for models expiring within ``warning_window_days``.

    Models with ``sunset_at <= now`` emit ``severity="expired"``. Models with
    ``0 < (sunset_at - now) <= warning_window_days`` emit ``severity="warning"``.
    Malformed ``sunset_at`` values fail closed with ``ValueError``.
    """
    if type(warning_window_days) is not int or warning_window_days < 0:
        raise ValueError("warning_window_days must be a non-negative integer")

    source_manifest = RAW_PROVIDER_MANIFEST if manifest is None else manifest
    ref_now = _normalize_utc_datetime(now)
    target_provider = provider_id.strip().lower() if provider_id else None
    target_model = model_id.strip() if model_id else None

    warnings: list[ModelSunsetWarning] = []
    for provider in source_manifest.get("providers") or ():
        pid = str(provider.get("id") or "").strip().lower()
        if target_provider is not None and pid != target_provider:
            continue
        for model in provider.get("models") or ():
            mid = str(model.get("id") or "").strip()
            if target_model is not None and mid != target_model:
                continue
            raw_sunset = model.get("sunset_at")
            if raw_sunset is None:
                continue
            sunset_dt = _parse_sunset_timestamp(
                raw_sunset, context=f"providers[{pid}].models[{mid}]"
            )
            lifecycle = str(model.get("lifecycle") or "unknown").strip().lower()
            remaining_seconds = (sunset_dt - ref_now).total_seconds()
            if remaining_seconds <= 0:
                days_remaining = math.floor(remaining_seconds / 86400)
                warnings.append(
                    ModelSunsetWarning(
                        provider_id=pid,
                        model_id=mid,
                        lifecycle=lifecycle,
                        sunset_at=sunset_dt,
                        days_remaining=days_remaining,
                        severity="expired",
                        message=(
                            f"Model {pid}/{mid} passed sunset_at "
                            f"{sunset_dt.isoformat()} ({days_remaining}d remaining)."
                        ),
                    )
                )
            elif remaining_seconds <= warning_window_days * 86400:
                days_remaining = math.ceil(remaining_seconds / 86400)
                warnings.append(
                    ModelSunsetWarning(
                        provider_id=pid,
                        model_id=mid,
                        lifecycle=lifecycle,
                        sunset_at=sunset_dt,
                        days_remaining=days_remaining,
                        severity="warning",
                        message=(
                            f"Model {pid}/{mid} reaches sunset_at "
                            f"{sunset_dt.isoformat()} in {days_remaining} day(s) "
                            f"(window: {warning_window_days}d)."
                        ),
                    )
                )
    return warnings


@dataclass(frozen=True, slots=True)
class ModelEvalCandidate:
    """Caller-supplied measured eval metrics for Pareto tier selection.

    No hardcoded or fabricated eval metrics live in this module.
    """

    provider_id: str
    model_id: str
    quality_score: float
    cost_usd_per_1k_tokens: float
    latency_p95_ms: float
    eligible: bool = True
    sunset_expired: bool = False

    def __post_init__(self) -> None:
        if not str(self.provider_id).strip() or not str(self.model_id).strip():
            raise ValueError("provider_id and model_id must be non-empty")
        if type(self.quality_score) not in (int, float) or not (
            math.isfinite(self.quality_score) and 0.0 <= self.quality_score <= 1.0
        ):
            raise ValueError("quality_score must be finite and within [0, 1]")
        if type(self.cost_usd_per_1k_tokens) not in (int, float) or not (
            math.isfinite(self.cost_usd_per_1k_tokens)
            and self.cost_usd_per_1k_tokens >= 0.0
        ):
            raise ValueError("cost_usd_per_1k_tokens must be finite and >= 0")
        if type(self.latency_p95_ms) not in (int, float) or not (
            math.isfinite(self.latency_p95_ms) and self.latency_p95_ms > 0.0
        ):
            raise ValueError("latency_p95_ms must be finite and > 0")
        if not isinstance(self.eligible, bool) or not isinstance(
            self.sunset_expired, bool
        ):
            raise ValueError("eligible and sunset_expired must be booleans")


@dataclass(frozen=True, slots=True)
class ParetoTierSelection:
    """Result of ranking eligible model candidates on the quality/cost/latency frontier."""

    tier: str
    selected: ModelEvalCandidate | None
    pareto_frontier: tuple[ModelEvalCandidate, ...]
    ranked_candidates: tuple[ModelEvalCandidate, ...]
    reason: str


def _dominates(a: ModelEvalCandidate, b: ModelEvalCandidate) -> bool:
    no_worse = (
        a.quality_score >= b.quality_score
        and a.cost_usd_per_1k_tokens <= b.cost_usd_per_1k_tokens
        and a.latency_p95_ms <= b.latency_p95_ms
    )
    strictly_better = (
        a.quality_score > b.quality_score
        or a.cost_usd_per_1k_tokens < b.cost_usd_per_1k_tokens
        or a.latency_p95_ms < b.latency_p95_ms
    )
    return no_worse and strictly_better


def select_pareto_tier_candidates(
    tier: str,
    candidates: Sequence[ModelEvalCandidate],
) -> ParetoTierSelection:
    """Select the best non-dominated candidate for ``tier`` from supplied metrics.

    Computes the quality (max), cost (min), and latency (min) Pareto frontier
    exclusively from caller-supplied ``ModelEvalCandidate`` measurements.
    """
    normalized_tier = str(tier or "").strip().lower()
    if normalized_tier not in _VALID_TIERS:
        raise ValueError(
            f"Unsupported tier {tier!r}; expected one of {sorted(_VALID_TIERS)}"
        )

    eligible = [c for c in candidates if c.eligible and not c.sunset_expired]
    if not eligible:
        return ParetoTierSelection(
            tier=normalized_tier,
            selected=None,
            pareto_frontier=(),
            ranked_candidates=(),
            reason="No eligible, non-expired candidates with supplied eval metrics.",
        )

    frontier = [
        candidate
        for idx, candidate in enumerate(eligible)
        if not any(
            other_idx != idx and _dominates(other, candidate)
            for other_idx, other in enumerate(eligible)
        )
    ]

    if normalized_tier == "fast":
        ranked = sorted(
            frontier,
            key=lambda c: (
                c.latency_p95_ms,
                c.cost_usd_per_1k_tokens,
                -c.quality_score,
                c.provider_id,
                c.model_id,
            ),
        )
    elif normalized_tier == "reasoning":
        ranked = sorted(
            frontier,
            key=lambda c: (
                -c.quality_score,
                c.cost_usd_per_1k_tokens,
                c.latency_p95_ms,
                c.provider_id,
                c.model_id,
            ),
        )
    else:
        q_min = min(c.quality_score for c in frontier)
        q_span = max(c.quality_score for c in frontier) - q_min
        c_min = min(c.cost_usd_per_1k_tokens for c in frontier)
        c_span = max(c.cost_usd_per_1k_tokens for c in frontier) - c_min
        l_min = min(c.latency_p95_ms for c in frontier)
        l_span = max(c.latency_p95_ms for c in frontier) - l_min

        def _standard_key(
            c: ModelEvalCandidate,
        ) -> tuple[float, float, float, float, str, str]:
            # Normalized distance to the frontier utopia point (0.0 is best).
            dq = 0.0 if q_span == 0.0 else (1.0 - (c.quality_score - q_min) / q_span)
            dc = 0.0 if c_span == 0.0 else (c.cost_usd_per_1k_tokens - c_min) / c_span
            dl = 0.0 if l_span == 0.0 else (c.latency_p95_ms - l_min) / l_span
            return (
                dq + dc + dl,
                -c.quality_score,
                c.cost_usd_per_1k_tokens,
                c.latency_p95_ms,
                c.provider_id,
                c.model_id,
            )

        ranked = sorted(frontier, key=_standard_key)

    selected = ranked[0]
    return ParetoTierSelection(
        tier=normalized_tier,
        selected=selected,
        pareto_frontier=tuple(ranked),
        ranked_candidates=tuple(ranked),
        reason=(
            f"Selected {selected.provider_id}/{selected.model_id} from "
            f"{len(frontier)} Pareto-optimal candidate(s) for tier '{normalized_tier}'."
        ),
    )
