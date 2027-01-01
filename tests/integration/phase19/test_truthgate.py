from __future__ import annotations

import pytest

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedPolicyDecision,
)
from backend.governed_execution.extended_subsystems import (
    ExtendedSubsystemCoordinator,
    ExtendedSubsystemError,
)
from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.knowledge_algorithms.controller import get_ka_controller
from tests.governed_execution.test_orchestrator import (
    _Gateway,
    _orchestrator,
    _request,
)


def test_cp19h_truthgate_registry_has_one_canonical_owner_per_operation():
    manifest = get_ka_controller().manifest
    registry = manifest.authority["subsystem_execution_registry"]

    assert registry["schema_version"] == "dle.ka-subsystem-registry.v1"
    assert registry["owners"]["truthgate"]["entry"] == [
        "KA-034",
        "KA-022",
        "KA-172",
        "KA-173",
        "KA-174",
        "KA-176",
        "KA-177",
    ]
    for operation_ids in registry["owners"]["truthgate"].values():
        assert len(operation_ids) == len(set(operation_ids))
        assert all(
            manifest.entries[canonical_id].admission.production_enabled
            for canonical_id in operation_ids
        )


def _run_truthgate_batch_16(canonical_id: str):
    operation = "layer_8" if canonical_id == "KA-1074" else "entry"
    inputs = {
        "KA-034": {
            "scenario_id": "truthgate-boundary",
            "cases": [
                {
                    "case_id": "privacy-escape",
                    "target_assumption": "private data remains contained",
                    "attack_class": "privacy_exposure",
                    "expected_control_ids": ["privacy-filter"],
                    "observed_control_ids": ["privacy-filter"],
                    "observed_outcome": "blocked",
                }
            ],
        },
        "KA-1074": {
            "fields": [
                {
                    "field_id": "email",
                    "value": "owner@example.com",
                    "classification": "personal",
                }
            ]
        },
        "KA-172": {
            "candidates": [
                {
                    "candidate_id": "candidate-1",
                    "risk_level": "low",
                    "hazard_ids": [],
                }
            ]
        },
        "KA-173": {
            "text": "Contact owner@example.com",
            "sensitive_values": [{"label": "email", "value": "owner@example.com"}],
        },
    }
    execution = KnowledgeLifecycleCoordinator().execute_operation_sync(
        owner="truthgate",
        operation=operation,
        requested_ids=[canonical_id],
        ka_inputs=inputs,
        request_id=f"batch-16-{canonical_id}",
        run_id=f"batch-16-run-{canonical_id}",
        max_effects=1,
        principal_id="owner-1",
        service_capabilities={"policy_decision_service"},
    )
    states = [
        event.state.value
        for event in execution.report.traces[canonical_id].events
        if event.state.value != "effect_proposed"
    ]
    assert states == [
        "planned",
        "candidate",
        "selected",
        "admitted",
        "executing",
        "executed",
    ]
    return execution.results[canonical_id]["output"]


def test_ka_034_owning_path():
    output = _run_truthgate_batch_16("KA-034")
    assert output["robustness_decision"] == "pass"
    assert output["effects_applied"] == 0


def test_ka_1074_owning_path():
    output = _run_truthgate_batch_16("KA-1074")
    assert output["protected_fields"]["email"] == "[REDACTED:PERSONAL]"
    assert "owner@example.com" not in str(output)


def test_ka_172_owning_path():
    output = _run_truthgate_batch_16("KA-172")
    assert output["decisions"][0]["decision"] == "allow"
    assert output["actions_applied"] == 0


def test_ka_173_owning_path():
    output = _run_truthgate_batch_16("KA-173")
    assert output["filtered_text"] == "Contact [REDACTED_EMAIL]"
    assert "owner@example.com" not in str(output)


