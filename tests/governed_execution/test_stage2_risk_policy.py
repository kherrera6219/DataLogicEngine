"""CP19-E / G06. Keep the approved high-risk hold through final release."""

from datetime import UTC, datetime

import pytest

from backend.governed_execution.contracts import EvidenceRecord, SourceRecord
from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.memory.unified_memory_service import UnifiedMemoryService
from tests.governed_execution.test_orchestrator import (
    _DMRFResult,
    _Gateway,
    _orchestrator,
    _request,
)

_ANSWER = "Logs must be retained for 30 days [S1][S2]."


class _PolicyProvider(_Gateway):
    def __init__(self):
        super().__init__()
        self.assistant_messages = []

    async def _direct_llm_call(self, *args, **kwargs):
        response = await super()._direct_llm_call(*args, **kwargs)
        response["answer"] = _ANSWER
        return response

    async def _save_chat_message(
        self, session_id, user_id, role, content, *args, **kwargs
    ):
        if role == "assistant":
            self.assistant_messages.append(content)


def _policy_source(name, label, obligation, quality):
    return EvidenceRecord(
        source_id=name,
        citation_label=label,
        text=f"Logs {obligation} be retained for 30 days.",
        source=SourceRecord(
            source_id=name,
            source_type="document",
            origin=f"test:{name}",
            author_publisher=name,
            captured_at=datetime.now(UTC).isoformat(),
            permissions={"owner_user_id": 7},
            embedding_revision="v1",
        ),
        locator={"revision": "r1"},
        metadata={"source_quality_score": quality, "freshness_max_age_days": 30},
        score=0.99,
    )


async def _run_policy(monkeypatch, tmp_path, tier, axis, quality):
    class RoutingResult(_DMRFResult):
        def export_bundle(self):
            bundle = super().export_bundle()
            bundle["axis_vector"]["axes"]["15"]["value"] = axis
            return bundle

    class Routing:
        async def process(self, *args, **kwargs):
            routed = RoutingResult()
            routed.tier = tier
            return routed

    evidence = [
        _policy_source("records", "S1", "must", quality),
        _policy_source("operations", "S2", "shall", quality),
    ]
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (evidence, []),
    )
    gateway = _PolicyProvider()
    orchestrator = _orchestrator(gateway)
    orchestrator.dmrf_factory = lambda **kwargs: Routing()
    path = tmp_path / "memory.json"
    memory = UnifiedMemoryService(storage_path=path, strict=True)
    orchestrator.knowledge_lifecycle = KnowledgeLifecycleCoordinator(
        ka_controller=orchestrator.layer_stages.ka_controller,
        memory_service=memory,
    )
    result = await orchestrator.execute(
        _request(
            user_id=7,
            session_id="risk-session",
            principal_id="desktop-7",
            metadata={"tenant_id": "local"},
            constraints={"max_refinement_cycles": 0},
        )
    )
    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    layers = {
        layer["layer_id"]: layer
        for layer in result.metadata["reasoning_state"]["layers"]
    }
    assert gateway.provider_calls == 1
    assert len(gateway.persisted) == 1
    assert gateway.persisted[0]["trace_id"] == result.trace_id
    assert gateway.persisted[0]["answer"] == result.answer
    assert len(result.claims) == 1
    claim = result.claims[0]
    assert claim.status == "supported"
    assert {link.source_id for link in claim.evidence_links} == {
        "records",
        "operations",
    }
    assert all(link.relationship == "supports" for link in claim.evidence_links)
    return result, gateway, memory, reopened, layers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,axis",
    [
        ("moderate", "healthcare"),
        ("high", "standard"),
        ("high", "healthcare"),
        ("autonomous", "high_risk"),
    ],
)
@pytest.mark.parametrize(
    "quality,score,after_decay",
    [
        (None, None, None),
        (0.974, 0.9948, None),
        (0.975, 0.995, 0.9751),
        (0.976, 0.9952, 0.975296),
        (1.0, 1.0, 0.98),
    ],
)
@pytest.mark.usefixtures("app")
async def test_high_risk_never_releases_or_promotes_even_perfect_evidence(
    monkeypatch, tmp_path, tier, axis, quality, score, after_decay
):
    result, gateway, memory, reopened, layers = await _run_policy(
        monkeypatch, tmp_path, tier, axis, quality
    )
    measurement = result.confidence_measurement
    assert measurement.status == ("not_measured" if quality is None else "measured")
    assert measurement.components["source_quality"] == quality
    assert measurement.value == score
    policy = layers["L8"]["outputs"]["trust_policy_decision"]
    assert policy["risk_domain"] == "high_risk"
    assert policy["minimum_confidence"] == 0.995
    assert not result.ok
    assert result.status == "policy_block"
    assert result.answer == ""
    assert gateway.assistant_messages == []
    assert not memory.graph.vertices
    assert not reopened.graph.vertices
    assert gateway.persisted[0]["failure"]["code"] == result.failure.code
    if tier == "autonomous":
        assert policy["decision"] == "block"
        assert "human_review_required" in policy["opa_policy"]["violations"]
        assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
        assert "L10" not in layers
        assert result.metadata["memory_lifecycle"] is None
        return

    if after_decay is None:
        assert policy["decision"] == "block"
        assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
        assert "L10" not in layers
        assert result.metadata["memory_lifecycle"] is None
        return

    assert policy["decision"] == "allow"
    trust = layers["L10"]["ka_results"]["L10-KA-006"]["output"]
    assert trust["original_confidence"] == score
    assert trust["decay_factor"] == 0.98
    assert trust["decayed_confidence"] == after_decay
    assert trust["threshold"] == 0.985
    assert trust["passed"] is False
    assert result.failure.code == "L10_RELEASE_BLOCK"
    assert result.metadata["memory_lifecycle"]["applied"] is False
    assert result.metadata["memory_lifecycle"]["receipt"] is None


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_standard_risk_releases_and_promotes_the_same_perfect_evidence(
    monkeypatch, tmp_path
):
    result, gateway, memory, reopened, layers = await _run_policy(
        monkeypatch, tmp_path, "moderate", "standard", 1.0
    )
    assert result.ok
    assert result.status == "completed"
    assert result.answer == _ANSWER
    assert gateway.assistant_messages == [_ANSWER]
    policy = layers["L8"]["outputs"]["trust_policy_decision"]
    assert policy["risk_domain"] == "standard"
    assert policy["minimum_confidence"] == 0.95
    assert policy["decision"] == "allow"
    trust = layers["L10"]["ka_results"]["L10-KA-006"]["output"]
    assert trust["original_confidence"] == 1.0
    assert trust["decayed_confidence"] == 0.98
    assert trust["threshold"] == 0.95
    assert trust["passed"] is True
    assert result.metadata["memory_lifecycle"]["applied"] is True
    assert len(memory.graph.vertices) == len(reopened.graph.vertices) == 1
    record = next(iter(reopened.graph.vertices.values()))
    assert record.content == _ANSWER
    assert record.metadata["validation_state"] == "validated"
    assert record.metadata["source_run_id"] == result.trace_id
