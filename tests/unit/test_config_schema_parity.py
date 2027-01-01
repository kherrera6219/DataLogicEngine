"""Tests for UP-7.3 config schema parity, fail-fast Settings validation, and CR-B6 digest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.config.settings import Settings
from backend.runtime.production_profile import (
    assess_production_profile,
    build_egress_config_digest,
)
from scripts.verify_config_schema_parity import check_parity, main as parity_main

REPO_ROOT = Path(__file__).resolve().parents[2]


def _desktop_env(**changes: str) -> dict[str, str]:
    return {
        "FLASK_ENV": "production",
        "PYTHON_DOTENV_DISABLED": "1",
        "IS_DESKTOP_APP": "true",
        "DLE_DESKTOP_SECRET_HANDOFF": "true",
        "SESSION_SECRET": "synthetic-session-secret-0001",
        "ENCRYPTION_KEK_SECRET": "synthetic-kek-secret-0002",
        "CORS_ORIGINS": "app://dashboard,app://-",
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": "false",
        "DLE_DATA_PLANE_PROFILE": "qualification",
        **changes,
    }


def test_repo_config_schema_parity_passes(capsys):
    assert parity_main(["--check"]) == 0
    output = capsys.readouterr().out
    assert "status=pass" in output
    assert "issues=0" in output


def test_config_schema_parity_detects_helper_leak_doc_drift_and_prohibited_env(
    tmp_path: Path,
):
    (tmp_path / "backend" / "config").mkdir(parents=True)
    (tmp_path / "docs").mkdir(parents=True)

    (tmp_path / "backend" / "config" / "settings.py").write_text(
        'import os\nclass Settings:\n    API_GATEWAY_PORT: int = int(os.getenv("API_GATEWAY_PORT", "5000"))\n',
        encoding="utf-8",
    )
    (tmp_path / ".env.template").write_text(
        "API_GATEWAY_PORT=5000\nSENTRY_DSN=https://leak.example/123\nDLE_EXTERNAL_TELEMETRY_ENABLED=true\n",
        encoding="utf-8",
    )
    (tmp_path / "backend" / "child_environment.py").write_text(
        '_OS_KEYS = frozenset("""PATH API_GATEWAY_PORT MY_API_KEY""".split())\n',
        encoding="utf-8",
    )
    (tmp_path / "docs" / "DEPLOYMENT_HARDENING.md").write_text(
        "Uses `API_GATEWAY_PORT` and `PHANTOM_UNDECLARED_FLAG`.\n",
        encoding="utf-8",
    )

    result = check_parity(tmp_path)
    assert result["status"] == "fail"
    codes = {(item["check"], item["key"]) for item in result["issues"]}
    assert ("child_env_config_leak", "API_GATEWAY_PORT") in codes
    assert ("child_env_secret_pattern", "MY_API_KEY") in codes
    assert ("doc_unknown_config_key", "PHANTOM_UNDECLARED_FLAG") in codes
    assert ("env_template_prohibited_value", "SENTRY_DSN") in codes
    assert ("env_template_prohibited_flag", "DLE_EXTERNAL_TELEMETRY_ENABLED") in codes


def test_settings_validate_fails_fast_naming_keys_only_never_values():
    sentinel = "SUPER_SECRET_SENTINEL_VALUE_98765"
    bad_env = {
        "API_GATEWAY_PORT": sentinel,
        "LLM_DEFAULT_TEMPERATURE": "9.5",
        "LOG_LEVEL": f"INVALID_{sentinel}",
        "IS_DESKTOP_APP": f"maybe_{sentinel}",
        "DEFAULT_PAGE_SIZE": "200",
        "MAX_PAGE_SIZE": "100",
        "SESSION_COOKIE_SAMESITE": "CrossSite",
    }
    with pytest.raises(ValueError) as exc_info:
        Settings.validate(bad_env)

    message = str(exc_info.value)
    assert sentinel not in message
    assert "9.5" not in message
    assert "CrossSite" not in message
    for expected_key in (
        "API_GATEWAY_PORT",
        "LLM_DEFAULT_TEMPERATURE",
        "LOG_LEVEL",
        "IS_DESKTOP_APP",
        "DEFAULT_PAGE_SIZE",
        "SESSION_COOKIE_SAMESITE",
    ):
        assert expected_key in message


def test_settings_validate_accepts_valid_environment():
    result = Settings.validate(
        {
            "API_GATEWAY_PORT": "5000",
            "FRONTEND_PORT": "3000",
            "SESSION_LIFETIME_MINUTES": "30",
            "LLM_DEFAULT_TEMPERATURE": "0.7",
            "UKG_DEFAULT_CONFIDENCE_THRESHOLD": "0.85",
            "DEFAULT_PAGE_SIZE": "25",
            "MAX_PAGE_SIZE": "100",
            "LOG_LEVEL": "INFO",
            "SESSION_COOKIE_SAMESITE": "Lax",
            "IS_DESKTOP_APP": "true",
        }
    )
    assert result["valid"] is True
    assert result["issues"] == []


def test_cr_b6_egress_config_digest_is_secret_free_and_deterministic():
    sentinel_secret = "sk-" + "proj-" + "must-not-appear-in-digest"
    sentinel_dsn = "https://public@ingest.sentry.invalid/42"
    sentinel_host = "syslog.outside.invalid"

    env_a = _desktop_env(
        OPENAI_API_KEY=sentinel_secret,
        SENTRY_DSN=sentinel_dsn,
        LOG_AGGREGATION_HOST=sentinel_host,
    )
    env_b = _desktop_env(
        OPENAI_API_KEY="sk-" + "proj-" + "rotated-different-secret",
        SENTRY_DSN=sentinel_dsn,
        LOG_AGGREGATION_HOST=sentinel_host,
    )
    env_c = _desktop_env(
        OPENAI_API_KEY=sentinel_secret,
        DLE_EXPERIMENTAL_AIR_GAP="true",
    )

    digest_a = build_egress_config_digest(env_a)
    digest_b = build_egress_config_digest(env_b)
    digest_c = build_egress_config_digest(env_c)

    serialized = json.dumps(digest_a)
    assert sentinel_secret not in serialized
    assert sentinel_dsn not in serialized
    assert sentinel_host not in serialized
    assert digest_a["sentry_dsn_present"] is True
    assert digest_a["log_aggregation_host_present"] is True
    assert digest_a["providers_configured"]["openai_api_key"] is True
    assert digest_a["release_authorized"] is False
    assert digest_a["egress_config_sha256"] == digest_b["egress_config_sha256"]
    assert digest_a["egress_config_sha256"] != digest_c["egress_config_sha256"]

    profile = assess_production_profile(env_a)
    assert len(profile["egress_config_sha256"]) == 64
    assert (
        profile["egress_config_sha256"]
        == assess_production_profile(env_b)["egress_config_sha256"]
    )
    assert (
        profile["egress_config_sha256"]
        != assess_production_profile(env_c)["egress_config_sha256"]
    )
    profile_json = json.dumps(profile)
    assert sentinel_secret not in profile_json
    assert sentinel_dsn not in profile_json
    assert sentinel_host not in profile_json
