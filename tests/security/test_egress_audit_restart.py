"""CR-B3 durable model audits across mocked transport and process boundaries."""

import asyncio
import json
import multiprocessing
import os
from pathlib import Path

import httpx
import httpx2
import pytest

from backend.security.audit_logger import AuditLogger, AuditReplicaError
from core.security.egress_guard import (
    EgressDenied,
    EgressPolicy,
    GuardedHTTPTransport,
    model_async_client,
    model_async_httpx2_client,
)


ALLOWED = "http://127.0.0.1:12345"
DENIED = "http://127.0.0.1:12346"
PROMPT = b"private fixture prompt"
ANSWER = b"private fixture answer"
HEADER = "private-fixture-header"
REQUEST_ID = "same-request"
INTERRUPTED = 73


def _logger(root: Path):
    return AuditLogger(
        {
            "log_dir": str(root / "ordinary"),
            "immutable_replica_dir": str(root / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "test-only-key",
        },
        auto_start=False,
    )


def _client(module, audit):
    factory = model_async_httpx2_client if module is httpx2 else model_async_client
    return factory(
        EgressPolicy.for_endpoint(ALLOWED),
        timeout=5,
        audit_resolver=lambda: (
            audit.log_egress_event,
            REQUEST_ID,
            audit.log_egress_start,
        ),
    )


def _reopen(root):
    audit = _logger(root)
    pending = audit.pending_egress_attempts()
    events = []
    for path in sorted(root.rglob("*")):
        if path.is_file():
            data = path.read_bytes()
            for marker in (PROMPT, ANSWER, HEADER.encode()):
                assert marker not in data, path.name
            if path.match("audit_immutable_*.jsonl"):
                events.extend(json.loads(line)["event"] for line in data.splitlines())
    assert all(event["request_id"] == REQUEST_ID for event in events)
    return events, pending


@pytest.mark.asyncio
@pytest.mark.parametrize("module", [httpx, httpx2])
async def test_stream_and_denial_reconcile_once_after_restart(
    tmp_path, monkeypatch, module
):
    audit = _logger(tmp_path)
    sent = []
    closed = []

    class Body(module.AsyncByteStream):
        async def __aiter__(self):
            yield ANSWER
            yield b"unread tail"

        async def aclose(self):
            closed.append(True)

    async def respond(_transport, request):
        sent.append(b"".join([chunk async for chunk in request.stream]))
        return module.Response(200, stream=Body())

    monkeypatch.setattr(module.AsyncHTTPTransport, "handle_async_request", respond)
    headers = {"Authorization": HEADER}
    async with _client(module, audit) as client:
        with pytest.raises(EgressDenied):
            await client.post(DENIED, content=PROMPT, headers=headers)
        assert not sent
        async with client.stream(
            "POST", ALLOWED, content=PROMPT, headers=headers
        ) as response:
            chunks = response.aiter_raw()
            assert await anext(chunks) == ANSWER
            events, pending = _reopen(tmp_path)
            denied, start = events
            assert (denied["event_type"], denied["status"]) == ("egress", "deny")
            assert denied["details"] == {
                "destination_host": "127.0.0.1",
                "bytes_out": 0,
                "bytes_in": 0,
            }
            assert (start["event_type"], start["status"]) == ("egress_start", "pending")
            assert [item["attempt_id"] for item in pending] == [start["id"]]
        await response.aclose()
        await chunks.aclose()
    assert sent == [PROMPT]
    assert closed == [True]
    events, pending = _reopen(tmp_path)
    assert not pending
    assert events[:-1] == [denied, start]
    terminal = events[-1]
    assert (terminal["event_type"], terminal["status"]) == ("egress", "allow")
    assert terminal["details"] == {
        "destination_host": "127.0.0.1",
        "bytes_out": len(PROMPT),
        "bytes_in": len(ANSWER),
        "attempt_id": start["id"],
    }


@pytest.mark.asyncio
async def test_httpx2_cancelled_after_body_consumption_is_not_replayed(
    tmp_path, monkeypatch
):
    entered = asyncio.Event()
    sent = []

    async def block(_transport, request):
        sent.append(b"".join([part async for part in request.stream]))
        entered.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", block)
    async with _client(httpx2, _logger(tmp_path)) as client:
        task = asyncio.create_task(client.post(ALLOWED, content=PROMPT))
        try:
            await asyncio.wait_for(entered.wait(), timeout=5)
            events, pending = _reopen(tmp_path)
            assert [item["attempt_id"] for item in pending] == [events[0]["id"]]
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
    (start, terminal), pending = _reopen(tmp_path)
    assert sent == [PROMPT]
    assert pending == []
    assert terminal["status"] == "allow"
    assert terminal["details"] == {
        "destination_host": "127.0.0.1",
        "bytes_out": len(PROMPT),
        "bytes_in": 0,
        "attempt_id": start["id"],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("phase", ["start", "terminal"])
async def test_httpx2_journal_failure_stops_or_preserves_pending(
    tmp_path, monkeypatch, phase
):
    audit = _logger(tmp_path)
    sent = []

    def unavailable(**_metadata):
        raise AuditReplicaError("fixture write failed")

    async def respond(_transport, request):
        sent.append(b"".join([chunk async for chunk in request.stream]))
        return httpx2.Response(200, content=ANSWER)

    method = "log_egress_start" if phase == "start" else "log_egress_event"
    monkeypatch.setattr(audit, method, unavailable)
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    async with _client(httpx2, audit) as client:
        with pytest.raises(AuditReplicaError, match="fixture write failed"):
            await client.post(ALLOWED, content=PROMPT)
    events, pending = _reopen(tmp_path)
    if phase == "start":
        assert not sent and not events and not pending
    else:
        assert sent == [PROMPT]
        (start,) = events
        assert [item["attempt_id"] for item in pending] == [start["id"]]


def _interrupt(root, mode):
    """Exit without cleanup immediately before or inside the transport double."""
    audit = _logger(root)
    durable_start = audit.log_egress_start

    def stop_before_send(**fields):
        durable_start(**fields)
        os._exit(INTERRUPTED)

    def unexpected_send(*_args):
        raise AssertionError("transport reached before expected process interruption")

    async def stop_after_body(_transport, request):
        assert b"".join([chunk async for chunk in request.stream]) == PROMPT
        os._exit(INTERRUPTED)

    httpx.HTTPTransport.handle_request = unexpected_send
    httpx.AsyncHTTPTransport.handle_async_request = unexpected_send
    httpx2.AsyncHTTPTransport.handle_async_request = unexpected_send
    if mode == "httpx2-after-body":
        httpx2.AsyncHTTPTransport.handle_async_request = stop_after_body
    else:
        audit.log_egress_start = stop_before_send

    if mode == "sync":
        transport = GuardedHTTPTransport(
            EgressPolicy.for_endpoint(ALLOWED),
            audit_resolver=lambda: (
                audit.log_egress_event,
                REQUEST_ID,
                audit.log_egress_start,
            ),
        )
        with httpx.Client(transport=transport, trust_env=False) as client:
            client.post(ALLOWED, content=PROMPT)
    else:

        async def run():
            async with _client(httpx if mode == "async" else httpx2, audit) as client:
                await client.post(ALLOWED, content=PROMPT)

        asyncio.run(run())


@pytest.mark.parametrize("mode", ["sync", "async", "httpx2", "httpx2-after-body"])
@pytest.mark.asyncio
async def test_interruption_leaves_unknown_outcome_across_restart(
    tmp_path, monkeypatch, mode
):
    # Pending intent alone cannot distinguish a sent request from an unsent one.
    child = multiprocessing.get_context("spawn").Process(
        target=_interrupt, args=(tmp_path, mode)
    )
    child.start()
    try:
        child.join(timeout=30)
        assert child.exitcode == INTERRUPTED
    finally:
        if child.is_alive():
            child.kill()
            child.join(timeout=5)
        child.close()

    (start,), pending = _reopen(tmp_path)
    assert (start["event_type"], start["status"]) == ("egress_start", "pending")
    assert start["details"] == {"destination_host": "127.0.0.1"}
    assert pending == [
        {
            "attempt_id": start["id"],
            "request_id": REQUEST_ID,
            "destination_host": "127.0.0.1",
            "timestamp": start["timestamp"],
        }
    ]
    sent = []

    async def respond(_transport, request):
        sent.append(b"".join([chunk async for chunk in request.stream]))
        return httpx2.Response(200, content=ANSWER)

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    async with _client(httpx2, _logger(tmp_path)) as client:
        assert sent == []
        response = await client.post(ALLOWED, content=PROMPT)
        assert response.content == ANSWER
    (original, new, terminal), remaining = _reopen(tmp_path)
    assert original == start
    assert sent == [PROMPT]
    assert remaining == pending
    assert new["id"] != original["id"]
    assert terminal["details"]["attempt_id"] == new["id"]
    assert terminal["details"]["bytes_in"] == len(ANSWER)
