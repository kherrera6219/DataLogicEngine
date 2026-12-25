"""G01-G03. Provider-reported references do not establish independent support."""

import pytest

from backend.governed_execution.contracts import GovernedMode
from backend.llm_gateway.gateway import cited_sources
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator, _request


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,expected,links",
    [
        ("single", "completed", 1),
        ("duplicate", "completed", 1),
        ("distinct", "abstained", 2),
        ("reversed", "abstained", 2),
        ("separate_quotes", "abstained", 2),
        ("required", "policy_block", 1),
    ],
)
async def test_standard_unverified_web_references(monkeypatch, case, expected, links):
    monkeypatch.delenv("PROVIDER_WEB_SEARCH_ENABLED", raising=False)
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: ([], []),
    )
    text = "Xenon ions give low thrust."
    first = {
        "url": "https://example.org/ion",
        "title": "Ion propulsion",
        "spans": [[0, len(text)]],
    }
    second = {**first, "url": "https://example.org/jet"}
    sources = {
        "single": [first],
        "duplicate": [first, dict(first)],
        "distinct": [first, second],
        "reversed": [second, first],
        "separate_quotes": [
            {**first, "cited_text": "one"},
            {**first, "cited_text": "two"},
        ],
        "required": [first],
    }[case]

    class Gateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            response = await super()._direct_llm_call(*args, **kwargs)
            response.update(
                answer=text,
                web_grounding={
                    "provider": "openai",
                    "queries": ["ion"],
                    "sources": sources,
                },
            )
            return response

    gateway = Gateway()
    orchestrator = _orchestrator(gateway)
    result = await orchestrator.execute(
        _request(
            mode=GovernedMode.STANDARD,
            constraints={"requires_evidence": case == "required"},
        )
    )
    assert result.status == expected
    assert gateway.provider_calls == 1
    assert len(result.claims) == 1
    claim = result.claims[0]
    assert claim.status == "insufficient"
    assert len(claim.citation_ids) == links
    assert len(gateway.persisted) == 1
    assert gateway.persisted[0]["answer"] == result.answer
    references = cited_sources(result.answer, result.evidence)
    if expected == "completed":
        assert "Xenon" in result.answer
        assert len(references) == 1
        assert references[0]["provider_reported"] is True
        assert references[0]["independently_verified"] is False
    else:
        assert "Xenon" not in result.answer
        assert references == []
