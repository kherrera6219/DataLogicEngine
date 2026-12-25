"""G09. A post-restart receipt may settle only its exact live reservation."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from threading import Barrier
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from backend.governed_execution.contracts import GovernedContext
from backend.llm_gateway.provider_budget import AttemptEstimate, ProviderBudgetPolicy
from models import ExternalAPIKey, LLMProvider, LLMProviderUsage, User
from tests.governed_execution.test_stage3_persona_limits import (
    _MeteredGateway,
    _standard_request,
    metered_ledger as metered_ledger,
)


def _reserve(ledger):
    user = User(username="meter", _email="meter@example.invalid")
    provider = LLMProvider(name="mock", provider_type="openai")
    ledger.add_all([user, provider])
    ledger.flush()
    key = ExternalAPIKey(
        name="test", key_prefix="test", key_hash="fixture", user_id=user.id
    )
    ledger.add(key)
    ledger.flush()
    request = _standard_request()
    request.user_id = user.id
    request.api_key_id = str(key.id)
    attempt = AttemptEstimate(
        provider_id=provider.id,
        provider_type="openai",
        model="mock",
        purpose="answer",
        request_stage="provider_execution",
        attempt_number=1,
        idempotency_key=f"{request.request_id}:answer:1",
        tokens_in=80,
        tokens_out=60,
        cost_usd=0.60,
    )
    ledger.commit()
    decision, ids = ProviderBudgetPolicy(ledger).reserve(
        context=GovernedContext(request=request), attempts=[attempt]
    )
    assert decision.allowed and len(ids) == 1


def _receipt(ledger):
    hold = ledger.query(LLMProviderUsage).one()
    assert hold.status == "reserved" and not hold.success
    assert hold.user_id and hold.api_key_id and hold.provider_id and hold.run_id
    return dict(
        reservation_id=hold.id,
        idempotency_key=hold.idempotency_key,
        provider_id=hold.provider_id,
        provider_type=hold.provider_type,
        user_id=hold.user_id,
        api_key_id=str(hold.api_key_id),
        run_id=str(hold.run_id),
        session_id=hold.session_id,
        model=hold.model,
        purpose=hold.purpose,
        request_stage=hold.request_stage,
        attempt_number=hold.attempt_number,
        retry_index=hold.retry_index,
        tokens_in=20,
        tokens_out=10,
        latency_ms=42,
        success=True,
        status="completed",
        estimated_cost_usd=0.25,
    )


async def _settle(session, receipt):
    gateway = _MeteredGateway()
    gateway.db = session
    success = await gateway._record_usage(**receipt)
    assert not gateway.persona_calls and gateway.provider_calls == 0
    return success


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("reservation_id", None),
        ("reservation_id", UUID(int=123)),
        ("idempotency_key", "wrong"),
        ("provider_id", None),
        ("provider_type", "google"),
        ("model", "other"),
        ("user_id", None),
        ("api_key_id", None),
        ("run_id", str(UUID(int=123))),
        ("session_id", "other"),
        ("purpose", "persona"),
        ("request_stage", "other"),
        ("attempt_number", 2),
        ("retry_index", 1),
        ("attempt_number", 0),
        ("retry_index", -1),
        ("status", "reserved"),
        ("status", "failed"),
        ("tokens_in", -1),
        ("tokens_out", -1),
        ("estimated_cost_usd", -0.01),
        ("estimated_cost_usd", float("nan")),
        ("estimated_cost_usd", float("inf")),
    ],
)
async def test_inconsistent_receipt_cannot_reassign_or_release_hold(
    ledger, field, value
):
    _reserve(ledger)
    receipt = _receipt(ledger)
    ledger.remove()
    assert not await _settle(ledger, {**receipt, field: value})
    ledger.remove()
    assert _receipt(ledger) == receipt
    hold = ledger.query(LLMProviderUsage).one()
    assert (hold.tokens_in, hold.tokens_out, hold.estimated_cost_usd) == (80, 60, 0.60)


@pytest.mark.asyncio
async def test_receipt_after_process_exit_settles_once_without_dispatch(ledger):
    # The child owns its connection and exits immediately after reservation.
    # The parent has only the persisted hold. No client is created to recover it.
    uri = str(ledger.get_bind().url)
    assert uri.startswith("sqlite:///")
    script = """
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
import sys
from tests.governed_execution.test_stage3_reconciliation import _reserve
engine=create_engine(sys.argv[1])
try:
    with Session(engine) as ledger:
        _reserve(ledger)
finally:
    engine.dispose()
"""
    subprocess.run(
        [sys.executable, "-B", "-c", script, uri],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=60,
    )
    receipt = _receipt(ledger)
    ledger.remove()
    assert await _settle(ledger, receipt)
    assert not await _settle(ledger, {**receipt, "tokens_in": 2})
    ledger.remove()
    final = ledger.query(LLMProviderUsage).one()
    assert final.status == "completed" and final.success
    assert (final.tokens_in, final.tokens_out, final.estimated_cost_usd) == (
        20,
        10,
        0.25,
    )
    assert final.id == receipt["reservation_id"]


def test_concurrent_receipts_have_one_winner(ledger):
    _reserve(ledger)
    receipt = _receipt(ledger)
    engine = ledger.get_bind()
    ledger.remove()
    barrier = Barrier(2)

    def worker(tokens):
        with Session(engine) as session:
            barrier.wait(timeout=15)
            return asyncio.run(_settle(session, {**receipt, "tokens_in": tokens}))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, [20, 30]))
    assert results.count(True) == 1 and results.count(False) == 1
    assert (
        ledger.query(LLMProviderUsage).one().tokens_in == [20, 30][results.index(True)]
    )
