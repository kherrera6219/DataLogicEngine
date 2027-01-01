"""Compatibility exports and tier metadata derived from the provider manifest."""

from dataclasses import dataclass

from backend.llm_gateway.provider_manifest import (
    DEFAULT_MODEL_BY_PROVIDER,
    SUPPORTED_PROVIDER_TYPES,
    default_model_for_provider,
)

__all__ = [
    "DEFAULT_MODEL_BY_PROVIDER",
    "SUPPORTED_PROVIDER_TYPES",
    "default_model_for_provider",
    "ModelTierMetadata",
    "MODEL_TIER_METADATA",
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