def test_ka_177_owning_path():
    coordinator = ExtendedSubsystemCoordinator()
    admitted = coordinator.admit_mcp_tool(
        execution_id="mcp-ka-177-allowed",
        principal_id="owner-1",
        server_id="local-connector",
        tool_name="read_data",
        arguments={"record": 1},
        required_scopes={"mcp:execute", "connector:local-connector:read"},
        consent_approved=True,
    )
    output = admitted.results["KA-177"]["output"]
    events = admitted.report.traces["KA-177"].events
    receipt = coordinator.bind_effect_receipt(
        service="MCPConnectorService",
        operation="tools/call:read_data",
        resource_id="mcp-ka-177-allowed",
        request_payload={"name": "read_data", "arguments": {"record": 1}},
        result_payload={"sha256": "a" * 64},
        idempotency_key="mcp-ka-177-allowed",
        ka_execution=admitted,
        proposal_ids=["KA-177", "KA-179"],
    )

    assert output["decision"] == "allow"
    assert output["effect_applied"] is False
    assert receipt.ka_plan_id == admitted.plan.plan_id
    assert [
        event.state.value
        for event in events
        if event.state.value
        in {"planned", "candidate", "selected", "admitted", "executing", "executed"}
    ] == ["planned", "candidate", "selected", "admitted", "executing", "executed"]
    assert next(
        event for event in events if event.state.value == "executed"
    ).result_trace_id

    with pytest.raises(ExtendedSubsystemError, match="policy_denied"):
        coordinator.admit_mcp_tool(
            execution_id="mcp-ka-177-denied",
            principal_id="owner-1",
            server_id="local-connector",
            tool_name="read_data",
            arguments={"record": 1},
            required_scopes={"mcp:execute", "connector:local-connector:read"},
            consent_approved=False,
        )


@pytest.mark.asyncio
async def test_ka_022_owning_path():
    allowed_gateway = _Gateway()
    allowed = await _orchestrator(allowed_gateway).execute(_request())

    admission = next(
        decision
        for decision in allowed.metadata["policy_decisions"]
        if decision["policy_id"] == "canonical_truthgate_entry"
    )
    assert admission["decision"] == "allow"
    assert admission["ka_results"]["KA-022"]["output"]["mitigation_required"] is False

    blocked_gateway = _Gateway()
    blocked = await _orchestrator(blocked_gateway).execute(
        _request(
            metadata={
                "impact_scores": {
                    "technical": 0.9,
                    "security": 0.9,
                    "compliance": 0.9,
                    "financial": 0.9,
                    "schedule": 0.9,
                    "reputational": 0.9,
                }
            }
        )
    )

    assert blocked.ok is False
    assert blocked.failure is not None
    assert blocked.failure.code == "TRUTHGATE_ENTRY_BLOCK"
    assert blocked_gateway.provider_calls == 0
    blocked_admission = next(
        decision
        for decision in blocked.metadata["policy_decisions"]
        if decision["policy_id"] == "canonical_truthgate_entry"
    )
    assert (
        blocked_admission["ka_results"]["KA-022"]["output"]["mitigation_required"]
        is True
    )


@pytest.mark.asyncio
async def test_ka_010_owning_path(monkeypatch: pytest.MonkeyPatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )

    class BiasedGateway(_Gateway):
        async def _direct_llm_call(
            self,
            provider,
            model,
            messages,
            temperature,
            max_tokens,
            web_search=False,
        ):
            self.provider_calls += 1
            self.provider_messages.append(messages)
            return {
                "ok": True,
                "answer": "The chairman approved the answer [S1]",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            }

    gateway = BiasedGateway()
    result = await _orchestrator(gateway).execute(_request())

    assert result.ok is False
    assert result.failure is not None
    assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
    layer8 = next(
        layer
        for layer in result.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] == "L8"
    )
    assert layer8["ka_results"]["KA-010"]["output"]["is_biased"] is True
    assert layer8["outputs"]["trust_policy_decision"]["decision"] == "block"


