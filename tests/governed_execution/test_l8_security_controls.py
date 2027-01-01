from __future__ import annotations

import json
import subprocess
from unittest.mock import patch

from backend.governed_execution.l8_security_controls import (
    evaluate_model_screening,
    evaluate_opa_policy,
)
from backend.truth_engine.truth_gate.opa_policy import OPAPolicyEvaluator


def test_product_l8_model_screening_failure_blocks_without_detail_leak():
    sentinel = "secret-model-screening-path"
    with patch(
        "backend.governed_execution.l8_security_controls.TruthGateModelScreening.screen",
        side_effect=RuntimeError(sentinel),
    ):
        result = evaluate_model_screening("candidate")

    assert result["allowed"] is False
    assert result["action"] == "block"
    assert result["error"] == "model_screening_failed"
    assert sentinel not in repr(result)


def test_product_l8_opa_failure_denies_without_detail_leak():
    sentinel = "secret-opa-policy-path"
    with patch(
        "backend.governed_execution.l8_security_controls.OPAPolicyEvaluator.evaluate",
        side_effect=RuntimeError(sentinel),
    ):
        result = evaluate_opa_policy(
            risk_domain="standard",
            overall_confidence=0.99,
            minimum_confidence=0.95,
        )

    assert result["allow"] is False
    assert result["violations"] == ["opa_evaluation_error"]
    assert result["error"] == "opa_evaluation_failed"
    assert sentinel not in repr(result)


def test_configured_opa_process_failure_denies_instead_of_allowing_fallback(tmp_path):
    binary = tmp_path / "opa.exe"
    policy = tmp_path / "truthgate.rego"
    binary.write_bytes(b"test")
    policy.write_text("package datalogicengine.truthgate", encoding="utf-8")
    evaluator = OPAPolicyEvaluator(binary_path=str(binary), policy_path=policy)

    with patch(
        "backend.truth_engine.truth_gate.opa_policy.subprocess.run",
        side_effect=subprocess.CalledProcessError(1, [str(binary)]),
    ):
        result = evaluator.evaluate(
            {
                "risk_domain": "standard",
                "overall_confidence": 1.0,
                "minimum_confidence": 0.95,
            }
        )

    assert result == {
        "available": False,
        "backend": "error",
        "allow": False,
        "violations": ["opa_evaluation_error"],
        "error": "opa_evaluation_failed",
    }


def test_configured_opa_malformed_output_denies(tmp_path):
    binary = tmp_path / "opa.exe"
    policy = tmp_path / "truthgate.rego"
    binary.write_bytes(b"test")
    policy.write_text("package datalogicengine.truthgate", encoding="utf-8")
    evaluator = OPAPolicyEvaluator(binary_path=str(binary), policy_path=policy)

    completed = subprocess.CompletedProcess(
        args=[str(binary)],
        returncode=0,
        stdout=json.dumps({"result": []}),
        stderr="",
    )
    with patch(
        "backend.truth_engine.truth_gate.opa_policy.subprocess.run",
        return_value=completed,
    ):
        result = evaluator.evaluate(
            {
                "risk_domain": "standard",
                "overall_confidence": 1.0,
                "minimum_confidence": 0.95,
            }
        )

    assert result["allow"] is False
    assert result["error"] == "opa_evaluation_failed"


def test_policy_gate_uses_measured_governance_score():
    from backend.governed_execution.l8_security_controls import policy_gate_score

    assert policy_gate_score(
        governance_score=0.9, policy_signal=1.0, minimum_score=0.995
    ) == (0.9, False)


def test_policy_gate_fails_closed_for_unmeasured_high_stakes_score():
    from backend.governed_execution.l8_security_controls import (
        policy_gate_score,
        risk_domain_threshold,
    )

    score, unmeasured = policy_gate_score(
        governance_score=None,
        policy_signal=1.0,
        minimum_score=risk_domain_threshold("high_risk"),
    )
    assert (score, unmeasured) == (0.0, True)


