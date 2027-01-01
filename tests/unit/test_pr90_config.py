"""Offline preflight, startup parity and helper-process isolation."""

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from flask import Flask, session
from redis import Redis

from backend.runtime.production_profile import assess_production_profile
from backend.runtime.podman_data_plane import PodmanDataPlaneManager
from scripts.validate_production_config import main


def _desktop(**changes):
    return {
        "FLASK_ENV": "production",
        "PYTHON_DOTENV_DISABLED": "1",
        "IS_DESKTOP_APP": "true",
        "DLE_DESKTOP_SECRET_HANDOFF": "true",
        "SESSION_SECRET": "synthetic-session-secret",
        "ENCRYPTION_KEK_SECRET": "synthetic-encryption-secret",
        "CORS_ORIGINS": "app://dashboard,app://-",
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": "false",
        "DLE_DATA_PLANE_PROFILE": "qualification",
        **changes,
    }


def _https(**changes):
    return {
        "FLASK_ENV": "production",
        "PYTHON_DOTENV_DISABLED": "1",
        "DLE_GATEWAY_PROFILE": "same_host_gateway",
        "SESSION_SECRET_FILE": "synthetic-no-such-file",
        "ENCRYPTION_KEK_SECRET": "synthetic-encryption-secret",
        "CORS_ORIGINS": "https://synthetic.internal:443",
        "TRUSTED_HOSTS": "synthetic.internal",
        **changes,
    }


@pytest.mark.parametrize(
    ("environ", "reason"),
    [
        (_desktop(), None),
        (
            _desktop(
                DLE_SERVICE_START_TIMEOUT_SECONDS="25",
                DLE_SERVICE_STOP_TIMEOUT_SECONDS="3.5",
            ),
            None,
        ),
        (
            _desktop(DLE_SERVICE_STOP_TIMEOUT_SECONDS="synthetic"),
            "invalid_runtime_timeout:DLE_SERVICE_STOP_TIMEOUT_SECONDS",
        ),
        (
            _desktop(DLE_DRAIN_TIMEOUT_SECONDS="nan"),
            "invalid_runtime_timeout:DLE_DRAIN_TIMEOUT_SECONDS",
        ),
        (_https(), None),
        (
            _desktop(DLE_GATEWAY_PROFILE="private_windows_gateway"),
            "gateway_profile_denied",
        ),
        (_desktop(DLE_GATEWAY_PROFILE="synthetic-secret"), "gateway_profile_denied"),
        (_desktop(FLASK_RUN_HOST="0.0.0.0"), "loopback_listener_required"),
        (_desktop(SESSION_COOKIE_SECURE="true"), "session_policy_invalid"),
        (_https(SESSION_COOKIE_SECURE="false"), "session_policy_invalid"),
        (_https(CORS_ORIGINS="http://localhost"), "explicit_https_origins_required"),
        (
            _https(CORS_ORIGINS="https://x@synthetic.invalid"),
            "explicit_https_origins_required",
        ),
        (
            _desktop(DLE_REQUIRED_SERVICES="redis"),
            "required_services_manifest_mismatch",
        ),
        (
            _desktop(SESSION_SECRET_FILE="synthetic-file"),
            "packaged_desktop_secret_handoff_required",
        ),
        (
            _desktop(DLE_SECRET_STORE_JSON="synthetic-file"),
            "packaged_desktop_secret_handoff_required",
        ),
        (_desktop(SESSION_SECRET=""), "packaged_desktop_secret_handoff_required"),
        (_desktop(ENCRYPTION_KEK_SECRET=""), "encryption_key_required"),
        (_https(SESSION_SECRET_FILE=""), "session_vault_source_required"),
        (_https(SESSION_SECRET="synthetic-plaintext"), "session_vault_source_required"),
        (
            _desktop(ALLOW_PLAINTEXT_PROD_SECRETS="true"),
            "production_vault_exception_denied",
        ),
        (
            _https(PRODUCTION_VAULT_SECRETS_REQUIRED="false"),
            "production_vault_exception_denied",
        ),
        (
            _desktop(DLE_EXTERNAL_TELEMETRY_ENABLED="true"),
            "unsupported_production_setting:external_telemetry",
        ),
        (
            _desktop(DLE_MCP_CONNECTORS_QUALIFIED="true"),
            "unsupported_production_setting:connectors_qualified",
        ),
        (
            _desktop(DLE_EXPERIMENTAL_AIR_GAP="synthetic"),
            "invalid_boolean:DLE_EXPERIMENTAL_AIR_GAP",
        ),
        (
            _desktop(AUTO_CREATE_SCHEMA="true"),
            "unsupported_production_setting:create_schema",
        ),
        (_desktop(DLE_DATA_PLANE_PROFILE="synthetic"), "data_plane_profile_denied"),
    ],
)
def test_offline_validator_matches_disposable_startup(
    monkeypatch, capsys, tmp_path, environ, reason
):
    import app as application

    app = Flask(__name__)
    if environ.get("SESSION_SECRET_FILE") == "synthetic-no-such-file":
        secret_file = tmp_path / "synthetic-secret"
        secret_file.write_text("synthetic-file-only", encoding="utf-8")
        environ = {**environ, "SESSION_SECRET_FILE": str(secret_file)}
    monkeypatch.setattr(os, "environ", environ)
    with monkeypatch.context() as offline:

        def forbidden(*args, **kwargs):
            pytest.fail("Offline profile evaluation attempted I/O")

        offline.setattr("backend.security.secret_resolver._read_secret_file", forbidden)
        offline.setattr(subprocess, "run", forbidden)
        assert main() == int(reason is not None)
    serialized = capsys.readouterr().out
    assert "synthetic" not in serialized
    report = json.loads(serialized)
    assert not report["release_authorized"]
    if reason:
        assert reason in report["issues"]
        with pytest.raises(RuntimeError, match=reason):
            application._configure_application(app, "production", start_runtime=True)
    else:
        application._configure_application(app, "production", start_runtime=True)
        application.validate_production_security(app)
        assert (
            report["declared_session_source"] == app.config["DLE_SESSION_SECRET_SOURCE"]
        )
    assert app.extensions["dle_production_profile"] == report


