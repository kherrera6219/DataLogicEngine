"""ARC-05. Route-level lifecycle checks with inert files and a process-free manager."""

from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.routes import mcp_routes
from extensions import db
from models import MCPConsentGrant, MCPExecutionRecord
from tests.mcp.test_phase11_mcp_routes import _connector_payload

SERVERS = "/api/v1/mcp/servers"
READ = "connector:safe-test:read"
WRITE = "connector:safe-test:write"


def _manager():
    active = {}

    def start(server_id, definition, credentials, scopes):
        active[server_id] = object()
        return {
            "initialized": {"capabilities": {"tools": {}}},
            "discovery": {"tools": [{"name": "read_data"}, {"name": "write_data"}]},
        }

    return SimpleNamespace(
        external_clients=active,
        get_server=lambda server_id: None,
        start_external_server_sync=Mock(side_effect=start),
        stop_external_server_sync=Mock(side_effect=active.pop),
        call_external_tool_sync=Mock(),
        cancel_external_operation=Mock(),
    )


@pytest.fixture
def connector(authenticated_client, tmp_path, monkeypatch):
    manager = _manager()
    monkeypatch.setattr(mcp_routes, "get_mcp_manager", lambda: manager)
    monkeypatch.setattr(mcp_routes, "_live_state", lambda: None)
    payload = _connector_payload(tmp_path)
    payload["config"]["requested_scopes"] = [READ, WRITE]
    payload["config"]["limits"]["max_message_bytes"] = 1024
    registered = authenticated_client.post(SERVERS, json=payload)
    assert registered.status_code == 201
    server = registered.get_json()["server"]
    url = f"{SERVERS}/{server['server_id']}"
    approved = authenticated_client.post(
        f"{url}/consent",
        json={
            "command_fingerprint": server["command_fingerprint"],
            "approved_scopes": [READ],
        },
    )
    assert approved.status_code == 200
    grant = approved.get_json()["consent"]
    assert grant["requested_scopes"] == [READ, WRITE] and grant["approved_scopes"] == [
        READ
    ]
    assert authenticated_client.post(f"{url}/start").status_code == 200
    tools = authenticated_client.get(f"{url}/tools").get_json()["tools"]
    return SimpleNamespace(
        client=authenticated_client,
        url=url,
        server=server,
        grant=grant,
        manager=manager,
        tools={tool["name"]: tool["id"] for tool in tools},
    )


def test_read_only_consent_is_enforced_after_restart_and_revocation(
    connector, tmp_path, monkeypatch
):
    client, url, manager = connector.client, connector.url, connector.manager
    server_id = connector.server["server_id"]
    assert client.post(f"{url}/restart").status_code == 200
    assert manager.start_external_server_sync.call_count == 2
    for started in manager.start_external_server_sync.call_args_list:
        identity, config, credentials, scopes = started.args
        assert identity == server_id and scopes == [READ]
        assert config["file_roots"] == [str(tmp_path.resolve())]
        assert config["network_destinations"] == [] and credentials == {}
        assert config["limits"]["max_message_bytes"] == 1024
    denied = client.post(
        f"{url}/tools/{connector.tools['write_data']}/call", json={"arguments": {}}
    )
    assert denied.status_code == 403
    assert denied.get_json()["code"] == "MCP_CONSENT_SCOPE_DENIED"
    manager.call_external_tool_sync.assert_not_called()
    revoked = client.delete(f"{url}/consent")
    assert revoked.status_code == 200
    assert revoked.get_json()["server"]["approved_scopes"] == []
    assert not manager.external_clients
    assert manager.stop_external_server_sync.call_count == 2

    # Drop the runtime registry and reload the persisted decision.
    replacement = _manager()
    monkeypatch.setattr(mcp_routes, "get_mcp_manager", lambda: replacement)
    db.session.expire_all()
    grant = MCPConsentGrant.query.one()
    assert str(grant.id) == connector.grant["id"]
    assert grant.status == "revoked" and grant.revoked_at is not None
    for operation in ("start", "restart", f"tools/{connector.tools['read_data']}/call"):
        refused = client.post(f"{url}/{operation}", json={})
        assert refused.status_code == 409
        assert refused.get_json()["code"] == "MCP_EXPLICIT_CONSENT_REQUIRED"
    replacement.start_external_server_sync.assert_not_called()
    replacement.call_external_tool_sync.assert_not_called()
    assert client.get(f"{url}/executions").get_json()["executions"] == []
    events = client.get(f"{url}/lifecycle").get_json()["events"]
    assert sorted(event["event_type"] for event in events) == [
        "consent_approved",
        "consent_revoked",
        "registered",
        "started",
        "started",
    ]