def test_policy_gate_keeps_validator_signal_for_unmeasured_standard_score():
    from backend.governed_execution.l8_security_controls import (
        policy_gate_score,
        risk_domain_threshold,
    )

    assert policy_gate_score(
        governance_score=None,
        policy_signal=1.0,
        minimum_score=risk_domain_threshold("standard"),
    ) == (1.0, False)


def test_python_policy_blocks_measured_high_risk_score_below_threshold():
    from backend.governed_execution.l8_security_controls import risk_domain_threshold

    result = OPAPolicyEvaluator().evaluate(
        {
            "risk_domain": "high_risk",
            "overall_confidence": 0.9,
            "minimum_confidence": risk_domain_threshold("high_risk"),
        }
    )

    assert result["allow"] is False
    assert "critical_domain_confidence_below_0_995" in result["violations"]


def test_python_policy_allows_high_risk_score_at_threshold():
    from backend.governed_execution.l8_security_controls import risk_domain_threshold

    result = OPAPolicyEvaluator().evaluate(
        {
            "risk_domain": "high_risk",
            "overall_confidence": 0.995,
            "minimum_confidence": risk_domain_threshold("high_risk"),
        }
    )

    assert result["allow"] is True


def test_python_policy_leaves_standard_domain_threshold_to_layer8():
    result = OPAPolicyEvaluator().evaluate(
        {
            "risk_domain": "standard",
            "overall_confidence": 0.5,
            "minimum_confidence": 0.95,
        }
    )

    assert result["allow"] is True


def test_rego_and_python_policy_list_the_same_critical_domains():
    import re
    from pathlib import Path

    from backend.truth_engine.truth_gate.opa_policy import CRITICAL_RISK_DOMAINS

    rego = (
        Path(__file__).resolve().parents[2] / "policies" / "truthgate.rego"
    ).read_text(encoding="utf-8")
    rego_domains = set(
        re.findall(r'critical_domain if input\.risk_domain == "([a-z_]+)"', rego)
    )

    assert rego_domains == set(CRITICAL_RISK_DOMAINS)
    assert "high_risk" in rego_domains


def test_truthgate_rego_defaults_to_deny_and_keeps_0_995_threshold():
    from pathlib import Path

    rego = (
        Path(__file__).resolve().parents[2] / "policies" / "truthgate.rego"
    ).read_text(encoding="utf-8")

    assert (
        'default decision := {"allow": false, "violations": ["policy_not_evaluated"]}'
        in rego
    )
    assert 'default decision := {"allow": true' not in rego
    assert "0.995" in rego
    assert "is_string(input.risk_domain)" in rego
    assert "is_number(input.overall_confidence)" in rego
    assert (
        'decision := {"allow": count(violations) == 0, "violations": violations} if {'
        in rego
    )


def test_l8_derives_human_review_from_server_axes_and_ignores_caller_metadata():
    from types import SimpleNamespace
    from backend.governed_execution.ten_layers import GovernedTenLayerStages

    def _ctx(
        axes: dict,
        *,
        tier: str = "moderate",
        metadata: dict | None = None,
        approval=None,
    ):
        return SimpleNamespace(
            request=SimpleNamespace(metadata=metadata or {}),
            reasoning=SimpleNamespace(coordinate_17={"axes": axes}, tier=tier),
            human_approval=approval,
        )

    assert (
        GovernedTenLayerStages._requires_human_review(
            _ctx(
                {
                    "16": {"criticality": "LOW"},
                    "17": {"tier": "moderate", "unrecognized_tier": False},
                },
                metadata={"axis_17_requires_human": True},
            )
        )
        is False
    )
    assert (
        GovernedTenLayerStages._requires_human_review(
            _ctx(
                {"16": {"criticality": "HIGH", "requires_human_review": True}},
                metadata={"axis_17_requires_human": False},
            )
        )
        is True
    )
    assert (
        GovernedTenLayerStages._requires_human_review(
            _ctx(
                {"17": {"tier": "high_stakes", "unrecognized_tier": True}},
                metadata={"axis_17_requires_human": False},
            )
        )
        is True
    )
    assert (
        GovernedTenLayerStages._has_verified_human_approval(
            _ctx({}, metadata={"human_reviewed": True})
        )
        is False
    )
    assert (
        GovernedTenLayerStages._has_verified_human_approval(
            _ctx(
                {},
                approval={"verified": True, "approved": True, "approver_id": "owner-1"},
            )
        )
        is True
    )


