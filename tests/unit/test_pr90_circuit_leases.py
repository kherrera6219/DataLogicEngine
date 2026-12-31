"""Provider circuit ownership across concurrent requests, retries and cancellation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import GovernedContext, GovernedMode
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


def _attempt(gateway):
    request = _request(constraints={"max_provider_calls": 2})
    context = GovernedContext(
        request=request, query="fixture", provider_messages=request.messages
    )
    return _orchestrator(gateway)._execute_provider(context, save_user_message=False)


def _set_backoff_clock(monkeypatch, pause):
    monkeypatch.setattr(
        orchestrator,
        "asyncio",
        SimpleNamespace(
            sleep=pause,
            wait_for=asyncio.wait_for,
            CancelledError=asyncio.CancelledError,
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("healthy", [True, False])
async def test_recovery_allows_only_one_adapter_call_among_twenty(monkeypatch, healthy):
    breaker = CircuitBreaker("fixture", failure_threshold=1)
    breaker.record_failure()
    _allow_recovery(breaker)
    entered = asyncio.Event()
    release = asyncio.Event()

    class Held(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            self.provider_calls += 1
            entered.set()
            await release.wait()
            if not healthy:
                raise ConnectionError("fixture")
            return {"ok": True, "answer": "recovered"}

    gateway = Held()
    monkeypatch.setattr(gateway, "_get_circuit_breaker", lambda key: breaker)
    monkeypatch.setattr(gateway, "_provider_max_retries", lambda record: 2)
    trial = asyncio.create_task(_attempt(gateway))
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)
        others = await asyncio.wait_for(
            asyncio.gather(*(_attempt(gateway) for _ in range(19))), timeout=5
        )
        assert all(not result["ok"] for result in others)
        for result in others:
            assert [item["status"] for item in result["attempts"]] == ["circuit_open"]
        assert breaker.state == "HALF_OPEN"
    finally:
        release.set()
        outcome = await asyncio.wait_for(trial, timeout=5)
    assert outcome["ok"] is healthy
    assert gateway.provider_calls == 1
    assert breaker.state == ("CLOSED" if healthy else "OPEN")


@pytest.mark.asyncio
async def test_simultaneous_retries_wait_independently_and_honor_provider_delay(
    monkeypatch,
):
    waits = {}
    resumed = {}
    waiting = asyncio.Event()
    choose = iter([min, max])

    # The test clock releases only the chosen deadline at each step.
    async def pause(delay):
        resumed[delay] = asyncio.Event()
        waits[delay] = asyncio.current_task()
        if len(waits) == 3:
            waiting.set()
        await resumed[delay].wait()

    class Transient(_Gateway):
        @staticmethod
        def _provider_max_retries(record):
            return 2

        async def _direct_llm_call(self, *args, **kwargs):
            self.provider_calls += 1
            if self.provider_calls == 1:
                fail = ConnectionError("network unavailable")
                if self is directed:
                    fail.headers = {"Retry-After": "3"}
                raise fail
            return {"ok": True, "answer": "recovered"}

    monkeypatch.setattr(
        orchestrator,
        "random",
        SimpleNamespace(uniform=lambda low, high: next(choose)(low, high)),
    )
    _set_backoff_clock(monkeypatch, pause)
    directed = Transient()
    tasks = {
        asyncio.create_task(_attempt(g)): g
        for g in (Transient(), Transient(), directed)
    }
    try:
        await asyncio.wait_for(waiting.wait(), timeout=5)
        assert sorted(waits) == [0.25, 0.5, 3]
        assert tasks[waits[3]] is directed
        assert all(g.provider_calls == 1 for g in tasks.values())
        waits[0.5].cancel()
        with pytest.raises(asyncio.CancelledError):
            await waits[0.5]
        for delay in (0.25, 3):
            assert tasks[waits[delay]].provider_calls == 1
            resumed[delay].set()
            assert (await asyncio.wait_for(waits[delay], timeout=5))["ok"]
            assert tasks[waits[delay]].provider_calls == 2
        assert tasks[waits[0.5]].provider_calls == 1
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("reason", ["credentials", "deadline", "unconfirmed_usage"])
async def test_no_retry_on_final_refusal_or_uncertain_receipt(monkeypatch, reason):
    class Failed(_Gateway):
        @staticmethod
        def _provider_max_retries(record):
            return 2

        async def _direct_llm_call(self, *args, **kwargs):
            self.provider_calls += 1
            if reason == "credentials":
                raise ValueError("Invalid API key")
            error = ConnectionError("fixture")
            if reason == "deadline":
                error.headers = {"Retry-After": "600"}
            raise error

        async def _record_usage(self, *args, **kwargs):
            return reason != "unconfirmed_usage"

    async def no_delay(delay):
        pytest.fail("A terminal outcome entered retry backoff")

    _set_backoff_clock(monkeypatch, no_delay)
    gateway = Failed()
    result = await _attempt(gateway)
    assert not result["ok"]
    assert gateway.provider_calls == 1
    if reason == "unconfirmed_usage":
        assert result["failure"]["code"] == "PROVIDER_LEDGER_PERSISTENCE_FAILED"