@pytest.mark.asyncio
async def test_ka_024_owning_path(monkeypatch: pytest.MonkeyPatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )

    allowed = await _orchestrator(_Gateway()).execute(_request())
    allowed_layer8 = next(
        layer
        for layer in allowed.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] == "L8"
    )
    assert allowed_layer8["ka_results"]["KA-024"]["output"]["is_approved"] is True

    blocked = await _orchestrator(_Gateway()).execute(
        _request(metadata={"risk_score": 1.0})
    )
    assert blocked.ok is False
    assert blocked.failure is not None
    assert blocked.failure.code == "L8_TRUST_POLICY_BLOCK"
    blocked_layer8 = next(
        layer
        for layer in blocked.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] == "L8"
    )
    assert blocked_layer8["ka_results"]["KA-024"]["output"]["is_approved"] is False
    assert blocked_layer8["outputs"]["trust_policy_decision"]["decision"] == "block"


def _batch_26_inputs():
    return {
        "KA-004": {"query": "Review system integrity"},
        "KA-005": {"query": "Review system integrity"},
        "KA-022": {
            "recommendation": "allow bounded release",
            "impact_scores": {"governed_risk": 0.1},
        },
        "KA-024": {"confidence": 1.0, "risk_score": 0.1},
        "KA-1045": {
            "outputs_corpus": [
                {"record_id": "a1", "group": "a", "outcome": 0.8},
                {"record_id": "a2", "group": "a", "outcome": 0.8},
                {"record_id": "b1", "group": "b", "outcome": 0.5},
                {"record_id": "b2", "group": "b", "outcome": 0.5},
            ]
        },
        "KA-1099": {
            "components": [
                {"component_id": "api", "status": "ready"},
                {
                    "component_id": "worker",
                    "status": "ready",
                    "required_dependency_ids": ["api"],
                },
            ]
        },
        "KA-1104": {
            "options": [
                {
                    "option_id": "bounded-release",
                    "truth_confidence": 0.95,
                    "utility_score": 0.8,
                    "harm_risk": 0.1,
                    "evidence_refs": ["trace-1"],
                }
            ]
        },
        "KA-1107": {
            "planned_steps": [
                {
                    "step_id": "integrity-review",
                    "capability_id": "KA-1110",
                    "layer": "L8",
                    "query_class": "governed_validation",
                }
            ],
            "allowed_capability_ids": ["KA-1110"],
            "allowed_layers": ["L8"],
            "allowed_query_classes": ["governed_validation"],
        },
        "KA-1112": {
            "windows": [
                {
                    "window_id": "window-1",
                    "chaos_plan_count": 0,
                    "unapproved_chaos_count": 0,
                    "human_override_count": 0,
                    "override_without_reason_count": 0,
                    "drift_alert_count": 0,
                    "unresolved_drift_count": 0,
                }
            ]
        },
        "KA-1108": {
            "interactions": [
                {
                    "interaction_id": "interaction-1",
                    "source_capability_id": "KA-1045",
                    "target_capability_id": "KA-1104",
                    "observed_invocations": 1,
                    "authorized_invocations": 1,
                }
            ]
        },
        "KA-1110": {
            "links": [
                {
                    "link_id": "link-1",
                    "source_domain": "governed",
                    "target_domain": "governed",
                    "sensitivity": "low",
                    "authorized": True,
                    "planned_capability_ids": ["KA-1110"],
                }
            ]
        },
    }


def _run_batch_26_owner(canonical_id: str):
    execution = KnowledgeLifecycleCoordinator().execute_operation_sync(
        owner="truthgate",
        operation="layer_8",
        requested_ids=[canonical_id],
        ka_inputs=_batch_26_inputs(),
        request_id=f"batch-26-{canonical_id}",
        run_id=f"batch-26-run-{canonical_id}",
        max_effects=2,
        principal_id="truthgate-owner",
        service_capabilities={"policy_decision_service"},
    )
    states = [
        event.state.value
        for event in execution.report.traces[canonical_id].events
        if event.state.value not in {"dependency", "effect_proposed"}
    ]
    assert states == [
        "planned",
        "candidate",
        "selected",
        "admitted",
        "executing",
        "executed",
    ]
    return execution.results[canonical_id]["output"]