def test_session_source_priority_is_checked_again_after_resolution():
    env = _https(DLE_SECRET_STORE_JSON="synthetic-other")
    assert assess_production_profile(env)["declared_session_source"] == "file"
    result = assess_production_profile(
        env, {"DLE_SESSION_SECRET_SOURCE": "json_store", "SECRET_KEY": "synthetic"}
    )
    assert result["issues"] == ["session_secret_source_mismatch"]


@pytest.mark.parametrize("primary", ["present", "missing", "empty"])
def test_startup_must_resolve_the_declared_vault_source(
    monkeypatch, tmp_path, capsys, primary
):
    import app as application

    first = tmp_path / "synthetic-primary"
    second = tmp_path / "synthetic-secondary"
    second.write_text(
        json.dumps({"SESSION_SECRET": "synthetic-backup"}), encoding="utf-8"
    )
    if primary != "missing":
        first.write_text(
            "synthetic-first" if primary == "present" else " ", encoding="utf-8"
        )
    env = _https(SESSION_SECRET_FILE=str(first), DLE_SECRET_STORE_JSON=str(second))
    monkeypatch.setattr(os, "environ", env)
    assert main() == 0
    output = capsys.readouterr().out
    assert "synthetic" not in output
    assert json.loads(output)["declared_session_source"] == "file"
    app = Flask(__name__)
    if primary == "present":
        application._configure_application(app, "production", start_runtime=True)
        assert app.secret_key == "synthetic-first"
        assert app.extensions["dle_production_profile"] == json.loads(output)
    else:
        with pytest.raises(RuntimeError, match="^session_secret_source_mismatch$"):
            application._configure_application(app, "production", start_runtime=True)
        decision = app.extensions["dle_production_profile"]
        assert not decision["accepted"]
        assert "synthetic" not in json.dumps(decision)


