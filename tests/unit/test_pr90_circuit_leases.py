"""Provider circuit ownership across concurrent requests, retries and cancellation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta

import pytest

from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import GovernedMode
from backend.llm_gateway.gateway import CircuitBreaker
from tests.governed_execution.test_orchestrator import (
    _Gateway,
    _orchestrator,
    _request,
    _SlowGateway,
)


def _allow_recovery(breaker):
    breaker.last_failure_time = datetime.now(UTC) - timedelta(minutes=5)


@pytest.mark.parametrize("success", [True, False])
def test_old_call_cannot_resolve_a_new_probe(success):
    breaker = CircuitBreaker("fixture", failure_threshold=1)
    with ExitStack() as active:
        slow = breaker.acquire_attempt(active)
        first = breaker.acquire_attempt(active)
        first.record_failure()
        assert breaker.acquire_attempt(active) is None
        _allow_recovery(breaker)
        probe = breaker.acquire_attempt(active)
        assert probe.probing
        if success:
            slow.record_success()
        else:
            slow.record_failure()
        assert breaker.state == "HALF_OPEN"
        assert breaker.acquire_attempt(active) is None
        assert not breaker.register_probe_cleanup(active)
        probe.record_success()
        assert breaker.state == "CLOSED" and breaker.failures == 0
    assert breaker.state == "CLOSED"


def test_old_probe_cleanup_cannot_abandon_another_requests_probe():
    breaker = CircuitBreaker("fixture", failure_threshold=1)
    breaker.record_failure()
    _allow_recovery(breaker)
    with ExitStack() as second:
        with ExitStack() as first:
            probe = breaker.acquire_attempt(first)
            probe.record_failure()
            _allow_recovery(breaker)
            replacement = breaker.acquire_attempt(second)
            assert replacement.probing
        assert breaker.state == "HALF_OPEN"
        probe.record_success()
        assert breaker.acquire_attempt(second) is None
    assert breaker.state == "OPEN"
    replacement.record_success()
    assert breaker.state == "OPEN"


def test_parallel_recovery_grants_one_lease_and_abandoning_it_restarts_cooldown():
    breaker = CircuitBreaker("fixture", failure_threshold=1)
    breaker.record_failure()
    _allow_recovery(breaker)
    with ExitStack() as cleanup:
        stacks = [cleanup.enter_context(ExitStack()) for _ in range(32)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            attempts = list(pool.map(breaker.acquire_attempt, stacks))
        assert sum(item is not None for item in attempts) == 1
        assert breaker.state == "HALF_OPEN"
    assert breaker.state == "OPEN"
    assert not breaker.can_execute()


@pytest.mark.asyncio
async def test_cancelled_governed_call_releases_probe(monkeypatch):
    monkeypatch.setattr(orchestrator, "retrieve_evidence", lambda *a, **k: ([], []))
    gateway = _SlowGateway()
    breaker = CircuitBreaker("fixture", failure_threshold=1)
    breaker.record_failure()
    _allow_recovery(breaker)
    monkeypatch.setattr(gateway, "_get_circuit_breaker", lambda key: breaker)
    running = asyncio.create_task(
        _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))
    )
    try:
        await asyncio.wait_for(gateway.provider_started.wait(), timeout=10)
        assert breaker.state == "HALF_OPEN"
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)
    assert breaker.state == "OPEN"
    assert not breaker.can_execute()


@pytest.mark.asyncio
async def test_retry_is_not_sent_when_breaker_opens_during_backoff(monkeypatch):
    monkeypatch.setattr(orchestrator, "retrieve_evidence", lambda *a, **k: ([], []))

    class OfflineGateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            self.provider_calls += 1
            return {"ok": False, "error": "network error"}

    gateway = OfflineGateway()
    breaker = CircuitBreaker("fixture", failure_threshold=2)
    monkeypatch.setattr(gateway, "_get_circuit_breaker", lambda key: breaker)
    monkeypatch.setattr(gateway, "_provider_max_retries", lambda provider: 3)
    sleeps = []

    async def backoff(delay):
        sleeps.append(delay)
        breaker.record_failure()

    monkeypatch.setattr(orchestrator.asyncio, "sleep", backoff)
    await _orchestrator(gateway).execute(
        _request(mode=GovernedMode.ENHANCED, constraints={"max_provider_calls": 2})
    )
    assert len(sleeps) == 1
    assert breaker.state == "OPEN"
    assert gateway.provider_calls == 1
