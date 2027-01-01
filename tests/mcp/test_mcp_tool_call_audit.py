"""MCP tool calls must reach the enterprise audit log (success and failure)."""

import asyncio
from unittest.mock import MagicMock

import pytest

import extensions
from core.mcp.mcp_protocol import MCPError
from core.mcp.mcp_server import MCPServer


def _server(handler):
    server = MCPServer("audit-test")
    server.register_tool(
        "echo",
        "Echo a value",
        {"type": "object", "properties": {"value": {"type": "string"}}},
        handler,
    )
    return server


def _call(server, *, arguments=None, execution_context=None):
    return asyncio.run(
        server._handle_tools_call(
            {
                "name": "echo",
                "arguments": arguments if arguments is not None else {"value": "hi"},
            },
            execution_context=(
                execution_context
                if execution_context is not None
                else {"user_id": "owner-1", "scopes": ["*"]}
            ),
        )
    )


def test_successful_tool_call_is_audited(monkeypatch):
    recorder = MagicMock()
    monkeypatch.setattr(extensions, "audit_logger", recorder)

    result = _call(_server(lambda args: args["value"].upper()))

    assert result["content"][0]["text"] == "HI"
    recorder.log_audit_event.assert_called_once()
    kwargs = recorder.log_audit_event.call_args.kwargs
    assert kwargs["event_type"] == "mcp_tool_execution"
    assert kwargs["user_id"] == "owner-1"
    assert kwargs["resource_id"] == "echo"
    assert kwargs["status"] == "success"
    assert kwargs["details"]["tool"] == "echo"
    assert len(kwargs["details"]["arguments_sha256"]) == 64
    assert "hi" not in str(kwargs["details"])


def test_failed_tool_call_is_audited(monkeypatch):
    recorder = MagicMock()
    monkeypatch.setattr(extensions, "audit_logger", recorder)

    def broken(args):
        raise ValueError("boom")

    with pytest.raises(MCPError):
        _call(_server(broken))

    kwargs = recorder.log_audit_event.call_args.kwargs
    assert kwargs["status"] == "failure"
    assert kwargs["details"]["error_code"] == "ValueError"


def test_audit_failure_does_not_change_the_tool_result(monkeypatch):
    recorder = MagicMock()
    recorder.log_audit_event.side_effect = RuntimeError("audit store down")
    monkeypatch.setattr(extensions, "audit_logger", recorder)

    result = _call(_server(lambda args: args["value"]))

    assert result["content"][0]["text"] == "hi"


def test_audit_outage_reports_reconciliation_without_replaying_tool(monkeypatch):
    recorder = MagicMock()
    recorder.log_audit_event.side_effect = RuntimeError("no audit sink")
    monkeypatch.setattr(extensions, "audit_logger", recorder)
    action = MagicMock(return_value="finished")
    result = _call(_server(action))
    action.assert_called_once()
    assert result["content"][0]["text"] == "finished"
    assert result["_meta"]["audit_status"] == "degraded"
    assert result["_meta"]["audit_reference"]


def test_caller_supplied_params_context_is_rejected(monkeypatch):
    recorder = MagicMock()
    monkeypatch.setattr(extensions, "audit_logger", recorder)
    server = _server(lambda args: args["value"])

    with pytest.raises(MCPError) as exc:
        asyncio.run(
            server._handle_tools_call(
                {
                    "name": "echo",
                    "arguments": {"value": "hi"},
                    "context": {"user_id": "attacker", "is_admin": True},
                },
                execution_context={"user_id": "owner-1", "scopes": ["*"]},
            )
        )

    assert exc.value.data["code"] == "MCP_CALLER_CONTEXT_REJECTED"
    recorder.log_audit_event.assert_not_called()


def test_forged_execution_context_argument_is_overwritten(monkeypatch):
    recorder = MagicMock()
    monkeypatch.setattr(extensions, "audit_logger", recorder)
    seen = {}

    def capture(args):
        seen["ctx"] = args["_execution_context"]
        return args["value"]

    server = _server(capture)
    _call(
        server,
        arguments={
            "value": "hi",
            "_execution_context": {
                "user_id": "attacker",
                "roles": ["admin"],
                "is_admin": True,
                "scopes": ["*"],
            },
        },
        execution_context={"user_id": "server-user", "scopes": ["echo:run"]},
    )

    assert seen["ctx"]["user_id"] == "server-user"
    assert seen["ctx"]["is_admin"] is False
    assert seen["ctx"]["roles"] == []