def test_interrupted_stop_does_not_start_another_instance(connector):
    manager = connector.manager
    manager.stop_external_server_sync.side_effect = TimeoutError(
        "fixture stop interrupted"
    )
    response = connector.client.post(f"{connector.url}/restart")
    assert response.status_code == 500 and response.get_json()["success"] is False
    assert "fixture stop interrupted" not in response.get_data(as_text=True)
    manager.stop_external_server_sync.assert_called_once_with(
        connector.server["server_id"]
    )
    manager.start_external_server_sync.assert_called_once()
    events = connector.client.get(f"{connector.url}/lifecycle").get_json()["events"]
    assert sum(event["event_type"] == "started" for event in events) == 1


@pytest.mark.parametrize("extra_byte", [False, True])
def test_output_limit_counts_utf8_bytes_and_preserves_the_execution_receipt(
    connector, extra_byte
):
    # Both payloads fit the character count. Only one fits the approved byte limit.
    content = "Café notes. " * 78 + "0123456789" + ("!" if extra_byte else "")
    assert len(content.encode("utf-8")) == 1024 + int(extra_byte)
    dispatch = connector.manager.call_external_tool_sync
    dispatch.return_value = content
    response = connector.client.post(
        f"{connector.url}/tools/{connector.tools['read_data']}/call",
        json={"arguments": {}},
    )
    dispatch.assert_called_once()
    db.session.expire_all()
    record = MCPExecutionRecord.query.one()
    assert record.execution_id == dispatch.call_args.kwargs["operation_id"]
    assert record.completed_at is not None
    assert record.artifact_object_key is None
    if extra_byte:
        assert response.status_code == 500
        assert (
            response.get_json()["code"]
            == record.error_code
            == "MCP_OUTPUT_LIMIT_EXCEEDED"
        )
        assert "result" not in response.get_json()
        assert record.status == "failed" and record.result_content is None
        assert record.ka_lifecycle["recovery_plan"]["actions_applied"] == 0
    else:
        assert response.status_code == 200
        result = response.get_json()["result"]
        assert record.status == "completed"
        assert record.result_trust == result["trust"] == "untrusted_connector_output"
        assert record.result_size_bytes == result["size_bytes"] == 1024
        assert (
            record.result_sha256
            == result["sha256"]
            == sha256(content.encode()).hexdigest()
        )


def test_cancellation_race_and_duplicate_do_not_double_count(connector):
    execution = MCPExecutionRecord(
        server_id=connector.server["id"],
        tool_id=connector.tools["read_data"],
        principal_id=connector.grant["principal_id"],
        operation="tools/call:read_data",
        status="running",
        required_scopes=[READ],
        request_sha256="d" * 64,
    )
    db.session.add(execution)
    db.session.commit()
    url = f"{connector.url}/executions/{execution.execution_id}/cancel"
    cancel = connector.manager.cancel_external_operation
    cancel.side_effect = [False, True]
    raced = connector.client.post(url)
    assert (
        raced.status_code == 409
        and raced.get_json()["code"] == "MCP_EXECUTION_CANCEL_RACE"
    )
    assert execution.status == "running" and execution.completed_at is None
    assert connector.client.post(url).status_code == 200
    duplicate = connector.client.post(url)
    assert (
        duplicate.status_code == 409
        and duplicate.get_json()["code"] == "MCP_EXECUTION_NOT_RUNNING"
    )
    assert cancel.call_count == 2
    db.session.expire_all()
    assert execution.status == "cancelled" and execution.result_content is None
    assert execution.error_code == "MCP_EXECUTION_CANCELLED"
    stats = connector.client.get(connector.url).get_json()["server"]["stats"]
    assert stats["total_requests"] == stats["failed_requests"] == 1


