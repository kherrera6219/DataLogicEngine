"""UP-7.7 deterministic chaos & fault-injection matrix.

Exercises all 5 data-plane stores (PostgreSQL, Redis, Neo4j, Chroma, SeaweedFS)
crossed with all 3 supported model provider transports (OpenAI, Google, Anthropic)
under deterministic faults with zero real network sockets:
- typed error classification (never silent success defaults)
- zero hangs (bounded completion)
- durable ``pending-reconciliation.jsonl`` receipts on audit DB failure
- optional atomic Redis TTL ``CircuitBreaker`` with clean local fallback
"""

from __future__ import annotations

from contextlib import ExitStack
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock
import uuid

import pytest

from backend.llm_gateway.gateway import CircuitBreaker, LLMGateway
from backend.llm_gateway.governance import AIGovernanceEngine, AuditWriteStatus
from backend.mcp_server.live_state import MCPLiveStateUnavailable, RedisMCPLiveState
from backend.runtime.podman_data_plane import (
    PodmanDataPlaneError,
    PodmanDataPlaneManager,
)

STORES = ("postgresql", "redis", "neo4j", "chroma", "minio")
PROVIDERS = ("openai", "google", "anthropic")


class _FakeRedisBreakerClient:
    """In-memory atomic evaluator matching the CircuitBreaker Lua contract."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.hashes: dict[str, dict[str, Any]] = {}
        self.ttls: dict[str, int] = {}
        self.calls: list[str] = []

    def eval(self, script: str, numkeys: int, *args: Any) -> list[Any]:
        assert numkeys == 1
        if self.fail:
            raise ConnectionError("redis connection refused")
        key = str(args[0])
        if "HSET" in script and "outcome" in script:
            self.calls.append("finish")
            _now, recovery, threshold, outcome, attempt_gen, has_attempt, probing = (
                float(args[1]),
                float(args[2]),
                int(args[3]),
                str(args[4]),
                int(args[5]),
                int(args[6]),
                int(args[7]),
            )
            bucket = self.hashes.setdefault(
                key,
                {"state": "CLOSED", "failures": 0, "generation": 0, "opened_at": 0.0},
            )
            state = str(bucket["state"])
            gen = int(bucket["generation"])
            failures = int(bucket["failures"])
            ttl = max(int(recovery * 2), 10)
            if has_attempt == 0:
                if state != "CLOSED":
                    return [state, failures, gen]
            else:
                if attempt_gen != gen:
                    return [state, failures, gen]
                if outcome == "abandon" and probing == 0:
                    return [state, failures, gen]
            if outcome == "success":
                if state == "HALF_OPEN":
                    gen += 1
                bucket.update(
                    {
                        "state": "CLOSED",
                        "failures": 0,
                        "generation": gen,
                        "opened_at": 0.0,
                    }
                )
                self.ttls[key] = ttl
                return ["CLOSED", 0, gen]
            if outcome == "failure":
                failures += 1
            bucket["failures"] = failures
            bucket["opened_at"] = float(args[1])
            if state == "HALF_OPEN" or failures >= threshold:
                gen += 1
                state = "OPEN"
                bucket["state"] = "OPEN"
                bucket["generation"] = gen
            self.ttls[key] = ttl
            return [state, failures, gen]

        self.calls.append("admit")
        now, recovery = float(args[1]), float(args[2])
        bucket = self.hashes.get(
            key, {"state": "CLOSED", "failures": 0, "generation": 0, "opened_at": 0.0}
        )
        state = str(bucket["state"])
        gen = int(bucket["generation"])
        opened_at = float(bucket["opened_at"])
        if state == "CLOSED":
            return [1, "CLOSED", gen, 0]
        if state == "OPEN" and (now - opened_at) > recovery:
            bucket["state"] = "HALF_OPEN"
            self.hashes[key] = bucket
            self.ttls[key] = max(int(recovery * 2), 10)
            return [1, "HALF_OPEN", gen, 1]
        return [0, state, gen, 0]


def _make_manager_stub() -> PodmanDataPlaneManager:
    manager = object.__new__(PodmanDataPlaneManager)
    manager.credentials = {
        "postgresql": SimpleNamespace(username="dle_app", password="pw"),
        "redis": SimpleNamespace(username="dle_redis", password="pw"),
        "neo4j": SimpleNamespace(username="neo4j", password="pw"),
        "object_store_app": SimpleNamespace(access_key="ak", secret_key="sk"),
    }
    manager.connection_settings = lambda: {  # type: ignore[method-assign]  # UP-7.7 stub
        "database_url": "postgresql://dle_app:pw@127.0.0.1:5432/datalogic",
        "redis_url": "redis://dle_redis:pw@127.0.0.1:6379/0",
        "neo4j_uri": "bolt://127.0.0.1:7687",
        "neo4j_user": "neo4j",
        "neo4j_password": "pw",
        "chroma_host": "127.0.0.1",
        "chroma_port": 8000,
        "object_endpoint": "http://127.0.0.1:8333",
        "object_access_key": "ak",
        "object_secret_key": "sk",
        "object_region": "us-east-1",
        "object_buckets": ("audit-logs",),
    }
    return manager


def _inject_store_fault(monkeypatch: pytest.MonkeyPatch, store: str) -> None:
    if store == "postgresql":
        fake_pg = SimpleNamespace(
            connect=MagicMock(side_effect=ConnectionError("pg down"))
        )
        monkeypatch.setitem(sys.modules, "psycopg2", fake_pg)
    elif store == "redis":
        fake_redis = SimpleNamespace(
            Redis=SimpleNamespace(
                from_url=MagicMock(
                    return_value=SimpleNamespace(
                        ping=MagicMock(side_effect=TimeoutError("redis timeout"))
                    )
                )
            )
        )
        monkeypatch.setitem(sys.modules, "redis", fake_redis)
    elif store == "neo4j":
        fake_driver = SimpleNamespace(
            verify_connectivity=MagicMock(side_effect=ConnectionError("neo4j down")),
            close=MagicMock(),
        )
        fake_neo4j = SimpleNamespace(
            GraphDatabase=SimpleNamespace(driver=MagicMock(return_value=fake_driver))
        )
        monkeypatch.setitem(sys.modules, "neo4j", fake_neo4j)
    elif store == "chroma":
        monkeypatch.setattr(
            "backend.runtime.podman_data_plane.local_http_get",
            MagicMock(side_effect=OSError("chroma connection reset")),
        )
    elif store == "minio":
        fake_s3 = SimpleNamespace(
            list_objects_v2=MagicMock(side_effect=ConnectionError("seaweedfs down"))
        )
        monkeypatch.setattr(
            "backend.runtime.podman_data_plane.loopback_s3_client",
            MagicMock(return_value=fake_s3),
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("store", STORES)
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_chaos_matrix_typed_errors_zero_hang_and_reconciliation_receipt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    store: str,
    provider: str,
) -> None:
    started = time.monotonic()
    _inject_store_fault(monkeypatch, store)
    manager = _make_manager_stub()

    # 1. Data-plane store fault produces a typed exception quickly (zero hang).
    expected_exc = (
        PodmanDataPlaneError if store == "chroma" else (ConnectionError, TimeoutError)
    )
    with pytest.raises(expected_exc):
        manager._probe_protocol(store)

    # 2. Provider transport fault returns explicit typed failure dict (never ok=True).
    class _FaultingProvider:
        async def complete(self, **_kwargs: Any) -> Any:
            raise TimeoutError(f"{provider} transport timed out during {store} outage")

    gateway = LLMGateway()
    outcome = await gateway._direct_llm_call(
        _FaultingProvider(),
        model=f"{provider}-fixture",
        messages=[{"role": "user", "content": "chaos check"}],
        temperature=0.0,
        max_tokens=32,
    )
    assert outcome["ok"] is False
    assert isinstance(outcome["exception"], TimeoutError)
    assert provider in outcome["error"]

    # 3. Audit DB outage writes a durable pending-reconciliation.jsonl receipt.
    audit_dir = tmp_path / f"{store}-{provider}"
    monkeypatch.setenv("AUDIT_LOG_DIR", str(audit_dir))
    run_id = str(uuid.uuid4())
    gov = AIGovernanceEngine(db_session=None)
    status = gov.record_audit_event(
        run_id=run_id,
        provider=provider,
        model=f"{provider}-fixture",
        success=False,
        error_code="CHAOS_FAULT",
    )
    assert isinstance(status, AuditWriteStatus)
    assert status.persisted is False
    assert status.reason == "audit_db_session_missing"
    assert status.receipt_written is True
    receipt_path = audit_dir / "pending-reconciliation.jsonl"
    assert receipt_path.is_file()
    lines = [
        json.loads(line)
        for line in receipt_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(lines) == 1
    assert lines[0]["event_id"] == status.event_id
    assert lines[0]["run_id"] == run_id
    assert lines[0]["failed_sinks"] == ["ai_audit_db"]

    assert (time.monotonic() - started) < 2.0


def test_redis_live_state_fault_raises_typed_error() -> None:
    broken_redis = SimpleNamespace(
        pipeline=MagicMock(side_effect=ConnectionError("redis down"))
    )
    live = RedisMCPLiveState(broken_redis)
    with pytest.raises(MCPLiveStateUnavailable):
        live.record_execution("mcp-1", "exec-1", "running")


def test_circuit_breaker_redis_ttl_atomic_state_and_local_fallback() -> None:
    fake_redis = _FakeRedisBreakerClient()
    cb_a = CircuitBreaker(
        "openai", failure_threshold=2, recovery_timeout=5, redis_client=fake_redis
    )
    cb_b = CircuitBreaker(
        "openai", failure_threshold=2, recovery_timeout=5, redis_client=fake_redis
    )
    assert cb_a.backend_mode == "redis"

    with ExitStack() as stack:
        attempt = cb_a.acquire_attempt(stack)
        assert attempt is not None
        attempt.record_failure()
    with ExitStack() as stack:
        attempt = cb_b.acquire_attempt(stack)
        assert attempt is not None
        attempt.record_failure()

    assert cb_b.state == "OPEN"
    assert fake_redis.ttls["dle:cb:openai"] >= 10
    with ExitStack() as stack:
        assert cb_a.acquire_attempt(stack) is None

    # Redis outage falls back cleanly to local thread-safe state.
    fake_redis.fail = True
    local_cb = CircuitBreaker(
        "anthropic", failure_threshold=1, recovery_timeout=60, redis_client=fake_redis
    )
    with ExitStack() as stack:
        attempt = local_cb.acquire_attempt(stack)
        assert attempt is not None
        attempt.record_failure()
    assert local_cb.backend_mode == "local_fallback"
    assert local_cb.last_redis_error == "ConnectionError"
    assert local_cb.state == "OPEN"
    with ExitStack() as stack:
        assert local_cb.acquire_attempt(stack) is None
