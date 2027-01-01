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


def test_rag5_pre_retrieval_freshness_and_web_cache_ttl():
    from datetime import UTC, datetime, timedelta

    from backend.governed_execution.contracts import GovernedContext, GovernedRequest
    from backend.governed_execution.retrieval import retrieve_evidence
    from backend.governed_execution.web_evidence import (
        DEFAULT_WEB_CACHE_TTL_DAYS,
        apply_web_grounding,
    )

    now = datetime.now(UTC)
    old_web = (now - timedelta(days=DEFAULT_WEB_CACHE_TTL_DAYS + 1)).isoformat()
    fresh_doc = (now - timedelta(days=2)).isoformat()

    rag = SimpleNamespace(
        search_documents=lambda query, k: [
            {
                "id": "undated-doc",
                "text": "Undated policy text.",
                "score": 0.9,
                "metadata": {},
            },
            {
                "id": "dated-doc",
                "text": "Dated policy text.",
                "score": 0.85,
                "metadata": {"captured_at": fresh_doc, "freshness_max_age_days": 30},
            },
        ],
        search_knowledge=lambda query, k: [],
        search_web_sources=lambda query, k: [
            {
                "id": "web_expired",
                "text": "Expired cached web answer.",
                "score": 0.95,
                "metadata": {
                    "url": "https://example.org/old",
                    "title": "Old",
                    "captured_at": old_web,
                },
            },
            {
                "id": "web_undated",
                "text": "Undated cached web answer.",
                "score": 0.8,
                "metadata": {"url": "https://example.org/undated", "title": "Undated"},
            },
        ],
    )
    request = GovernedRequest(messages=[{"role": "user", "content": "policy"}])
    evidence, _ = retrieve_evidence(request, "policy", rag_service=rag)
    by_id = {item.source_id: item for item in evidence}

    assert "web_expired" not in by_id
    assert any(
        d.get("source_id") == "web_expired" and d.get("reason") == "web_cache_expired"
        for d in request.metadata["_retrieval_decisions"]
    )
    assert by_id["undated-doc"].metadata["age_days"] is None
    assert by_id["undated-doc"].metadata["freshness_status"] == "undated"
    assert by_id["web_undated"].metadata["age_days"] is None
    assert by_id["web_undated"].metadata["freshness_status"] == "undated"
    assert by_id["dated-doc"].metadata["age_days"] is not None
    assert 1.9 <= by_id["dated-doc"].metadata["age_days"] <= 2.1
    assert by_id["dated-doc"].metadata["freshness_status"] == "fresh"

    context = GovernedContext(request=request)
    answer = "Example claim."
    _, summary = apply_web_grounding(
        context,
        answer,
        {
            "sources": [
                {
                    "url": "https://example.org/fresh",
                    "title": "Fresh",
                    "cited_text": "Example claim.",
                    "spans": [[0, len(answer)]],
                }
            ]
        },
        provider="anthropic",
        model="test",
    )
    assert summary["cited_sources"] == 1
    meta = context.evidence[0].metadata
    assert meta["cache_ttl_days"] == DEFAULT_WEB_CACHE_TTL_DAYS
    assert "expires_at" in meta
    assert context.evidence[0].freshness_score is None
