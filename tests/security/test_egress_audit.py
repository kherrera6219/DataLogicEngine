"""CR-B3 exit gate: every model egress attempt leaves one content-free audit event.

Each attempt the guard admits is journaled as an ``egress_start`` record before
sending and finalized by exactly one ``egress`` event that references it. A
refused attempt produces exactly one ``egress`` event with ``status == "deny"``
and no start record, because nothing was sent. These tests drive the real
provider adapters and the real guarded transport against a local mock model,
and then scan every file the audit logger wrote for request and response
content and credentials.

Scope decision (owner-delegated, 2026-12-10): loopback-only clients for the
application's own local services (database, object store, tracking) are not
egress and are not audited per attempt; the guard refuses any non-loopback
target for them with ``EgressDenied``. See CR-B3 in REMEDIATION_PLAN.md.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from flask import Flask

from backend.observability.context import bound_observation_context
from backend.security.audit_logger import AuditLogger
from backend.security.egress_audit_context import resolve_model_egress_audit
from core.security.egress_guard import EgressDenied, EgressPolicy, model_async_client

PROMPT = "cr-b3 private prompt text"
RESPONSE = "cr-b3 private model response"
API_KEY = "cr-b3-private-api-key"
MODELS = {"openai": "gpt-6.3-astra", "google": "gemini-4-carbon"}


def _response_payload(path: str) -> dict:
    if "/models/" in path:
        return {
            "candidates": [
                {
                    "content": {"role": "model", "parts": [{"text": RESPONSE}]},
                    "finishReason": "STOP",
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 1,
                "candidatesTokenCount": 2,
                "totalTokenCount": 3,
            },
        }
    return {
        "id": "resp_local",
        "object": "response",
        "created_at": 1,
        "status": "completed",
        "model": MODELS["openai"],
        "output": [
            {
                "id": "msg_local",
                "type": "message",
                "status": "completed",
                "role": "assistant",
                "content": [
                    {"type": "output_text", "text": RESPONSE, "annotations": []}
                ],
            }
        ],
        "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
    }


@pytest.fixture
def model_server():
    received: list[bytes] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(self.rfile.read(int(self.headers["Content-Length"])))
            body = json.dumps(_response_payload(self.path)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST

        def log_message(self, _format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_port, received
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()


@pytest.fixture
def audited_app(tmp_path, monkeypatch):
    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "true")
    monkeypatch.delenv("DLE_EXPERIMENTAL_AIR_GAP", raising=False)
    app = Flask(__name__)
    app.config["DLE_EXPERIMENTAL_EGRESS_AUDIT"] = True
    logger = AuditLogger(
        {
            "log_dir": str(tmp_path / "ordinary"),
            "immutable_replica_dir": str(tmp_path / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "test-key",
        },
        auto_start=False,
    )
    app.extensions["dle_audit_logger"] = logger
    return app, logger, tmp_path


def _records(logger: AuditLogger) -> list[dict]:
    path = Path(logger._immutable_log_file_path())
    if not path.exists():
        return []
    return [
        json.loads(line)["event"]
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def _assert_no_content_written(root: Path) -> None:
    written = [path for path in root.rglob("*") if path.is_file()]
    assert written, "the audit logger wrote nothing"
    for path in written:
        data = path.read_bytes()
        for secret in (PROMPT, RESPONSE, API_KEY):
            assert secret.encode() not in data, (path.name, secret)


def _provider(provider_type: str, endpoint: str):
    from backend.llm_gateway.providers.google import GoogleProvider
    from backend.llm_gateway.providers.openai import OpenAIProvider

    adapter = {"openai": OpenAIProvider, "google": GoogleProvider}[provider_type]
    return adapter(api_key=API_KEY, base_url=endpoint)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type", ["openai", "google"])
async def test_allowed_model_call_produces_exactly_one_egress_event(
    audited_app, model_server, provider_type
):
    app, logger, root = audited_app
    port, received = model_server
    endpoint = f"http://127.0.0.1:{port}/v1"
    with app.app_context(), bound_observation_context(f"req-allow-{provider_type}"):
        provider = _provider(provider_type, endpoint)
        try:
            response = await provider.complete(
                messages=[{"role": "user", "content": PROMPT}],
                model=MODELS[provider_type],
            )
        finally:
            await provider.close()

    assert response.text == RESPONSE
    assert len(received) == 1 and PROMPT.encode() in received[0]
    records = _records(logger)
    egress = [r for r in records if r["event_type"] == "egress"]
    starts = [r for r in records if r["event_type"] == "egress_start"]
    assert len(egress) == 1 and len(starts) == 1 and len(records) == 2
    (event,) = egress
    assert event["status"] == "allow"
    assert event["request_id"] == f"req-allow-{provider_type}"
    assert event["details"]["attempt_id"] == starts[0]["id"]
    assert event["details"]["destination_host"] == "127.0.0.1"
    assert event["details"]["bytes_out"] > 0 and event["details"]["bytes_in"] > 0
    assert logger.verify_immutable_replica_integrity()["verified"] is True
    _assert_no_content_written(root)


@pytest.mark.parametrize("provider_type", ["openai", "google"])
def test_policy_rejected_model_origin_produces_exactly_one_deny_event(
    audited_app, monkeypatch, provider_type
):
    app, logger, root = audited_app
    monkeypatch.setenv("DLE_EXPERIMENTAL_AIR_GAP", "true")
    with app.app_context(), bound_observation_context(f"req-deny-{provider_type}"):
        with pytest.raises(EgressDenied):
            _provider(provider_type, "https://models.example.test/v1")

    records = _records(logger)
    assert len(records) == 1
    (event,) = records
    assert event["event_type"] == "egress"
    assert event["status"] == "deny"
    assert event["request_id"] == f"req-deny-{provider_type}"
    assert event["details"] == {
        "destination_host": "models.example.test",
        "bytes_out": 0,
        "bytes_in": 0,
    }
    _assert_no_content_written(root)


@pytest.mark.asyncio
async def test_request_outside_allowlist_produces_one_deny_event_and_sends_nothing(
    audited_app, model_server
):
    app, logger, root = audited_app
    port, received = model_server
    policy = EgressPolicy.for_endpoint(f"http://127.0.0.1:{port}/v1")
    with app.app_context(), bound_observation_context("req-outside"):
        async with model_async_client(
            policy, timeout=5, audit_resolver=resolve_model_egress_audit
        ) as client:
            with pytest.raises(EgressDenied):
                await client.post(
                    f"http://localhost:{port}/v1/responses",
                    content=PROMPT.encode(),
                )

    assert received == []
    records = _records(logger)
    assert len(records) == 1
    (event,) = records
    assert event["status"] == "deny"
    assert event["details"]["destination_host"] == "localhost"
    assert event["details"]["bytes_out"] == 0
    _assert_no_content_written(root)