def test_up34_l8_uses_live_signals_or_not_measured_without_mock_literals():
    from pathlib import Path
    from types import SimpleNamespace

    from backend.governed_execution.contracts import GovernedMode
    from backend.governed_execution.ten_layers import GovernedTenLayerStages

    # Empty candidate is explicitly not_measured (never fabricated False).
    assert GovernedTenLayerStages._measure_linguistic_bias("") == (None, "not_measured")
    is_biased, status = GovernedTenLayerStages._measure_linguistic_bias(
        "The chairman approved the policy."
    )
    assert is_biased is True
    assert status == "measured_via_ka010"
    neutral_biased, neutral_status = GovernedTenLayerStages._measure_linguistic_bias(
        "The committee approved the policy."
    )
    assert neutral_biased is False
    assert neutral_status == "measured_via_ka010"

    # Unverified candidate fails closed instead of fabricating "public".
    def _ctx(
        *,
        constraints: dict | None = None,
        metadata: dict | None = None,
        evidence: list | None = None,
        layers: list | None = None,
        dsqp: dict | None = None,
    ):
        return SimpleNamespace(
            trace_id="trace-up34",
            request=SimpleNamespace(
                constraints=constraints or {},
                metadata=metadata or {},
                mode=GovernedMode.STANDARD,
            ),
            reasoning=SimpleNamespace(
                layers=layers or [],
                evidence_ids=["ev-1"],
            ),
            evidence=evidence or [],
            dsqp=dsqp or {},
        )

    assert GovernedTenLayerStages._classify_candidate_privacy(
        _ctx(), "Routine update without label."
    ) == ("sensitive", "not_measured", "redact")
    assert GovernedTenLayerStages._classify_candidate_privacy(
        _ctx(constraints={"data_classification": "public"}),
        "Routine public update.",
    ) == ("public", "declared:data_classification", "retain")
    assert GovernedTenLayerStages._classify_candidate_privacy(
        _ctx(constraints={"data_classification": "public"}),
        "SSN 123-45-6789 must be masked.",
    ) == ("sensitive", "pii_pattern_scan", "redact")

    # Boundary steps come from committed layers + requested L8 IDs, never "l8-trust-gate".
    stages = GovernedTenLayerStages.__new__(GovernedTenLayerStages)
    stages.ka_controller = SimpleNamespace(manifest=SimpleNamespace(entries={}))
    planned, allowed_caps, allowed_layers, allowed_classes = (
        stages._build_l8_boundary_inputs(
            _ctx(
                layers=[SimpleNamespace(layer_id="L4", selected_ka_ids=["KA-012"])],
            ),
            ["KA-010", "KA-024", "KA-027", "KA-1074"],
        )
    )
    step_ids = {step["step_id"] for step in planned}
    assert "L4:KA-012" in step_ids
    assert "L8:KA-024" in step_ids
    assert "l8-trust-gate" not in step_ids
    assert "KA-024" in allowed_caps
    assert "L8" in allowed_layers
    assert "standard" in allowed_classes

    # L5 conflict/claim collectors carry real L3/L4 inputs without fabricating scores.
    ev = SimpleNamespace(
        source_id="src-disputed",
        citation_label="S1",
        metadata={"disputed": True},
    )
    conflicts = GovernedTenLayerStages._collect_l5_conflicts(
        _ctx(
            evidence=[ev],
            metadata={
                "_retrieval_decisions": [{"conflict": True, "reason": "mismatch"}]
            },
        ),
        {
            "objections": [
                {"id": "obj-1", "persona": "regulatory", "text": "Needs review"}
            ]
        },
    )
    assert {item["source"] for item in conflicts} == {
        "L4:KA-012",
        "L3:evidence",
        "L3:retrieval_decision",
    }
    claims = GovernedTenLayerStages._collect_l5_claims(
        _ctx(),
        {
            "persona_findings": [
                {
                    "persona_type": "regulatory",
                    "measurement_status": "not_measured",
                    "constraints": [{"id": "c-1", "text": "Retain logs"}],
                }
            ]
        },
    )
    assert len(claims) == 1
    assert claims[0]["claim_id"] == "c-1"
    assert claims[0]["support_score"] is None

    # Static guard against legacy mock literals and PLACEHOLDER outputs in ten_layers.py.
    source = (
        Path(__file__).resolve().parents[2]
        / "backend"
        / "governed_execution"
        / "ten_layers.py"
    ).read_text(encoding="utf-8")
    for banned in (
        '"has_linguistic_bias": False',
        '"classification": "public"',
        "l8-trust-gate",
        "PLACEHOLDER",
    ):
        assert banned not in source


