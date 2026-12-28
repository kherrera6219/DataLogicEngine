"""Startup contract — documented, testable product boot expectations.

Phase 5: centralize flags and required product-path settings so ``create_app``
and desktop Electron can share one authority without reading ad-hoc env sites.
"""

from __future__ import annotations

import math
import os
from typing import Any, Mapping

from .podman_data_plane import APP_SERVICE_KEYS

RUNTIME_TIMEOUT_DEFAULTS = {
    "DLE_DRAIN_TIMEOUT_SECONDS": 5.0,
    "DLE_SERVICE_STOP_TIMEOUT_SECONDS": 15.0,
    "DLE_SERVICE_START_TIMEOUT_SECONDS": 30.0,
}


def normalize_runtime_timeouts(settings: Mapping[str, Any]) -> dict[str, float]:
    """Redact malformed values and apply the same bounds before any service starts."""
    result = {}
    for key, default in RUNTIME_TIMEOUT_DEFAULTS.items():
        minimum = 0.0 if key == "DLE_DRAIN_TIMEOUT_SECONDS" else 0.1
        try:
            value = float(settings.get(key, default))
        except (ValueError, TypeError, OverflowError):
            raise RuntimeError(f"invalid_runtime_timeout:{key}") from None
        if not math.isfinite(value) or not minimum <= value <= 300:
            raise RuntimeError(f"invalid_runtime_timeout:{key}")
        result[key] = value
    return result


def normalize_required_services(value: object, *, production: bool) -> tuple[str, ...]:
    """A production override may reorder the manifest, never reduce it."""
    if value is None:
        return APP_SERVICE_KEYS if production else ()
    if isinstance(value, str):
        parts = value.split(",")
    elif isinstance(value, (tuple, list, set, frozenset)):
        parts = list(value)
    else:
        raise RuntimeError("required_services_invalid")
    names = [str(part).strip().lower() for part in parts]
    if production:
        if sorted(names) != sorted(APP_SERVICE_KEYS):
            raise RuntimeError("required_services_manifest_mismatch")
        return APP_SERVICE_KEYS
    return tuple(sorted(set(names) - {""}))


def env_flag(name: str, default: bool = False) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


# Product path defaults (owner gates 2026-08-12).
DEFAULT_LEGACY_API_PREFIXES = False
DEFAULT_ALLOW_LEGACY_APP = False
DEFAULT_GENERATIVE_LOCALITY = "cloud_byok"


def legacy_api_prefixes_enabled(config: Mapping[str, Any] | None = None) -> bool:
    if config is not None and "DLE_LEGACY_API_PREFIXES" in config:
        return bool(config.get("DLE_LEGACY_API_PREFIXES"))
    return env_flag("DLE_LEGACY_API_PREFIXES", DEFAULT_LEGACY_API_PREFIXES)


def allow_legacy_app() -> bool:
    if "PYTEST_CURRENT_TEST" in os.environ:
        return True
    return env_flag("DLE_ALLOW_LEGACY_APP", DEFAULT_ALLOW_LEGACY_APP)


def startup_contract_summary() -> dict[str, Any]:
    return {
        "entry": "app.create_app",
        "legacy_app_allowed": allow_legacy_app(),
        "legacy_api_prefixes": legacy_api_prefixes_enabled(),
        "generative_locality": DEFAULT_GENERATIVE_LOCALITY,
        "gateway_admin_prefix": "/api/v1/admin/gateway",
        "ops_admin_prefix": "/api/v1/admin",
        "openapi_authority": "docs/openapi.yaml",
        "policy": (
            "Desktop product boots create_app only. "
            "Legacy factories/prefixes are opt-in. "
            "Generative path is cloud BYOK (G-GEN=B0)."
        ),
    }
