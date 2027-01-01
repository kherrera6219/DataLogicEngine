"""ARC-04. Hold a cited answer fixed and vary only the available support."""

from datetime import UTC, datetime
from functools import partial
from hashlib import sha256
from unittest.mock import Mock
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.governed_execution.quality import measure_evidence
from backend.governed_execution.retrieval import retrieve_evidence
from backend.llm_gateway.gateway import LLMGateway
from backend.memory.unified_memory_service import UnifiedMemoryService
from extensions import db
from models import TraceCitation, TraceClaim, TraceEvidence, TraceRun
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator, _request
from tests.governed_execution.test_phase9_retrieval_authority import (
    IngestionRag,
    _authority,
)

_POLICY = "Logs must be retained for 30 days."
_PROCEDURE = "Operations staff must retain logs for 30 days."
_ANSWER = "Logs must be retained for 30 days [S1][S2]."
_AS_OF = datetime(2025, 1, 1, tzinfo=UTC)
_MEASUREMENTS = {
    "captured_at": _AS_OF.isoformat(),
    "freshness_max_age_days": 30,
    "author_publisher": "Fixture",
    "embedding_revision": "r1",
    "source_quality_score": 0.99,
}


class _FixedCandidate(_Gateway):
    """Stateless provider simulation with real SQL trace persistence."""

    async def _direct_llm_call(self, *args, **kwargs):
        response = await super()._direct_llm_call(*args, **kwargs)
        response["answer"] = _ANSWER
        return response

    async def _create_trace_run(self, *args):
        return await LLMGateway(db_session=db.session)._create_trace_run(*args)


