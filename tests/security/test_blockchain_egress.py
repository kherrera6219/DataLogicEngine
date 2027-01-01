"""External blockchain anchoring is disabled and legacy transport stays loopback-only."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from backend.truth_engine.truth_link import blockchain_adapter as adapter_module
from backend.truth_engine.truth_link.blockchain_adapter import (
    BlockchainAdapter,
    MerkleTree,
    blockchain_adapter,
)
from backend.truth_engine.truth_memory.commit_service import TruthMemoryCommitService
from core.security.egress_guard import EgressDenied, loopback_requests_session


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://outside.example",
        "http://outside.example:8545",
        "http://192.0.2.1:8545",
        "http://127.0.0.1@outside.example:8545",
        "http://user:pass@127.0.0.1:8545",
    ],
)
def test_blockchain_rejects_nonlocal_endpoints(endpoint):
    with pytest.raises(EgressDenied):
        BlockchainAdapter(rpc_url=endpoint)


class _RPCHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps(
            {"jsonrpc": "2.0", "id": request["id"], "result": "local"}
        ).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", "http://outside.example/")
        self.end_headers()

    def log_message(self, *_args):
        pass


@pytest.fixture
def rpc_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RPCHandler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield f"http://localhost:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


def test_blockchain_adapter_has_no_web3_or_simulated_anchor(rpc_server):
    adapter = BlockchainAdapter(rpc_url=rpc_server, private_key="0x" + "1" * 64)
    assert adapter.enabled is False
    assert adapter.rpc_url.startswith("http://127.0.0.1:")
    assert not hasattr(adapter, "w3")
    assert not hasattr(adapter, "account")
    assert not hasattr(adapter, "private_key")
    assert not hasattr(adapter, "_simulated_anchor")
    assert "web3" not in vars(adapter_module)
    assert "Web3" not in vars(adapter_module)


def test_anchor_returns_explicit_disabled_contract():
    root = MerkleTree(["event-1", "event-2"]).get_root()
    assert len(root) == 64
    int(root, 16)

    result = asyncio.run(
        blockchain_adapter.anchor_to_blockchain(root, {"run_id": "run-1"})
    )
    assert result["status"] == "disabled"
    assert result["reason"] == "not_configured"
    assert result["merkle_root"] == root
    assert result["network"] is None
    assert result["transaction_hash"] is None
    assert result["confirmed"] is False
    assert result["metadata"] == {"run_id": "run-1"}
    assert "simulated-production" not in json.dumps(result)


def test_commit_service_anchor_returns_disabled_and_never_simulated():
    run = SimpleNamespace(run_id="run-42", tier="3", status="pass")
    result = TruthMemoryCommitService._anchor_merkle_root(run, "a" * 64)
    assert result["status"] == "disabled"
    assert result["reason"] == "not_configured"
    assert result["transaction_hash"] is None
    assert result["confirmed"] is False
    assert "simulated-production" not in json.dumps(result)

    async def _inside_loop():
        return TruthMemoryCommitService._anchor_merkle_root(run, "b" * 64)

    loop_result = asyncio.run(_inside_loop())
    assert loop_result["status"] == "disabled"
    assert loop_result["transaction_hash"] is None
    assert loop_result["confirmed"] is False
    assert "simulated-production" not in json.dumps(loop_result)


def test_commit_service_anchor_sanitizes_internal_errors(monkeypatch):
    def _boom(_merkle_root, _metadata=None):
        raise RuntimeError("http://internal-secret:8545/token=supersecret")

    monkeypatch.setattr(blockchain_adapter, "disabled_anchor", _boom)
    run = SimpleNamespace(run_id="run-99", tier="3", status="pass")
    result = TruthMemoryCommitService._anchor_merkle_root(run, "c" * 64)
    serialized = json.dumps(result)
    assert result["status"] == "error"
    assert result["error"] == "external_anchoring_unavailable"
    assert result["transaction_hash"] is None
    assert result["confirmed"] is False
    assert "internal-secret" not in serialized
    assert "supersecret" not in serialized


def test_update_audit_artifact_fields_records_disabled_status(monkeypatch):
    import models

    event = SimpleNamespace(
        object_store_bucket=None,
        object_store_key=None,
        merkle_root=None,
        blockchain_anchor_tx="stale",
        blockchain_anchor_status="stale",
    )
    fake_session = MagicMock()
    fake_session.query.return_value.filter_by.return_value.first.return_value = event
    monkeypatch.setattr(models, "TruthAuditEvent", object())

    TruthMemoryCommitService._update_audit_artifact_fields(
        fake_session,
        event_id="evt-1",
        merkle_root="d" * 64,
        anchor={
            "status": "disabled",
            "reason": "not_configured",
            "transaction_hash": None,
            "confirmed": False,
        },
    )
    assert event.blockchain_anchor_tx is None
    assert event.blockchain_anchor_status == "disabled"


def test_local_session_refuses_redirects_and_other_origins(rpc_server):
    endpoint, session = loopback_requests_session(rpc_server)
    try:
        assert session.get(endpoint, allow_redirects=True, timeout=3).status_code == 302
        with pytest.raises(EgressDenied):
            session.get("http://outside.example/", timeout=3)
        with pytest.raises(EgressDenied):
            session.get(endpoint, headers={"Host": "outside.example"}, timeout=3)
        assert (
            session.get(
                endpoint, proxies={"http": "http://outside.example:8080"}, timeout=3
            ).status_code
            == 302
        )
    finally:
        session.close()
