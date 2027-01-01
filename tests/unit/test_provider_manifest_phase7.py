from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from backend.llm_gateway.provider_manifest import (
    MANIFEST_PATH,
    PROVIDERS,
    SUPPORTED_PROVIDER_TYPES,
    normalize_provider_type,
    validate_provider_model,
)


ROOT = Path(__file__).resolve().parents[2]


def test_manifest_is_only_provider_model_contract() -> None:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    assert raw["schema_version"] == "provider-manifest.v1"
    assert SUPPORTED_PROVIDER_TYPES == {"openai", "google", "anthropic"}
    assert [provider.id for provider in PROVIDERS] == ["openai", "google", "anthropic"]
    assert all(provider.pricing_status == "unknown" for provider in PROVIDERS)


def test_provider_alias_is_explicit_and_unknown_provider_fails_closed() -> None:
    assert normalize_provider_type("gemini") == "google"
    assert normalize_provider_type("claude") == "anthropic"
    with pytest.raises(ValueError, match="Unsupported provider"):
        normalize_provider_type("mistral")
    with pytest.raises(ValueError, match="Unsupported provider"):
        normalize_provider_type(None)


def test_undeclared_model_fails_closed() -> None:
    assert validate_provider_model("openai", None) == "gpt-6.3-astra"
    with pytest.raises(ValueError, match="Unsupported model"):
        validate_provider_model("openai", "gpt-4")


def test_openai_default_declares_high_reasoning_effort() -> None:
    openai = next(provider for provider in PROVIDERS if provider.id == "openai")
    assert openai.default_model == "gpt-6.3-astra"
    assert openai.models[0].reasoning_effort == "high"


