"""OpenAPI parity, legacy prefix gating, and UP-4.3 wire contract checks."""

from __future__ import annotations

from collections import defaultdict
from email.utils import parsedate_to_datetime
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import re

import pytest
import yaml

from app import create_app
from tests._helpers import authenticate_client_session

ROOT = Path(__file__).resolve().parents[2]
DOCS_OPENAPI = ROOT / "docs" / "openapi.yaml"
SDK_OPENAPI = ROOT / "sdk" / "UKG_Python_SDK" / "ukg_sdk" / "data" / "openapi.yaml"
GATEWAY_BASELINE = ROOT / "docs" / "contracts" / "gateway-v1-compatibility.json"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _normalize_flask_path(rule: str) -> str:
    return re.sub(r"<(?:[^:>]+:)?([^>]+)>", r"{\1}", rule)


def _live_v1_operations(flask_app) -> dict[str, set[str]]:
    ops: dict[str, set[str]] = defaultdict(set)
    for rule in flask_app.url_map.iter_rules():
        if not rule.rule.startswith("/api/v1/"):
            continue
        rel = _normalize_flask_path(rule.rule[len("/api/v1") :])
        ops[rel].update(m.lower() for m in (rule.methods - {"HEAD", "OPTIONS"}))
    return dict(ops)


def test_openapi_sdk_copy_sha256_parity():
    assert DOCS_OPENAPI.is_file()
    assert SDK_OPENAPI.is_file()
    assert _sha256(DOCS_OPENAPI) == _sha256(SDK_OPENAPI)


def test_openapi_matches_all_live_v1_routes(app):
    spec = yaml.safe_load(DOCS_OPENAPI.read_text(encoding="utf-8"))
    paths = spec["paths"]
    live = _live_v1_operations(app)
    assert live, "Expected mounted /api/v1/* routes"

    missing_paths = sorted(set(live) - set(paths))
    assert not missing_paths, (
        f"Missing /api/v1 paths in docs/openapi.yaml: {missing_paths}"
    )

    missing_methods: list[tuple[str, str]] = []
    for path, methods in sorted(live.items()):
        for method in sorted(methods):
            if method not in paths[path]:
                missing_methods.append((path, method))
    assert not missing_methods, (
        f"Missing HTTP methods in docs/openapi.yaml: {missing_methods}"
    )


def test_search_v1_mounted_and_legacy_prefixes_off_by_default(
    app, authenticated_client
):
    rules = {rule.rule for rule in app.url_map.iter_rules()}
    assert "/api/v1/search/nodes" in rules
    assert "/api/v1/search/global" in rules
    assert "/api/v1/search/suggest" in rules

    for legacy_prefix in (
        "/api/search/",
        "/api/contextual/",
        "/api/methods",
        "/api/honeycomb/",
    ):
        matches = [
            r for r in rules if r == legacy_prefix or r.startswith(legacy_prefix)
        ]
        assert not matches, f"Legacy prefix mounted by default: {matches}"

    assert authenticated_client.get("/api/search/global?q=test").status_code == 404
    assert authenticated_client.get("/api/contextual/experts").status_code == 404
    assert authenticated_client.get("/api/methods").status_code == 404
    assert (
        authenticated_client.post("/api/honeycomb/generate", json={}).status_code == 404
    )


def test_legacy_prefixes_emit_deprecation_sunset_and_successor_headers(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("DLE_LEGACY_API_PREFIXES", "true")
    monkeypatch.setenv("TESTING", "true")
    monkeypatch.setenv("DLE_TESTING", "true")
    legacy_app = create_app(
        "testing",
        {
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'legacy_up41.db'}",
            "DLE_RUNTIME_ROOT": str(tmp_path / "runtime"),
            "DLE_INITIALIZE_SCHEMA": True,
            "DLE_INITIALIZE_STORES": False,
            "DLE_START_MANAGED_SERVICES": False,
            "DLE_START_BACKGROUND_WORKERS": False,
            "TESTING": True,
            "WTF_CSRF_ENABLED": False,
            "DLE_LEGACY_API_PREFIXES": True,
        },
        start_runtime=False,
    )
    client = legacy_app.test_client()
    with legacy_app.app_context():
        from werkzeug.security import generate_password_hash

        from extensions import db
        from models import User

        db.create_all()
        user = User()
        user.username = "up41-legacy-tester"
        user._email = "up41-legacy@example.com"
        user.password_hash = generate_password_hash("test-password-not-used")
        user.active = True
        db.session.add(user)
        db.session.commit()
        authenticate_client_session(client, user.id)

    search_resp = client.get("/api/search/global?q=a")
    assert search_resp.status_code in {200, 400, 503}
    assert search_resp.headers.get("Deprecation") == "true"
    sunset = search_resp.headers.get("Sunset")
    assert sunset
    assert parsedate_to_datetime(sunset) > datetime(2026, 12, 31, tzinfo=UTC)
    assert (
        '</api/v1/search/global>; rel="successor-version"'
        in search_resp.headers.get("Link", "")
    )

    contextual_resp = client.get("/api/contextual/experts")
    assert contextual_resp.status_code == 501
    assert contextual_resp.headers.get("Deprecation") == "true"
    assert (
        '</api/v1/knowledge>; rel="successor-version"'
        in contextual_resp.headers.get("Link", "")
    )


