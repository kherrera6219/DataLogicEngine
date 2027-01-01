"""Unit tests for the UP-7.23 SOTA calibration ratchet.

All fixtures in this module are strictly synthetic (`mock_only=True`).
No human-labeled baseline data is fabricated or written to disk.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, cast

import pytest

from evals.calibration import (
    SOTA_MAX_ECE,
    SOTA_MIN_HUMAN_BASELINE_SAMPLES,
    SOTA_RATCHET_SCHEMA_VERSION,
    SotaCalibrationRatchetResult,
    evaluate_sota_calibration_ratchet,
)


def _synthetic_entries(
    count: int = 20,
    *,
    score: float = 1.0,
    is_correct: bool = True,
    claim_status: str = "supported",
    trap_categories: list[str] | None = None,
    trap_detected: bool | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for idx in range(count):
        cats = list(trap_categories or [])
        if trap_categories is None:
            if idx == 0:
                cats = ["negation"]
            elif idx == 1:
                cats = ["numeric_trap"]
        row: dict[str, Any] = {
            "id": f"mock-{idx:04d}",
            "mock_only": True,
            "predicted_score": score,
            "is_correct": is_correct,
            "trap_categories": cats,
            "claims": [
                {
                    "claim_id": f"c-{idx:04d}",
                    "status": claim_status,
                    "is_factual": True,
                }
            ],
        }
        if trap_detected is not None:
            row["trap_detected"] = trap_detected
        rows.append(row)
    return rows


def test_ratchet_passes_when_all_thresholds_and_mock_provenance_hold() -> None:
    entries = _synthetic_entries(20, score=0.98, is_correct=True)
    result = evaluate_sota_calibration_ratchet(
        entries,
        baseline_brier=0.01,
        max_ece=SOTA_MAX_ECE,
        max_hallucination_rate=0.05,
        human_labeled_baseline=False,
        mock_only=True,
    )
    assert isinstance(result, SotaCalibrationRatchetResult)
    assert result.passed is True
    assert result.failure_reasons == ()
    assert all(result.checks.values())
    assert result.ece <= SOTA_MAX_ECE
    assert result.brier <= 0.01
    assert result.hallucination_rate == 0.0
    assert result.trap_detection_rate == 1.0
    assert result.mock_only is True
    assert result.human_labeled_baseline is False

    payload = result.to_dict()
    assert payload["schema_version"] == SOTA_RATCHET_SCHEMA_VERSION
    assert payload["passed"] is True
    json.dumps(payload, allow_nan=False)


def test_ratchet_fails_on_ece_exceeding_ceiling() -> None:
    # Predicted confidence 0.90 on all-incorrect entries -> ECE = 0.90 > 0.05.
    entries = _synthetic_entries(10, score=0.90, is_correct=False)
    for row in entries:
        if row["trap_categories"]:
            row["trap_detected"] = True
    result = evaluate_sota_calibration_ratchet(entries, max_ece=0.05)
    assert result.passed is False
    assert result.checks["ece_within_ceiling"] is False
    assert any("ECE" in reason for reason in result.failure_reasons)


def test_ratchet_fails_on_brier_regression_and_respects_tolerance() -> None:
    entries = _synthetic_entries(10, score=0.96, is_correct=True)
    # brier == (0.96 - 1.0)^2 == 0.0016
    regressed = evaluate_sota_calibration_ratchet(entries, baseline_brier=0.001)
    assert regressed.passed is False
    assert regressed.checks["brier_non_regression"] is False
    assert any("Brier" in reason for reason in regressed.failure_reasons)

    tolerated = evaluate_sota_calibration_ratchet(
        entries,
        baseline_brier=0.001,
        brier_regression_tolerance=0.001,
    )
    assert tolerated.checks["brier_non_regression"] is True
    assert tolerated.passed is True


def test_ratchet_fails_on_hallucination_ceiling_and_unmeasured_claims() -> None:
    entries = _synthetic_entries(10, score=0.98, is_correct=True)
    entries[2]["claims"] = [
        {"claim_id": "h-1", "status": "contradicted", "is_factual": True}
    ]
    result = evaluate_sota_calibration_ratchet(entries, max_hallucination_rate=0.05)
    assert result.passed is False
    assert result.checks["hallucination_within_ceiling"] is False
    assert result.hallucination_rate == pytest.approx(0.1)
    assert any("hallucination_rate" in reason for reason in result.failure_reasons)

    no_claims = _synthetic_entries(10, score=0.98, is_correct=True)
    for row in no_claims:
        row["claims"] = []
    unmeasured = evaluate_sota_calibration_ratchet(
        no_claims, max_hallucination_rate=0.05
    )
    assert unmeasured.passed is False
    assert unmeasured.hallucination_status == "not_measured"
    assert unmeasured.hallucination_rate is None
    assert unmeasured.checks["hallucination_within_ceiling"] is False


def test_ratchet_fails_on_missed_trap_or_missing_trap_category() -> None:
    missed = _synthetic_entries(10, score=0.98, is_correct=True)
    missed[1]["trap_detected"] = False
    missed_result = evaluate_sota_calibration_ratchet(missed)
    assert missed_result.passed is False
    assert missed_result.checks["trap_detection_rate"] is False
    assert missed_result.trap_detection_rate == pytest.approx(0.5)
    assert any("numeric_trap" in reason for reason in missed_result.failure_reasons)

    missing_cat = _synthetic_entries(
        10, score=0.98, is_correct=True, trap_categories=["negation"]
    )
    missing_result = evaluate_sota_calibration_ratchet(missing_cat)
    assert missing_result.passed is False
    assert missing_result.checks["trap_detection_rate"] is False
    assert any(
        "missing required trap category coverage: numeric_trap" in reason
        for reason in missing_result.failure_reasons
    )


def test_ratchet_rejects_mock_only_and_undersized_human_labeled_baselines() -> None:
    entries_500 = _synthetic_entries(
        SOTA_MIN_HUMAN_BASELINE_SAMPLES, score=0.98, is_correct=True
    )
    mock_claim = evaluate_sota_calibration_ratchet(
        entries_500,
        human_labeled_baseline=True,
        mock_only=True,
    )
    assert mock_claim.passed is False
    assert mock_claim.checks["human_baseline_provenance"] is False
    assert any("mock_only=True" in reason for reason in mock_claim.failure_reasons)

    small_entries = _synthetic_entries(
        SOTA_MIN_HUMAN_BASELINE_SAMPLES - 1, score=0.98, is_correct=True
    )
    undersized = evaluate_sota_calibration_ratchet(
        small_entries,
        human_labeled_baseline=True,
        mock_only=False,
    )
    assert undersized.passed is False
    assert undersized.checks["human_baseline_provenance"] is False
    assert any(
        f"sample_count >= {SOTA_MIN_HUMAN_BASELINE_SAMPLES}" in reason
        for reason in undersized.failure_reasons
    )

    # Note: verifies threshold boundary only using in-memory synthetic inputs;
    # never persists fake human_labeled_baseline data to disk.
    boundary_ok = evaluate_sota_calibration_ratchet(
        entries_500,
        human_labeled_baseline=True,
        mock_only=False,
    )
    assert boundary_ok.checks["human_baseline_provenance"] is True
    assert boundary_ok.passed is True


def test_ratchet_rejects_invalid_arguments_and_evaluates_ci_fixture() -> None:
    entries = _synthetic_entries(4, score=0.98, is_correct=True)
    with pytest.raises(ValueError, match="human_labeled_baseline"):
        evaluate_sota_calibration_ratchet(
            entries, human_labeled_baseline=cast(Any, "yes")
        )
    with pytest.raises(ValueError, match="max_ece"):
        evaluate_sota_calibration_ratchet(entries, max_ece=1.5)
    with pytest.raises(ValueError, match="baseline_brier"):
        evaluate_sota_calibration_ratchet(entries, baseline_brier=-0.1)

    fixture_path = Path("evals/datasets/ci_fixture_v1.json")
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["mock_only"] is True
    assert fixture["human_labeled_baseline"] is False
    report = evaluate_sota_calibration_ratchet(
        fixture["entries"],
        mock_only=fixture["mock_only"],
        human_labeled_baseline=fixture["human_labeled_baseline"],
    )
    # The small CI fixture intentionally contains traps, errors, and hallucinations.
    assert report.passed is False
    assert report.checks["human_baseline_provenance"] is True
    assert report.checks["trap_detection_rate"] is False
    assert report.checks["hallucination_within_ceiling"] is False
