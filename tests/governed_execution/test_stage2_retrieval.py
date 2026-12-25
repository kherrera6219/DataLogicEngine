"""CP19-D / G04. Bound relevance before ranking, budgeting and trace output."""

import json
from types import SimpleNamespace

import pytest

from backend.governed_execution.contracts import GovernedRequest
from backend.governed_execution.retrieval import retrieve_evidence


class _Retrieval:
    def __init__(self, *rows):
        self.rows = rows
        self.calls = 0

    def search_documents(self, query, k):
        self.calls += 1
        return self.rows

    def search_knowledge(self, query, k):
        self.calls += 1
        return []

    def search_web_sources(self, query, k):
        self.calls += 1
        return []


def _request(**constraints):
    return GovernedRequest(
        messages=[{"role": "user", "content": "Find the policy"}],
        constraints=constraints,
    )


def _row(name, score):
    return {"id": name, "text": "Policy text", "score": score}


@pytest.mark.parametrize(
    "score",
    [
        True,
        False,
        None,
        float("nan"),
        float("inf"),
        float("-inf"),
        "NaN",
        "private-invalid-value",
        [1],
        {},
        10**400,
        -0.1,
        1.1,
    ],
)
def test_invalid_scores_do_not_compete_or_poison_the_trace(score):
    request = _request(min_relevance_score=0, max_evidence_items=1)
    service = _Retrieval(_row("invalid", score), _row("lower", 0.25), _row("best", 0.8))
    records, warnings = retrieve_evidence(request, "policy", rag_service=service)
    assert [(item.source_id, item.score, item.citation_label) for item in records] == [
        ("best", 0.8, "S1")
    ]
    decisions = request.metadata["_retrieval_decisions"]
    assert any(
        item["disposition"] == "rejected"
        and item.get("source_id") == "invalid"
        and item["reason"] == "invalid_relevance_score"
        for item in decisions
    )
    assert "private-invalid-value" not in json.dumps(
        [decisions, warnings], allow_nan=False
    )


def test_malformed_results_do_not_hide_valid_rows_or_manufacture_zeroes():
    request = _request(min_relevance_score=0)
    service = _Retrieval(
        None,
        "malformed",
        {"text": "Missing score", "id": "absent"},
        {"id": "invalid", "text": ["draft"], "score": 1.0},
        _row("zero", 0),
    )
    records, _ = retrieve_evidence(request, "policy", rag_service=service)
    assert [(item.source_id, item.score) for item in records] == [("zero", 0)]
    rejected = [
        row["reason"]
        for row in request.metadata["_retrieval_decisions"]
        if row["disposition"] == "rejected"
    ]
    assert rejected.count("invalid_result") == 3
    assert rejected.count("invalid_relevance_score") == 1


@pytest.mark.parametrize(
    "value", [True, False, "not-a-score", "NaN", float("inf"), -0.1, 1.1, 10**400]
)
def test_bad_request_threshold_fails_closed_before_retrieval(value):
    request = _request(min_relevance_score=value)
    service = _Retrieval(_row("one", 1))
    records, warnings = retrieve_evidence(request, "policy", rag_service=service)
    assert not records
    assert warnings == ["invalid_min_relevance_score"]
    assert request.metadata["_graph_context_status"] == "retrieval_unavailable"
    assert service.calls == 0


@pytest.mark.parametrize("value", ["invalid", "nan", "-inf", "1.1", "-1", ""])
def test_bad_configured_threshold_does_not_use_an_implicit_fallback(monkeypatch, value):
    monkeypatch.setenv("RAG_MIN_SCORE", value)
    service = _Retrieval(_row("one", 1))
    records, warnings = retrieve_evidence(_request(), "policy", rag_service=service)
    assert not records
    assert warnings == ["invalid_min_relevance_score"]
    assert service.calls == 0


