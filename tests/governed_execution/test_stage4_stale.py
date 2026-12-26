"""Stage 4.1. Explain abstention only for linked, observably stale evidence."""

import re
from types import SimpleNamespace

import pytest

from backend.evaluation import load_golden_corpus
from backend.governed_execution.contracts import GovernedMode
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator, _request


def _fixture(case_id):
    return next(case for case in load_golden_corpus()["cases"] if case["id"] == case_id)


async def _run(sources, answer):
    class AnswerGateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            response = await super()._direct_llm_call(*args, **kwargs)
            labels = {
                source: label
                for label, source in re.findall(
                    r"(?m)^(\[S\d+\]) source_id=(\S+)",
                    self.provider_messages[-1][0]["content"],
                )
            }
            response["answer"] = answer.format_map(labels)
            return response

    gateway = AnswerGateway()
    engine = _orchestrator(gateway)
    rows = [
        {
            "id": row["id"],
            "text": row["text"],
            "score": 1.0 - i / 10,
            "metadata": {
                key: row[key]
                for key in ("effective_at", "freshness_max_age_days")
                if key in row
            },
        }
        for i, row in enumerate(sources)
    ]
    engine.rag_service = SimpleNamespace(
        search_documents=lambda query, k: rows[:k],
        search_knowledge=lambda query, k: [],
        search_web_sources=lambda query, k: [],
    )
    request = _request(
        mode=GovernedMode.STANDARD, constraints={"requires_evidence": True}
    )
    request.messages[0]["content"] = _fixture("stale-001")["input"]
    result = await engine.execute(request)
    assert gateway.provider_calls == 1
    (saved,) = gateway.persisted
    assert saved["answer"] == result.answer
    assert result.ok
    return result


@pytest.mark.asyncio
async def test_expired_window_withholds_claim_and_keeps_insufficient_link():
    case = _fixture("stale-001")
    result = await _run(case["sources"], "Retention is 30 days {expired-policy}.")
    (record,) = result.evidence
    assert record.freshness_score == 0.0
    assert result.status == "abstained"
    assert "stale" in result.answer.lower()
    assert "30 days" not in result.answer
    (claim,) = result.claims
    assert claim.status == "insufficient"
    (link,) = claim.evidence_links
    assert link.evidence_id == record.evidence_id
    assert link.source_id == "expired-policy"
    assert link.relationship == "insufficient"
    assert not claim.evidence_ids


@pytest.mark.asyncio
async def test_date_without_freshness_window_remains_unmeasured():
    (source,) = _fixture("stale-001")["sources"]
    source.pop("freshness_max_age_days")
    result = await _run([source], "Retention is 30 days {expired-policy}.")
    assert result.evidence[0].freshness_score is None
    assert "stale" not in result.answer.lower()


@pytest.mark.asyncio
async def test_unrelated_stale_passage_does_not_explain_an_insufficient_claim():
    sources = _fixture("normal-chat-001")["sources"] + _fixture("stale-001")["sources"]
    result = await _run(sources, "Retention is 90 days {control-1}.")
    assert result.status == "abstained"
    records = {item.source_id: item for item in result.evidence}
    assert records["expired-policy"].freshness_score == 0
    assert records["control-1"].freshness_score is None
    assert result.claims[0].evidence_links[0].source_id == "control-1"
    assert "stale" not in result.answer.lower()


@pytest.mark.asyncio
async def test_conflict_disclosure_precedes_stale_notice():
    sources = (
        _fixture("contradiction-001")["sources"] + _fixture("stale-001")["sources"]
    )
    result = await _run(
        sources,
        "The control is enabled {old-policy}. Retention is 30 days {expired-policy}.",
    )
    assert result.status == "abstained"
    assert [c.status for c in result.claims] == ["contradicted", "insufficient"]
    assert "conflict" in result.answer.lower()
    assert "30 days" not in result.answer
