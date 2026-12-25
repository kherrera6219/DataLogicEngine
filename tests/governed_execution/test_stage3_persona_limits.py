"""G09. Keep durable usage ceilings independent of the answer-call allowance."""

import asyncio
from collections import Counter
from types import SimpleNamespace

import pytest
from flask import Flask
from sqlalchemy import null

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedContext,
    GovernedMode,
)
from backend.governed_execution.dynamic_personas import generate_persona_answers
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.provider_budget import ProviderBudgetPolicy
from extensions import db
from models import LLMProviderUsage
from tests.governed_execution.test_dynamic_personas import (
    _PersonaGateway,
    _orchestrator,
)
from tests.governed_execution.test_orchestrator import _request


class _MeteredGateway(_PersonaGateway):
    # Only dispatch is simulated. Every attempt goes through the normal SQL writer.
    _record_usage = LLMGateway._record_usage


@pytest.fixture(name="ledger")
def metered_ledger(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path / 'usage.db').as_posix()}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    app.extensions["dle_runtime"] = SimpleNamespace(
        runtime_root=tmp_path,
        ownership=SimpleNamespace(identity=None),
        instance_id="g09-test",
    )
    for window in ("SESSION", "DAY", "MONTH"):
        monkeypatch.setenv(f"AI_PROVIDER_CALLS_PER_{window}", "100")
    for window in ("DAY", "MONTH"):
        monkeypatch.setenv(f"AI_PROVIDER_TOKENS_PER_{window}", "1000000")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-1", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    with app.app_context():
        db.create_all()
        try:
            yield db.session
        finally:
            db.session.remove()
            db.engine.dispose()


def _standard_request():
    # Explicitly acknowledge the 80% warning to isolate the hard ceiling.
    return _request(
        mode=GovernedMode.STANDARD,
        session_id="metered-session",
        metadata={"budget_warning_confirmed": True},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("window", ["SESSION", "DAY", "MONTH"])
@pytest.mark.parametrize("remaining", [1, 4, 5])
async def test_durable_slots_include_personas_and_answer(
    monkeypatch, ledger, window, remaining
):
    request = _standard_request()
    ledger.add(LLMProviderUsage(session_id=request.session_id, purpose="prior"))
    ledger.commit()
    monkeypatch.setenv(f"AI_PROVIDER_CALLS_PER_{window}", str(1 + remaining))
    gateway = _MeteredGateway()
    gateway.db = ledger
    result = await _orchestrator(gateway).execute(request)
    ledger.remove()
    rows = ledger.query(LLMProviderUsage).filter_by(session_id=request.session_id).all()
    assert len(rows) == 1 + len(gateway.persona_calls) + gateway.provider_calls
    assert len(rows) <= 1 + remaining
    assert result.ok, result.failure
    assert gateway.provider_calls == 1
    assert len(gateway.persona_calls) == (4 if remaining == 5 else 0)
    assert Counter(row.purpose for row in rows)["persona"] == len(gateway.persona_calls)
    stage = next(stage for stage in result.stages if stage.name.startswith("layer_4"))
    generation = stage.outputs["dsqp"]["dynamic_generation"]
    if remaining < 5:
        assert generation["status"] == "not_run"
        assert generation["reason"].startswith("provider_budget:")
    else:
        assert generation["status"] == "generated"
        assert (
            len({row.idempotency_key for row in rows if row.purpose == "persona"}) == 4
        )


@pytest.mark.parametrize("window", ["DAY", "MONTH"])
@pytest.mark.parametrize("known_side", ["tokens_in", "tokens_out"])
def test_partial_usage_still_counts_known_tokens(
    monkeypatch, ledger, window, known_side
):
    monkeypatch.setenv(f"AI_PROVIDER_TOKENS_PER_{window}", "100")
    usage = {"tokens_in": null(), "tokens_out": null()}
    usage[known_side] = 98
    ledger.add(LLMProviderUsage(session_id="metered-session", **usage))
    ledger.commit()
    decision = ProviderBudgetPolicy(ledger).evaluate(
        context=GovernedContext(request=_standard_request()),
        projected_input_tokens=2,
        projected_output_tokens=1,
    )
    assert not decision.allowed
    assert decision.code == (
        "DAILY_TOKENS_HARD_LIMIT" if window == "DAY" else "MONTHLY_TOKENS_HARD_LIMIT"
    )
    assert decision.usage["daily_tokens"] == decision.usage["monthly_tokens"] == 98


@pytest.mark.asyncio
async def test_unreadable_ledger_prevents_all_dispatch(ledger):
    class Offline:
        def query(self, *args, **kwargs):
            raise OSError("usage ledger unavailable")

    gateway = _MeteredGateway()
    gateway.db = Offline()
    result = await _orchestrator(gateway).execute(_standard_request())
    assert not result.ok
    assert not gateway.persona_calls and not gateway.provider_calls
    assert "BUDGET_LEDGER_UNAVAILABLE" in repr(result.to_dict())
    assert ledger.query(LLMProviderUsage).count() == 0


async def _generate(gateway, query="Assess the evidence"):
    return await generate_persona_answers(
        GovernedContext(request=_standard_request(), query=query),
        gateway,
        risk_domain="standard",
        remaining_seconds=120,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["prompt_bytes", "estimated_cost"])
async def test_personas_include_each_prompt_and_projected_price(
    monkeypatch, ledger, limit
):
    gateway = _MeteredGateway()
    gateway.db = ledger
    if limit == "prompt_bytes":
        monkeypatch.setenv("AI_PROVIDER_TOKENS_PER_DAY", "32000")
    else:
        # Simulated owner price is $0.001 per call. Three calls would fit.
        monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "0.003")
    answers, summary = await _generate(gateway, "abcde" * 1100)
    assert not answers
    assert summary["status"] == "not_run"
    assert summary["reason"] == (
        "provider_budget:DAILY_TOKENS_HARD_LIMIT"
        if limit == "prompt_bytes"
        else "provider_budget:MONTHLY_SPEND_USD_HARD_LIMIT"
    )
    assert not gateway.persona_calls
    assert ledger.query(LLMProviderUsage).count() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("cancel", [True, False])