def test_generated_provider_artifacts_are_current() -> None:
    completed = subprocess.run(
        [sys.executable, "scripts/generate_provider_manifest.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_each_provider_lists_its_current_lineup_with_default_first() -> None:
    lineups = {provider.id: provider.model_ids for provider in PROVIDERS}
    assert lineups == {
        "openai": ("gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"),
        "google": (
            "gemini-4-carbon",
            "gemini-4-argon",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.5-flash-lite",
        ),
        "anthropic": (
            "claude-opus-5-5",
            "claude-fable-5-2",
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
        ),
    }
    for provider in PROVIDERS:
        assert provider.model_ids[0] == provider.default_model


def test_claude_models_declare_effort_and_reject_undeclared_ids() -> None:
    anthropic = next(provider for provider in PROVIDERS if provider.id == "anthropic")
    assert anthropic.request_api == "messages"
    assert anthropic.api_key_environment == ("ANTHROPIC_API_KEY",)
    assert {model.id: model.reasoning_effort for model in anthropic.models} == {
        "claude-opus-5-5": "medium",
        "claude-fable-5-2": "high",
        "claude-sonnet-5-5": "high",
        "claude-haiku-5-5": "medium",
    }
    with pytest.raises(ValueError, match="Unsupported model"):
        validate_provider_model("anthropic", "claude-opus-5-5-20260401")


def test_manifest_declares_google_base_url_env_and_optional_pricing_fields() -> None:
    google = next(provider for provider in PROVIDERS if provider.id == "google")
    assert google.base_url_environment == "GOOGLE_GEMINI_BASE_URL"
    for provider in PROVIDERS:
        assert provider.pricing_effective_from is None
        assert provider.pricing_effective_until is None
        assert provider.pricing_web_search_cost_usd is None


def test_pricing_metadata_time_bounds_and_g09_guidance(monkeypatch) -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from backend.llm_gateway.provider_budget import (
        ProviderBudgetPolicy,
        evaluate_pricing_metadata,
    )

    now = datetime(2026, 12, 31, tzinfo=UTC)
    assert (
        evaluate_pricing_metadata(
            {
                "status": "available",
                "effective_from": "2026-01-01T00:00:00Z",
                "effective_until": "2027-01-01T00:00:00Z",
                "web_search_cost_usd": 0.01,
            },
            now=now,
            web_search=True,
        ).usable
        is True
    )
    assert (
        evaluate_pricing_metadata(
            {
                "status": "available",
                "effective_from": "2027-01-01T00:00:00Z",
            },
            now=now,
        ).usable
        is False
    )
    assert (
        evaluate_pricing_metadata(
            {
                "status": "available",
                "effective_until": "2026-01-01T00:00:00Z",
            },
            now=now,
        ).usable
        is False
    )
    assert (
        evaluate_pricing_metadata(
            {
                "status": "available",
                "effective_from": "2026-01-01T00:00:00Z",
                "effective_until": "2027-01-01T00:00:00Z",
                "web_search_cost_usd": None,
            },
            now=now,
            web_search=True,
        ).usable
        is False
    )
    assert (
        evaluate_pricing_metadata(
            {"status": "available", "web_search_cost_usd": True},
            now=now,
            web_search=True,
        ).usable
        is False
    )

    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "10.0")
    context = SimpleNamespace(
        request=SimpleNamespace(
            mode="standard",
            constraints={},
            metadata={},
            user_id=None,
            session_id=None,
        ),
        provider_call_count=0,
    )
    decision = ProviderBudgetPolicy(None).evaluate(
        context=context,
        projected_input_tokens=10,
        projected_output_tokens=10,
        projected_cost_usd=None,
    )
    assert decision.allowed is False
    assert decision.code == "MONTHLY_SPEND_USD_PRICE_UNKNOWN"
    assert "AI_MODEL_PRICING_USD_PER_1K" in decision.message
    assert "effective_from" in decision.message
    assert "effective_until" in decision.message
    assert "web_search_cost_usd" in decision.message
    assert "AI_PROVIDER_SPEND_USD_PER_MONTH" in decision.message


def test_model_defaults_expose_tier_metadata_without_invented_models() -> None:
    from backend.llm_gateway.model_defaults import (
        GOOGLE_LATEST_MODEL,
        MODEL_TIER_METADATA,
        OPENAI_LATEST_MODEL,
    )

    assert set(MODEL_TIER_METADATA) == {"fast", "standard", "reasoning"}
    for tier in ("fast", "standard", "reasoning"):
        meta = MODEL_TIER_METADATA[tier]
        assert meta.openai_alias == OPENAI_LATEST_MODEL
        assert meta.google_alias == GOOGLE_LATEST_MODEL
        assert meta.distinct_model_ids_configured is False


def test_manifest_models_declare_lifecycle_and_sunset_at() -> None:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    total_models = 0
    for provider in raw["providers"]:
        for model in provider["models"]:
            total_models += 1
            assert model["lifecycle"] == "active"
            assert "sunset_at" in model
            assert model["sunset_at"] is None
    assert total_models == 13


def test_model_sunset_warnings_deterministic_window_and_expiry() -> None:
    from datetime import UTC, datetime

    from backend.llm_gateway.model_defaults import evaluate_model_sunset_warnings

    now = datetime(2027, 1, 1, 0, 0, 0, tzinfo=UTC)
    assert evaluate_model_sunset_warnings(now=now) == []

    synthetic_manifest = {
        "providers": [
            {
                "id": "openai",
                "models": [
                    {
                        "id": "soon-model",
                        "lifecycle": "deprecated",
                        "sunset_at": "2027-02-15T00:00:00Z",
                    },
                    {
                        "id": "boundary-60d",
                        "lifecycle": "deprecated",
                        "sunset_at": "2027-03-02T00:00:00Z",
                    },
                    {
                        "id": "far-model",
                        "lifecycle": "active",
                        "sunset_at": "2027-04-01T00:00:00Z",
                    },
                    {
                        "id": "expired-model",
                        "lifecycle": "retired",
                        "sunset_at": "2026-12-31T12:00:00Z",
                    },
                ],
            }
        ]
    }
    warnings = evaluate_model_sunset_warnings(synthetic_manifest, now=now)
    by_id = {w.model_id: w for w in warnings}
    assert set(by_id) == {"soon-model", "boundary-60d", "expired-model"}
    assert by_id["soon-model"].severity == "warning"
    assert by_id["soon-model"].days_remaining == 45
    assert by_id["boundary-60d"].severity == "warning"
    assert by_id["boundary-60d"].days_remaining == 60
    assert by_id["expired-model"].severity == "expired"
    assert by_id["expired-model"].days_remaining < 0

    filtered = evaluate_model_sunset_warnings(
        synthetic_manifest,
        provider_id="openai",
        model_id="soon-model",
        now=now,
    )
    assert [w.model_id for w in filtered] == ["soon-model"]

    with pytest.raises(ValueError, match="invalid ISO-8601"):
        evaluate_model_sunset_warnings(
            {
                "providers": [
                    {
                        "id": "openai",
                        "models": [{"id": "bad", "sunset_at": "not-a-date"}],
                    }
                ]
            },
            now=now,
        )


def test_pricing_updated_at_staleness_warning_g09() -> None:
    from datetime import UTC, datetime

    from backend.llm_gateway.provider_budget import evaluate_pricing_staleness

    now = datetime(2027, 4, 1, 0, 0, 0, tzinfo=UTC)

    missing = evaluate_pricing_staleness({}, now=now)
    assert missing.stale is True
    assert missing.code == "PRICING_UPDATED_AT_MISSING"
    assert missing.policy_ref == "G09"

    invalid = evaluate_pricing_staleness({"pricing_updated_at": "yesterday"}, now=now)
    assert invalid.stale is True
    assert invalid.code == "PRICING_UPDATED_AT_INVALID"

    future = evaluate_pricing_staleness(
        {"pricing_updated_at": "2027-04-02T00:00:00Z"}, now=now
    )
    assert future.stale is True
    assert future.code == "PRICING_UPDATED_AT_FUTURE"

    stale = evaluate_pricing_staleness(
        {"pricing_updated_at": "2026-12-01T00:00:00Z"}, now=now, max_age_days=90
    )
    assert stale.stale is True
    assert stale.code == "PRICING_STALE"
    assert stale.age_days == 121
    assert "G09" in stale.reason

    current = evaluate_pricing_staleness(
        {"pricing_updated_at": "2027-03-01T00:00:00Z"}, now=now, max_age_days=90
    )
    assert current.stale is False
    assert current.code == "PRICING_CURRENT"
    assert current.age_days == 31


def test_pareto_tier_selection_ranks_only_supplied_eligible_candidates() -> None:
    from backend.llm_gateway.model_defaults import (
        ModelEvalCandidate,
        select_pareto_tier_candidates,
    )

    candidates = [
        ModelEvalCandidate(
            provider_id="google",
            model_id="fast-candidate",
            quality_score=0.80,
            cost_usd_per_1k_tokens=0.001,
            latency_p95_ms=150.0,
        ),
        ModelEvalCandidate(
            provider_id="openai",
            model_id="balanced-candidate",
            quality_score=0.92,
            cost_usd_per_1k_tokens=0.005,
            latency_p95_ms=400.0,
        ),
        ModelEvalCandidate(
            provider_id="anthropic",
            model_id="reasoning-candidate",
            quality_score=0.98,
            cost_usd_per_1k_tokens=0.020,
            latency_p95_ms=1200.0,
        ),
        ModelEvalCandidate(
            provider_id="openai",
            model_id="dominated-candidate",
            quality_score=0.85,
            cost_usd_per_1k_tokens=0.010,
            latency_p95_ms=600.0,
        ),
        ModelEvalCandidate(
            provider_id="google",
            model_id="expired-candidate",
            quality_score=0.99,
            cost_usd_per_1k_tokens=0.0001,
            latency_p95_ms=10.0,
            sunset_expired=True,
        ),
    ]

    fast = select_pareto_tier_candidates("fast", candidates)
    assert fast.selected is not None
    assert fast.selected.model_id == "fast-candidate"
    assert {c.model_id for c in fast.pareto_frontier} == {
        "fast-candidate",
        "balanced-candidate",
        "reasoning-candidate",
    }

    reasoning = select_pareto_tier_candidates("reasoning", candidates)
    assert reasoning.selected is not None
    assert reasoning.selected.model_id == "reasoning-candidate"

    standard = select_pareto_tier_candidates("standard", candidates)
    assert standard.selected is not None
    assert standard.selected.model_id == "balanced-candidate"

    empty = select_pareto_tier_candidates("fast", [])
    assert empty.selected is None
    assert empty.pareto_frontier == ()

    with pytest.raises(ValueError, match="Unsupported tier"):
        select_pareto_tier_candidates("ultra", candidates)
