"""UP-7.12 multi-surface API contract parity checks.

Covers contract parity across all four exposed surfaces without opening any
outbound network destinations or adding unapproved dependencies:

1. OpenAPI (`docs/openapi.yaml` and Python SDK bundled copy)
2. GraphQL schema introspection (`backend/graphql_schema.py`)
3. Socket.IO event contract (`backend/websocket.py`)
4. Desktop IPC capability & replay protection (`backend/security/desktop_*.py`)
5. Gateway compatibility baseline (`docs/contracts/gateway-v1-compatibility.json`)

Note: Property-based OpenAPI fuzzing via ``schemathesis`` is opt-in through
``RUN_SCHEMATHESIS=1`` in ``tests/contract/test_api_contract.py``; it is not
enabled by default in ``.github/workflows/ci.yml`` and no extra dependency is
added here.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

import pytest
import yaml

from backend import graphql_schema
from backend import websocket as ws
from backend.security.desktop_local_auth import (
    _CONSUMED_REQUEST_NONCES,
    _CONSUMED_REQUEST_NONCES_LOCK,
    build_desktop_ipc_signature,
    verify_desktop_ipc_signature,
)

ROOT = Path(__file__).resolve().parents[2]
DOCS_OPENAPI_PATH = ROOT / "docs" / "openapi.yaml"
SDK_OPENAPI_PATH = ROOT / "sdk" / "UKG_Python_SDK" / "ukg_sdk" / "data" / "openapi.yaml"
COMPAT_BASELINE_PATH = ROOT / "docs" / "contracts" / "gateway-v1-compatibility.json"
GRAPHQL_SOURCE_PATH = ROOT / "backend" / "graphql_schema.py"
WEBSOCKET_SOURCE_PATH = ROOT / "backend" / "websocket.py"
DESKTOP_IPC_SOURCE_PATH = ROOT / "backend" / "security" / "desktop_ipc.py"

REQUIRED_PROVIDERS = frozenset({"openai", "google", "anthropic"})
REQUIRED_OPENAPI_V1_PATHS = (
    "/gateway/chat",
    "/gateway/chat/stream",
    "/gateway/capabilities",
    "/gateway/runs",
    "/gateway/traces/{run_id}",
    "/truth/gate/evaluate",
    "/ka/algorithms",
    "/search/global",
)
EXPECTED_GRAPHQL_QUERY_FIELDS = frozenset(
    {
        "me",
        "nodes",
        "node",
        "edges",
        "simulations",
        "simulation",
        "traces",
        "trace",
        "nodeCount",
        "edgeCount",
        "simulationCount",
    }
)
EXPECTED_SOCKETIO_INBOUND_EVENTS = frozenset(
    {
        "connect",
        "disconnect",
        "join",
        "leave",
        "join_run_room",
        "leave_run_room",
        "subscribe_simulation",
        "chat_message",
    }
)
EXPECTED_SOCKETIO_OUTBOUND_EVENTS = frozenset(
    {
        "connected",
        "joined",
        "subscribed",
        "simulation_progress",
        "simulation_complete",
        "trace_stage_update",
        "notification",
        "chat_response",
        "error",
    }
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict), f"Expected YAML mapping in {path}"
    return data


def _registered_socketio_events(source: str) -> tuple[set[str], set[str]]:
    tree = ast.parse(source)
    inbound: set[str] = set()
    outbound: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr == "on_event":
            if (
                node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                inbound.add(node.args[0].value)
        elif (
            isinstance(func, ast.Name)
            and func.id == "emit"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            outbound.add(node.args[0].value)
        elif (
            isinstance(func, ast.Attribute)
            and func.attr == "emit"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            outbound.add(node.args[0].value)
    return inbound, outbound


# ---------------------------------------------------------------------------
# 1. OpenAPI surface
# ---------------------------------------------------------------------------


def test_openapi_surface_parity_version_routes_and_providers() -> None:
    assert DOCS_OPENAPI_PATH.is_file()
    assert SDK_OPENAPI_PATH.is_file()
    assert _sha256(DOCS_OPENAPI_PATH) == _sha256(SDK_OPENAPI_PATH)

    spec = _load_yaml(DOCS_OPENAPI_PATH)
    openapi_version = str(spec.get("openapi", ""))
    assert re.fullmatch(r"3\.\d+\.\d+", openapi_version), (
        f"Expected OpenAPI 3.x version, got {openapi_version!r}"
    )

    info_version = str(spec.get("info", {}).get("version", ""))
    assert re.fullmatch(r"\d+\.\d+\.\d+", info_version), (
        f"Expected semver info.version, got {info_version!r}"
    )

    server_urls = [s.get("url", "") for s in spec.get("servers", [])]
    assert any(str(url).endswith("/api/v1") for url in server_urls), (
        f"Expected /api/v1 server URL in {server_urls}"
    )

    paths = spec["paths"]
    missing = [p for p in REQUIRED_OPENAPI_V1_PATHS if p not in paths]
    assert not missing, f"Missing required OpenAPI /api/v1 paths: {missing}"

    schemas = spec["components"]["schemas"]
    provider_enums = {
        "ChatRequest.provider": schemas["ChatRequest"]["properties"]["provider"][
            "enum"
        ],
        "ClientKeyCreate.allowed_providers": schemas["ClientKeyCreate"]["properties"][
            "allowed_providers"
        ]["items"]["enum"],
        "AISettings.preferred_provider": schemas["AISettings"]["properties"][
            "preferred_provider"
        ]["enum"],
        "/gateway/keys.post.provider": paths["/gateway/keys"]["post"]["requestBody"][
            "content"
        ]["application/json"]["schema"]["properties"]["provider"]["enum"],
    }
    for name, values in provider_enums.items():
        assert REQUIRED_PROVIDERS.issubset(values), (
            f"{name} missing providers: {REQUIRED_PROVIDERS - set(values)}"
        )

    # v1 aliases must remain intact until owner-gated v2 removal (OG-06).
    storage_enum = schemas["GatewayJob"]["properties"]["result_storage"]["enum"]
    assert "minio_ciphertext" in storage_enum
    chat_props = schemas["ChatResponse"]["properties"]
    assert "governance_score" in chat_props
    assert chat_props["confidence_score"]["deprecated"] is True
    assert chat_props["confidence_measurement"]["deprecated"] is True


# ---------------------------------------------------------------------------
# 2. GraphQL schema introspection surface
# ---------------------------------------------------------------------------


def test_graphql_schema_introspection_and_no_error_leakage() -> None:
    gql_schema = graphql_schema.schema.graphql_schema
    query_type = gql_schema.query_type
    assert query_type is not None
    assert EXPECTED_GRAPHQL_QUERY_FIELDS.issubset(query_type.fields.keys())

    mutation_type = gql_schema.mutation_type
    assert mutation_type is not None
    assert "createSimulation" in mutation_type.fields

    trace_run_type = gql_schema.type_map.get("TraceRunType")
    assert trace_run_type is not None
    gov_field = trace_run_type.fields["governanceScore"]
    assert gov_field.deprecation_reason is None
    conf_field = trace_run_type.fields["confidence"]
    assert conf_field.deprecation_reason is not None
    assert "governance_score" in conf_field.deprecation_reason

    source = GRAPHQL_SOURCE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # Zero bare `except Exception` handlers in GraphQL surface.
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            if node.type is None:
                pytest.fail("Bare except clause found in backend/graphql_schema.py")
            if isinstance(node.type, ast.Name) and node.type.id == "Exception":
                pytest.fail("except Exception found in backend/graphql_schema.py")

    # No str(e)/str(exc) interpolation passed directly into GraphQLError / _graphql_error.
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func_name = (
            node.func.id
            if isinstance(node.func, ast.Name)
            else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
        )
        if func_name not in {"GraphQLError", "_graphql_error"}:
            continue
        call_src = ast.unparse(node)
        assert "str(e)" not in call_src and "str(exc)" not in call_src, (
            f"Raw exception string leaked in GraphQL error: {call_src}"
        )

    assert "api_login_required" in source
    assert "_require_authenticated_user" in source


# ---------------------------------------------------------------------------
# 3. Socket.IO event contract surface
# ---------------------------------------------------------------------------


def test_socketio_event_contract_and_nonce_replay_guard() -> None:
    source = WEBSOCKET_SOURCE_PATH.read_text(encoding="utf-8")
    inbound, outbound = _registered_socketio_events(source)

    assert EXPECTED_SOCKETIO_INBOUND_EVENTS.issubset(inbound), (
        f"Missing Socket.IO inbound handlers: {EXPECTED_SOCKETIO_INBOUND_EVENTS - inbound}"
    )
    assert EXPECTED_SOCKETIO_OUTBOUND_EVENTS.issubset(outbound), (
        f"Missing Socket.IO outbound events: {EXPECTED_SOCKETIO_OUTBOUND_EVENTS - outbound}"
    )
    assert "governed_path_required" in source
    assert "CORS_ORIGINS must be explicitly configured in production" in source
    assert "DESKTOP_WEBSOCKET_IPC_CAPABILITY" in source

    nonce = f"contract-ws-nonce-{time.time_ns()}"
    with ws._state_lock:
        ws._CONSUMED_IPC_NONCES.pop(nonce, None)
    try:
        assert ws._consume_ipc_nonce(nonce) is True
        assert ws._consume_ipc_nonce(nonce) is False
    finally:
        with ws._state_lock:
            ws._CONSUMED_IPC_NONCES.pop(nonce, None)


# ---------------------------------------------------------------------------
# 4. Desktop IPC contract surface
# ---------------------------------------------------------------------------


def test_desktop_ipc_signature_and_replay_protection(monkeypatch) -> None:
    # This contract uses the process-local cache isolated below.
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    secret = "contract-test-install-secret"
    timestamp = str(int(time.time()))
    nonce = f"ipc-contract-{time.time_ns()}"
    capability = "websocket"
    method = "GET"
    full_path = "/socket.io/?EIO=4&transport=websocket"

    sig = build_desktop_ipc_signature(
        method=method,
        full_path=full_path,
        timestamp=timestamp,
        capability=capability,
        install_secret=secret,
        request_nonce=nonce,
    )

    # Missing nonce rejected in production desktop mode.
    ok_missing_nonce, reason_missing = verify_desktop_ipc_signature(
        method=method,
        full_path=full_path,
        timestamp=timestamp,
        capability=capability,
        signature=sig,
        install_secret=secret,
        request_nonce="",
    )
    assert ok_missing_nonce is False
    assert "nonce required" in reason_missing.lower()

    # Wrong capability rejected.
    ok_wrong_cap, reason_cap = verify_desktop_ipc_signature(
        method=method,
        full_path=full_path,
        timestamp=timestamp,
        capability="file_read",
        signature=sig,
        install_secret=secret,
        request_nonce=nonce,
    )
    assert ok_wrong_cap is False
    assert "invalid" in reason_cap.lower()

    # Expired timestamp rejected.
    expired_ts = str(int(time.time()) - 3600)
    expired_sig = build_desktop_ipc_signature(
        method=method,
        full_path=full_path,
        timestamp=expired_ts,
        capability=capability,
        install_secret=secret,
        request_nonce=nonce,
    )
    ok_expired, reason_expired = verify_desktop_ipc_signature(
        method=method,
        full_path=full_path,
        timestamp=expired_ts,
        capability=capability,
        signature=expired_sig,
        install_secret=secret,
        request_nonce=nonce,
    )
    assert ok_expired is False
    assert "expired" in reason_expired.lower()

    # Valid signature succeeds once, then replay is rejected.
    cache_key = f"ipc:{nonce}"
    with _CONSUMED_REQUEST_NONCES_LOCK:
        _CONSUMED_REQUEST_NONCES.pop(cache_key, None)
    try:
        ok_first, err_first = verify_desktop_ipc_signature(
            method=method,
            full_path=full_path,
            timestamp=timestamp,
            capability=capability,
            signature=sig,
            install_secret=secret,
            request_nonce=nonce,
        )
        assert ok_first is True
        assert err_first == ""

        ok_replay, reason_replay = verify_desktop_ipc_signature(
            method=method,
            full_path=full_path,
            timestamp=timestamp,
            capability=capability,
            signature=sig,
            install_secret=secret,
            request_nonce=nonce,
        )
        assert ok_replay is False
        assert "replay" in reason_replay.lower()
    finally:
        with _CONSUMED_REQUEST_NONCES_LOCK:
            _CONSUMED_REQUEST_NONCES.pop(cache_key, None)

    ipc_source = DESKTOP_IPC_SOURCE_PATH.read_text(encoding="utf-8")
    assert "DESKTOP_IPC_CAPABILITY_REQUIRED" in ipc_source
    assert "verify_desktop_ipc_signature" in ipc_source
    assert '{"127.0.0.1", "::1", "localhost"}' in ipc_source


# ---------------------------------------------------------------------------
# 5. Gateway compatibility JSON surface
# ---------------------------------------------------------------------------


def test_gateway_compatibility_json_parity() -> None:
    baseline = json.loads(COMPAT_BASELINE_PATH.read_text(encoding="utf-8"))
    openapi = _load_yaml(DOCS_OPENAPI_PATH)

    assert baseline["contract_version"] == "dle-gateway.v1"
    envelope = baseline["response_envelope"]
    assert "canonical_success" in envelope
    assert "canonical_error" in envelope
    assert "success" in envelope["canonical_success"]["required"]
    assert {"success", "error"}.issubset(envelope["canonical_error"]["required"])

    baseline_providers = baseline["schemas"]["ChatRequest"]["properties"]["provider"][
        "enum"
    ]
    openapi_providers = openapi["components"]["schemas"]["ChatRequest"]["properties"][
        "provider"
    ]["enum"]
    assert REQUIRED_PROVIDERS.issubset(baseline_providers)
    assert baseline_providers == openapi_providers

    # v1 aliases preserved.
    storage_dep = baseline["deprecations"]["result_storage.minio_ciphertext"]
    assert storage_dep["wire_compatible_v1"] is True
    assert storage_dep["replacement_v2"] == "object_store_ciphertext"
    assert (
        "minio_ciphertext"
        in baseline["schemas"]["GatewayJob"]["properties"]["result_storage"]["enum"]
    )
    assert baseline["deprecations"]["ChatResponse.confidence_score"]["replacement"] == (
        "governance_score"
    )
    assert (
        baseline["deprecations"]["ChatResponse.confidence_measurement"]["replacement"]
        == "governance_score_measurement"
    )

    cap_props = baseline["schemas"]["GatewayCapabilities"]["properties"]
    assert cap_props["provider_credentials_exposed"]["enum"] == [False]

    for op in (
        "/gateway/chat",
        "/gateway/chat/stream",
        "/gateway/capabilities",
        "/gateway/runs",
        "/gateway/traces/{run_id}",
        "/v1/models",
        "/v1/chat/completions",
    ):
        assert op in baseline["operations"], f"Missing baseline operation: {op}"