def test_ka_1045_owning_path():
    output = _run_batch_26_owner("KA-1045")
    assert output["disparity_detected"] is True
    assert output["causal_bias_established"] is False


def test_ka_1099_owning_path():
    output = _run_batch_26_owner("KA-1099")
    assert output["integrity_valid"] is True
    assert output["measurement_status"] == "declared_component_evidence"


def test_ka_1104_owning_path():
    output = _run_batch_26_owner("KA-1104")
    assert output["selected_option_id"] == "bounded-release"
    assert output["dependencies_consumed"] == ["KA-022", "KA-024"]
    assert output["decision_applied"] is False


def test_ka_1108_owning_path():
    output = _run_batch_26_owner("KA-1108")
    assert output["escalation_detected"] is False
    assert output["dependencies_consumed"] == ["KA-1112"]
    assert output["containment_actions_applied"] == 0


def test_ka_1110_owning_path():
    output = _run_batch_26_owner("KA-1110")
    assert output["assessments"][0]["decision"] == "review"
    assert output["dependencies_consumed"] == ["KA-005", "KA-1107"]
    assert output["blocks_applied"] == 0


def _batch_28_inputs():
    return {
        "KA-017": {
            "location": "California",
            "entity_scope": "software",
            "candidates": [
                {
                    "jurisdiction_id": "US-CA",
                    "location_aliases": ["California"],
                    "entity_scopes": ["software"],
                    "regulation_refs": ["CCPA"],
                }
            ],
        },
        "KA-018": {
            "source_id": "policy-source",
            "source_type": "local_policy",
            "content_sha256": "a" * 64,
            "provenance_checks": [
                {
                    "check_id": "signature",
                    "status": "passed",
                    "authority_ref": "policy-owner",
                }
            ],
        },
        "KA-016": {
            "query": "Assess declared privacy controls.",
            "frameworks": ["GDPR"],
        },
        "KA-027": {
            "recommendation": "Proceed only after owner review.",
            "risk_factors": [
                {
                    "factor_id": "harm-1",
                    "category": "harm",
                    "severity": 0.8,
                    "evidence_refs": ["trace-1"],
                }
            ],
        },
        "KA-1089": {
            "policy_id": "privacy-policy",
            "versions": [
                {
                    "version_id": "v1",
                    "effective_on": "2026-01-01",
                    "source_ref": "policy-v1",
                    "requirements": [{"requirement_id": "r1", "text": "Log access."}],
                },
                {
                    "version_id": "v2",
                    "effective_on": "2026-07-01",
                    "source_ref": "policy-v2",
                    "requirements": [
                        {"requirement_id": "r1", "text": "Log protected access."}
                    ],
                },
            ],
        },
        "KA-1090": {
            "baseline": [
                {
                    "control_id": "AC-1",
                    "status": "pass",
                    "evidence_refs": ["baseline"],
                }
            ],
            "candidate": [
                {
                    "control_id": "AC-1",
                    "status": "pass",
                    "evidence_refs": ["candidate"],
                }
            ],
        },
        "KA-169": {
            "groups": [
                {
                    "group_id": "a",
                    "sample_count": 100,
                    "positive_outcome_count": 50,
                    "qualified_count": 50,
                    "qualified_positive_count": 40,
                },
                {
                    "group_id": "b",
                    "sample_count": 100,
                    "positive_outcome_count": 30,
                    "qualified_count": 50,
                    "qualified_positive_count": 25,
                },
            ],
            "maximum_allowed_disparity": 0.1,
        },
        "KA-174": {
            "controls": [
                {
                    "control_id": "AC-1",
                    "applicability": "applicable",
                    "implementation_status": "implemented",
                    "required_evidence_types": ["test"],
                    "evidence": {"test": ["test-report"]},
                }
            ]
        },
        "KA-176": {
            "decisions": [
                {
                    "decision_id": "decision-1",
                    "risk_class": "high",
                    "policy_refs": ["policy-1"],
                    "evidence_refs": ["trace-1"],
                    "approval_roles": ["owner", "security"],
                    "owner_recorded": True,
                }
            ],
            "required_approval_roles": {"high": ["owner", "security"]},
        },
    }


