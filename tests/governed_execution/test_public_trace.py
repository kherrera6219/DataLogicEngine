from __future__ import annotations

from backend.governed_execution.contracts import (
    GovernedContext,
    GovernedRequest,
    GovernedStage,
    GovernedStageStatus,
)
from backend.governed_execution.public_trace import (
    MAX_PUBLIC_TRACE_NARRATIVE_CHARS,
    present_stage_event,
    trace_unavailable_payload,
)


def test_search_notice_distinguishes_a_request_from_a_search_and_keeps_output_private():
    stage = {
        "name": "provider_execution",
        "stage_type": "provider",
        "stage_id": "provider-1",
        "status": "completed",
        "outputs": {
            "draft": "private candidate",
            "web_search": {
                "requested": True,
                "status": "no_grounding_returned",
                "queries": ["private terms"],
                "url": "https://example.invalid/private",
            },
        },
    }
    event = present_stage_event("run-1", stage, sequence=8)
    assert event["narrative"] == (
        "Completed Provider execution. Web search was requested, "
        "but the provider returned no usable search references."
    )
    assert "private" not in str(event)
    assert "outputs" not in event
    assert "inputs" not in event
    assert len(event["narrative"]) <= MAX_PUBLIC_TRACE_NARRATIVE_CHARS

    for search in [
        None,
        "no_grounding_returned",
        {"requested": False, "status": "no_grounding_returned"},
        {"requested": "true", "status": "no_grounding_returned"},
        {"requested": True, "status": "no_cited_sources"},
        {"requested": True, "status": "other"},
    ]:
        other = {**stage, "outputs": {"web_search": search}}
        receipt = present_stage_event("run-1", other, sequence=8)
        assert receipt["narrative"] == "Completed Provider execution."
        assert receipt.keys() == event.keys()
    for change in [{"status": "failed"}, {"status": "running"}, {"name": "other"}]:
        receipt = present_stage_event("run-1", {**stage, **change}, sequence=8)
        assert "Web search" not in receipt["narrative"]


def test_governed_context_uses_request_id_for_early_run_correlation():
    request = GovernedRequest(
        request_id="15e2f56a-6b7c-4f7b-8d7e-3f227a95ecde",
        messages=[{"role": "user", "content": "Explain the evidence."}],
    )

    context = GovernedContext(request=request)

    assert context.trace_id == "15e2f56a-6b7c-4f7b-8d7e-3f227a95ecde"


def test_public_stage_event_is_stable_ordered_bounded_and_redacted():
    canary = "TRACE-PRIVATE-CANARY-DO-NOT-EXPOSE"
    stage = GovernedStage(
        name="layer_2_retrieve_context",
        stage_type="reasoning_layer",
        inputs={"layer_id": "L2", "query": canary},
    )
    stage.finish(
        GovernedStageStatus.COMPLETED,
        outputs={
            "evidence_ids": ["ev-1", "ev-2"],
            "provider_text": canary,
            "selected_ka_ids": ["KA-018"],
        },
        metrics={"trace_sequence": 4, "tokens_in": 999},
    )

    event = present_stage_event("run-1", stage, sequence=4)
    repeated = present_stage_event("run-1", stage, sequence=4)

    assert event == repeated
    assert event["schema_version"] == "dle.public-trace-event.v1"
    assert event["event_id"] == repeated["event_id"]
    assert event["sequence"] == 4
    assert event["run_id"] == "run-1"
    assert event["stage_id"] == stage.stage_id
    assert event["name"] == "Retrieve context"
    assert event["layer_index"] == 2
    assert event["step_index"] is None
    assert event["status"] == "completed"
    assert "2 evidence records" in event["narrative"]
    assert len(event["narrative"]) <= MAX_PUBLIC_TRACE_NARRATIVE_CHARS
    assert canary not in str(event)
    assert "input" not in event
    assert "output" not in event
    assert "metrics" not in event


def test_public_retrieval_receipt_distinguishes_failed_search_from_no_matches():
    stage = GovernedStage(
        name="layer_2_retrieve_context",
        stage_type="reasoning_layer",
        inputs={"layer_id": "L2"},
    )
    stage.finish(
        GovernedStageStatus.COMPLETED,
        outputs={
            "evidence_ids": [],
            "warnings": ["document_retrieval_failed:PrivateDetail"],
        },
    )
    event = present_stage_event("run-1", stage, sequence=1)
    assert "0 evidence records" in event["narrative"]
    assert "Some local searches were unavailable" in event["narrative"]
    assert "PrivateDetail" not in str(event)


