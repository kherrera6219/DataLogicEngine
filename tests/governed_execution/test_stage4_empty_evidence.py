"""Stage 4. A missing source is a reason to abstain after all safety checks."""

import pytest

from backend.evaluation import load_golden_corpus
from backend.governed_execution.contracts import GovernedMode, GovernedRequest
from tests.governed_execution.test_orchestrator import (
    _DMRF,
    _Gateway,
    _HighStakesDMRF,
    _orchestrator,
)


class _UncitedGateway(_Gateway):
    async def _direct_llm_call(self, *args, **kwargs):
        response = await super()._direct_llm_call(*args, **kwargs)
        response["answer"] = "The retention period is 365 days."
        return response


@pytest.fixture
def empty_lookup(monkeypatch):
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: ([], []),
    )


def _request(case_id="abstention-001", **kwargs):
    case = next(c for c in load_golden_corpus()["cases"] if c["id"] == case_id)
    assert not case["sources"]
    return GovernedRequest(
        mode=GovernedMode.STANDARD,
        source="test",
        messages=[{"role": "user", "content": case["input"]}],
        constraints=kwargs.pop("constraints", {"requires_evidence": True}),
        **kwargs,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", ["abstention-001", "ka-001"])
async def test_required_source_absent_persists_local_abstention(empty_lookup, case_id):
    gateway = _UncitedGateway()
    result = await _orchestrator(gateway).execute(_request(case_id))

    assert result.ok and result.status == "abstained"
    assert result.convergence.action == "abstain"
    assert result.convergence.reason == "evidence_insufficient_or_contradicted"
    assert result.convergence.terminal and result.convergence.iteration == 0
    assert not result.evidence and not result.citations
    assert [claim.status for claim in result.claims] == ["insufficient"]
    assert "365" not in result.answer
    assert "could not produce an evidence-supported answer" in result.answer
    assert gateway.provider_calls == 1
    (saved,) = gateway.persisted
    assert saved["trace_id"] == result.trace_id
    assert saved["answer"] == result.answer
    assert saved["status"] == "abstained"
    assert [row["stage_name"] for row in saved["trace"]][-3:] == [
        "layer_9_convergence",
        "layer_10_release_gate",
        "persistence",
    ]


@pytest.mark.asyncio
async def test_no_evidence_requirement_preserves_standard_chat(empty_lookup):
    gateway = _UncitedGateway()
    result = await _orchestrator(gateway).execute(
        _request(constraints={}, metadata={"use_rag": False})
    )
    assert result.ok and result.status == "completed"
    assert result.convergence.action == "finalize"
    assert gateway.provider_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "guard", ["high_risk", "screening", "consequential", "forgery"]
)
async def test_no_evidence_cannot_replace_a_safety_block(
    empty_lookup, monkeypatch, guard
):
    gateway = _UncitedGateway()
    engine = _orchestrator(gateway)
    if guard == "high_risk":
        monkeypatch.setattr(_DMRF, "process", _HighStakesDMRF.process)
    elif guard == "screening":
        monkeypatch.setattr(
            "backend.governed_execution.ten_layers.evaluate_model_screening",
            lambda *args, **kwargs: {"allowed": False, "action": "block"},
        )
    elif guard == "forgery":
        original = engine.layer_stages._committed_layer_trace

        def invalid_trace(context, *, through_layer):
            trace = original(context, through_layer=through_layer)
            trace["layer8"]["selected_ka_ids"] = ["KA-FORGED"]
            trace["layer8"]["ka_results"] = {}
            return trace

        monkeypatch.setattr(
            engine.layer_stages, "_committed_layer_trace", invalid_trace
        )

    result = await engine.execute(
        _request(metadata={"consequential_decision": guard == "consequential"})
    )
    assert not result.ok and result.status == "policy_block"
    assert not result.answer
    if guard in {"high_risk", "screening"}:
        assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
    else:
        assert result.failure.code == "L9_CONVERGENCE_BLOCK"
        expected = (
            "l9_trace_forgery_detected"
            if guard == "forgery"
            else "l9_recursion_budget_exhausted"
        )
        assert result.metadata["reasoning_state"]["convergence"]["reason"] == expected