def test_canonical_envelope_and_deprecations_documented():
    spec = yaml.safe_load(DOCS_OPENAPI.read_text(encoding="utf-8"))
    baseline = json.loads(GATEWAY_BASELINE.read_text(encoding="utf-8"))

    # Canonical envelope present in baseline and OpenAPI schemas.
    assert "canonical_success" in baseline["response_envelope"]
    assert "canonical_error" in baseline["response_envelope"]
    assert (
        "correlation_id"
        in spec["components"]["schemas"]["StandardResponse"]["properties"]
    )

    # v1 wire compatibility preserved while deprecation is documented.
    storage_schema = spec["components"]["schemas"]["GatewayJob"]["properties"][
        "result_storage"
    ]
    assert "minio_ciphertext" in storage_schema["enum"]
    assert "object_store_ciphertext" in storage_schema["description"]
    assert baseline["deprecations"]["result_storage.minio_ciphertext"][
        "replacement_v2"
    ] == ("object_store_ciphertext")
    chat_props = spec["components"]["schemas"]["ChatResponse"]["properties"]
    assert chat_props["confidence_score"]["deprecated"] is True
    assert chat_props["confidence_measurement"]["deprecated"] is True


@pytest.mark.parametrize(
    "endpoint,body",
    [
        ("/api/v1/mcp/servers", ["not-a-dict"]),
        ("/api/v1/mcp/servers", "not-a-dict"),
        ("/api/v1/mcp/clients", ["not-a-dict"]),
        ("/api/v1/mcp/console", ["not-a-dict"]),
        ("/api/v1/mcp/rpc", ["not-a-dict"]),
    ],
)
def test_mcp_routes_reject_non_dict_json_bodies(authenticated_client, endpoint, body):
    response = authenticated_client.post(endpoint, json=body)
    assert response.status_code == 400
    assert response.get_json()["success"] is False


def test_mcp_routes_reject_invalid_semver_and_empty_schemas_and_extra_fields(
    authenticated_client,
):
    bad_client_semver = authenticated_client.post(
        "/api/v1/mcp/clients", json={"name": "agent", "version": "not-semver"}
    )
    assert bad_client_semver.status_code == 400
    assert bad_client_semver.get_json()["code"] == "MCP_VERSION_INVALID"

    bad_server_semver = authenticated_client.post(
        "/api/v1/mcp/servers", json={"name": "srv", "version": "1.0"}
    )
    assert bad_server_semver.status_code == 400
    assert bad_server_semver.get_json()["code"] == "MCP_VERSION_INVALID"

    empty_input_schema = authenticated_client.post(
        "/api/v1/mcp/servers",
        json={"name": "srv", "version": "1.0.0", "input_schema": {}},
    )
    assert empty_input_schema.status_code == 400
    assert empty_input_schema.get_json()["code"] == "MCP_SCHEMA_INVALID"

    empty_tool_schema = authenticated_client.post(
        "/api/v1/mcp/servers",
        json={
            "name": "srv",
            "version": "1.0.0",
            "tools": [{"name": "t1", "inputSchema": {}}],
        },
    )
    assert empty_tool_schema.status_code == 400
    assert empty_tool_schema.get_json()["code"] == "MCP_SCHEMA_INVALID"

    extra_field = authenticated_client.post(
        "/api/v1/mcp/clients",
        json={"name": "agent", "version": "1.0.0", "unexpected_field": True},
    )
    assert extra_field.status_code == 400
    assert extra_field.get_json()["success"] is False