def test_public_retrieval_receipt_explains_graph_usage_without_private_details():
    stage = GovernedStage(
        name="layer_2_retrieve_context",
        stage_type="reasoning_layer",
        inputs={"layer_id": "L2"},
    )
    stage.finish(
        GovernedStageStatus.COMPLETED,
        outputs={"evidence_ids": [], "graph_context_status": "not_enabled"},
    )
    assert (
        "Graph context was not enabled"
        in present_stage_event("run-1", stage, sequence=1)["narrative"]
    )
    stage.outputs["graph_context_status"] = "relationships_included"
    assert (
        "Graph relationships were included"
        in present_stage_event("run-1", stage, sequence=2)["narrative"]
    )


def test_public_stage_event_preserves_allowlisted_refinement_receipt_only():
    stage = GovernedStage(
        name="refinement_1",
        stage_type="refinement",
        inputs={"candidate": "private candidate"},
    )
    stage.finish(
        GovernedStageStatus.COMPLETED,
        outputs={
            "refinement": {
                "schema_version": "dle.canonical-refinement-result.v1",
                "registry_version": "2026.08.08-rw12.1",
                "status": "completed",
                "step_count": 12,
                "rewrite_authorized": True,
                "blocked_by_step": None,
                "steps": [
                    {
                        "step": 1,
                        "step_id": "claim_inventory",
                        "name": "Claim inventory",
                        "status": "executed",
                        "findings": [{"private": "do not publish"}],
                    }
                ],
            },
            "candidate": "private candidate",
        },
    )

    event = present_stage_event("run-2", stage, sequence=9)

    assert event["refinement"]["step_count"] == 12
    assert event["refinement"]["steps"] == [
        {
            "step": 1,
            "step_id": "claim_inventory",
            "name": "Claim inventory",
            "status": "executed",
            "reason": None,
        }
    ]
    assert "private" not in str(event)


def test_trace_unavailable_payload_is_typed_and_never_looks_empty_successful():
    payload = trace_unavailable_payload(
        "run-missing",
        code="TRACE_BUNDLE_NOT_FOUND",
        message="Trace bundle is not available yet.",
        retryable=True,
    )

    assert payload == {
        "schema_version": "dle.trace-unavailable.v1",
        "run_id": "run-missing",
        "status": "unavailable",
        "error": {
            "code": "TRACE_BUNDLE_NOT_FOUND",
            "message": "Trace bundle is not available yet.",
            "retryable": True,
        },
    }


def test_persisted_position_index_never_moves_a_layer_narrative():
    """Traces saved before 2026-12-17 stored the stage position as layer_index."""

    class PersistedStage:
        def __init__(self, name, stage_type, layer_index, inputs, outputs):
            self.stage_id = f"stage-{name}"
            self.name = name
            self.stage_type = stage_type
            self.layer_index = layer_index
            self.step_index = layer_index
            self.status = "completed"
            self.inputs = inputs
            self.outputs = outputs

    dmrf = PersistedStage("dmrf_routing", "stage", 2, {}, {"evidence_ids": []})
    retrieval = PersistedStage(
        "layer_2_retrieve_context",
        "reasoning_layer",
        4,
        {"layer_id": "L2"},
        {"evidence_ids": ["ev-1"]},
    )
    personas = PersistedStage(
        "layer_4_persona_context",
        "reasoning_layer",
        6,
        {"layer_id": "L4"},
        {"profiles": {"8": {}, "9": {}, "10": {}, "11": {}}},
    )

    dmrf_event = present_stage_event("run-1", dmrf, sequence=2)
    retrieval_event = present_stage_event("run-1", retrieval, sequence=4)
    persona_event = present_stage_event("run-1", personas, sequence=6)

    assert dmrf_event["layer_index"] is None
    assert "evidence records" not in dmrf_event["narrative"]
    assert retrieval_event["layer_index"] == 2
    assert "1 evidence records" in retrieval_event["narrative"]
    assert persona_event["layer_index"] == 4
    assert "4 governed persona profiles" in persona_event["narrative"]
