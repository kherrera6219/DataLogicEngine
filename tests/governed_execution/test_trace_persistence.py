import uuid
from unittest.mock import patch

import pytest

from backend.llm_gateway.gateway import LLMGateway


@pytest.mark.asyncio
async def test_trace_transaction_persists_exact_stages_and_governance_artifacts(app):
    from extensions import db
    from models import (
        TraceCitation,
        TraceClaim,
        TraceEvidence,
        TraceKAInvocation,
        TracePersona,
        TracePolicyDecision,
        TraceQualityDecision,
        TraceRun,
        TraceStage,
        TraceValidator,
    )

    run_id = uuid.uuid4()
    evidence_id = uuid.uuid4()
    admission_id = uuid.uuid4()
    persistence_id = uuid.uuid4()
    payload = {
        "contract_version": "governed.v1",
        "ok": True,
        "status": "completed",
        "answer": "Use the approved control [S1].",
        "provider_used": "openai",
        "model_used": "test-model",
        "confidence": 1.0,
        "usage": {"prompt_tokens": 2, "completion_tokens": 3},
        "latency_ms": 9,
        "trace": [
            {
                "stage_id": str(admission_id),
                "stage_name": "admission",
                "stage_type": "policy",
                "status": "completed",
                "start_time": "2026-07-13T20:00:00+00:00",
                "end_time": "2026-07-13T20:00:00.001000+00:00",
                "duration_ms": 1,
                "input": {"request_id": "request-1"},
                "output": {
                    "decision": "allow",
                    "refinement": {
                        "schema_version": "dle.canonical-refinement-result.v1",
                        "registry_version": "2026.08.08-rw12.1",
                        "status": "completed",
                        "step_count": 12,
                        "rewrite_authorized": True,
                        "steps": [
                            {
                                "step": 1,
                                "step_id": "claim_inventory",
                                "name": "Claim inventory",
                                "status": "executed",
                            }
                        ],
                    },
                },
                "metrics": {},
            },
            {
                "stage_id": str(persistence_id),
                "stage_name": "persistence",
                "stage_type": "persistence",
                "status": "completed",
                "start_time": "2026-07-13T20:00:00.001000+00:00",
                "end_time": "2026-07-13T20:00:00.002000+00:00",
                "duration_ms": 1,
                "input": {"trace_id": str(run_id)},
                "output": {"trace_id": str(run_id)},
                "metrics": {},
            },
        ],
        "evidence": [
            {
                "evidence_id": str(evidence_id),
                "source_id": "source-1",
                "citation_label": "S1",
                "text": "Approved control text",
                "source_type": "document",
                "title": "Control Manual",
                "score": 0.9,
                "content_hash": "abc123",
                "locator": {"page": 4},
                "metadata": {"retrieval_method": "vector", "authority": "high"},
                "source": {
                    "source_id": "source-1",
                    "source_type": "document",
                    "origin": "owner-upload",
                    "author_publisher": "Security Team",
                    "captured_at": "2026-07-01T00:00:00+00:00",
                    "permissions": {"scope": "owner"},
                    "transformation_chain": [{"operation": "chunk", "version": "1"}],
                    "embedding_revision": "embed-v1",
                },
                "retrieved_at": "2026-07-13T20:00:00+00:00",
                "quality_score": 0.8,
                "freshness_score": 0.5,
                "provenance_completeness": 1.0,
            }
        ],
        "claims": [
            {
                "claim_id": "claim-1",
                "text": "Use the approved control [S1].",
                "evidence_ids": [str(evidence_id)],
                "status": "supported",
                "confidence": 1.0,
                "claim_type": "factual",
                "evidence_links": [
                    {
                        "evidence_id": str(evidence_id),
                        "source_id": "source-1",
                        "relationship": "supports",
                        "rationale": "Fixture support",
                        "validator_id": "validator-1",
                        "score": 1.0,
                    }
                ],
                "citation_ids": ["citation-1"],
            }
        ],
        "citations": [
            {
                "citation_id": "citation-1",
                "label": "S1",
                "evidence_id": str(evidence_id),
                "source_id": "source-1",
                "claim_id": "claim-1",
                "answer_span_start": 25,
                "answer_span_end": 29,
            }
        ],
        "validators": [
            {
                "validator_id": "validator-1",
                "validator_type": "claim_support",
                "version": "claim-support.v1",
                "status": "passed",
                "claim_id": "claim-1",
                "inputs": {"evidence_ids": [str(evidence_id)]},
                "outputs": {"claim_status": "supported"},
                "missing_inputs": [],
            }
        ],
        "confidence_measurement": {
            "formula_version": "dle-confidence.v1",
            "value": 1.0,
            "status": "measured",
            "components": {"claim_support": 1.0},
            "missing_components": [],
            "explanation": "Fixture measurement",
        },
        "metadata": {
            "provider_call_count": 1,
            "refinement_cycles": 0,
            "convergence_decisions": [
                {
                    "decision_version": "dle-convergence.v1",
                    "action": "finalize",
                    "reason": "claims_supported",
                    "iteration": 0,
                    "terminal": True,
                }
            ],
            "source_ids": ["source-1"],
            "dmrf": {
                "run_id": "dmrf-1",
                "tier": "moderate",
                "query_digest": "digest",
                "axis_vector": {
                    "axes": {"15": {"value": "standard"}},
                    "confidence": 0.5,
                },
                "gate_result": {"decision": "allow"},
            },
            "dsqp": {
                "profiles": {
                    "8": {
                        "persona_id": "persona-8",
                        "axis_number": 8,
                        "persona_type": "knowledge",
                        "name": "Knowledge Expert",
                        "description": "Knowledge contribution",
                        "coverage_score": 1.0,
                        "components": {"skills": {"items": ["analysis"]}},
                        "metadata": {"construction_mode": "deterministic"},
                        "validation": {"valid": True, "errors": []},
                    }
                },
                "persona_contributions": [
                    {
                        "persona_type": "knowledge",
                        "persona_name": "Knowledge Expert",
                        "finding": "Evaluate the approved control against the recorded evidence.",
                        "focus": "evidence quality",
                        "evidence_ids": [str(evidence_id)],
                        "objections": [{"text": "Confirm the source revision."}],
                        "measurement_status": "not_measured",
                        "profile_coverage": 1.0,
                        "provider_generated": False,
                        "synthesis_influence": {
                            "disposition": "included_as_prompt_constraint",
                            "authority_weight": 0.4,
                            "reason": "deterministic_review_lens_included",
                        },
                    }
                ],
            },
            "truthcore": {
                "mode": "standard",
                "steps_executed": [
                    {
                        "step": "complexity_routing",
                        "ka_id": "KA-113",
                        "status": "completed",
                        "input": {"query": "Assess control"},
                        "output": {"route": "standard"},
                        "duration_ms": 2,
                    }
                ],
            },
            "policy_decisions": [
                {
                    "policy_id": "ai_governance_admission",
                    "decision": "allow",
                    "rationale": "fixture",
                    "stage": "admission",
                }
            ],
        },
    }

    with (
        app.app_context(),
        patch(
            "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture",
            side_effect=RuntimeError("capture-hook-failure"),
        ),
    ):
        gateway = LLMGateway(db_session=db.session)
        persisted = await gateway._create_trace_run(
            payload,
            "Assess control",
            str(run_id),
            "anonymous",
            None,
            "test-model",
        )

        assert persisted is True
        run = db.session.get(TraceRun, run_id)
        stages = (
            TraceStage.query.filter_by(run_id=run_id)
            .order_by(TraceStage.step_index)
            .all()
        )
        assert run.status == "completed"
        assert run.confidence == 1.0
        assert run.data_snapshot["governed_status"] == "completed"
        assert [(stage.stage_id, stage.name, stage.status) for stage in stages] == [
            (admission_id, "admission", "completed"),
            (persistence_id, "persistence", "completed"),
        ]
        # Non-layer stages carry no design layer; position lives in step_index.
        assert [stage.layer_index for stage in stages] == [None, None]
        assert [stage.step_index for stage in stages] == [1, 2]
        assert stages[0].inputs == {"request_id": "request-1"}
        assert stages[0].outputs["refinement"]["steps"][0]["name"] == "Claim inventory"
        assert stages[1].end_time is not None
        assert (
            TraceEvidence.query.filter_by(run_id=run_id).one().source_id == "source-1"
        )
        assert TraceClaim.query.filter_by(run_id=run_id).one().evidence_ids == [
            str(evidence_id)
        ]
        assert (
            TraceCitation.query.filter_by(run_id=run_id).one().evidence_id
            == evidence_id
        )
        assert TraceValidator.query.filter_by(run_id=run_id).one().status == "passed"
        assert TraceQualityDecision.query.filter_by(run_id=run_id).count() == 2
        persona = TracePersona.query.filter_by(run_id=run_id).one()
        assert persona.status == "completed"
        assert (
            persona.draft_text
            == "Evaluate the approved control against the recorded evidence."
        )
        assert persona.confidence is None
        assert persona.evidence_ids == [str(evidence_id)]
        assert persona.consensus_impact["measurement_status"] == "not_measured"
        assert (
            persona.consensus_impact["synthesis_influence"]["disposition"]
            == "included_as_prompt_constraint"
        )
        ka = TraceKAInvocation.query.filter_by(run_id=run_id).one()
        assert ka.ka_id == "KA-113"
        assert ka.inputs == {"query": "Assess control"}
        assert ka.outputs == {"route": "standard"}
        assert ka.duration_ms == 2
        decision = TracePolicyDecision.query.filter_by(run_id=run_id).one()
        assert decision.decision == "allow"
        assert decision.stage_id == admission_id

        payload["trace"][1]["output"] = {"trace_id": str(run_id), "idempotent": True}
        assert (
            await gateway._create_trace_run(
                payload,
                "Assess control",
                str(run_id),
                "anonymous",
                None,
                "test-model",
            )
            is True
        )
        assert TraceStage.query.filter_by(run_id=run_id).count() == 2
        assert db.session.get(TraceStage, persistence_id).outputs["idempotent"] is True


