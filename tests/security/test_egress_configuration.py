"""CR-B6: the effective egress configuration is readable and secret-free."""

from __future__ import annotations

import io
import json
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy.exc import OperationalError

from backend import egress_configuration_cli
from backend.llm_gateway.provider_manifest import PROVIDERS
from backend.llm_gateway.egress_configuration import (
    build_effective_egress_configuration,
    resolve_model_endpoint,
)

URL = "/api/v1/admin/gateway/egress-configuration"
SECRET_KEY = "sk-test-cr-b6-secret-value"
ENDPOINT_SECRET = "endpoint-credential-cr-b6"

# Every provider's key and base-URL variables come from the manifest, so a new
# provider is cleared automatically. A host that sets one (ANTHROPIC_BASE_URL
# is common on developer machines) must not leak into these assertions.
_PROVIDER_ENV = tuple(
    sorted(
        {name for provider in PROVIDERS for name in provider.api_key_environment}
        | {
            provider.base_url_environment
            for provider in PROVIDERS
            if provider.base_url_environment
        }
    )
)

_ENV = (
    *_PROVIDER_ENV,
    "OPENAI_API_KEY",
    "GOOGLE_API_KEY",
    "GEMINI_API_KEY",
    "OPENAI_BASE_URL",
    "GOOGLE_GEMINI_BASE_URL",
    "DLE_EXPERIMENTAL_AIR_GAP",
    "DLE_EXPERIMENTAL_EGRESS_AUDIT",
    "LLM_DEFAULT_PROVIDER",
    "AI_PROVIDER",
)


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    for name in _ENV:
        monkeypatch.delenv(name, raising=False)


def _api_module(app):
    view = app.view_functions["gateway_admin.get_effective_egress_configuration"]
    return sys.modules[view.__module__]


def _owner(app, monkeypatch):
    monkeypatch.setattr(_api_module(app), "current_user_is_owner", lambda: True)


def _add_provider(
    name, provider_type, *, endpoint=None, api_key=SECRET_KEY, active=True
):
    from extensions import db
    from models import LLMProvider

    row = LLMProvider(
        name=name,
        provider_type=provider_type,
        endpoint=endpoint,
        is_active=active,
        priority=10,
    )
    if api_key:
        row.set_api_key(api_key)
    db.session.add(row)
    db.session.commit()
    return row


def _record(provider_type, *, endpoint=None, key=True, name="p"):
    return SimpleNamespace(
        name=name,
        provider_type=provider_type,
        endpoint=endpoint,
        api_key_encrypted=b"ciphertext" if key else None,
    )


# --- access control -------------------------------------------------------


def test_endpoint_requires_authenticated_session(app, client):
    assert client.get(URL).status_code == 401


def test_endpoint_rejects_non_owner(app, authenticated_client, monkeypatch):
    monkeypatch.setattr(_api_module(app), "current_user_is_owner", lambda: False)
    assert authenticated_client.get(URL).status_code == 403


# --- effective configuration ----------------------------------------------


def test_owner_reads_effective_configuration(app, authenticated_client, monkeypatch):
    _owner(app, monkeypatch)
    _add_provider("Primary OpenAI", "openai")

    response = authenticated_client.get(URL)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["source"] == "running_instance"
    assert payload["default_policy"] == "deny"
    assert payload["air_gap"]["state"] == "disabled"
    assert payload["egress_audit"]["state"] == "enabled"
    assert payload["allowed_model_origins"] == ["https://api.openai.com"]
    (entry,) = payload["model_endpoints"]
    assert entry == {
        "source": "database",
        "name": "Primary OpenAI",
        "provider_type": "openai",
        "supported": True,
        "credential_configured": True,
        "origin": "https://api.openai.com",
        "permitted": True,
        "denial_reason": None,
    }


def test_empty_configuration_allows_no_origin(app, authenticated_client, monkeypatch):
    _owner(app, monkeypatch)
    payload = authenticated_client.get(URL).get_json()
    assert payload["allowed_model_origins"] == []
    assert payload["model_endpoints"] == []
    assert payload["default_policy"] == "deny"


def test_endpoint_reflects_runtime_configuration_change(
    app, authenticated_client, monkeypatch
):
    _owner(app, monkeypatch)
    _add_provider("Remote", "openai")
    before = authenticated_client.get(URL).get_json()
    assert before["allowed_model_origins"] == ["https://api.openai.com"]

    _add_provider("Local", "google", endpoint="http://127.0.0.1:11434/")
    monkeypatch.setenv("DLE_EXPERIMENTAL_AIR_GAP", "true")
    after = authenticated_client.get(URL).get_json()

    assert after["air_gap"]["state"] == "enabled"
    assert after["allowed_model_origins"] == ["http://127.0.0.1:11434"]
    by_name = {entry["name"]: entry for entry in after["model_endpoints"]}
    assert by_name["Remote"]["permitted"] is False
    assert by_name["Remote"]["denial_reason"] == "air_gap_requires_loopback_ip"
    assert by_name["Remote"]["origin"] is None
    assert by_name["Local"]["permitted"] is True


