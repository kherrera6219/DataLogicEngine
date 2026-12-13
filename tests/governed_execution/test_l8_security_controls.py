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