@pytest.fixture
def session_store(monkeypatch):
    """Share only the synthetic server-side session records within one case."""
    monkeypatch.delenv("SESSION_LIFETIME_MINUTES", raising=False)
    records = {}
    client = Mock(spec=Redis)

    def save(name, value, ex):
        assert ex == 900
        records[name] = value
        return True

    client.set.side_effect = save
    client.get.side_effect = records.get
    client.delete.side_effect = lambda name: int(records.pop(name, None) is not None)
    return client


@pytest.mark.parametrize("identity", ["user_id", "_user_id"])
def test_timed_session_rotation_retires_one_record_and_preserves_state(
    session_store, identity
):
    from backend.security.session_manager import configure_session_manager

    app = Flask(__name__)
    app.secret_key = "synthetic-session"
    configure_session_manager(app, redis_client=session_store)

    @app.get("/fixture")
    def check():
        return {"active": session.get(identity) == "7", "state": session.get("state")}

    client = app.test_client()
    with client.session_transaction() as current:
        current[identity] = "7"
        current["state"] = "preserved"
        original = current.sid
    assert client.get("/fixture").get_json()["active"]
    with client.session_transaction() as current:
        assert current.sid == original
        assert current["last_rotation"]
        expired = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
        current["last_rotation"] = expired
    session_store.delete.assert_not_called()
    previous = client.get_cookie("session").value
    expected = {"active": True, "state": "preserved"}
    assert client.get("/fixture").get_json() == expected
    assert client.get_cookie("session").value != previous
    with client.session_transaction() as current:
        assert current.sid != original
        assert current["last_rotation"] != expired
    assert client.get("/fixture").get_json() == expected
    session_store.delete.assert_called_once_with("session:" + original)
    assert session_store.get("session:" + original) is None


def test_failed_session_deletion_does_not_advance_the_rotation_timer(session_store):
    from backend.security.session_manager import configure_session_manager
    from redis.exceptions import ConnectionError as StoreUnavailable

    app = Flask(__name__)
    app.secret_key = "synthetic-session"
    configure_session_manager(app, redis_client=session_store)
    session_store.delete.side_effect = StoreUnavailable("fixture")
    with app.test_request_context("/fixture"):
        session["_user_id"] = "7"
        expired = (datetime.now(UTC) - timedelta(minutes=6)).isoformat()
        session["last_rotation"] = expired
        original = session.sid
        with pytest.raises(StoreUnavailable):
            app.preprocess_request()
        assert session.sid == original
        assert session["last_rotation"] == expired


@pytest.mark.parametrize("profile", ["desktop", "https"])
def test_production_cookie_and_cache_policy_across_synthetic_key_change(
    monkeypatch, tmp_path, capsys, profile, session_store
):
    import app as application
    from backend.security.security_headers import configure_security_headers
    from backend.security.session_manager import configure_session_manager

    desktop = profile == "desktop"
    base = "http://127.0.0.1" if desktop else "https://synthetic.internal"
    store = tmp_path / "synthetic-vault"

    def configured_app(secret):
        if desktop:
            env = _desktop(SESSION_SECRET=secret)
        else:
            store.write_text(json.dumps({"SESSION_SECRET": secret}), encoding="utf-8")
            env = _https(SESSION_SECRET_FILE="", DLE_SECRET_STORE_JSON=str(store))
        monkeypatch.setattr(os, "environ", env)
        assert main() == 0
        output = capsys.readouterr().out
        assert "synthetic" not in output
        app = Flask(__name__)
        application._configure_application(app, "production", start_runtime=True)
        decision = app.extensions["dle_production_profile"]
        assert decision == json.loads(output)
        assert not decision["release_authorized"]
        assert app.permanent_session_lifetime == timedelta(minutes=30)
        configure_security_headers(app, {"ENV": app.config["ENV"]})
        configure_session_manager(app, redis_client=session_store)
        assert app.permanent_session_lifetime == timedelta(minutes=15)

        @app.post("/api/fixture")
        def set_session():
            session.permanent = True
            session["fixture"] = True
            return {"ok": True}

        @app.get("/api/fixture")
        def check_session():
            active = bool(session.get("fixture"))
            return {"ok": active}, 200 if active else 401

        return app.test_client(), decision

    client, before = configured_app("synthetic-original")
    created = client.post("/api/fixture", base_url=base)
    assert created.status_code == 200
    session_store.set.assert_called_once()
    cookie = SimpleCookie(created.headers["Set-Cookie"])["session"]
    assert cookie["httponly"] and cookie["expires"]
    assert bool(cookie["secure"]) is not desktop
    assert cookie["samesite"] == ("Lax" if desktop else "Strict")
    accepted = client.get("/api/fixture", base_url=base)
    assert accepted.status_code == 200 and accepted.get_json()["ok"]

    domain = "127.0.0.1" if desktop else "synthetic.internal"
    same_key, _ = configured_app("synthetic-original")
    same_key.set_cookie("session", cookie.value, domain=domain)
    assert same_key.get("/api/fixture", base_url=base).status_code == 200
    fresh, after = configured_app("synthetic-replacement")
    assert before == after
    fresh.set_cookie("session", cookie.value, domain=domain)
    rejected = fresh.get("/api/fixture", base_url=base)
    assert rejected.status_code == 401 and not rejected.get_json()["ok"]
    for response in (created, accepted, rejected):
        assert "no-store" in response.cache_control
        policy = response.headers["Content-Security-Policy"].split("; ")
        assert "connect-src 'self'" in policy and "object-src 'none'" in policy
        assert not any("https:" in clause or "*" in clause for clause in policy)


