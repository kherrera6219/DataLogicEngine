"""Canonical provider/model contract shared by backend, UI, tests, and docs."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import json
import math
from pathlib import Path
from typing import Any

from backend.product_version import CONTRACT_VERSIONS


MANIFEST_PATH = (
    Path(__file__).resolve().parents[2] / "config" / "provider_manifest.v1.json"
)
EXPECTED_SCHEMA_VERSION = CONTRACT_VERSIONS["provider_manifest"]


@dataclass(frozen=True, slots=True)
class ProviderModel:
    id: str
    label: str
    minimum_output_tokens: int
    max_output_tokens: int
    max_input_tokens: int
    max_context_tokens: int | None
    reasoning_effort: str | None


@dataclass(frozen=True, slots=True)
class ProviderDefinition:
    id: str
    label: str
    aliases: tuple[str, ...]
    default_model: str
    models: tuple[ProviderModel, ...]
    api_key_environment: tuple[str, ...]
    base_url_environment: str | None
    request_api: str
    native_streaming: bool
    buffered_output: bool
    pricing_status: str
    pricing_reason: str
    pricing_effective_from: str | None = None
    pricing_effective_until: str | None = None
    pricing_web_search_cost_usd: float | None = None

    @property
    def model_ids(self) -> tuple[str, ...]:
        return tuple(model.id for model in self.models)


def _required_text(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"Provider manifest field {field!r} must be non-empty")
    return text


def _optional_iso_timestamp(
    value: Any, field: str
) -> tuple[str | None, datetime | None]:
    if value is None:
        return None, None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            f"Provider manifest field {field!r} must be an ISO-8601 string"
        )
    raw = value.strip()
    normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(
            f"Provider manifest field {field!r} must be a valid ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return raw, parsed.astimezone(UTC)


def _optional_non_negative_float(value: Any, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"Provider manifest field {field!r} must be a number")
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Provider manifest field {field!r} must be a number") from exc
    if not math.isfinite(parsed) or parsed < 0:
        raise ValueError(
            f"Provider manifest field {field!r} must be a finite non-negative number"
        )
    return parsed


def _load_manifest() -> tuple[dict[str, Any], tuple[ProviderDefinition, ...]]:
    raw = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if raw.get("schema_version") != EXPECTED_SCHEMA_VERSION:
        raise ValueError("Unsupported provider manifest schema version")

    providers: list[ProviderDefinition] = []
    claimed_names: set[str] = set()
    for entry in raw.get("providers") or []:
        provider_id = _required_text(entry.get("id"), "providers[].id").lower()
        aliases = tuple(
            _required_text(alias, f"providers[{provider_id}].aliases[]").lower()
            for alias in entry.get("aliases") or []
        )
        names = {provider_id, *aliases}
        if names & claimed_names:
            raise ValueError(
                f"Duplicate provider id or alias: {sorted(names & claimed_names)}"
            )
        claimed_names.update(names)

        models = tuple(
            ProviderModel(
                id=_required_text(
                    model.get("id"), f"providers[{provider_id}].models[].id"
                ),
                label=_required_text(
                    model.get("label"), f"providers[{provider_id}].models[].label"
                ),
                minimum_output_tokens=max(
                    1, int(model.get("minimum_output_tokens") or 1)
                ),
                max_output_tokens=int(model["max_output_tokens"]),
                max_input_tokens=int(model["max_input_tokens"]),
                max_context_tokens=(
                    int(model["max_context_tokens"])
                    if model.get("max_context_tokens") is not None
                    else None
                ),
                reasoning_effort=(
                    str(model["reasoning_effort"]).strip().lower()
                    if model.get("reasoning_effort")
                    else None
                ),
            )
            for model in entry.get("models") or []
        )
        invalid_efforts = {
            model.reasoning_effort
            for model in models
            if model.reasoning_effort
            not in {None, "none", "low", "medium", "high", "xhigh", "max"}
        }
        if invalid_efforts:
            raise ValueError(
                f"Unsupported reasoning effort for {provider_id}: {sorted(invalid_efforts)}"
            )
        if any(
            model.max_output_tokens < model.minimum_output_tokens
            or model.max_input_tokens < 1
            or (
                model.max_context_tokens is not None
                and (
                    model.max_context_tokens <= model.max_output_tokens
                    or model.max_context_tokens > model.max_input_tokens
                )
            )
            for model in models
        ):
            raise ValueError(f"Invalid model token capacities for {provider_id}")
        default_model = _required_text(
            entry.get("default_model"), f"providers[{provider_id}].default_model"
        )
        if default_model not in {model.id for model in models}:
            raise ValueError(
                f"Default model {default_model!r} is not declared for {provider_id}"
            )

        capabilities = entry.get("capabilities") or {}
        pricing = entry.get("pricing") or {}
        effective_from_raw, effective_from_dt = _optional_iso_timestamp(
            pricing.get("effective_from"),
            f"providers[{provider_id}].pricing.effective_from",
        )
        effective_until_raw, effective_until_dt = _optional_iso_timestamp(
            pricing.get("effective_until"),
            f"providers[{provider_id}].pricing.effective_until",
        )
        if (
            effective_from_dt is not None
            and effective_until_dt is not None
            and effective_until_dt < effective_from_dt
        ):
            raise ValueError(
                f"Provider manifest field 'providers[{provider_id}].pricing.effective_until' "
                "must not precede 'effective_from'"
            )
        web_search_cost_usd = _optional_non_negative_float(
            pricing.get("web_search_cost_usd"),
            f"providers[{provider_id}].pricing.web_search_cost_usd",
        )
        providers.append(
            ProviderDefinition(
                id=provider_id,
                label=_required_text(
                    entry.get("label"), f"providers[{provider_id}].label"
                ),
                aliases=aliases,
                default_model=default_model,
                models=models,
                api_key_environment=tuple(
                    _required_text(
                        name, f"providers[{provider_id}].api_key_environment[]"
                    )
                    for name in entry.get("api_key_environment") or []
                ),
                base_url_environment=(
                    str(entry["base_url_environment"]).strip()
                    if entry.get("base_url_environment")
                    else None
                ),
                request_api=_required_text(
                    entry.get("request_api"), f"providers[{provider_id}].request_api"
                ),
                native_streaming=bool(capabilities.get("native_streaming")),
                buffered_output=bool(capabilities.get("buffered_output")),
                pricing_status=_required_text(
                    pricing.get("status"), f"providers[{provider_id}].pricing.status"
                ),
                pricing_reason=_required_text(
                    pricing.get("reason"), f"providers[{provider_id}].pricing.reason"
                ),
                pricing_effective_from=effective_from_raw,
                pricing_effective_until=effective_until_raw,
                pricing_web_search_cost_usd=web_search_cost_usd,
            )
        )

    if not providers:
        raise ValueError("Provider manifest must declare at least one provider")
    return raw, tuple(providers)


RAW_PROVIDER_MANIFEST, PROVIDERS = _load_manifest()
PROVIDERS_BY_ID = {provider.id: provider for provider in PROVIDERS}
PROVIDER_ALIASES = {
    name: provider.id
    for provider in PROVIDERS
    for name in (provider.id, *provider.aliases)
}
SUPPORTED_PROVIDER_TYPES = frozenset(PROVIDERS_BY_ID)
DEFAULT_MODEL_BY_PROVIDER = {
    provider.id: provider.default_model for provider in PROVIDERS
}


def normalize_provider_type(provider_type: str | None) -> str:
    """Return the canonical supported provider id or fail closed."""
    normalized = str(provider_type or "").strip().lower()
    canonical = PROVIDER_ALIASES.get(normalized)
    if canonical is None:
        raise ValueError(f"Unsupported provider: {normalized or '<missing>'}")
    return canonical


def provider_definition(provider_type: str | None) -> ProviderDefinition:
    return PROVIDERS_BY_ID[normalize_provider_type(provider_type)]


def default_model_for_provider(provider_type: str | None) -> str:
    return provider_definition(provider_type).default_model


def validate_provider_model(provider_type: str | None, model: str | None) -> str:
    provider = provider_definition(provider_type)
    selected = str(model or provider.default_model).strip()
    if selected not in provider.model_ids:
        raise ValueError(f"Unsupported model {selected!r} for provider {provider.id}")
    return selected


def provider_model_definition(
    provider_type: str | None,
    model: str | None,
) -> ProviderModel:
    """Return the validated model contract for a supported provider."""
    provider = provider_definition(provider_type)
    selected = validate_provider_model(provider.id, model)
    return next(candidate for candidate in provider.models if candidate.id == selected)
