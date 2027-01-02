"""Exercise a governed request against a local mock model."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.llm_gateway.gateway import GatewayRequest, LLMGateway
from backend.observability.context import bound_observation_context
from backend.security.audit_logger import AuditLogger


@contextmanager
def _record_model_connections(port: int):
    """Permit only TCP to this test's server for the duration of gateway processing."""
    allowed = ("127.0.0.1", port)
    observed = []
    blocked = 0
    getaddrinfo = socket.getaddrinfo

    def deny(*args, **kwargs):
        nonlocal blocked
        blocked += 1
        raise AssertionError("Unexpected socket or DNS operation")

    def numeric_address(host, port, family=0, type=0, proto=0, flags=0):
        if (host, port) != allowed:
            deny()
        return getaddrinfo(
            host, port, family, type, proto, flags | socket.AI_NUMERICHOST
        )

    def check(sock, address):
        if sock.type != socket.SOCK_STREAM or address != allowed:
            deny()
        observed.append(address)

    def guard(connect):
        def checked(sock, address):
            check(sock, address)
            return connect(sock, address)

        return checked

    with pytest.MonkeyPatch.context() as hooks:
        hooks.setattr(socket, "getaddrinfo", numeric_address)
        for name in (
            "gethostbyname",
            "gethostbyname_ex",
            "gethostbyaddr",
            "getnameinfo",
        ):
            hooks.setattr(socket, name, deny)
        for name in ("connect", "connect_ex"):
            hooks.setattr(socket.socket, name, guard(getattr(socket.socket, name)))
        hooks.setattr(socket.socket, "sendto", deny)
        if hasattr(socket.socket, "sendmsg"):
            hooks.setattr(socket.socket, "sendmsg", deny)
        if sys.platform == "win32":
            # The Windows proactor calls ConnectEx directly, bypassing socket.connect.
            from asyncio.windows_events import IocpProactor

            connect = IocpProactor.connect

            def proactor_connect(self, sock, address):
                check(sock, address)
                return connect(self, sock, address)

            hooks.setattr(IocpProactor, "connect", proactor_connect)
            hooks.setattr(IocpProactor, "sendto", deny)
        yield observed
    # A library can catch a refusal and retry. Even a recovered attempt fails the run.
    assert not blocked, "Blocked network attempts during governed request"


def test_cr_b5_recorder_detects_even_caught_connection_and_dns_denials():
    with (
        patch.object(socket.socket, "connect") as connect,
        patch.object(socket.socket, "connect_ex") as connect_ex,
        patch.object(socket, "getaddrinfo") as resolve,
        socket.socket() as sock,
    ):
        with pytest.raises(AssertionError, match="Blocked network attempts"):
            with _record_model_connections(12345) as observed:
                for call in (
                    lambda: sock.connect(("127.0.0.1", 12346)),
                    lambda: sock.connect_ex(("127.0.0.2", 12345)),
                    lambda: socket.getaddrinfo("model.invalid", 12345),
                ):
                    with pytest.raises(
                        AssertionError, match="Unexpected socket or DNS"
                    ):
                        call()
                assert observed == []
        connect.assert_not_called()
        connect_ex.assert_not_called()
        resolve.assert_not_called()


