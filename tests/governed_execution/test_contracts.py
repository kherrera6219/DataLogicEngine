import json

import pytest

from backend.governed_execution import layer_contracts
from backend.governed_execution.contracts import (
    GOVERNED_CONTRACT_VERSION,
    GovernedContext,
    GovernedMode,
    GovernedPolicyDecision,
    GovernedRequest,
    LayerMetadataEnvelope,
    ReplayManifest,
)
from backend.llm_gateway.gateway import GatewayRequest


def test_contract_normalizes_supported_compatibility_modes():
    request = GovernedRequest(
        messages=[{"role": "user", "content": "hello"}],
        mode="quad",
    )

    assert request.contract_version == GOVERNED_CONTRACT_VERSION
    assert request.mode is GovernedMode.ENHANCED
    assert request.query_text() == "hello"


def test_contract_rejects_unknown_version_and_missing_user_message():
    with pytest.raises(ValueError, match="Unsupported governed contract version"):
        GovernedRequest(
            messages=[{"role": "user", "content": "hello"}],
            contract_version="governed.v0",
        )
    with pytest.raises(ValueError, match="requires a user message"):
        GovernedRequest(messages=[{"role": "system", "content": "system"}])


def test_gateway_adapter_refuses_legacy_pipeline_bypass():
    request = GovernedRequest.from_gateway(
        GatewayRequest(
            messages=[{"role": "user", "content": "hello"}],
            run_ukg_pipeline=False,
            mode="chat",
        )
    )

    assert request.mode is GovernedMode.STANDARD
    assert request.metadata["compatibility_warnings"] == [
        "run_ukg_pipeline=false is deprecated and does not bypass governance"
    ]


def test_layer_metadata_envelope_roundtrip_immutability_and_validation():
    request = GovernedRequest(
        messages=[{"role": "user", "content": "check envelope"}],
        metadata={
            "_trace_id": "trace-123",
            "_graph_context_status": "relationships_included",
            "_retrieval_decisions": [{"source_id": "s1", "disposition": "accepted"}],
            "_knowledge_lifecycle": {"retrieval": {"status": "ok"}},
            "_store_chat_history": False,
            "_provider_call_limit": 3,
            "public_key": "kept",
        },
    )
    envelope = request.metadata_envelope()
    assert envelope.trace_id == "trace-123"
    assert envelope.graph_context_status == "relationships_included"
    assert envelope.retrieval_decisions == (
        {"source_id": "s1", "disposition": "accepted"},
    )
    assert envelope.knowledge_lifecycle == {"retrieval": {"status": "ok"}}
    assert envelope.store_chat_history is False
    assert envelope.provider_call_limit == 3

    with pytest.raises(AttributeError):
        envelope.trace_id = "mutated"  # type: ignore[misc]

    updated = LayerMetadataEnvelope(
        trace_id="trace-456",
        graph_context_status="no_eligible_source",
        store_chat_history=True,
        provider_call_limit=5,
    )
    request.apply_metadata_envelope(updated)
    assert request.metadata["_trace_id"] == "trace-456"
    assert request.metadata["_graph_context_status"] == "no_eligible_source"
    assert request.metadata["_store_chat_history"] is True
    assert request.metadata["_provider_call_limit"] == 5
    assert request.metadata["public_key"] == "kept"

    with pytest.raises(ValueError, match="store_chat_history"):
        LayerMetadataEnvelope(store_chat_history="yes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="provider_call_limit"):
        LayerMetadataEnvelope(provider_call_limit=-1)
    with pytest.raises(ValueError, match="provider_call_limit"):
        LayerMetadataEnvelope.from_metadata({"_provider_call_limit": True})
    with pytest.raises(ValueError, match="knowledge_lifecycle"):
        LayerMetadataEnvelope(knowledge_lifecycle=["bad"])  # type: ignore[arg-type]

    assert layer_contracts.LayerMetadataEnvelope is LayerMetadataEnvelope
    assert layer_contracts.ReplayManifest is ReplayManifest
    spec = layer_contracts.typed_layer_contract(8)
    assert spec.layer_id == "L8"
    assert spec.name == "trust_policy_gate"


def test_replay_manifest_canonical_digest_stability_and_sensitivity():
    req_a = GovernedRequest(
        messages=[{"role": "user", "content": "Evaluate control A"}],
        constraints={"z": 1, "a": 2},
        provider="openai",
        model="gpt-6.3-astra",
        metadata={"prompt_versions": {"sys": {"sha256": "a" * 64}}},
    )
    req_b = GovernedRequest(
        messages=[{"role": "user", "content": "Evaluate control A"}],
        constraints={"a": 2, "z": 1},
        provider="openai",
        model="gpt-6.3-astra",
        metadata={"prompt_versions": {"sys": {"sha256": "a" * 64}}},
    )
    ctx_a = GovernedContext(request=req_a, query="Evaluate control A")
    ctx_b = GovernedContext(request=req_b, query="Evaluate control A")
    for ctx in (ctx_a, ctx_b):
        ctx.policy_decisions.append(
            GovernedPolicyDecision(
                policy_id="pol-1",
                decision="allow",
                stage="admission",
                flags=["f2", "f1"],
            )
        )

    m_a = ReplayManifest.from_context(
        ctx_a, policy_version="v1", policy_payload={"b": 2, "a": 1}
    )
    m_b = ReplayManifest.from_context(
        ctx_b, policy_version="v1", policy_payload={"a": 1, "b": 2}
    )
    assert m_a.canonical_json() == m_b.canonical_json()
    assert m_a.compute_digest() == m_b.compute_digest()
    assert json.loads(m_a.canonical_json())["policy_version"] == "v1"
    assert m_a.to_dict()["manifest_digest"] == m_a.compute_digest()

    req_changed = GovernedRequest(
        messages=[{"role": "user", "content": "Evaluate control B"}],
        constraints={"a": 2, "z": 1},
        provider="openai",
        model="gpt-6.3-astra",
    )
    ctx_changed = GovernedContext(request=req_changed, query="Evaluate control B")
    m_changed = ReplayManifest.from_context(ctx_changed, policy_version="v1")
    assert m_changed.input_digest != m_a.input_digest
    assert m_changed.compute_digest() != m_a.compute_digest()

    with pytest.raises(ValueError, match="64-hex SHA-256"):
        ReplayManifest(
            input_digest="bad",
            ka_plan_digest="a" * 64,
            model_provider_digest="a" * 64,
            policy_version="v1",
            policy_digest="a" * 64,
            call_sequence=(),
            call_sequence_digest="a" * 64,
        )
