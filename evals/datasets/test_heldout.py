"""Tests for HD-6 held-out directory validator and CI fixture profile."""

from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path

import pytest

from evals.datasets.heldout import (
    DEFAULT_CI_FIXTURE_PATH,
    GA_MIN_CASES,
    HELDOUT_CASES_NAME,
    HELDOUT_MANIFEST_NAME,
    HELDOUT_MANIFEST_SCHEMA,
    SOTA_MIN_CASES,
    load_ci_fixture,
    validate_heldout_directory,
)
from evals.datasets.loader import DatasetError
from evals.datasets.test_record import synthetic_record


def _build_heldout_dir(
    root: Path,
    *,
    count: int = GA_MIN_CASES,
    trap_categories: dict[str, list[str]] | None = None,
    manifest_overrides: dict | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    rows = []
    for idx in range(count):
        rec = synthetic_record()
        rec["id"] = f"ho-{idx:04d}"
        rec["input"] = f"Question number {idx}?"
        passage = f"Passage content number {idx}."
        rec["sources"][0].update(
            id=f"src-{idx:04d}",
            family=f"fam-{idx:04d}",
            text=passage,
            sha256=sha256(passage.encode("utf-8")).hexdigest(),
        )
        rec["expected"]["required_evidence_ids"] = [f"src-{idx:04d}"]
        rows.append(rec)

    cases_path = root / HELDOUT_CASES_NAME
    cases_bytes = "".join(
        json.dumps(row, separators=(",", ":")) + "\n" for row in rows
    ).encode("utf-8")
    cases_path.write_bytes(cases_bytes)

    traps = (
        trap_categories
        if trap_categories is not None
        else {
            "ho-0000": ["negation"],
            "ho-0001": ["numeric_trap"],
        }
    )
    trap_counts: dict[str, int] = {}
    for tags in traps.values():
        for tag in tags:
            trap_counts[tag] = trap_counts.get(tag, 0) + 1

    manifest = {
        "schema_version": HELDOUT_MANIFEST_SCHEMA,
        "dataset_kind": "human_labeled_heldout",
        "mock_only": False,
        "human_labeled_baseline": True,
        "cases_sha256": sha256(cases_bytes).hexdigest(),
        "total_cases": count,
        "held_out_cases": count,
        "provenance": {
            "curator_id": "curator-01",
            "created_at": "2026-12-31T00:00:00Z",
            "source_register_ref": "private-register-v1",
            "license_basis": "owner-authored-private-heldout",
        },
        "trap_categories": traps,
        "trap_counts": trap_counts,
    }
    if manifest_overrides:
        manifest.update(manifest_overrides)
    (root / HELDOUT_MANIFEST_NAME).write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return root


def test_ci_fixture_is_explicitly_mock_only_and_covers_traps():
    fixture = load_ci_fixture(DEFAULT_CI_FIXTURE_PATH)
    assert fixture["dataset_kind"] == "synthetic_ci_fixture"
    assert fixture["mock_only"] is True
    assert fixture["human_labeled_baseline"] is False
    assert fixture["provenance"]["human_labeled"] is False
    tags = {tag for entry in fixture["entries"] for tag in entry["trap_categories"]}
    assert {"negation", "numeric_trap"} <= tags


def test_heldout_validator_accepts_ga_and_sota_minimums(tmp_path):
    ga_dir = _build_heldout_dir(tmp_path / "ga", count=GA_MIN_CASES)
    summary = validate_heldout_directory(ga_dir, tier="ga")
    assert summary["status"] == "validated"
    assert summary["held_out_cases"] == GA_MIN_CASES
    assert summary["mock_only"] is False
    assert summary["human_labeled_baseline"] is True
    assert summary["trap_counts"]["negation"] == 1
    assert summary["trap_counts"]["numeric_trap"] == 1
    # Content-free diagnostic summary.
    assert "Question number 0?" not in json.dumps(summary)
    assert "curator-01" not in json.dumps(summary)

    with pytest.raises(DatasetError, match="sota"):
        validate_heldout_directory(ga_dir, tier="sota")

    sota_dir = _build_heldout_dir(tmp_path / "sota", count=SOTA_MIN_CASES)
    assert validate_heldout_directory(sota_dir, tier="sota")["status"] == "validated"


def test_heldout_validator_rejects_bad_digest_missing_traps_and_mock_flags(tmp_path):
    bad_sha = _build_heldout_dir(
        tmp_path / "sha",
        count=GA_MIN_CASES,
        manifest_overrides={"cases_sha256": "0" * 64},
    )
    with pytest.raises(DatasetError, match="digest mismatch"):
        validate_heldout_directory(bad_sha, tier="ga")

    no_numeric = _build_heldout_dir(
        tmp_path / "traps",
        count=GA_MIN_CASES,
        trap_categories={"ho-0000": ["negation"]},
    )
    with pytest.raises(DatasetError, match="numeric_trap"):
        validate_heldout_directory(no_numeric, tier="ga")

    mocked = _build_heldout_dir(
        tmp_path / "mocked",
        count=GA_MIN_CASES,
        manifest_overrides={"mock_only": True},
    )
    with pytest.raises(DatasetError, match="mock_only"):
        validate_heldout_directory(mocked, tier="ga")

    small = _build_heldout_dir(tmp_path / "small", count=5)
    with pytest.raises(DatasetError, match="insufficient held_out cases"):
        validate_heldout_directory(small, tier="ga")
