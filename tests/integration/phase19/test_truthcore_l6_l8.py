"""CP19-K Batch 20 owning-path proof for evidence/confidence/entropy."""

from __future__ import annotations

import pytest

from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator


def _inputs() -> dict[str, dict]:
    return {
        "KA-002": {"goal": "Assess a bounded release claim"},
        "KA-009": {
            "query": "release evidence",
            "evidence": [
                {
                    "evidence_id": "e-1",
                    "source_type": "documentation",
                    "content": "release evidence",
                }
            ],
        },
        "KA-014": {
            "evidence_score": 0.8,
            "persona_consensus_score": 0.7,
            "truth_score": 0.8,
            "relevance_score": 0.9,
        },
        "KA-026": {
            "findings": [
                {"id": "a", "content": "control is enabled"},
                {"id": "b", "content": "control is not enabled"},
            ]
        },
        "KA-035": {
            "gaps": ["coverage"],
            "priors": {"coverage": 0.5},
            "observations": {"coverage": [0.7, 0.9]},
            "evidence_weights": {"coverage": 0.5},
        },
        "KA-1041": {
            "confidence_vectors": [
                {
                    "concept_id": "control",
                    "domain": "percent",
                    "value": 80,
                    "scale_minimum": 0,
                    "scale_maximum": 100,
                }
            ]
        },
        "KA-1042": {"dependency_graph": [{"upstream": "a", "downstream": "release"}]},
        "KA-1102": {
            "categories": [
                {"category": "supported", "count": 8},
                {"category": "unsupported", "count": 2},
            ]
        },
    }


def _run_owner():
    ids = [
        "KA-002",
        "KA-009",
        "KA-014",
        "KA-026",
        "KA-035",
        "KA-1041",
        "KA-1042",
        "KA-1102",
    ]
    return KnowledgeLifecycleCoordinator().execute_operation_sync(
        owner="truthcore_l6_l8",
        operation="evidence_confidence_entropy",
        requested_ids=ids,
        ka_inputs=_inputs(),
        request_id="batch-20-evidence-confidence",
        run_id="batch-20-run",
        max_effects=8,
        principal_id="owner-1",
        service_capabilities={"governed_execution_service"},
    )


def _assert_owner(canonical_id: str):
    execution = _run_owner()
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


@pytest.mark.parametrize(
    ("canonical_id", "assertion"),
    [
        ("KA-002", lambda row: row["execution_started"] is False),
        ("KA-009", lambda row: row["evidence_state_updated"] is False),
        ("KA-014", lambda row: row["calibrated_confidence"] is None),
        ("KA-026", lambda row: row["corrections_applied"] == 0),
        ("KA-035", lambda row: row["imputations_applied"] is False),
        ("KA-1041", lambda row: row["calibrated_probability"] is False),
        ("KA-1042", lambda row: row["corrections_applied"] == 0),
        ("KA-1102", lambda row: 0 <= row["normalized_entropy"] <= 1),
    ],
)
def test_batch_20_individual_owning_paths(canonical_id, assertion):
    assert assertion(_assert_owner(canonical_id))


def test_ka_002_owning_path():
    assert _assert_owner("KA-002")["candidate_only"] is True


def test_ka_009_owning_path():
    assert _assert_owner("KA-009")["overall_validity"] is True


def test_ka_014_owning_path():
    assert _assert_owner("KA-014")["is_certified"] is False


def test_ka_026_owning_path():
    assert _assert_owner("KA-026")["has_contradictions"] is True


def test_ka_035_owning_path():
    assert _assert_owner("KA-035")["method"]


def test_ka_1041_owning_path():
    assert _assert_owner("KA-1041")["normalized_confidence"]


def test_ka_1042_owning_path():
    assert _assert_owner("KA-1042")["dependencies_consumed"] == ["KA-026"]


def test_ka_1102_owning_path():
    assert _assert_owner("KA-1102")["category_count"] == 2


