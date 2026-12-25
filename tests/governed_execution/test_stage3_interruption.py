"""G09. Interruption and simultaneous calls against one durable ledger."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session

from backend.governed_execution.contracts import GovernedContext, GovernedMode
from backend.llm_gateway.governance import AIGovernanceEngine
from backend.llm_gateway.provider_budget import AttemptEstimate, ProviderBudgetPolicy
from models import LLMProviderUsage
from tests.governed_execution.test_stage3_persona_limits import (
    metered_ledger as metered_ledger,
    _MeteredGateway,
    _standard_request,
    _orchestrator,
)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["two_requests", "cancel"])
async def test_one_slot_covers_concurrent_and_cancelled_attempts(
    monkeypatch, ledger, mode
):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "1")
    started, release = asyncio.Event(), asyncio.Event()
    attempts = []

    class Waiting(_MeteredGateway):
        async def _direct_llm_call(self, *args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                started.set()
                await release.wait()
            return await super()._direct_llm_call(*args, **kwargs)

    def runner():
        gw = Waiting()
        gw.db = ledger
        return _orchestrator(gw).execute(_standard_request())

    first = asyncio.create_task(runner())
    try:
        await asyncio.wait_for(started.wait(), timeout=8)
        if mode == "cancel":
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
        await asyncio.wait_for(runner(), timeout=8)
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
    ledger.remove()
    rows = ledger.query(LLMProviderUsage).filter_by(session_id="metered-session").all()
    assert len(attempts) == 1, (len(attempts), [r.status for r in rows])
    assert len(rows) == 1
    if mode == "cancel":
        assert rows[0].status == "cancelled"


@pytest.mark.asyncio
async def test_failed_persona_ledger_write_stops_answer(ledger):
    class FailingLedger(_MeteredGateway):
        async def _record_usage(self, *args, **kwargs):
            if kwargs.get("purpose") == "persona":
                return False
            return await super()._record_usage(*args, **kwargs)

    gw = FailingLedger()
    gw.db = ledger
    result = await _orchestrator(gw).execute(_standard_request())
    assert gw.persona_calls
    assert gw.provider_calls == 0
    assert not result.ok

    assert result.failure.code == "PROVIDER_LEDGER_PERSISTENCE_FAILED"
    assert ledger.query(LLMProviderUsage).filter_by(status="reserved").count() == 4


def _reserve(session, cost=0.3):
    return ProviderBudgetPolicy(session).reserve(
        context=GovernedContext(request=_standard_request()),
        attempts=[
            AttemptEstimate(
                provider_id=None,
                provider_type="openai",
                model="mock",
                purpose="answer",
                request_stage="provider_execution",
                attempt_number=1,
                idempotency_key=str(uuid4()),
                tokens_in=53,
                tokens_out=7,
                cost_usd=cost,
            )
        ],
    )


@pytest.mark.parametrize(
    ("ceiling", "limit", "code"),
    [
        ("AI_PROVIDER_CALLS_PER_SESSION", "1", "SESSION_CALLS_HARD_LIMIT"),
        ("AI_PROVIDER_TOKENS_PER_DAY", "100", "DAILY_TOKENS_HARD_LIMIT"),
        ("AI_PROVIDER_SPEND_USD_PER_MONTH", "0.5", "MONTHLY_SPEND_USD_HARD_LIMIT"),
    ],
)
def test_parallel_sessions_cannot_double_spend(
    monkeypatch, ledger, ceiling, limit, code
):
    monkeypatch.setenv(ceiling, limit)
    barrier = Barrier(4)
    engine = ledger.get_bind()

    def worker():
        with Session(engine) as independent:
            barrier.wait(timeout=8)
            return _reserve(independent)

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(worker) for _ in range(4)]
        results = [f.result(timeout=12) for f in futures]
    assert sorted(decision.code for decision, _ in results) == sorted(
        ["BUDGET_OK", code, code, code]
    )
    row = ledger.query(LLMProviderUsage).one()
    assert row.status == "reserved" and not row.success
    assert (row.tokens_in, row.tokens_out, row.estimated_cost_usd) == (53, 7, 0.3)
    assert [ids for decision, ids in results if decision.allowed] == [[row.id]]


@pytest.mark.parametrize("price", [None, -0.01, float("nan"), float("inf")])
def test_bad_forecast_never_creates_a_hold_under_cap(ledger, monkeypatch, price):
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "1")
    budget, ids = _reserve(ledger, price)
    assert not budget.allowed and budget.code == "MONTHLY_SPEND_USD_PRICE_UNKNOWN"
    assert not ids and not ledger.query(LLMProviderUsage).count()


@pytest.mark.parametrize("price", ["-0.01", "NaN", "Infinity", "true"])
def test_invalid_unit_price_cannot_hide_in_total(monkeypatch, price):
    monkeypatch.setenv(
        "AI_MODEL_PRICING_USD_PER_1K", '{"x":{"input":' + price + ',"output":10}}'
    )
    assert AIGovernanceEngine.estimate_cost_usd("x", 10, 10) is None


def test_unknown_history_blocks_a_priced_call_under_cap(ledger, monkeypatch):
    ledger.add(
        LLMProviderUsage(session_id="a-different-session", estimated_cost_usd=None)
    )
    ledger.commit()
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "1")
    budget, ids = _reserve(ledger)
    assert not budget.allowed and budget.code == "MONTHLY_SPEND_USD_PRICE_UNKNOWN"
    assert not ids and ledger.query(LLMProviderUsage).count() == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("personas", ["true", "false"])
async def test_unpriced_search_with_cap_never_opens_client(
    ledger, monkeypatch, personas
):
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "true")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", personas)
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "10")
    gateway = _MeteredGateway()
    gateway.db = ledger
    result = await _orchestrator(gateway).execute(_standard_request())
    assert not result.ok and gateway.provider_calls == 0
    assert not gateway.persona_calls
    assert "MONTHLY_SPEND_USD_PRICE_UNKNOWN" in repr(result.to_dict())
    assert ledger.query(LLMProviderUsage).count() == 0


@pytest.mark.asyncio
async def test_reservation_write_failure_blocks_dispatch(ledger):
    engine = ledger.get_bind()

    def unavailable(conn, cursor, statement, parameters, context, executemany):
        if statement.lower().startswith("insert into llm_provider_usage"):
            raise OSError("simulated disk failure")

    event.listen(engine, "before_cursor_execute", unavailable)
    try:
        gateway = _MeteredGateway()
        gateway.db = ledger
        result = await _orchestrator(gateway).execute(_standard_request())
    finally:
        event.remove(engine, "before_cursor_execute", unavailable)
    assert not result.ok
    assert "BUDGET_LEDGER_UNAVAILABLE" in repr(result.to_dict())
    assert not gateway.persona_calls and not gateway.provider_calls
    assert ledger.query(LLMProviderUsage).count() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("reported", [True, False])
async def test_failed_attempts_keep_reported_usage_or_unresolved_hold(
    ledger, monkeypatch, reported
):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")

    class Failing(_MeteredGateway):
        async def _direct_llm_call(self, *args, **kwargs):
            return {
                "ok": False,
                "error": "provider unavailable",
                "usage": {"prompt_tokens": 21, "completion_tokens": 2}
                if reported
                else {},
            }

    gateway = Failing()
    gateway.db = ledger
    result = await _orchestrator(gateway).execute(_standard_request())
    assert not result.ok
    ledger.remove()
    row = ledger.query(LLMProviderUsage).one()
    assert row.status == "failed" and not row.success
    if reported:
        assert (row.tokens_in, row.tokens_out, row.pricing_status) == (
            21,
            2,
            "available",
        )
    else:
        assert row.tokens_in > 0 and row.tokens_out == _standard_request().max_tokens
        assert row.pricing_status == "reserved"


@pytest.mark.asyncio
@pytest.mark.parametrize("slots", [1, 2])
async def test_retry_requires_its_own_slot_and_settles_once(ledger, monkeypatch, slots):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", str(slots))
    starts = []

    class Retry(_MeteredGateway):
        @staticmethod
        def _provider_max_retries(record):
            return 2

        async def _direct_llm_call(self, *args, **kwargs):
            starts.append(1)
            if len(starts) == 1:
                raise ConnectionError("network down")
            return await super()._direct_llm_call(*args, **kwargs)

    gateway = Retry()
    gateway.db = ledger
    request = _standard_request()
    request.mode = GovernedMode.ENHANCED
    await _orchestrator(gateway).execute(request)
    ledger.remove()
    rows = (
        ledger.query(LLMProviderUsage).order_by(LLMProviderUsage.attempt_number).all()
    )
    assert len(starts) == len(rows) == slots
    assert [(row.status, row.retry_index) for row in rows] == [
        ("failed", 0),
        ("completed", 1),
    ][:slots]
    assert len({row.idempotency_key for row in rows}) == slots


@pytest.mark.asyncio
async def test_uncapped_search_cannot_create_fake_price_history(ledger, monkeypatch):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "true")
    gateway = _MeteredGateway()
    gateway.db = ledger
    await _orchestrator(gateway).execute(_standard_request())
    ledger.remove()
    row = ledger.query(LLMProviderUsage).one()
    assert row.status == "completed" and row.estimated_cost_usd is None
    assert row.pricing_status == "unknown"
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "1")
    budget, holds = _reserve(ledger)
    assert budget.code == "MONTHLY_SPEND_USD_PRICE_UNKNOWN" and not holds


@pytest.mark.asyncio
async def test_cancelled_hold_rejects_late_completion(ledger):
    decision, ids = _reserve(ledger)
    assert decision.allowed
    before = ledger.query(LLMProviderUsage).one()
    key = before.idempotency_key
    ledger.remove()
    ProviderBudgetPolicy(ledger).cancel(ids[0])
    gateway = _MeteredGateway()
    gateway.db = ledger
    recorded = await gateway._record_usage(
        None,
        "openai",
        None,
        None,
        "",
        "metered-session",
        "mock",
        20,
        10,
        5,
        True,
        estimated_cost_usd=0.01,
        idempotency_key=key,
        reservation_id=ids[0],
    )
    assert recorded is False
    after = ledger.query(LLMProviderUsage).one()
    assert after.status == "cancelled" and not after.success
    assert after.estimated_cost_usd == 0.3


@pytest.mark.asyncio
async def test_ledger_update_failure_withholds_response_and_retains_capacity(
    ledger, monkeypatch
):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "1")
    engine = ledger.get_bind()

    def unavailable(conn, cursor, statement, parameters, context, executemany):
        if statement.lower().startswith("update llm_provider_usage"):
            raise OSError("simulated settlement failure")

    event.listen(engine, "before_cursor_execute", unavailable)
    try:
        gateway = _MeteredGateway()
        gateway.db = ledger
        result = await _orchestrator(gateway).execute(_standard_request())
    finally:
        event.remove(engine, "before_cursor_execute", unavailable)
    assert not result.ok and gateway.provider_calls == 1
    assert "PROVIDER_LEDGER_PERSISTENCE_FAILED" in repr(result.to_dict())
    budget, holds = _reserve(ledger)
    assert budget.code == "SESSION_CALLS_HARD_LIMIT" and not holds
    assert ledger.query(LLMProviderUsage).one().status == "reserved"
