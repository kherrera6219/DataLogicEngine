"""Unit tests for UP-4.4 config consolidation and UP-4.7 hardening."""

from __future__ import annotations

import importlib
import importlib.util
import json
import os
import subprocess
import warnings
from pathlib import Path
from unittest.mock import patch

import pytest
from flask import Flask, Response

from backend.auth import sso
from backend.config.settings import (
    Settings,
    default_desktop_db_url,
    parse_bool_flag,
)
from backend.runtime.production_profile import assess_production_profile
from backend.truth_engine.truth_gate.opa_policy import OPAPolicyEvaluator
from core.security.egress_guard import EgressDenied

REPO = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("1", True),
        ("true", True),
        ("TRUE", True),
        (" Yes ", True),
        ("on", True),
        (True, True),
        ("0", False),
        ("false", False),
        ("FALSE", False),
        (" no ", False),
        ("OFF", False),
        (False, False),
    ],
)
def test_parse_bool_flag_valid_values(raw, expected):
    assert parse_bool_flag(raw) is expected


def test_parse_bool_flag_defaults_on_none_and_blank():
    assert parse_bool_flag(None, default=False) is False
    assert parse_bool_flag(None, default=True) is True
    assert parse_bool_flag("", default=True) is True
    assert parse_bool_flag("   ", default=False) is False


@pytest.mark.parametrize("bad", ["maybe", "2", "y", "n", 1, 0, ["true"]])
def test_parse_bool_flag_rejects_unexpected_values(bad):
    with pytest.raises(ValueError, match="Invalid boolean flag value"):
        parse_bool_flag(bad)


def test_no_hardcoded_passwords_or_retired_replit_flag_in_config_modules():
    banned = ("ukg-local-neo4j", "ukg_local_pwd", "replit_auth_enabled")
    for rel in (
        "config.py",
        "backend/config.py",
        "backend/config_manager.py",
        "backend/config/settings.py",
    ):
        text = (REPO / rel).read_text(encoding="utf-8")
        for needle in banned:
            assert needle not in text, f"{needle!r} found in {rel}"


def test_quantum_simulation_defaults_false_in_settings():
    assert Settings.UKG_ENABLE_QUANTUM_SIMULATION is False


