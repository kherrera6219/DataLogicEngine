"""Read-only report of the effective model egress configuration (CR-B6).

The report lets a customer's assessor read, from a running instance, which
model origins the egress guard would permit, whether air-gap mode is on, and
which model endpoints are configured, without reading source.

The report is built from the same inputs the gateway uses when it constructs a
provider client: active, supported ``LLMProvider`` records and the provider
API-key/base-URL environment variables. Each configured endpoint is evaluated
with :meth:`EgressPolicy.for_endpoint`, the same check the provider adapters
run. Evaluation never constructs a client, never opens a connection and never
writes an egress audit event.

Secrets never appear in the report. Endpoints are reduced to their scheme,
host and port; a rejected endpoint is reported only by a fixed reason code,
because its raw text may carry credentials in user-info or a query string.
API keys are represented only by whether one is configured.
"""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from typing import Any

from backend.llm_gateway.provider_manifest import PROVIDERS, normalize_provider_type
from core.security.egress_guard import EgressDenied, EgressPolicy

SCHEMA_VERSION = 1

AIR_GAP_SETTING = "DLE_EXPERIMENTAL_AIR_GAP"
EGRESS_AUDIT_SETTING = "DLE_EXPERIMENTAL_EGRESS_AUDIT"

_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})

# Mirrors the endpoint resolution in ``backend/llm_gateway/providers``. A test
# constructs the real adapters and asserts their guard policy matches this
# table, so a change to either side fails rather than drifting silently.
_ENDPOINT_RESOLUTION: dict[str, tuple[str, str]] = {
    "openai": ("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "google": ("GOOGLE_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/"),
    "anthropic": ("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
}

_AIR_GAP_MESSAGES = frozenset(
    {
        "Air-gap mode requires a loopback IP address for the model endpoint",
    }
)
_INVALID_AIR_GAP_MESSAGE = f"Invalid {AIR_GAP_SETTING} setting"

COVERAGE_NOTICE = (
    "Lists the model endpoint origins the egress guard permits for configured "
    "providers. Loopback-only application services and MCP connector "
    "processes have separate controls and are not listed. Values reflect this "
    "process's configuration when the report was produced."
)


def _flag_state(
    name: str, environ: Mapping[str, str], *, default: str = "false"
) -> dict[str, Any]:
    raw = environ.get(name, default).strip().lower()
    if raw in _TRUE_VALUES:
        enabled: bool | None = True
        state = "enabled"
    elif raw in _FALSE_VALUES:
        enabled = False
        state = "disabled"
    else:
        enabled = None
        state = "invalid"
    return {"setting": name, "state": state, "enabled": enabled, "experimental": True}


def _egress_audit_state(
    application_enabled: bool, environ: Mapping[str, str]
) -> dict[str, Any]:
    """Combine the app's startup audit flag with the live environment value.

    Mirrors ``resolve_model_egress_audit``: an app started with auditing audits
    model calls; an app started without it refuses model calls while the
    environment requests auditing (or holds an invalid value).
    """
    environment = _flag_state(EGRESS_AUDIT_SETTING, environ, default="true")
    if application_enabled:
        state = "enabled"
    elif environment["state"] == "disabled":
        state = "disabled"
    else:
        state = "misconfigured_model_calls_refused"
    return {
        "setting": EGRESS_AUDIT_SETTING,
        "state": state,
        "application_enabled": application_enabled,
        "environment_state": environment["state"],
        "experimental": True,
    }


def resolve_model_endpoint(
    provider_type: str, configured: str | None, environ: Mapping[str, str]
) -> str:
    """Return the endpoint a provider adapter would use for this configuration."""
    base_url_setting, default = _ENDPOINT_RESOLUTION[provider_type]
    return configured or environ.get(base_url_setting) or default


def _evaluate_endpoint(endpoint: str) -> dict[str, Any]:
    """Apply the guard's own endpoint check and describe the outcome safely."""
    try:
        policy = EgressPolicy.for_endpoint(endpoint)
    except EgressDenied as exc:
        message = str(exc)
        if message in _AIR_GAP_MESSAGES:
            reason = "air_gap_requires_loopback_ip"
        elif message == _INVALID_AIR_GAP_MESSAGE:
            reason = "invalid_air_gap_setting"
        else:
            reason = "invalid_endpoint"
        return {"origin": None, "permitted": False, "denial_reason": reason}
    (origin,) = policy.origins()
    return {"origin": origin, "permitted": True, "denial_reason": None}


def _env_key_configured(provider_type: str, environ: Mapping[str, str]) -> bool:
    definition = next(item for item in PROVIDERS if item.id == provider_type)
    return any(environ.get(name) for name in definition.api_key_environment)


def build_effective_egress_configuration(
    provider_records: Iterable[Any],
    *,
    egress_audit_enabled: bool,
) -> dict[str, Any]:
    """Describe the effective model egress boundary for the given providers.

    ``provider_records`` are the active ``LLMProvider`` rows and
    ``egress_audit_enabled`` is the application's startup audit flag. Unsupported
    provider types are listed with ``supported: false`` and never contribute an
    allowed origin, because the gateway cannot build a client for them.
    """
    # The guard reads the process environment directly, so the report does
    # too; an injected mapping could disagree with the guard's decision.
    env = os.environ
    endpoints: list[dict[str, Any]] = []
    present_types: set[str] = set()

    for record in provider_records:
        raw_type = str(getattr(record, "provider_type", "") or "")
        name = str(getattr(record, "name", "") or "")
        try:
            provider_type = normalize_provider_type(raw_type)
        except ValueError:
            endpoints.append(
                {
                    "source": "database",
                    "name": name,
                    "provider_type": raw_type.strip().lower() or None,
                    "supported": False,
                    "credential_configured": bool(
                        getattr(record, "api_key_encrypted", None)
                    ),
                    "origin": None,
                    "permitted": False,
                    "denial_reason": "unsupported_provider",
                }
            )
            continue
        present_types.add(provider_type)
        configured = getattr(record, "endpoint", None)
        if configured is not None and not isinstance(configured, str):
            evaluation = {
                "origin": None,
                "permitted": False,
                "denial_reason": "invalid_endpoint",
            }
        else:
            evaluation = _evaluate_endpoint(
                resolve_model_endpoint(provider_type, configured, env)
            )
        endpoints.append(
            {
                "source": "database",
                "name": name,
                "provider_type": provider_type,
                "supported": True,
                # The gateway falls back to the environment key for a record
                # without a stored key, so either source makes the provider usable.
                "credential_configured": bool(
                    getattr(record, "api_key_encrypted", None)
                )
                or _env_key_configured(provider_type, env),
                **evaluation,
            }
        )

    for definition in PROVIDERS:
        if definition.id in present_types or definition.id not in _ENDPOINT_RESOLUTION:
            continue
        if not _env_key_configured(definition.id, env):
            continue
        endpoints.append(
            {
                "source": "environment",
                "name": definition.id,
                "provider_type": definition.id,
                "supported": True,
                "credential_configured": True,
                **_evaluate_endpoint(resolve_model_endpoint(definition.id, None, env)),
            }
        )

    allowed = sorted(
        {
            entry["origin"]
            for entry in endpoints
            if entry["permitted"] and entry["credential_configured"]
        }
    )
    return {
        "schema_version": SCHEMA_VERSION,
        "default_policy": "deny",
        "air_gap": _flag_state(AIR_GAP_SETTING, env),
        "egress_audit": _egress_audit_state(egress_audit_enabled, env),
        "allowed_model_origins": allowed,
        "model_endpoints": endpoints,
        "scope": "model_http",
        "notice": COVERAGE_NOTICE,
    }
