"""Independent tests for the CR-F1 offline release probe."""

import json
from collections import Counter
from pathlib import Path

from backend.evaluation import load_provider_model_matrix, provider_matrix_release_ready
from backend.llm_gateway.provider_manifest import PROVIDERS
from evals import release_fixtures, release_probe


def test_inventory_counts_all_selectable_models_and_local_control():
    cloud = {
        (provider.id, model, "governed-provider-answer")
        for provider in PROVIDERS
        for model in provider.model_ids
    }
    local = ("deterministic_local", "none", "governed-control-plane")
    rows = load_provider_model_matrix()["combinations"]
    counts = Counter((r["provider"], r["model"], r["workflow"]) for r in rows)
    result = release_probe.run_release_probe()
    coverage = result["coverage"]
    assert coverage["cloud_models"] == len(cloud)
    assert coverage["matrix_cloud_models"] == len(cloud.intersection(counts))
    assert coverage["local_rows"] == counts[local]
    assert coverage["rows_per_combination"] == {
        "/".join(key): counts[key] for key in cloud | {local}
    }
    assert coverage["missing"] == [
        list(k) for k in sorted((cloud | {local}) - counts.keys())
    ]
    assert result["status"] == coverage["status"]
    if coverage["missing"]:
        assert coverage["status"] == "fail"


def test_duplicate_or_unproved_exclusion_cannot_improve_coverage(tmp_path):
    scope = release_fixtures.scope()
    matrix, _, _ = release_fixtures.build_fixture(tmp_path)
    assert release_probe._coverage(matrix, scope)["status"] == "pass"
    rows = matrix["combinations"]
    rows.append({**rows[0], "release_required": False})
    result = release_probe._coverage(matrix, scope)
    assert result["duplicates"] == result["excluded_without_proof"] == [list(scope[0])]
    assert result["status"] == "fail"


def test_live_decision_and_synthetic_results_stay_separate(monkeypatch):
    source = load_provider_model_matrix()
    before = json.dumps(source)
    monkeypatch.setattr(release_probe, "load_provider_model_matrix", lambda: source)
    report = release_probe.run_release_probe()
    encoded = json.dumps(report, allow_nan=False)
    assert json.loads(encoded) == report == release_probe.run_release_probe()
    assert "owner_signature" not in encoded and "owner_key" not in report
    assert json.dumps(source) == before
    assert report["matrix_release_ready"] is provider_matrix_release_ready(source)
    assert report["declared_release_ready"] is source["release_ready"]
    assert report["blocker_count"] == len(source["blockers"])
    assert report["blockers"] == source["blockers"]


def test_production_gate_accepts_complete_controls_and_rejects_failed_evidence():
    report = release_probe.run_release_probe()
    assert report["failed_cases"] == []
    cases = {case["id"]: case for case in report["cases"]}
    assert len(cases) == len(report["cases"])
    assert {k for k, case in cases.items() if case["observed"]} == {
        "synthetic_complete",
        "same_rows_reversed",
    }
    assert {
        "missing_local_control",
        "missing_nondefault",
        "duplicate",
        "conflicting_duplicate_first",
        "conflicting_duplicate_last",
        "unknown_workflow",
        "stale_model",
        "excluded_without_proof",
        "unresolved_blockers",
        "unapproved",
        "pending_human",
        "pending_automation",
        "quarantined",
        "status_only",
        "untrusted_approval",
        "invalid_signature",
        "changed_after_signature",
        "unblinded_review",
        "absent_report",
        "reused_report",
        "unknown_report_evaluator_version",
        "unknown_matrix_version",
        "unknown_schema_version",
        "unknown_corpus_version",
        "stale_hash",
        "stale_manifest_sha256",
        "stale_installer_sha256",
        "stale_corpus_sha256",
        "missing_metric",
        "missed_threshold",
        "unsupported_ceiling",
        "baseline_regression",
    } <= {k for k, case in cases.items() if case["observed"] is False}


def test_blanket_acceptance_or_rejection_fails_controls(monkeypatch):
    roots: set[Path] = set()

    def fake_gate(matrix, *, root, artifact, owner_key):
        assert artifact.is_file() and artifact.is_relative_to(root)
        roots.add(root)
        return errors

    monkeypatch.setattr(release_fixtures, "validate_matrix", fake_gate)
    errors = ["rejected"]
    result = release_probe.run_release_probe()
    assert result["status"] == "fail"
    assert result["failed_cases"] == ["synthetic_complete", "same_rows_reversed"]
    errors = []
    result = release_probe.run_release_probe()
    assert result["status"] == "fail"
    assert "absent_report" in result["failed_cases"]
    assert "stale_hash" in result["failed_cases"]
    assert len(roots) == 2 and all(not root.exists() for root in roots)
