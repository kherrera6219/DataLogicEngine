"""Content-free configuration decisions shared by preflight and startup.

This gate checks declarations. Only runtime startup resolves a secret and only
separate qualification evidence can verify an assurance claim.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from backend.config.settings import parse_bool_flag
from backend.llm_gateway.external_contract import (
    GatewayProfile,
    resolve_gateway_profile,
)
from .startup_contract import (
    RUNTIME_TIMEOUT_DEFAULTS,
    normalize_required_services,
    normalize_runtime_timeouts,
)


def _https_origin(origin: str) -> bool:
    try:
        url = urlsplit(origin)
        return bool(
            url.scheme == "https"
            and url.hostname
            and not url.username
            and not url.password
            and url.port != 0
            and not (url.path or url.query or url.fragment)
            and not any(c.isspace() or c in "*@\\" for c in origin)
        )
    except ValueError:
        return False


def _loopback(host: str) -> bool:
    host = host.strip().lower()
    if host == "localhost":
        return True
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def build_egress_config_digest(
    environ: Mapping[str, str], config: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Return a secret-free CR-B6 effective egress configuration digest.

    Never echoes secret values, endpoint URLs, DSNs, or remote hostnames; only
    boolean presence flags, policy modes, and a deterministic SHA-256 digest.
    """
    settings = config or {}

    def _safe_flag(key: str, default: bool = False) -> bool:
        raw = settings.get(key, environ.get(key))
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return default
        try:
            return parse_bool_flag(raw, default=default)
        except ValueError:
            return False

    try:
        profile_name = resolve_gateway_profile(
            environ.get("DLE_GATEWAY_PROFILE") or "desktop_loopback"
        ).value
    except RuntimeError:
        profile_name = "denied"

    plane = (
        str(
            settings.get(
                "DLE_DATA_PLANE_PROFILE",
                environ.get("DLE_DATA_PLANE_PROFILE", "production"),
            )
        )
        .strip()
        .lower()
    )
    if plane not in {"production", "qualification"}:
        plane = "denied"

    provider_keys = (
        "OPENAI_API_KEY",
        "GOOGLE_API_KEY",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_BASE_URL",
        "GOOGLE_GEMINI_BASE_URL",
        "ANTHROPIC_BASE_URL",
    )
    providers_configured = {
        key.lower(): bool(str(environ.get(key, "")).strip()) for key in provider_keys
    }

    payload: dict[str, Any] = {
        "schema_version": "dle.cr-b6-egress-digest.v1",
        "profile": profile_name,
        "data_plane": plane,
        "air_gap_requested": _safe_flag("DLE_EXPERIMENTAL_AIR_GAP"),
        "egress_audit_requested": _safe_flag("DLE_EXPERIMENTAL_EGRESS_AUDIT"),
        "external_telemetry_requested": _safe_flag("DLE_EXTERNAL_TELEMETRY_ENABLED"),
        "external_telemetry_effective": False,
        "sentry_dsn_present": bool(str(environ.get("SENTRY_DSN", "")).strip()),
        "log_aggregation_host_present": bool(
            str(environ.get("LOG_AGGREGATION_HOST", "")).strip()
        ),
        "oidc_client_id_present": bool(str(environ.get("OIDC_CLIENT_ID", "")).strip()),
        "provider_web_search_enabled": _safe_flag("PROVIDER_WEB_SEARCH_ENABLED", True),
        "providers_configured": providers_configured,
        "release_authorized": False,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return {**payload, "egress_config_sha256": digest}


def assess_production_profile(
    environ: Mapping[str, str], config: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Never echo environment values, file names, endpoints or secret hashes."""
    settings = config or {}
    issues: list[str] = []

    def flag(key: str, default: bool = False, *, effective_key: str = "") -> bool:
        if key not in environ:
            parsed = default
        else:
            raw = environ[key]
            if isinstance(raw, str) and not raw.strip():
                issues.append(f"invalid_boolean:{key}")
                parsed = False
            else:
                try:
                    parsed = parse_bool_flag(raw, default=default)
                except ValueError:
                    issues.append(f"invalid_boolean:{key}")
                    parsed = False
        effective = settings.get(effective_key or key, parsed)
        if not isinstance(effective, bool):
            issues.append(f"invalid_boolean:{key}")
        return effective is True

    if environ.get("FLASK_ENV", "production").lower() != "production" or flag(
        "FLASK_DEBUG"
    ):
        issues.append("production_environment_required")
    desktop = flag("IS_DESKTOP_APP", effective_key="DLE_DESKTOP_MODE")
    try:
        gateway = resolve_gateway_profile(
            environ.get("DLE_GATEWAY_PROFILE") or "desktop_loopback"
        )
        profile = gateway.value
        if desktop != (gateway == GatewayProfile.DESKTOP_LOOPBACK):
            issues.append("gateway_profile_mismatch")
    except RuntimeError:
        profile = "denied"
        issues.append("gateway_profile_denied")
    if not _loopback(environ.get("FLASK_RUN_HOST") or "127.0.0.1"):
        issues.append("loopback_listener_required")
    secure = flag("SESSION_COOKIE_SECURE", True)
    same_site = str(
        settings.get(
            "SESSION_COOKIE_SAMESITE", environ.get("SESSION_COOKIE_SAMESITE", "Strict")
        )
    ).lower()
    if (
        secure == desktop
        or not flag("SESSION_COOKIE_HTTPONLY", True)
        or same_site not in {"lax", "strict"}
    ):
        issues.append("session_policy_invalid")
    raw = settings.get("CORS_ORIGINS", environ.get("CORS_ORIGINS")) or ""
    origins = {
        str(s).strip() for s in (raw.split(",") if isinstance(raw, str) else raw)
    }
    if desktop:
        if (
            flag("TRUST_PROXY_HEADERS")
            or not origins
            or not origins <= {"app://dashboard", "app://-"}
        ):
            issues.append("desktop_origin_policy_invalid")
    else:
        if not origins or not all(_https_origin(item) for item in origins):
            issues.append("explicit_https_origins_required")
        hosts = settings.get("TRUSTED_HOSTS") or environ.get("TRUSTED_HOSTS", "")
        if not str(hosts).strip() or "*" in str(hosts):
            issues.append("explicit_trusted_hosts_required")
    if "*" in str(
        settings.get("DLE_GATEWAY_CORS_ORIGINS")
        or environ.get("DLE_GATEWAY_CORS_ORIGINS", "")
    ):
        issues.append("gateway_origin_policy_invalid")

    driver = (
        str(
            settings.get(
                "DLE_DATA_PLANE_DRIVER", environ.get("DLE_DATA_PLANE_DRIVER", "podman")
            )
        )
        .strip()
        .lower()
    )
    if (
        driver != "podman"
        or settings.get("DLE_START_MANAGED_SERVICES", True) is not True
    ):
        issues.append("production_requires_podman_data_plane")
    plane = (
        str(
            settings.get(
                "DLE_DATA_PLANE_PROFILE",
                environ.get("DLE_DATA_PLANE_PROFILE", "production"),
            )
        )
        .strip()
        .lower()
    )
    if plane not in {"production", "qualification"}:
        plane = "denied"
        issues.append("data_plane_profile_denied")
    services: tuple[str, ...] = ()
    try:
        services = normalize_required_services(
            settings.get("DLE_REQUIRED_SERVICES", environ.get("DLE_REQUIRED_SERVICES")),
            production=True,
        )
    except RuntimeError as exc:
        issues.append(str(exc))
    timeouts: dict[str, float] = {}
    try:
        timeouts = normalize_runtime_timeouts(
            {
                key: settings.get(key, environ.get(key, str(default)))
                for key, default in RUNTIME_TIMEOUT_DEFAULTS.items()
            }
        )
    except RuntimeError as exc:
        issues.append(str(exc))

    if flag("ALLOW_PLAINTEXT_PROD_SECRETS") or not flag(
        "PRODUCTION_VAULT_SECRETS_REQUIRED", True
    ):
        issues.append("production_vault_exception_denied")
    handoff = flag("DLE_DESKTOP_SECRET_HANDOFF")
    sources = {
        "file": environ.get("SESSION_SECRET_FILE")
        or environ.get("SESSION_SECRET_VAULT_FILE"),
        "json_store": environ.get("DLE_SECRET_STORE_JSON"),
        "dpapi": environ.get("SESSION_SECRET_DPAPI_B64")
        or environ.get("SESSION_SECRET_VAULT_DPAPI_B64"),
        "keyring": flag("SECRET_KEYRING_ENABLED"),
        "desktop_handoff" if handoff else "env": environ.get(
            "SESSION_SECRET", ""
        ).strip(),
    }
    declared = [key for key, present in sources.items() if present]
    source = declared[0] if declared else "missing"
    if desktop:
        if (
            declared != ["desktop_handoff"]
            or environ.get("IS_DESKTOP_APP", "").lower() != "true"
        ):
            issues.append("packaged_desktop_secret_handoff_required")
    elif handoff or "env" in declared or not declared:
        issues.append("session_vault_source_required")
    if "DLE_SESSION_SECRET_SOURCE" in settings and (
        settings["DLE_SESSION_SECRET_SOURCE"] != source
        or not settings.get("SECRET_KEY")
    ):
        issues.append("session_secret_source_mismatch")
    if not environ.get("ENCRYPTION_KEK_SECRET", "").strip():
        issues.append("encryption_key_required")
    password = environ.get("ADMIN_PASSWORD", "")
    if environ.get("ADMIN_USERNAME", "").lower() in {
        "admin",
        "administrator",
        "root",
        "test",
        "user",
    } or (password and len(password) < 12):
        issues.append("insecure_admin_credentials")

    # Audit and locality remain experimental in both profiles. No profile
    # accepts external telemetry, manual connector qualification or schema creation.
    requested = {
        "egress_audit": flag("DLE_EXPERIMENTAL_EGRESS_AUDIT"),
        "air_gap": flag("DLE_EXPERIMENTAL_AIR_GAP"),
        "connectors_qualified": flag("DLE_MCP_CONNECTORS_QUALIFIED"),
        "external_telemetry": flag("DLE_EXTERNAL_TELEMETRY_ENABLED"),
        "create_schema": flag(
            "AUTO_CREATE_SCHEMA", effective_key="DLE_INITIALIZE_SCHEMA"
        ),
    }
    for key in ("connectors_qualified", "external_telemetry", "create_schema"):
        if requested[key]:
            issues.append(f"unsupported_production_setting:{key}")
    report = {
        "accepted": not issues,
        "issues": issues,
        "profile": profile,
        "data_plane": plane,
        "services": list(services),
        "timeouts_seconds": timeouts,
        "secure_cookie": secure,
        "same_site": same_site if same_site in {"lax", "strict"} else "invalid",
        "declared_session_source": source,
        "requested": requested,
        "effective": {key: value and not issues for key, value in requested.items()},
        "verified": dict.fromkeys(requested, False),
        "release_authorized": False,
    }
    fingerprint = hashlib.sha256(
        json.dumps(report, sort_keys=True).encode()
    ).hexdigest()
    egress_digest = build_egress_config_digest(environ, config)
    return {
        **report,
        "configuration_sha256": fingerprint,
        "egress_config_sha256": egress_digest["egress_config_sha256"],
    }