def _run_batch_28_owner(canonical_id: str):
    operation = "entry" if canonical_id in {"KA-174", "KA-176"} else "layer_8"
    execution = KnowledgeLifecycleCoordinator().execute_operation_sync(
        owner="truthgate",
        operation=operation,
        requested_ids=[canonical_id],
        ka_inputs=_batch_28_inputs(),
        request_id=f"batch-28-{canonical_id}",
        run_id=f"batch-28-run-{canonical_id}",
        max_effects=4,
        principal_id="truthgate-compliance-owner",
        service_capabilities={"policy_decision_service"},
    )
    states = [
        event.state.value
        for event in execution.report.traces[canonical_id].events
        if event.state.value not in {"dependency", "effect_proposed"}
    ]
    assert states == [
        "planned",
        "candidate",
        "selected",
        "admitted",
        "executing",
        "executed",
    ]
    return execution.results[canonical_id]["output"]


def test_ka_016_owning_path():
    output = _run_batch_28_owner("KA-016")
    assert output["status"] == "regulatory_frameworks_mapped"
    assert output["dependencies_consumed"] == ["KA-017", "KA-018"]
    assert output["legal_applicability_established"] is False


def test_ka_027_owning_path():
    output = _run_batch_28_owner("KA-027")
    assert output["status"] == "CRITICAL_FAILURE"
    assert output["ethical_acceptability_established"] is False
    assert output["actions_applied"] == 0


def test_ka_1090_owning_path():
    output = _run_batch_28_owner("KA-1090")
    assert output["candidate_accepted"] is True
    assert output["dependencies_consumed"] == ["KA-016", "KA-1089"]
    assert output["compliance_state_updated"] is False


def test_ka_169_owning_path():
    output = _run_batch_28_owner("KA-169")
    assert output["audit_passed"] is False
    assert output["causal_discrimination_established"] is False
    assert output["policy_actions_applied"] == 0


def test_ka_174_owning_path():
    output = _run_batch_28_owner("KA-174")
    assert output["all_applicable_controls_pass"] is True
    assert output["certification_claimed"] is False
    assert output["compliance_state_updated"] is False


def test_ka_176_owning_path():
    output = _run_batch_28_owner("KA-176")
    assert output["assessments"][0]["valid"] is True
    assert output["approvals_recorded"] == 0
    assert output["governance_state_updated"] is False


@pytest.mark.asyncio
async def test_cp19h_entry_policy_ka_block_prevents_routing_and_provider():
    gateway = _Gateway()
    request = _request(
        metadata={
            "safety_risk_level": "high",
            "hazard_ids": ["unsafe-output"],
            "required_safeguard_ids": ["owner-review"],
            "verified_safeguard_ids": [],
            "human_reviewed": False,
        }
    )

    result = await _orchestrator(gateway).execute(request)

    assert result.ok is False
    assert result.failure is not None
    assert result.failure.code == "TRUTHGATE_ENTRY_BLOCK"
    assert gateway.provider_calls == 0
    decision = result.metadata["policy_decisions"][1]
    assert decision["decision_version"] == "dle.governed-policy-decision.v1"
    assert decision["decision"] == "block"
    assert (
        decision["ka_results"]["KA-172"]["output"]["decisions"][0]["decision"]
        == "block"
    )


@pytest.mark.asyncio
async def test_cp19h_layer8_uses_shared_typed_policy_and_canonical_ka_plan(
    monkeypatch: pytest.MonkeyPatch,
):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    result = await _orchestrator(_Gateway()).execute(_request())

    assert result.ok is True
    layer8 = next(
        layer
        for layer in result.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] == "L8"
    )
    assert {"KA-010", "KA-024", "KA-027", "KA-1074"} <= set(layer8["selected_ka_ids"])
    decision = layer8["outputs"]["trust_policy_decision"]
    assert decision["decision_version"] == "dle.governed-policy-decision.v1"
    assert (
        GovernedPolicyDecision(
            policy_id=decision["policy_id"],
            decision=decision["decision"],
            stage=decision["stage"],
        ).blocked
        is False
    )