def test_output_contains_no_secrets(app, authenticated_client, monkeypatch):
    _owner(app, monkeypatch)
    monkeypatch.setenv("GOOGLE_API_KEY", SECRET_KEY + "-env")
    _add_provider(
        "Credentialed endpoint",
        "openai",
        endpoint=f"https://user:{ENDPOINT_SECRET}@models.example.test/v1",
    )
    _add_provider(
        "Query endpoint",
        "openai",
        endpoint=f"https://models.example.test/v1?key={ENDPOINT_SECRET}",
    )

    response = authenticated_client.get(URL)

    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert SECRET_KEY not in body
    assert ENDPOINT_SECRET not in body
    assert "user:" not in body
    rejected = [
        entry
        for entry in response.get_json()["model_endpoints"]
        if entry["source"] == "database"
    ]
    assert [entry["denial_reason"] for entry in rejected] == [
        "invalid_endpoint",
        "invalid_endpoint",
    ]
    assert all(entry["origin"] is None for entry in rejected)


def test_endpoint_fails_closed_when_providers_cannot_be_read(
    app, authenticated_client, monkeypatch
):
    _owner(app, monkeypatch)

    class _Broken:
        priority = 0

        class query:
            @staticmethod
            def filter_by(**_kwargs):
                raise OperationalError("SELECT", {}, Exception("database is down"))

    monkeypatch.setattr(_api_module(app), "LLMProvider", _Broken)
    response = authenticated_client.get(URL)
    assert response.status_code == 503
    assert "allowed_model_origins" not in response.get_data(as_text=True)


# --- report semantics -----------------------------------------------------


def test_environment_provider_listed_only_when_key_present(monkeypatch):
    assert (
        build_effective_egress_configuration([], egress_audit_enabled=False)[
            "model_endpoints"
        ]
        == []
    )
    monkeypatch.setenv("GEMINI_API_KEY", SECRET_KEY)
    report = build_effective_egress_configuration([], egress_audit_enabled=False)
    (entry,) = report["model_endpoints"]
    assert entry["source"] == "environment"
    assert entry["provider_type"] == "google"
    assert report["allowed_model_origins"] == [
        "https://generativelanguage.googleapis.com"
    ]
    assert SECRET_KEY not in json.dumps(report)


def test_database_record_suppresses_environment_duplicate(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET_KEY)
    report = build_effective_egress_configuration(
        [_record("openai", endpoint="http://127.0.0.1:8000/v1")],
        egress_audit_enabled=False,
    )
    assert [entry["source"] for entry in report["model_endpoints"]] == ["database"]
    assert report["allowed_model_origins"] == ["http://127.0.0.1:8000"]


def test_unsupported_and_keyless_records_are_not_allowed():
    report = build_effective_egress_configuration(
        [_record("mistral"), _record("openai", key=False)],
        egress_audit_enabled=False,
    )
    unsupported, keyless = report["model_endpoints"]
    assert unsupported["supported"] is False
    assert unsupported["denial_reason"] == "unsupported_provider"
    assert keyless["permitted"] is True
    assert keyless["credential_configured"] is False
    assert report["allowed_model_origins"] == []