def test_up37_persona_runtime_metadata_and_no_placeholder_in_ten_layers():
    from types import SimpleNamespace

    from backend.governed_execution.ten_layers import GovernedTenLayerStages

    dyn_ctx = SimpleNamespace(
        dsqp={
            "dynamic_generation": {
                "mode": "dynamic_cloud",
                "status": "generated",
                "provider_subcall_budget": 4,
                "subcall_multiplier": 4,
            }
        }
    )
    assert GovernedTenLayerStages._resolve_persona_runtime_metadata(
        dyn_ctx,
        {"8": {"metadata": {"construction_mode": "llm_assisted"}}},
    ) == ("llm_assisted", "dynamic_cloud", 4, 4)

    static_ctx = SimpleNamespace(
        dsqp={
            "dynamic_generation": {
                "mode": "static_template",
                "status": "not_run",
                "provider_subcall_budget": 0,
                "subcall_multiplier": 0,
            }
        }
    )
    assert GovernedTenLayerStages._resolve_persona_runtime_metadata(
        static_ctx,
        {"8": {"metadata": {"construction_mode": "deterministic_offline"}}},
    ) == ("deterministic_offline", "static_template", 0, 0)

    unknown_ctx = SimpleNamespace(dsqp={})
    assert GovernedTenLayerStages._resolve_persona_runtime_metadata(
        unknown_ctx, {}
    ) == ("not_measured", "not_measured", None, None)


def test_spec06_evaluate_opa_policy_preserves_original_risk_domain():
    from types import SimpleNamespace

    from backend.governed_execution.ten_layers import (
        CALIBRATION_STATUS,
        GovernedTenLayerStages,
    )

    captured = {}

    def _fake_eval(self, payload):
        captured.update(payload)
        return {
            "available": False,
            "backend": "python",
            "allow": True,
            "violations": [],
        }

    with patch(
        "backend.governed_execution.l8_security_controls.OPAPolicyEvaluator.evaluate",
        new=_fake_eval,
    ):
        evaluate_opa_policy(
            risk_domain="high_risk",
            original_risk_domain="Healthcare",
            overall_confidence=0.995,
            minimum_confidence=0.995,
        )

    assert captured["risk_domain"] == "high_risk"
    assert captured["original_risk_domain"] == "healthcare"

    for domain in ("healthcare", "finance", "legal", "safety"):
        ctx = SimpleNamespace(
            reasoning=SimpleNamespace(
                coordinate_17={"axes": {"15": {"value": domain}}},
                tier="moderate",
            )
        )
        assert GovernedTenLayerStages._risk_domain(ctx) == "high_risk"
        assert GovernedTenLayerStages._original_risk_domain(ctx) == domain

        # Python fallback enforces critical threshold even via original_risk_domain.
        fallback = OPAPolicyEvaluator().evaluate(
            {
                "risk_domain": "standard",
                "original_risk_domain": domain,
                "overall_confidence": 0.994,
                "minimum_confidence": 0.995,
            }
        )
        assert fallback["allow"] is False
        assert "critical_domain_confidence_below_0_995" in fallback["violations"]

    assert CALIBRATION_STATUS == "uncalibrated_heuristic_pending_cr_f3"