@pytest.mark.asyncio
async def test_trace_preserves_long_failure_status_and_unmeasured_confidence(app):
    from extensions import db
    from models import TraceRun

    run_id = uuid.uuid4()
    payload = {
        "contract_version": "governed.v1",
        "ok": False,
        "status": "capability_unavailable",
        "answer": "",
        "failure": {
            "kind": "capability_unavailable",
            "code": "SIMULATION_DURABLE_JOB_REQUIRED",
            "message": "Simulation is not connected",
            "stage": "simulation",
        },
        "trace": [],
        "evidence": [],
        "claims": [],
        "usage": {},
        "metadata": {"provider_call_count": 0},
    }

    with app.app_context():
        gateway = LLMGateway(db_session=db.session)
        assert (
            await gateway._create_trace_run(
                payload,
                "Run a simulation",
                str(run_id),
                "anonymous",
                None,
                "unknown",
            )
            is True
        )

        run = db.session.get(TraceRun, run_id)
        assert run.status == "capability_unavailable"
        assert run.confidence is None
        assert run.data_snapshot["failure"]["code"] == "SIMULATION_DURABLE_JOB_REQUIRED"


def test_design_layer_index_is_the_layer_not_the_stage_position():
    from backend.governed_execution.trace_persistence import _design_layer_index

    assert (
        _design_layer_index("layer_2_retrieve_context", {"input": {"layer_id": "L2"}})
        == 2
    )
    assert _design_layer_index("layer_10_release_gate", {"input": {}}) == 10
    assert _design_layer_index("dmrf_routing", {"input": {"layer_id": None}}) is None
    assert _design_layer_index("provider_execution", {}) is None