def test_relevance_boundary_ties_and_request_override_are_preserved(monkeypatch):
    monkeypatch.delenv("RAG_MIN_SCORE", raising=False)
    service = _Retrieval(
        _row("below", 0.14), _row("first", 0.15), _row("second", "0.15"), _row("one", 1)
    )
    for constraints, expected in [
        ({}, ["one", "first", "second"]),
        ({"min_relevance_score": "1"}, ["one"]),
        ({"min_relevance_score": 0}, ["one", "first", "second", "below"]),
    ]:
        records, warnings = retrieve_evidence(
            _request(**constraints), "policy", rag_service=service
        )
        assert not warnings
        assert [item.source_id for item in records] == expected
    monkeypatch.setenv("RAG_MIN_SCORE", "0.75")
    records, warnings = retrieve_evidence(_request(), "policy", rag_service=service)
    assert not warnings
    assert [item.source_id for item in records] == ["one"]


def test_importance_is_checked_before_normalizing_memory_scores():
    vertices = [
        SimpleNamespace(
            vertex_id=str(i), content="Policy", metadata={}, importance=value
        )
        for i, value in enumerate([True, float("nan"), float("inf"), "bad", 1.2])
    ]
    service = SimpleNamespace(recall=lambda *args, **kwargs: vertices)
    request = _request(min_relevance_score=0)
    request.session_id = "local"
    records, _ = retrieve_evidence(
        request, "policy", rag_service=_Retrieval(), memory_service=service
    )
    assert [(item.source_id, item.score) for item in records] == [("memory_4", 0.6)]
    decisions = request.metadata["_retrieval_decisions"]
    assert sum(row["reason"] == "invalid_relevance_score" for row in decisions) == 4
    json.dumps(decisions, allow_nan=False)


def test_malformed_memory_and_missing_importance_do_not_drop_following_rows():
    vertices = [
        None,
        SimpleNamespace(vertex_id="bad", content=None, metadata={}, importance=1.5),
        SimpleNamespace(vertex_id="absent", content="Unknown score", metadata={}),
        SimpleNamespace(vertex_id="ok", content="Policy", metadata={}, importance=2),
    ]
    request = _request(min_relevance_score=0)
    request.session_id = "local"
    records, warnings = retrieve_evidence(
        request,
        "policy",
        rag_service=_Retrieval(),
        memory_service=SimpleNamespace(recall=lambda *args, **kwargs: vertices),
    )
    assert [(item.source_id, item.score) for item in records] == [("memory_ok", 1.0)]
    assert not warnings
    reasons = [row["reason"] for row in request.metadata["_retrieval_decisions"]]
    assert reasons.count("invalid_result") == 2
    assert reasons.count("invalid_relevance_score") == 1


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -1, 10**400])
def test_invalid_source_measurements_are_safe_to_persist(value):
    from backend.governed_execution.quality import measure_evidence

    row = _row("policy", 0.8)
    row["metadata"] = {
        "source_quality_score": value,
        "freshness_max_age_days": value,
        "captured_at": "2026-12-01T00:00:00+00:00",
    }
    [record], _ = retrieve_evidence(_request(), "policy", rag_service=_Retrieval(row))
    measure_evidence(record)
    assert record.quality_score is None
    assert record.freshness_score is None
    assert record.metadata["source_quality_score"] is None
    assert record.metadata["freshness_max_age_days"] is None
    json.dumps(record.to_dict(), allow_nan=False)


@pytest.mark.parametrize("flag", ["disputed", "quarantined", "superseded", "expired"])
def test_unusable_passages_are_rejected_before_provider_context(flag):
    row = _row("retired", 0.9)
    row["metadata"] = {flag: True}
    request = _request()
    records, _ = retrieve_evidence(
        request, "policy", rag_service=_Retrieval(row, _row("current", 0.7))
    )
    assert [record.source_id for record in records] == ["current"]
    [rejected] = [
        item
        for item in request.metadata["_retrieval_decisions"]
        if item["source_id"] == "retired"
    ]
    assert rejected["disposition"] == "rejected"
    assert rejected["reason"] == flag