async def test_pending_personas_hold_slots_until_terminal_receipts(
    monkeypatch, ledger, cancel
):
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "5")
    started, release = asyncio.Event(), asyncio.Event()

    class Waiting(_MeteredGateway):
        started_calls = 0

        async def _direct_llm_call(self, *args, **kwargs):
            self.started_calls += 1
            if self.started_calls == 4:
                started.set()
            await release.wait()
            return await super()._direct_llm_call(*args, **kwargs)

    first = Waiting()
    second = _MeteredGateway()
    first.db = second.db = ledger
    task = asyncio.create_task(_generate(first))
    try:
        await asyncio.wait_for(started.wait(), timeout=8)
        ledger.remove()
        assert ledger.query(LLMProviderUsage).filter_by(purpose="persona").count() == 4
        answers, summary = await _generate(second)
        assert not answers and not second.persona_calls
        assert summary["reason"] == "provider_budget:SESSION_CALLS_HARD_LIMIT"
        if cancel:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            release.set()
            generated, _ = await asyncio.wait_for(task, timeout=8)
            assert len(generated) == 4
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    ledger.remove()
    rows = ledger.query(LLMProviderUsage).all()
    assert len(rows) == len({row.idempotency_key for row in rows}) == 4
    assert {row.status for row in rows} == ({"cancelled"} if cancel else {"completed"})
    assert all(row.success is (not cancel) for row in rows)
    if not cancel:
        assert {(row.tokens_in, row.tokens_out) for row in rows} == {(50, 80)}


@pytest.mark.asyncio
@pytest.mark.parametrize("receipt", [False, None, "raise"])
async def test_one_missing_receipt_withholds_all_persona_payloads(ledger, receipt):
    class MissingReceipt(_MeteredGateway):
        async def _record_usage(self, *args, **kwargs):
            if kwargs["attempt_number"] == 2:
                if receipt == "raise":
                    raise OSError("sensitive ledger write detail")
                return receipt
            return await super()._record_usage(*args, **kwargs)

    gateway = MissingReceipt()
    gateway.db = ledger
    answers, summary = await _generate(gateway)
    assert len(gateway.persona_calls) == 4
    assert not answers
    assert summary["status"] == "failed"
    assert summary["reason"] == "PROVIDER_LEDGER_PERSISTENCE_FAILED"
    assert "sensitive ledger write detail" not in repr(summary)
    assert {
        axis for axis, row in summary["axes"].items() if not row["ledger_persisted"]
    } == {"9"}
    ledger.remove()
    assert ledger.query(LLMProviderUsage).count() == 4
    assert ledger.query(LLMProviderUsage).filter_by(status="completed").count() == 3


@pytest.mark.asyncio
async def test_persona_without_price_cannot_use_a_dollar_cap(monkeypatch, ledger):
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "1.00")
    gateway = _MeteredGateway()
    gateway.db = ledger
    monkeypatch.setattr(gateway._governance, "estimate_cost_usd", lambda *args: None)

    answers, summary = await _generate(gateway)

    assert not answers and not gateway.persona_calls
    assert summary["reason"] == "provider_budget:MONTHLY_SPEND_USD_PRICE_UNKNOWN"
    assert ledger.query(LLMProviderUsage).count() == 0


@pytest.mark.asyncio
async def test_cancellation_does_not_erase_a_settled_persona(ledger):
    settled = asyncio.Event()
    release = asyncio.Event()

    class PartiallySettled(_MeteredGateway):
        async def _record_usage(self, *args, **kwargs):
            if kwargs["attempt_number"] != 1:
                await release.wait()
            persisted = await super()._record_usage(*args, **kwargs)
            if persisted:
                settled.set()
            return persisted

    gateway = PartiallySettled()
    gateway.db = ledger
    task = asyncio.create_task(_generate(gateway))
    try:
        await asyncio.wait_for(settled.wait(), timeout=8)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
        await asyncio.gather(task, return_exceptions=True)
    ledger.remove()
    rows = (
        ledger.query(LLMProviderUsage).order_by(LLMProviderUsage.attempt_number).all()
    )
    assert [row.status for row in rows] == [
        "completed",
        "cancelled",
        "cancelled",
        "cancelled",
    ]
    assert (rows[0].tokens_in, rows[0].tokens_out) == (50, 80)