class _Corpus(IngestionRag):
    def __init__(self, item, case):
        super().__init__(item)
        self.case = case
        self.lookups = 0

    def search_documents(self, query, k=5):
        self.lookups += 1
        rows = [
            {
                "id": "procedure",
                "text": _PROCEDURE,
                "score": 0.99,
                "citation": {
                    "locator": {"revision": "r1", "start": 0, "end": len(_PROCEDURE)}
                },
                "metadata": {
                    **_MEASUREMENTS,
                    "source_revision": "r1",
                    "origin": "fixture:procedure",
                    "permissions": {"read": True},
                },
            }
        ]
        if self.case == "conflict":
            rows.append(
                {
                    "id": "amendment",
                    "text": "Logs must be retained for 90 days.",
                    "score": 0.86,
                }
            )
        return rows

    def search_web_sources(self, query, k=3):
        if self.case != "web_copy":
            return []
        # The web excerpt takes the withdrawn policy's label and matches
        # its content exactly. Neither fact is proof of independent support.
        return [
            {
                "id": "web_copy",
                "text": _POLICY,
                "score": 0.95,
                "metadata": {
                    **_MEASUREMENTS,
                    "url": "https://example.invalid/policy",
                    "title": "Policy",
                    "source_text_available": True,
                    "source_revision": "r1",
                    "permissions": {"read": True},
                },
            }
        ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case,outcome,support",
    [
        ("current", "completed", "supported"),
        ("conflict", "abstained", "contradicted"),
        ("stale", "abstained", "insufficient"),
        ("web_copy", "abstained", "insufficient"),
        ("superseded", "validation_failure", "insufficient"),
        ("deleted", "validation_failure", "insufficient"),
        ("disabled", "validation_failure", "insufficient"),
    ],
)
async def test_frozen_policy_citations_and_memory(
    app, tmp_path, monkeypatch, case, outcome, support
):
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.measure_evidence",
        partial(measure_evidence, now=_AS_OF),
    )
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        partial(retrieve_evidence, now=_AS_OF),
    )
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", Mock()
    )
    path = tmp_path / "memory.json"
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(path))
    job, source, chunk, item = _authority(app, _POLICY)
    policy_id = chunk.node_uid
    item["metadata"].update(_MEASUREMENTS)
    item["citation"]["locator"] = {
        "revision": chunk.source_revision,
        "start": 0,
        "end": len(_POLICY),
    }
    if case == "stale":
        item["metadata"]["captured_at"] = "2024-12-02T00:00:00Z"
    if case == "superseded":
        job.status = "superseded"
    if case in {"deleted", "web_copy"}:
        source.status = "deleted"
    db.session.commit()

    gateway = _FixedCandidate()
    runner = _orchestrator(gateway)
    runner.rag_service = corpus = _Corpus(item, case)
    runner.knowledge_lifecycle = KnowledgeLifecycleCoordinator(
        ka_controller=runner.layer_stages.ka_controller,
        memory_service=UnifiedMemoryService(
            storage_path=path, auto_load=False, strict=True
        ),
    )
    request = _request(
        session_id="fixture",
        principal_id="desktop-1",
        constraints={
            "max_refinement_cycles": 0,
            "requires_evidence": True,
            "use_graph_context": False,
        },
        metadata={"use_rag": case != "disabled"},
    )
    request.messages[0]["content"] = "Must operations staff retain logs for 30 days?"
    result = await runner.execute(request)
    assert gateway.provider_calls == 1
    assert result.status == outcome, (result.failure, result.warnings)
    [claim] = result.claims
    assert claim.status == support
    assert corpus.lookups == int(case != "disabled")
    if case == "disabled":
        assert "retrieval_disabled_by_request" in result.warnings
        assert not result.evidence
    if case in {"deleted", "superseded", "web_copy"}:
        assert (
            f"ingestion_source_rejected:{policy_id}:postgresql_revision_not_eligible"
            in result.warnings
        )
        assert all(item.source_id != policy_id for item in result.evidence)
    if case == "conflict":
        assert ("amendment", "contradicts") in {
            (link.source_id, link.relationship) for link in claim.evidence_links
        }
    if case == "web_copy":
        web = next(item for item in result.evidence if item.source_id == "web_copy")
        assert web.metadata["provider_reported"] is True
        assert web.metadata["independently_verified"] is False
        assert web.metadata["from_local_web_index"] is True

    if outcome == "validation_failure":
        assert not result.ok and not result.answer
        assert result.failure.code == "L6_OUTPUT_VALIDATION_FAILURE"
        assert result.failure.details["checks"]["citations_known"] is False
    elif outcome == "abstained":
        assert result.ok and result.convergence.action == "abstain"
        assert "30 days" not in result.answer
    else:
        assert result.ok and result.answer == _ANSWER

    expected = {} if case == "disabled" else {"S1": "procedure"}
    if case == "web_copy":
        expected["S2"] = "web_copy"
    elif case in {"current", "stale", "conflict"}:
        expected["S2"] = policy_id
    with Session(db.engine) as reader:
        run = reader.get(TraceRun, UUID(result.trace_id))
        assert (run.status, run.final_answer) == (outcome, result.answer)
        stored = reader.query(TraceClaim).filter_by(run_id=run.run_id).one()
        assert stored.status == support
        citations = reader.query(TraceCitation).filter_by(run_id=run.run_id).all()
        assert len(citations) == len(expected)
        assert {c.label: c.source_id for c in citations} == expected
        for citation in citations:
            assert citation.claim_id == stored.claim_id
            assert (
                _ANSWER[citation.answer_span_start : citation.answer_span_end]
                == f"[{citation.label}]"
            )
            row = reader.get(TraceEvidence, citation.evidence_id)
            assert (row.run_id, row.source_id) == (run.run_id, citation.source_id)
            if citation.label == "S2":
                assert row.content_hash == sha256(_POLICY.encode()).hexdigest()
                if case == "web_copy":
                    assert row.authority == "low"
                    assert row.origin == "https://example.invalid/policy"
                assert row.freshness_score == (0 if case == "stale" else 1)

    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    if case == "current":
        [vertex] = reopened.graph.vertices.values()
        assert vertex.content == _ANSWER
        assert vertex.metadata["validation_state"] == "validated"
        assert vertex.metadata["source_run_id"] == result.trace_id
    else:
        assert not reopened.graph.vertices
