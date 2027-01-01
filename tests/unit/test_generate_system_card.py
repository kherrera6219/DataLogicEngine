"""Unit tests for deterministic AI system card generation and release version checks."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

from backend.evaluation.release import validate_eval_version
from scripts import generate_provider_manifest, generate_system_card


ROOT = Path(__file__).resolve().parents[2]


def test_generate_system_card_check_passes_and_is_deterministic(tmp_path):
    rendered_a = generate_system_card.render_system_card(ROOT)
    rendered_b = generate_system_card.render_system_card(ROOT)
    assert rendered_a == rendered_b

    completed = subprocess.run(
        [sys.executable, "scripts/generate_system_card.py", "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr

    # Drift detection must exit 1.
    drifted = tmp_path / "AI_SYSTEM_CARD.md"
    drifted.write_text(rendered_a + "\ndrift line\n", encoding="utf-8")
    assert generate_system_card.main(["--check", "--out", str(drifted)]) == 1


def test_system_card_covers_admta_hd3_honest_labels_and_provider_manifest():
    card_path = ROOT / "docs" / "evaluation" / "AI_SYSTEM_CARD.md"
    text = card_path.read_text(encoding="utf-8")

    # Colorado ADMTA (effective 2027-01-01) required documentation sections.
    for required in (
        "DLE-ASR-003",
        "Colorado ADMTA",
        "2027-01-01",
        "Out-of-scope uses",
        "Training-data posture",
        "Risk management and human oversight",
        "Known limitations and failure modes",
        "Material update notices",
        "Record retention (3-year policy)",
        "three (3) years",
        "EU AI Act",
        "out of scope",
        "HD-3",
        "Not measured (pending HD-6 human-labeled dataset)",
        "synthetic_ci_fixture",
        "mock_only: true",
        "human_labeled_baseline",
        "dle-hallucination.v1",
        "stage4-preflight-scored-fixture.json",
    ):
        assert required in text, f"Missing required system card text: {required}"

    # Must satisfy scripts/generate_provider_manifest.py --check contract.
    assert generate_provider_manifest._canonical_document_current(card_path)

    # Metrics from calibration.json must appear verbatim.
    calibration = json.loads(
        (ROOT / "reports" / "evals" / "calibration.json").read_text(encoding="utf-8")
    )
    assert f"{calibration['ece']:.6f}" in text
    assert f"{calibration['brier']:.6f}" in text


@pytest.mark.parametrize(
    "key,value,expected",
    [
        ("prompt_version", "1", True),
        ("prompt_version", "1.0.0", True),
        ("workflow_version", "1", True),
        ("workflow_version", "1.0.0", True),
        ("evaluator_version", "1", True),
        ("evaluator_version", "1.0.0", True),
        ("prompt_version", "unknown", False),
        ("prompt_version", "9.9.9", False),
        ("prompt_version", "0", False),
        ("prompt_version", "v1.0.0", False),
        ("prompt_version", "1.0", False),
        ("prompt_version", 1, False),
        ("prompt_version", None, False),
        ("unknown_key", "1", False),
    ],
)
def test_validate_eval_version_uses_semver_and_allowlist(key, value, expected):
    assert validate_eval_version(key, value) is expected