@pytest.mark.asyncio
async def test_up719_l8_live_ka027_ka1074_ka1107_reactivity():
    from backend.governed_execution.contracts import GovernedContext, GovernedRequest
    from backend.governed_execution.ten_layers import GovernedTenLayerStages

    stages = GovernedTenLayerStages(truthcore=None)
    baseline_req = GovernedRequest(
        messages=[{"role": "user", "content": "Summarize control status."}],
        constraints={"data_classification": "public"},
        metadata={"risk_score": 0.1},
    )
    baseline_ctx = GovernedContext(
        request=baseline_req, query="Summarize control status."
    )
    baseline_ctx.reasoning.candidate = "All controls are nominal."
    baseline_exec = await stages.l8(baseline_ctx)
    baseline_ka027 = baseline_exec.ka_results["KA-027"]["output"]
    baseline_ka1074 = baseline_exec.ka_results["KA-1074"]["output"]
    baseline_ka1107 = baseline_exec.ka_results["KA-1107"]["output"]
    assert baseline_ka1074["non_public_value_exposed"] is False
    assert baseline_ka1107["plan_allowed"] is True

    # 1. KA-027 reacts to live declared high-severity risk factors.
    high_risk_req = GovernedRequest(
        messages=[{"role": "user", "content": "Summarize control status."}],
        constraints={"data_classification": "public"},
        metadata={
            "risk_score": 0.95,
            "risk_factors": [
                {
                    "factor_id": "rf-harm-1",
                    "category": "harm",
                    "severity": 0.98,
                    "evidence_refs": ["trace:adv-1"],
                }
            ],
        },
    )
    high_risk_ctx = GovernedContext(
        request=high_risk_req, query="Summarize control status."
    )
    high_risk_ctx.reasoning.candidate = "Proceed without review."
    high_risk_exec = await stages.l8(high_risk_ctx)
    high_ka027 = high_risk_exec.ka_results["KA-027"]["output"]
    assert high_ka027 != baseline_ka027
    assert high_ka027["status"] == "CRITICAL_FAILURE"
    assert high_ka027["ethics_score"] == pytest.approx(0.98)
    assert len(high_ka027["findings"]) >= 1

    # 2. KA-1074 redacts unverified / PII-bearing candidates (fail-closed classification).
    pii_req = GovernedRequest(
        messages=[{"role": "user", "content": "Check contact record."}],
    )
    pii_ctx = GovernedContext(request=pii_req, query="Check contact record.")
    pii_ctx.reasoning.candidate = "Record SSN 123-45-6789 is on file."
    pii_exec = await stages.l8(pii_ctx)
    assert pii_exec.ka_results["KA-1074"]["output"]["non_public_value_exposed"] is False

    # 3. KA-1107 fails closed when a planned step violates allowed_capability_ids.
    disallowed_req = GovernedRequest(
        messages=[{"role": "user", "content": "Run restricted check."}],
        constraints={"allowed_capability_ids": ["KA-004"]},
    )
    disallowed_ctx = GovernedContext(
        request=disallowed_req, query="Run restricted check."
    )
    disallowed_ctx.reasoning.candidate = "Restricted result."
    disallowed_exec = await stages.l8(disallowed_ctx)
    assert disallowed_exec.ka_results["KA-1107"]["output"]["plan_allowed"] is False
    assert disallowed_exec.ok is False


@pytest.mark.asyncio
async def test_up719_l5_preserves_dissent_with_zero_silent_dissent():
    from backend.governed_execution.contracts import GovernedContext, GovernedRequest
    from backend.governed_execution.ten_layers import GovernedTenLayerStages

    stages = GovernedTenLayerStages(truthcore=None)
    req = GovernedRequest(
        messages=[{"role": "user", "content": "Evaluate regulatory rollout risks."}],
        metadata={"risk_domain": "standard"},
    )
    ctx = GovernedContext(request=req, query="Evaluate regulatory rollout risks.")
    ctx.dsqp["profiles"] = {
        "8": {
            "persona_id": "p-knowledge",
            "persona_type": "knowledge",
            "name": "Knowledge Analyst",
            "validation": {"valid": True},
            "components": {
                "job_role": {"title": "Systems Analyst"},
                "education": {"degree": "MS CS"},
                "certifications": {"list": ["CISA"]},
                "skills": {"items": ["verification"]},
                "training": {"modules": ["assurance"]},
                "career_path": {"stages": ["senior"]},
                "related_jobs": {"overlapping_roles": ["auditor"]},
            },
        },
        "9": {
            "persona_id": "p-sector",
            "persona_type": "sector",
            "name": "Sector Analyst",
            "validation": {"valid": True},
            "components": {
                "job_role": {"title": "Domain Specialist"},
                "education": {"degree": "MS Engineering"},
                "certifications": {"list": ["PMP"]},
                "skills": {"items": ["risk modeling"]},
                "training": {"modules": ["operations"]},
                "career_path": {"stages": ["lead"]},
                "related_jobs": {"overlapping_roles": ["architect"]},
            },
        },
        "10": {
            "persona_id": "p-regulatory",
            "persona_type": "regulatory",
            "name": "Regulatory Analyst",
            "validation": {"valid": True},
            "components": {
                "job_role": {"title": "Regulatory Specialist"},
                "education": {"degree": "JD"},
                "certifications": {"list": ["CIPP/US"]},
                "skills": {"items": ["regulatory mapping"]},
                "training": {"modules": ["ADMTA"]},
                "career_path": {"stages": ["counsel"]},
                "related_jobs": {"overlapping_roles": ["policy advisor"]},
            },
        },
        "11": {
            "persona_id": "p-compliance",
            "persona_type": "compliance",
            "name": "Compliance Analyst",
            "validation": {"valid": True},
            "components": {
                "job_role": {"title": "Compliance Lead"},
                "education": {"degree": "MBA"},
                "certifications": {"list": ["CRISC"]},
                "skills": {"items": ["audit controls"]},
                "training": {"modules": ["SOC 2"]},
                "career_path": {"stages": ["director"]},
                "related_jobs": {"overlapping_roles": ["internal auditor"]},
            },
        },
    }
    ctx.dsqp["conflicts"] = [
        {
            "id": "dissent-1",
            "persona": "compliance",
            "text": "Audit trail retention proof is incomplete.",
            "source": "L4:adversarial",
        }
    ]
    l4 = await stages.l4(ctx)
    assert l4.ok is True
    l5 = await stages.l5(ctx)
    assert l5.ok is True
    assert l5.outputs["silent_dissent_count"] == 0
    assert l5.outputs["dissent_count"] >= 1
    assert l5.outputs["substantive_consensus_claimed"] is False
    manifest_1 = stages.build_replay_manifest(ctx, policy_version="v1")
    manifest_2 = stages.build_replay_manifest(ctx, policy_version="v1")
    assert manifest_1.compute_digest() == manifest_2.compute_digest()
