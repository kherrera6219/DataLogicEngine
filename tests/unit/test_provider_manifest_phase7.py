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