def test_desktop_db_url_has_no_hardcoded_password(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("UKG_DB_PASSWORD", raising=False)
    monkeypatch.setattr(os, "name", "nt")

    url = default_desktop_db_url()
    assert url == "postgresql://ukg_app@localhost:5432/ukg_local"
    assert "ukg_local_pwd" not in url

    monkeypatch.setenv("UKG_DB_PASSWORD", "operator-supplied")
    assert (
        default_desktop_db_url()
        == "postgresql://ukg_app:operator-supplied@localhost:5432/ukg_local"
    )


def _load_legacy_backend_config_file():
    spec = importlib.util.spec_from_file_location(
        "legacy_backend_config_shim", REPO / "backend" / "config.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_config_shims_emit_deprecation_and_delegate_to_settings(monkeypatch):
    import backend.config_manager as manager_module
    import config as root_config_module

    for mod in (root_config_module, manager_module):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always", DeprecationWarning)
            importlib.reload(mod)
        assert any(issubclass(w.category, DeprecationWarning) for w in caught)

    # backend/config/ package shadows backend/config.py on normal import; load
    # the sibling shim directly to verify its contract.
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", DeprecationWarning)
        api_config_module = _load_legacy_backend_config_file()
    assert any(issubclass(w.category, DeprecationWarning) for w in caught)

    monkeypatch.setattr("dotenv.load_dotenv", lambda *args, **kwargs: False)
    monkeypatch.delenv("NEO4J_PASSWORD", raising=False)
    monkeypatch.delenv("UKG_ENABLE_QUANTUM_SIMULATION", raising=False)
    importlib.reload(root_config_module)
    assert root_config_module.Config.APP_NAME == Settings.APP_NAME
    assert root_config_module.Config.APP_VERSION == Settings.APP_VERSION
    assert root_config_module.Config.QUANTUM_SIMULATION_ENABLED is False
    assert root_config_module.DesktopConfig.NEO4J_PASSWORD is None
    assert root_config_module.DesktopConfig.QUANTUM_SIMULATION_ENABLED is False

    api_cfg = api_config_module.APIConfig()
    assert not hasattr(api_cfg, "replit_auth_enabled")
    assert api_cfg.jwt_expiry_days == Settings.JWT_EXPIRY_DAYS

    manager_module.ConfigManager._instance = None
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("UKG_DB_PASSWORD", raising=False)
    mgr = manager_module.get_config()
    assert mgr.get("ports.api_gateway") == Settings.API_GATEWAY_PORT
    assert "ukg_local_pwd" not in mgr.get("database.url")


def test_production_profile_uses_parse_bool_flag_and_flags_invalid_or_empty():
    report = assess_production_profile(
        {
            "FLASK_ENV": "production",
            "FLASK_DEBUG": "not-a-bool",
            "DLE_EXPERIMENTAL_AIR_GAP": "",
        }
    )
    assert "invalid_boolean:FLASK_DEBUG" in report["issues"]
    assert "invalid_boolean:DLE_EXPERIMENTAL_AIR_GAP" in report["issues"]


def test_opa_subprocess_receives_sanitized_helper_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-leak")
    monkeypatch.setenv("SESSION_SECRET", "session-must-not-leak")
    binary = tmp_path / "opa.exe"
    policy = tmp_path / "truthgate.rego"
    binary.write_bytes(b"test")
    policy.write_text("package datalogicengine.truthgate", encoding="utf-8")

    completed = subprocess.CompletedProcess(
        args=[str(binary)],
        returncode=0,
        stdout=json.dumps(
            {
                "result": [
                    {"expressions": [{"value": {"allow": True, "violations": []}}]}
                ]
            }
        ),
        stderr="",
    )
    with patch(
        "backend.truth_engine.truth_gate.opa_policy.subprocess.run",
        return_value=completed,
    ) as run_mock:
        result = OPAPolicyEvaluator(
            binary_path=str(binary), policy_path=policy
        ).evaluate({"risk_domain": "standard", "overall_confidence": 1.0})

    assert result["allow"] is True
    passed_env = run_mock.call_args.kwargs["env"]
    assert isinstance(passed_env, dict)
    assert "OPENAI_API_KEY" not in passed_env
    assert "SESSION_SECRET" not in passed_env


def test_sso_is_retired_and_fails_closed():
    assert sso.SSO_RETIRED is True

    app = Flask(__name__)
    with app.app_context():
        body, status = sso.login_sso()
        assert status == 501
        assert "not approved" in body

        with pytest.raises(EgressDenied):
            sso.handle_sso_callback()

    app.config["OIDC_CLIENT_ID"] = "client-id"
    with app.app_context():
        with pytest.raises(EgressDenied):
            sso.login_sso()
        with pytest.raises(EgressDenied):
            sso.handle_sso_callback()


def test_app_harden_response_headers_drops_hsts_on_loopback_http_and_tightens_dev_csp():
    from app import _harden_response_headers

    test_app = Flask(__name__)
    test_app.config["ENV"] = "development"

    with test_app.test_request_context("/api/test", base_url="http://127.0.0.1:5000"):
        resp = Response("ok")
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        resp.headers["Content-Security-Policy"] = (
            "script-src 'self' 'unsafe-inline' 'unsafe-eval' *; connect-src 'self' *"
        )
        hardened = _harden_response_headers(resp)
        assert "Strict-Transport-Security" not in hardened.headers
        csp = hardened.headers["Content-Security-Policy"]
        assert "*" not in csp
        assert "'unsafe-eval'" not in csp

    test_app.config["ENV"] = "production"
    with test_app.test_request_context("/api/test", base_url="https://app.example.com"):
        resp = Response("ok")
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        hardened = _harden_response_headers(resp)
        assert hardened.headers["Strict-Transport-Security"] == "max-age=31536000"


def test_app_rate_limit_key_hashes_api_key_and_session():
    from app import _rate_limit_key

    test_app = Flask(__name__)
    raw_key = "dle_secret_api_key_value"
    raw_cookie = "signed-session-cookie-value"

    with test_app.test_request_context(
        "/v1/chat/completions",
        headers={"X-API-Key": raw_key},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        key = _rate_limit_key()
        assert key.startswith("api_key:")
        assert key.endswith("|127.0.0.1")
        assert raw_key not in key

    with test_app.test_request_context(
        "/api/v1/system/capabilities",
        headers={"Authorization": f"Bearer {raw_key}"},
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        bearer_key = _rate_limit_key()
        assert bearer_key == key

    with test_app.test_request_context(
        "/api/v1/system/capabilities",
        headers={"Cookie": f"session={raw_cookie}"},
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
    ):
        sess_key = _rate_limit_key()
        assert sess_key.startswith("session:")
        assert sess_key.endswith("|10.0.0.5")
        assert raw_cookie not in sess_key

    with test_app.test_request_context(
        "/api/v1/health",
        environ_base={"REMOTE_ADDR": "10.0.0.9"},
    ):
        assert _rate_limit_key() == "anon|10.0.0.9"


def test_rate_limit_buckets_are_shared_across_workers_and_scoped_to_the_app():
    from app import _rate_limit_key

    def bucket(key: str | bytes, header: str) -> str:
        worker = Flask(__name__)
        worker.secret_key = key
        value = "session=fixture" if header == "Cookie" else "fixture"
        with worker.test_request_context("/api/test", headers={header: value}):
            return _rate_limit_key().split(":", 1)[1].split("|", 1)[0]

    api_bucket = bucket("worker-fixture", "X-API-Key")
    assert len(api_bucket) == 16
    assert api_bucket == bucket(b"worker-fixture", "X-API-Key")
    assert api_bucket != bucket("other-app", "X-API-Key")
    assert api_bucket != bucket("worker-fixture", "Cookie")