@pytest.mark.asyncio
async def test_trace_persistence_redacts_secrets_preserves_digests_and_emits_local_spans(
    app,
):
    import hashlib
    from types import SimpleNamespace

    from backend.tracing import api as tracing_api
    from extensions import db
    from models import TraceEvidence, TraceRun, TraceSpan

    run_id = uuid.uuid4()
    raw_query = (
        "Check patient alice@example.com DOB: 1990-05-14 MRN: 12345678 "
        "at 742 Evergreen Terrace key "
        + "sk-"
        + "proj-"
        + "AbCdEfGhIjKlMnOpQrStUvWx123456"
    )
    raw_answer = (
        "Line one summary.\n"
        "Line two with "
        + "AK"
        + "IA"
        + "IOSFODNN7EXAMPLE and "
        + "gh"
        + "p_"
        + "1234567890abcdefghijklmnopqrstuvwx "
        "and 555-123-4567."
    )
    raw_evidence = (
        "Evidence body with SSN 123-45-6789 and "
        + "-----BEGIN "
        + "PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END "
        + "PRIVATE KEY-----"
    )
    evidence_digest = hashlib.sha256(raw_evidence.encode("utf-8")).hexdigest()
    payload = {
        "contract_version": "governed.v1",
        "ok": True,
        "status": "completed",
        "answer": raw_answer,
        "trace": [
            {
                "stage_name": "layer_1_normalize_route",
                "stage_type": "reasoning_layer",
                "status": "completed",
                "start_time": "2026-07-13T20:00:00+00:00",
                "end_time": "2026-07-13T20:00:00.010000+00:00",
                "duration_ms": 10,
                "input": {
                    "layer_id": "L1",
                    "api_key": "raw-secret-value",
                },
                "output": {"route": "standard"},
                "metrics": {},
            },
            {
                "stage_name": "layer_2_retrieve_context",
                "stage_type": "reasoning_layer",
                "status": "completed",
                "start_time": "2026-07-13T20:00:00.010000+00:00",
                "end_time": "2026-07-13T20:00:00.025000+00:00",
                "duration_ms": 15,
                "input": {"layer_id": "L2"},
                "output": {"evidence_ids": ["ev-1"]},
                "metrics": {},
            },
            {
                "stage_name": "provider_execution",
                "stage_type": "provider",
                "status": "completed",
                "start_time": "2026-07-13T20:00:00.025000+00:00",
                "end_time": "2026-07-13T20:00:00.040000+00:00",
                "duration_ms": 15,
                "input": {},
                "output": {},
                "metrics": {},
            },
        ],
        "evidence": [
            {
                "evidence_id": str(uuid.uuid4()),
                "source_id": "ev-1",
                "text": raw_evidence,
                "content_hash": evidence_digest,
            }
        ],
        "claims": [],
        "citations": [],
        "usage": {},
        "metadata": {
            "dmrf": {"query_digest": "raw-query-digest"},
        },
    }

    with app.app_context():
        gateway = LLMGateway(db_session=db.session)
        assert (
            await gateway._create_trace_run(
                payload,
                raw_query,
                str(run_id),
                "anonymous",
                None,
                "test-model",
            )
            is True
        )
        run = db.session.get(TraceRun, run_id)
        assert "alice@example.com" not in run.input_message
        assert "1990-05-14" not in run.input_message
        assert "12345678" not in run.input_message
        assert "Evergreen Terrace" not in run.input_message
        assert "sk-proj-" not in run.input_message
        assert "Line one summary.\nLine two" in run.final_answer
        assert "AK" + "IA" + "IOSFODNN7EXAMPLE" not in run.final_answer
        assert "ghp_" not in run.final_answer
        assert "555-123-4567" not in run.final_answer
        assert (
            run.data_snapshot["input_sha256"]
            == hashlib.sha256(raw_query.encode("utf-8")).hexdigest()
        )
        assert (
            run.data_snapshot["answer_sha256"]
            == hashlib.sha256(raw_answer.encode("utf-8")).hexdigest()
        )
        assert run.data_snapshot["dmrf"]["query_digest"] == "raw-query-digest"

        from models import TraceStage

        l1_stage = TraceStage.query.filter_by(
            run_id=run_id, name="layer_1_normalize_route"
        ).one()
        assert l1_stage.inputs["api_key"] == "[REDACTED_SECRET]"

        ev = TraceEvidence.query.filter_by(run_id=run_id).one()
        assert "123-45-6789" not in ev.snippet
        assert "PRIVATE KEY" not in ev.snippet
        assert ev.content_hash == evidence_digest
        assert (
            run.evidence_pack_hash
            == hashlib.sha256(evidence_digest.encode("utf-8")).hexdigest()
        )

        spans = (
            TraceSpan.query.filter_by(run_id=run_id)
            .order_by(TraceSpan.start_time)
            .all()
        )
        assert len(spans) == 2
        assert spans[0].name == "L1:layer_1_normalize_route"
        assert spans[0].parent_id is None
        assert spans[0].service == "datalogicengine.local"
        assert spans[0].tags["otlp_exported"] is False
        assert spans[0].tags["span_kind"] == "local_trace_span"
        assert spans[1].name == "L2:layer_2_retrieve_context"
        assert spans[1].parent_id == spans[0].span_id
        assert spans[1].tags["previous_layer"] == "L1"

        serialized = tracing_api._serialize_trace_span(spans[1])
        assert serialized["span_id"] == str(spans[1].span_id)
        assert serialized["tags"]["layer"] == "L2"

        # Principal scoping in filter_by_permissions().
        foreign_bundle = {
            "user_id": 999,
            "tenant_id": "tenant-b",
            "input_message": "secret prompt",
            "evidence": [{"id": "e1"}],
            "policy_decisions": [{"id": "p1"}],
            "memory_events": [{"id": "m1"}],
            "export_url": "/export",
        }
        with (
            patch.object(tracing_api, "_user_is_owner", return_value=False),
            patch.object(
                tracing_api,
                "current_user",
                SimpleNamespace(is_authenticated=True, id=42, tenant_id="tenant-a"),
            ),
        ):
            assert tracing_api.filter_by_permissions(foreign_bundle) == {}

        same_user_bundle = dict(foreign_bundle, user_id=42, tenant_id="tenant-a")
        with (
            patch.object(tracing_api, "_user_is_owner", return_value=False),
            patch.object(
                tracing_api,
                "current_user",
                SimpleNamespace(is_authenticated=True, id=42, tenant_id="tenant-a"),
            ),
            patch.object(
                tracing_api,
                "user_has_permission",
                side_effect=lambda p: p == "TRACE_VIEW_BASIC",
            ),
        ):
            filtered = tracing_api.filter_by_permissions(same_user_bundle)
            assert "evidence" not in filtered
            assert "input_message" not in filtered
            assert "policy_decisions" not in filtered
            assert "memory_events" not in filtered
            assert "export_url" not in filtered
            assert filtered["user_id"] == 42
