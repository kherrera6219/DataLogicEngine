"""Durable intent is written before a guarded model HTTP request can leave."""

from __future__ import annotations

import json
import asyncio
import os
from pathlib import Path
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from backend.security.audit_logger import AuditLogger, AuditReplicaError
from core.security.egress_guard import (
    EgressAuditStartError,
    EgressPolicy,
    GuardedAsyncHTTPTransport,
    GuardedHTTPTransport,
)


def _logger(root: Path) -> AuditLogger:
    return AuditLogger(
        {
            "log_dir": str(root / "ordinary"),
            "immutable_replica_dir": str(root / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "test-only-key",
        },
        auto_start=False,
    )


def _binding(logger):
    return logger.log_egress_event, "request-123", logger.log_egress_start


def _records(logger):
    return [
        json.loads(line)["event"]
        for line in Path(logger._immutable_log_file_path())
        .read_text(encoding="utf-8")
        .splitlines()
    ]


@pytest.mark.parametrize("is_async", [False, True])
@pytest.mark.asyncio
async def test_start_write_failure_prevents_outbound_attempt(
    tmp_path, monkeypatch, is_async
):
    logger = _logger(tmp_path)

    def fail(**_kwargs):
        raise AuditReplicaError("start write failed")

    monkeypatch.setattr(logger, "log_egress_start", fail)

    def never_send(*_args):
        pytest.fail("transport ran after a failed durable start")

    if is_async:
        monkeypatch.setattr(
            httpx.AsyncHTTPTransport, "handle_async_request", never_send
        )
        async with httpx.AsyncClient(
            transport=GuardedAsyncHTTPTransport(
                EgressPolicy.for_endpoint("https://example.com"),
                audit_resolver=lambda: _binding(logger),
            )
        ) as client:
            with pytest.raises(AuditReplicaError, match="start write failed"):
                await client.post("https://example.com", content=b"private prompt")
    else:
        monkeypatch.setattr(httpx.HTTPTransport, "handle_request", never_send)
        with httpx.Client(
            transport=GuardedHTTPTransport(
                EgressPolicy.for_endpoint("https://example.com"),
                audit_resolver=lambda: _binding(logger),
            )
        ) as client:
            with pytest.raises(AuditReplicaError, match="start write failed"):
                client.post("https://example.com", content=b"private prompt")


@pytest.mark.parametrize("mode", ["sync", "async", "httpx2"])
def test_process_killed_after_real_loopback_send_leaves_verified_pending_record(
    tmp_path, mode
):
    received, release = threading.Event(), threading.Event()
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            if (
                self.rfile.read(int(self.headers["Content-Length"]))
                == b"private prompt"
            ):
                received.set()
            release.wait(timeout=20)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    code = """
import asyncio, sys, httpx
from backend.security.audit_logger import AuditLogger
from core.security.egress_guard import EgressPolicy, GuardedHTTPTransport, GuardedAsyncHTTPTransport, model_async_httpx2_client
endpoint, root, mode = sys.argv[1:]
logger = AuditLogger({'log_dir':root+'/ordinary','immutable_replica_dir':root+'/replica','immutable_replica_enabled':True,'immutable_hmac_secret':'test-only-key'}, auto_start=False)
binding = lambda: (logger.log_egress_event, 'request-123', logger.log_egress_start)
async def run():
    if mode == 'httpx2':
        async with model_async_httpx2_client(EgressPolicy.for_endpoint(endpoint), timeout=20, audit_resolver=binding) as client:
            await client.post(endpoint, content=b'private prompt')
        return
    async with httpx.AsyncClient(transport=GuardedAsyncHTTPTransport(EgressPolicy.for_endpoint(endpoint), audit_resolver=binding), trust_env=False) as client:
        await client.post(endpoint, content=b'private prompt', timeout=20)
if mode in ('async', 'httpx2'):
    asyncio.run(run())
else:
    with httpx.Client(transport=GuardedHTTPTransport(EgressPolicy.for_endpoint(endpoint), audit_resolver=binding), trust_env=False) as client:
        client.post(endpoint, content=b'private prompt', timeout=20)
"""
    child = subprocess.Popen(
        [
            sys.executable,
            "-c",
            code,
            f"http://127.0.0.1:{server.server_port}",
            str(tmp_path),
            mode,
        ],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert received.wait(timeout=15), "loopback request was not received"
        child.kill()
        child.communicate(timeout=10)
        logger = _logger(tmp_path)
        events = _records(logger)
        assert len(events) == 1
        assert events[0]["event_type"] == "egress_start"
        assert events[0]["status"] == "pending"
        assert events[0]["request_id"] == "request-123"
        assert events[0]["details"] == {"destination_host": "127.0.0.1"}
        assert (
            b"private prompt"
            not in Path(logger._immutable_log_file_path()).read_bytes()
        )
        assert logger.verify_immutable_replica_integrity()["verified"] is True
        pending = logger.pending_egress_attempts()
        assert len(pending) == 1
        assert pending[0]["attempt_id"] == events[0]["id"]
        assert pending[0]["request_id"] == "request-123"
        # The server received the body, but the client never saw a reply.
        # A second recovery must neither infer success nor resend the body.
        reopened = _logger(tmp_path)
        assert reopened.pending_egress_attempts() == pending
        assert _records(reopened) == events
        assert calls == ["/"]
    finally:
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=10)
        release.set()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_reconciliation_matches_individual_attempts_across_daily_files(tmp_path):
    logger = _logger(tmp_path)
    logger.current_date = "20990101"
    first = logger.log_egress_start(
        destination_host="127.0.0.1", request_id="same-request"
    )
    second = logger.log_egress_start(
        destination_host="127.0.0.1", request_id="same-request"
    )
    assert first != second
    logger.current_date = "20990102"
    logger.log_egress_event(
        destination_host="127.0.0.1",
        request_id="same-request",
        result="allow",
        bytes_out=12,
        bytes_in=2,
        attempt_id=first,
    )
    pending = logger.pending_egress_attempts()
    assert [item["attempt_id"] for item in pending] == [second]
    logger.log_egress_event(
        destination_host="127.0.0.1",
        request_id="same-request",
        result="allow",
        bytes_out=5,
        bytes_in=0,
        attempt_id=second,
    )
    assert logger.pending_egress_attempts() == []


def test_reconciliation_refuses_tampered_history(tmp_path):
    logger = _logger(tmp_path)
    logger.log_egress_start(destination_host="127.0.0.1", request_id="request-123")
    path = Path(logger._immutable_log_file_path())
    path.write_bytes(path.read_bytes().replace(b"request-123", b"request-456"))
    with pytest.raises(AuditReplicaError, match="integrity_failure"):
        logger.pending_egress_attempts()


def test_reconciliation_refuses_completion_with_no_matching_start(tmp_path):
    logger = _logger(tmp_path)
    logger.log_egress_event(
        destination_host="127.0.0.1",
        request_id="request-123",
        result="allow",
        bytes_out=1,
        bytes_in=0,
        attempt_id="00000000-0000-4000-8000-000000000001",
    )
    with pytest.raises(AuditReplicaError, match="invalid_attempt_chain"):
        logger.pending_egress_attempts()


def test_start_record_rejects_secret_bearing_host_and_invalid_request_id(tmp_path):
    logger = _logger(tmp_path)
    with pytest.raises(AuditReplicaError, match="invalid_host"):
        logger.log_egress_start(
            destination_host="https://user:password@example.com/path",
            request_id="request-123",
        )
    with pytest.raises(AuditReplicaError, match="invalid_request_id"):
        logger.log_egress_start(
            destination_host="example.com", request_id="private prompt"
        )
    assert not Path(logger._immutable_log_file_path()).exists()


def test_invalid_start_identity_denies_without_calling_transport(tmp_path, monkeypatch):
    logger = _logger(tmp_path)
    monkeypatch.setattr(logger, "log_egress_start", lambda **_kwargs: "not-a-uuid")

    def never_send(*_args):
        pytest.fail("transport ran without a valid durable start identity")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", never_send)
    with httpx.Client(
        transport=GuardedHTTPTransport(
            EgressPolicy.for_endpoint("https://example.com"),
            audit_resolver=lambda: _binding(logger),
        )
    ) as client:
        with pytest.raises(EgressAuditStartError):
            client.get("https://example.com")


def test_durable_start_sync_failure_prevents_network(tmp_path, monkeypatch):
    logger = _logger(tmp_path)

    def fail_sync(_fd):
        raise OSError("synthetic fsync failure")

    def never_send(*_args):
        pytest.fail("transport ran without a durable audit start")

    monkeypatch.setattr(os, "fsync", fail_sync)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", never_send)
    with httpx.Client(
        transport=GuardedHTTPTransport(
            EgressPolicy.for_endpoint("https://example.com"),
            audit_resolver=lambda: _binding(logger),
        )
    ) as client:
        with pytest.raises(AuditReplicaError, match="write_failed"):
            client.post("https://example.com", content=b"private prompt")


def test_unclosed_response_is_visible_as_pending_until_closed(tmp_path, monkeypatch):
    logger = _logger(tmp_path)

    class Body(httpx.SyncByteStream):
        def __iter__(self):
            yield b"private response"

    def respond(_transport, request):
        list(request.stream)
        return httpx.Response(200, stream=Body())

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    with httpx.Client(
        transport=GuardedHTTPTransport(
            EgressPolicy.for_endpoint("https://example.com"),
            audit_resolver=lambda: _binding(logger),
        ),
        trust_env=False,
    ) as client:
        request = client.build_request(
            "POST", "https://example.com", content=b"private prompt"
        )
        response = client.send(request, stream=True)
        pending = logger.pending_egress_attempts()
        assert len(pending) == 1
        assert pending[0]["request_id"] == "request-123"
        response.close()
        assert logger.pending_egress_attempts() == []
    events = _records(logger)
    assert len(events) == 2
    assert events[1]["details"]["attempt_id"] == events[0]["id"]
    assert events[1]["details"]["bytes_in"] == 0
    assert b"private prompt" not in Path(logger._immutable_log_file_path()).read_bytes()


@pytest.mark.asyncio
async def test_cancelled_journaled_request_is_completed_and_reconciled(
    tmp_path, monkeypatch
):
    logger = _logger(tmp_path)
    entered = asyncio.Event()
    blocked = asyncio.Event()

    async def wait_for_cancellation(_transport, request):
        _ = [chunk async for chunk in request.stream]
        entered.set()
        await blocked.wait()

    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", wait_for_cancellation
    )
    async with httpx.AsyncClient(
        transport=GuardedAsyncHTTPTransport(
            EgressPolicy.for_endpoint("https://example.com"),
            audit_resolver=lambda: _binding(logger),
        ),
        trust_env=False,
    ) as client:
        task = asyncio.create_task(
            client.post("https://example.com", content=b"private prompt")
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        assert len(logger.pending_egress_attempts()) == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert logger.pending_egress_attempts() == []
    events = _records(logger)
    assert len(events) == 2
    assert events[1]["details"]["attempt_id"] == events[0]["id"]
    assert events[1]["details"]["bytes_out"] == len(b"private prompt")