@pytest.mark.asyncio
async def test_governed_request_uses_loopback_model(app, monkeypatch, tmp_path):
    calls = []
    body_sizes = []

    class ModelHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            calls.append(self.path)
            request = self.rfile.read(int(self.headers["Content-Length"]))
            body = json.dumps(
                {
                    "id": "resp_local",
                    "object": "response",
                    "created_at": 1,
                    "status": "completed",
                    "model": "gpt-6.3-astra",
                    "output": [
                        {
                            "id": "msg_local",
                            "type": "message",
                            "status": "completed",
                            "role": "assistant",
                            "content": [
                                {
                                    "type": "output_text",
                                    "text": "Local response",
                                    "annotations": [],
                                }
                            ],
                        }
                    ],
                    "usage": {"input_tokens": 1, "output_tokens": 2, "total_tokens": 3},
                }
            ).encode()
            body_sizes.append((len(request), len(body)))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), ModelHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        endpoint = f"http://127.0.0.1:{server.server_port}/v1"
        monkeypatch.setenv("DLE_EXPERIMENTAL_AIR_GAP", "true")
        # conftest supplies a localhost URL even with USE_REDIS=False. Select
        # TruthLink's in-memory bus so the mock is the sole configured service.
        monkeypatch.delenv("REDIS_URL", raising=False)
        monkeypatch.setenv("OPENAI_BASE_URL", endpoint)
        monkeypatch.setenv("OPENAI_API_KEY", "local-test-key")
        audit = AuditLogger(
            {
                "log_dir": str(tmp_path / "ordinary"),
                "immutable_replica_dir": str(tmp_path / "replica"),
                "immutable_replica_enabled": True,
                "immutable_hmac_secret": "test-only-key",
            },
            auto_start=False,
        )
        monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "true")
        monkeypatch.setitem(app.config, "DLE_EXPERIMENTAL_EGRESS_AUDIT", True)
        monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
        from extensions import db
        from models import TraceRun, TraceStage

        request_id = "airgap-loopback-proof"
        with (
            app.app_context(),
            bound_observation_context(request_id),
            _record_model_connections(server.server_port) as observed,
        ):
            gateway = LLMGateway(db_session=db.session)
            provider = MagicMock()
            provider.id = uuid.uuid4()
            provider.name = "LocalMock"
            provider.provider_type = "openai"
            provider.model_id = "gpt-6.3-astra"
            provider.endpoint = endpoint
            provider.get_api_key.return_value = "local-test-key"
            provider.max_retries = 1
            provider.timeout_seconds = 30
            with (
                patch.object(
                    gateway,
                    "_get_eligible_providers",
                    AsyncMock(return_value=[provider]),
                ),
                patch.object(gateway, "_record_usage", AsyncMock()),
                patch.object(gateway, "_save_chat_message", AsyncMock()),
            ):
                response = await gateway.process(
                    GatewayRequest(
                        messages=[{"role": "user", "content": "Test local model"}],
                        run_ukg_pipeline=False,
                    )
                )
            assert response.ok is True, response.error
            assert calls == ["/v1/responses"]
            run = db.session.get(TraceRun, uuid.UUID(response.run_id))
            assert run is not None
            assert run.final_answer == "Local response"
            stages = run.stages.order_by(TraceStage.step_index).all()
            assert {
                "admission",
                "provider_execution",
                "layer_10_release_gate",
                "persistence",
            }.issubset({stage.name for stage in stages})
            assert all(stage.status == "completed" for stage in stages)
        assert observed == [server.server_address]
        assert not audit.pending_egress_attempts()
        start, final = [
            json.loads(line)["event"]
            for path in sorted((tmp_path / "replica").glob("audit_immutable_*.jsonl"))
            for line in path.read_bytes().splitlines()
        ]
        assert (start["event_type"], start["status"]) == ("egress_start", "pending")
        assert (final["event_type"], final["status"]) == ("egress", "allow")
        assert final["request_id"] == start["request_id"] == request_id
        assert start["details"]["destination_host"] == observed[0][0]
        ((sent, received),) = body_sizes
        assert final["details"] == {
            "destination_host": observed[0][0],
            "attempt_id": start["id"],
            "bytes_out": sent,
            "bytes_in": received,
        }
        if target := os.environ.get("DLE_GOVERNED_EGRESS_ATTESTATION_PATH"):
            report = {
                "schema_version": "dle.cr-b5-governed-request.v1",
                "revision": os.environ["GITHUB_SHA"],
                "generated_at": datetime.now(UTC).isoformat(),
                "platform": sys.platform,
                "status": "pass",
                "scope": "In-process Python socket calls during one synthetic governed request",
                "configured_endpoint": endpoint,
                "observed_hosts": sorted({host for host, _ in observed}),
                "observed_tcp_connections": [
                    {"host": host, "port": port} for host, port in observed
                ],
                "observed_model_paths": calls,
                "blocked_outbound_attempts": 0,
                "audit": {
                    "destination_host": final["details"]["destination_host"],
                    "decision": final["status"],
                    "body_bytes_out": sent,
                    "body_bytes_in": received,
                    "correlated_start_and_completion": True,
                },
                "excluded_surfaces": [
                    "startup and other requests",
                    "Redis-backed services and external data stores",
                    "native and child-process network activity",
                    "installed desktop and operating system traffic",
                    "live providers and provider-hosted searches",
                    "provider selection, usage recording, chat saves and UKG pipeline",
                ],
            }
            Path(target).write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