def test_record_without_key_uses_environment_key_like_gateway(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", SECRET_KEY)
    report = build_effective_egress_configuration(
        [_record("openai", key=False)], egress_audit_enabled=False
    )
    assert report["model_endpoints"][0]["credential_configured"] is True
    assert report["allowed_model_origins"] == ["https://api.openai.com"]


def test_invalid_air_gap_setting_is_reported_and_denies_everything(monkeypatch):
    monkeypatch.setenv("DLE_EXPERIMENTAL_AIR_GAP", "maybe")
    report = build_effective_egress_configuration(
        [_record("openai", endpoint="http://127.0.0.1:8000/v1")],
        egress_audit_enabled=False,
    )
    assert report["air_gap"]["state"] == "invalid"
    assert report["air_gap"]["enabled"] is None
    assert report["model_endpoints"][0]["denial_reason"] == "invalid_air_gap_setting"
    assert report["allowed_model_origins"] == []


@pytest.mark.parametrize(
    ("application_enabled", "environment", "state"),
    [
        (True, "false", "enabled"),
        (False, "false", "disabled"),
        (False, "true", "misconfigured_model_calls_refused"),
        (False, "bogus", "misconfigured_model_calls_refused"),
    ],
)
def test_egress_audit_state_matches_resolver(
    monkeypatch, application_enabled, environment, state
):
    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", environment)
    report = build_effective_egress_configuration(
        [], egress_audit_enabled=application_enabled
    )
    assert report["egress_audit"]["state"] == state


@pytest.mark.parametrize(
    ("provider_type", "configured", "environ"),
    [
        ("openai", None, {}),
        ("openai", None, {"OPENAI_BASE_URL": "http://127.0.0.1:9000/v1"}),
        (
            "openai",
            "http://localhost:8080/v1",
            {"OPENAI_BASE_URL": "http://127.0.0.1:1/"},
        ),
        ("google", None, {}),
        ("google", None, {"GOOGLE_GEMINI_BASE_URL": "http://127.0.0.1:9001/"}),
        ("google", "https://models.example.test/", {}),
        ("anthropic", None, {}),
        ("anthropic", None, {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9002/"}),
        ("anthropic", "https://models.example.test/", {}),
    ],
)
def test_reported_origin_matches_real_provider_policy(
    monkeypatch, provider_type, configured, environ
):
    """The report must agree with the policy the real adapter constructs."""
    from backend.llm_gateway.providers.anthropic import AnthropicProvider
    from backend.llm_gateway.providers.google import GoogleProvider
    from backend.llm_gateway.providers.openai import OpenAIProvider

    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    adapter = {
        "openai": OpenAIProvider,
        "google": GoogleProvider,
        "anthropic": AnthropicProvider,
    }[provider_type]
    provider = adapter(api_key="placeholder-not-used", base_url=configured)

    report = build_effective_egress_configuration(
        [_record(provider_type, endpoint=configured)], egress_audit_enabled=False
    )
    assert report["allowed_model_origins"] == list(provider.egress_policy.origins())
    assert resolve_model_endpoint(provider_type, configured, environ)


# --- CLI ------------------------------------------------------------------


def test_owner_endpoint_and_cli_agree_after_provider_change(
    app, authenticated_client, monkeypatch
):
    from extensions import db

    _owner(app, monkeypatch)
    provider = _add_provider(
        "Local fixture", "anthropic", endpoint="http://127.0.0.1:9002/v1"
    )

    def read_both():
        response = authenticated_client.get(URL)
        assert response.status_code == 200
        out, err = io.StringIO(), io.StringIO()
        status = egress_configuration_cli.run(
            [egress_configuration_cli.FLAG],
            app_factory=lambda: app,
            stdout=out,
            stderr=err,
        )
        assert status == egress_configuration_cli.EXIT_OK
        assert err.getvalue() == ""
        for raw in (response.get_data(as_text=True), out.getvalue()):
            assert SECRET_KEY not in raw
            assert ENDPOINT_SECRET not in raw
        running = response.get_json()
        cli = json.loads(out.getvalue())
        assert running.pop("source") == "running_instance"
        assert cli.pop("source") == "cli"
        assert running == cli
        return running

    before = read_both()
    assert before["allowed_model_origins"] == ["http://127.0.0.1:9002"]
    provider.endpoint = f"https://models.example.test/v1?key={ENDPOINT_SECRET}"
    db.session.commit()
    after = read_both()
    assert after["allowed_model_origins"] == []
    (rejected,) = after["model_endpoints"]
    assert rejected["denial_reason"] == "invalid_endpoint"
    assert rejected["origin"] is None


def test_cli_prints_same_secret_free_report(app):
    _add_provider("CLI OpenAI", "openai", endpoint="http://127.0.0.1:8000/v1")
    out, err = io.StringIO(), io.StringIO()

    status = egress_configuration_cli.run(
        [egress_configuration_cli.FLAG], app_factory=lambda: app, stdout=out, stderr=err
    )

    assert status == egress_configuration_cli.EXIT_OK
    assert err.getvalue() == ""
    report = json.loads(out.getvalue())
    assert report["source"] == "cli"
    assert report["allowed_model_origins"] == ["http://127.0.0.1:8000"]
    assert SECRET_KEY not in out.getvalue()


def test_cli_fails_explicitly_when_providers_unreadable(app, monkeypatch):
    import models

    class _Broken:
        priority = 0

        class query:
            @staticmethod
            def filter_by(**_kwargs):
                raise OperationalError("SELECT", {}, Exception("database is down"))

    monkeypatch.setattr(models, "LLMProvider", _Broken)
    out, err = io.StringIO(), io.StringIO()
    status = egress_configuration_cli.run(
        [], app_factory=lambda: app, stdout=out, stderr=err
    )
    assert status == egress_configuration_cli.EXIT_UNAVAILABLE
    assert out.getvalue() == ""
    assert "unavailable" in err.getvalue()


def test_cli_rejects_unknown_arguments():
    out, err = io.StringIO(), io.StringIO()
    status = egress_configuration_cli.run(["--bogus"], stdout=out, stderr=err)
    assert status == egress_configuration_cli.EXIT_UNAVAILABLE
    assert "usage" in err.getvalue()