def test_redacted_fingerprint_changes_with_policy_and_never_certifies_experimental_flags():
    base = assess_production_profile(_desktop())
    rotated = assess_production_profile(_desktop(SESSION_SECRET="synthetic-new"))
    assert base["configuration_sha256"] == rotated["configuration_sha256"]
    audit = assess_production_profile(_desktop(DLE_EXPERIMENTAL_EGRESS_AUDIT="true"))
    assert audit["requested"]["egress_audit"] and audit["effective"]["egress_audit"]
    assert not any(audit["verified"].values())
    assert base["configuration_sha256"] != audit["configuration_sha256"]
    denied = assess_production_profile(_desktop(DLE_EXTERNAL_TELEMETRY_ENABLED="true"))
    assert denied["requested"]["external_telemetry"] and not any(
        denied["effective"].values()
    )


def test_disposable_windows_helpers_do_not_inherit_secret_values(monkeypatch, tmp_path):
    from backend.security import windows_acl
    from backend.storage import data_at_rest

    calls = []

    def run(args, **kwargs):
        calls.append(args[0])
        assert kwargs["env"] == {"Path": "bin", "SystemRoot": "Windows"}
        if args[0] == "whoami":
            output = "user,S-1-5-21" if len(args) > 1 else "user"
        elif args[0] == "icacls":
            output = "user S-1-5-18"
        else:
            output = '{"ConversionStatus":1,"ProtectionStatus":1}'
        return subprocess.CompletedProcess(args, 0, output, "")

    monkeypatch.setattr(
        os,
        "environ",
        _desktop(Path="bin", SystemRoot="Windows", PROVIDER_KEY="synthetic-value"),
    )
    monkeypatch.setattr(windows_acl.platform, "system", lambda: "Windows")
    monkeypatch.setattr(subprocess, "run", run)
    assert windows_acl.ensure_restricted_user_acl(tmp_path, required=True)
    assert windows_acl.verify_restricted_user_acl(tmp_path)
    data_at_rest._probe_bitlocker("C:")
    manager = SimpleNamespace(runtime="podman", command_timeout_seconds=15.0)
    PodmanDataPlaneManager._run(manager, ["version"])
    # ensure_restricted_user_acl runs whoami + icacls apply + post-apply verify (whoami x2 + icacls);
    # explicit verify_restricted_user_acl adds whoami x2 + icacls.
    assert calls.count("icacls") == 3 and calls.count("whoami") == 5
    assert calls[-1] == "podman" and calls[-2].endswith("powershell.exe")
