"""OBS-02. Exercise opt-in audit refusal and reconciliation entirely in memory and tmp_path."""

import errno
import json
from pathlib import Path

from flask import Flask
import httpx
import pytest

from backend.observability.context import bound_observation_context
from backend.security.audit_logger import AuditLogger, AuditReplicaError
from backend.security.egress_audit_context import (
    EgressAuditConfigurationError,
    resolve_model_egress_audit,
)
from core.security.egress_guard import EgressDenied, EgressPolicy, model_async_client

ALLOWED = "http://127.0.0.1:12345"
DENIED = "http://127.0.0.1:12346"
PROMPT = b"private fixture prompt"
ANSWER = b"private fixture answer"


def _logger(root):
    return AuditLogger(
        {
            "log_dir": str(root / "ordinary"),
            "immutable_replica_dir": str(root / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "fixture-key",
        },
        auto_start=False,
    )


@pytest.fixture
def audited(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config["DLE_EXPERIMENTAL_EGRESS_AUDIT"] = True
    app.extensions["dle_audit_logger"] = _logger(tmp_path)
    received = []

    async def respond(_transport, request):
        received.append(b"".join([chunk async for chunk in request.stream]))
        return httpx.Response(200, content=ANSWER)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    with app.app_context():
        yield app, received


def _client():
    return model_async_client(
        EgressPolicy.for_endpoint(ALLOWED),
        timeout=5,
        audit_resolver=resolve_model_egress_audit,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("missing", ["writer", "replica", "correlation"])
async def test_required_audit_configuration_refuses_before_transport(audited, missing):
    app, received = audited
    if missing == "writer":
        del app.extensions["dle_audit_logger"]
    elif missing == "replica":
        app.extensions["dle_audit_logger"].immutable_replica_enabled = False
    with bound_observation_context(
        "startup" if missing == "correlation" else "request"
    ):
        async with _client() as client:
            with pytest.raises(EgressAuditConfigurationError, match=missing):
                await client.post(ALLOWED, content=PROMPT)
    assert not received


@pytest.mark.asyncio
@pytest.mark.parametrize("blocked_at", ["start", "terminal", "deny"])
async def test_replica_full_is_visible_after_restart_and_never_replays(
    audited, tmp_path, monkeypatch, blocked_at
):
    app, received = audited
    journal = Path(
        app.extensions["dle_audit_logger"]._immutable_log_file_path()
    ).resolve()
    original_open = Path.open
    writes = 0

    def limited_open(path, mode="r", *args, **kwargs):
        nonlocal writes
        if path == journal and mode == "a":
            writes += 1
            if writes == (2 if blocked_at == "terminal" else 1):
                raise OSError(errno.ENOSPC, "simulated full replica")
        return original_open(path, mode, *args, **kwargs)

    with bound_observation_context("shared-request"):
        async with _client() as client:
            with monkeypatch.context() as fault:
                fault.setattr(Path, "open", limited_open)
                with pytest.raises(AuditReplicaError, match="write_failed") as failure:
                    await client.post(
                        DENIED if blocked_at == "deny" else ALLOWED, content=PROMPT
                    )
                assert failure.value.__cause__.errno == errno.ENOSPC
            transmitted = blocked_at == "terminal"
            assert writes == (2 if transmitted else 1)
            assert received == ([PROMPT] if transmitted else [])

            # A different writer reloads the same journal. A later allowed attempt
            # with this request ID must never complete the interrupted attempt.
            fresh = _logger(tmp_path)
            app.extensions["dle_audit_logger"] = fresh
            pending = fresh.pending_egress_attempts()
            assert len(pending) == int(transmitted)
            with pytest.raises(EgressDenied):
                await client.post(DENIED, content=PROMPT)
            response = await client.post(ALLOWED, content=PROMPT)
            assert response.content == ANSWER

    assert received == [PROMPT] * (1 + int(transmitted))
    assert fresh.verify_immutable_replica_integrity()["verified"] is True
    assert fresh.pending_egress_attempts() == pending
    raw = journal.read_bytes()
    assert PROMPT not in raw and ANSWER not in raw
    events = [json.loads(line)["event"] for line in raw.splitlines()]
    assert {row["request_id"] for row in events} == {"shared-request"}
    if transmitted:
        interrupted = events.pop(0)
        assert interrupted["event_type"] == "egress_start"
        assert interrupted["id"] == pending[0]["attempt_id"]
    denied, start, terminal = events
    assert (denied["event_type"], denied["status"]) == ("egress", "deny")
    assert denied["details"] == {
        "destination_host": "127.0.0.1",
        "bytes_out": 0,
        "bytes_in": 0,
    }
    assert (start["event_type"], start["status"]) == ("egress_start", "pending")
    assert (terminal["event_type"], terminal["status"]) == ("egress", "allow")
    assert terminal["details"] == {
        "destination_host": "127.0.0.1",
        "attempt_id": start["id"],
        "bytes_out": len(PROMPT),
        "bytes_in": len(ANSWER),
    }