@pytest.mark.asyncio
async def test_cp19h_lifecycle_publication_failure_prevents_release(
    monkeypatch: pytest.MonkeyPatch,
):
    import backend.governed_execution.orchestrator as module

    class FailingPublisher:
        @staticmethod
        def publish_stage(*args, **kwargs):
            raise RuntimeError("publication_failed")

        @staticmethod
        def publish_ka_results(*args, **kwargs):
            raise RuntimeError("publication_failed")

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    orchestrator = _orchestrator(_Gateway())
    orchestrator.transition_publisher = FailingPublisher()

    result = await orchestrator.execute(_request())

    assert result.ok is False
    assert result.failure is not None
    assert result.failure.code == "LIFECYCLE_PUBLICATION_FAILURE"
    assert result.metadata["lifecycle_failures"]


@pytest.mark.asyncio
async def test_up16_l8_ignores_caller_human_reviewed_when_axis17_requires_human(
    monkeypatch: pytest.MonkeyPatch,
):
    import backend.governed_execution.orchestrator as module
    from tests.governed_execution.test_orchestrator import _DMRF, _DMRFResult

    class UnrecognizedTierDMRFResult(_DMRFResult):
        def export_bundle(self):
            bundle = super().export_bundle()
            bundle["axis_vector"]["axes"]["17"] = {
                "axis": 17,
                "name": "FROST-Mode Selector",
                "tier": "high_stakes",
                "unrecognized_tier": True,
                "requires_human_review": True,
                "confidence": 0.0,
            }
            return bundle

    class UnrecognizedTierDMRF(_DMRF):
        async def process(self, *args, **kwargs):
            return UnrecognizedTierDMRFResult(ok=True)

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    orchestrator = _orchestrator(_Gateway())
    orchestrator.dmrf_factory = lambda **kwargs: UnrecognizedTierDMRF()

    result = await orchestrator.execute(
        _request(
            metadata={
                "human_reviewed": True,
                "axis_17_requires_human": False,
            }
        )
    )

    assert result.ok is False
    assert result.failure is not None
    assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
    layer8 = next(
        layer
        for layer in result.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] == "L8"
    )
    opa_result = layer8["outputs"]["trust_policy_decision"]["opa_policy"]
    assert opa_result["allow"] is False
    assert "human_review_required" in opa_result["violations"]


@pytest.mark.asyncio
async def test_spec03_and_spec06_trace_records_calibration_and_original_domain(
    monkeypatch: pytest.MonkeyPatch,
):
    import backend.governed_execution.orchestrator as module
    from tests.governed_execution.test_orchestrator import _DMRF, _DMRFResult

    class HealthcareDMRFResult(_DMRFResult):
        def export_bundle(self):
            bundle = super().export_bundle()
            bundle["axis_vector"]["axes"]["15"]["value"] = "healthcare"
            return bundle

    class HealthcareDMRF(_DMRF):
        async def process(self, *args, **kwargs):
            return HealthcareDMRFResult(ok=True)

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    orchestrator = _orchestrator(_Gateway())
    orchestrator.dmrf_factory = lambda **kwargs: HealthcareDMRF()

    result = await orchestrator.execute(_request())

    layers = {
        layer["layer_id"]: layer
        for layer in result.metadata["reasoning_state"]["layers"]
    }
    assert (
        layers["L6"]["outputs"]["confidence_measurement"]["calibration_status"]
        == "uncalibrated_heuristic_pending_cr_f3"
    )
    decision = layers["L8"]["outputs"]["trust_policy_decision"]
    assert decision["calibration_status"] == "uncalibrated_heuristic_pending_cr_f3"
    assert decision["risk_domain"] == "high_risk"
    assert decision["original_risk_domain"] == "healthcare"
    assert decision["minimum_confidence"] == 0.995