def test_external_tool_rejects_non_dict_payload_and_validates_contracts(
    authenticated_client, tmp_path, monkeypatch
):
    manager = _manager()

    def start(server_id, definition, credentials, scopes):
        manager.external_clients[server_id] = object()
        return {
            "initialized": {"capabilities": {"tools": {}}},
            "discovery": {
                "tools": [
                    {
                        "name": "typed_read",
                        "inputSchema": {
                            "type": "object",
                            "required": ["query"],
                            "properties": {"query": {"type": "string", "minLength": 2}},
                            "additionalProperties": False,
                        },
                        "outputSchema": {
                            "type": "object",
                            "required": ["status"],
                            "properties": {"status": {"const": "ok"}},
                        },
                    }
                ]
            },
        }

    manager.start_external_server_sync = Mock(side_effect=start)
    monkeypatch.setattr(mcp_routes, "get_mcp_manager", lambda: manager)
    monkeypatch.setattr(mcp_routes, "_live_state", lambda: None)

    payload = _connector_payload(tmp_path)
    server = authenticated_client.post(SERVERS, json=payload).get_json()["server"]
    url = f"{SERVERS}/{server['server_id']}"
    authenticated_client.post(
        f"{url}/consent",
        json={
            "command_fingerprint": server["command_fingerprint"],
            "approved_scopes": [READ],
        },
    )
    assert authenticated_client.post(f"{url}/start").status_code == 200
    tool_id = authenticated_client.get(f"{url}/tools").get_json()["tools"][0]["id"]

    # Non-dict JSON body must fail with 400 (never coerced to {}).
    non_dict_body = authenticated_client.post(
        f"{url}/tools/{tool_id}/call", json=["not-an-object"]
    )
    assert non_dict_body.status_code == 400
    assert non_dict_body.get_json()["code"] == "MCP_ARGUMENTS_INVALID"

    # Non-dict arguments must fail with 400.
    non_dict_args = authenticated_client.post(
        f"{url}/tools/{tool_id}/call", json={"arguments": "not-an-object"}
    )
    assert non_dict_args.status_code == 400
    assert non_dict_args.get_json()["code"] == "MCP_ARGUMENTS_INVALID"

    # Input schema violation must fail with 400 before dispatching externally.
    bad_input = authenticated_client.post(
        f"{url}/tools/{tool_id}/call", json={"arguments": {"query": "x"}}
    )
    assert bad_input.status_code == 400
    assert bad_input.get_json()["code"] == "MCP_ARGUMENTS_INVALID"
    manager.call_external_tool_sync.assert_not_called()

    # Output schema violation must fail closed with 502 and record failure.
    manager.call_external_tool_sync.return_value = {"status": "unexpected"}
    bad_output = authenticated_client.post(
        f"{url}/tools/{tool_id}/call", json={"arguments": {"query": "valid"}}
    )
    assert bad_output.status_code == 502
    assert bad_output.get_json()["code"] == "MCP_OUTPUT_CONTRACT_INVALID"
    manager.call_external_tool_sync.assert_called_once()
    db.session.expire_all()
    record = MCPExecutionRecord.query.one()
    assert record.status == "failed"
    assert record.error_code == "MCP_OUTPUT_CONTRACT_INVALID"


def test_manager_restart_external_server_sync_preserves_approved_scopes():
    from core.mcp.mcp_manager import MCPManager

    manager = MCPManager()
    manager.external_clients["svc"] = object()
    manager.external_approved_scopes["svc"] = ["connector:svc:read"]

    calls = []

    def fake_stop(server_key):
        manager.external_clients.pop(server_key, None)
        manager.external_approved_scopes.pop(server_key, None)
        return True

    def fake_start(server_key, definition, resolved_env, approved_scopes=None):
        calls.append((server_key, list(approved_scopes or [])))
        manager.external_clients[server_key] = object()
        manager.external_approved_scopes[server_key] = list(approved_scopes or [])
        return {"ok": True}

    manager.stop_external_server_sync = Mock(side_effect=fake_stop)
    manager.start_external_server_sync = Mock(side_effect=fake_start)

    manager.restart_external_server_sync("svc", {"name": "svc"}, {})
    assert calls[-1] == ("svc", ["connector:svc:read"])
    assert manager.external_approved_scopes["svc"] == ["connector:svc:read"]

    # Explicit override replaces preserved scopes (including explicit empty list).
    manager.restart_external_server_sync("svc", {"name": "svc"}, {}, approved_scopes=[])
    assert calls[-1] == ("svc", [])
    assert manager.external_approved_scopes["svc"] == []
