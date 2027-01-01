from backend.evaluation import (
    detect_provider_model_drift,
    load_provider_model_matrix,
    provider_matrix_release_ready,
)
from backend.llm_gateway.model_defaults import GOOGLE_PRIMARY_MODEL, OPENAI_LATEST_MODEL


def test_provider_model_rows_are_separate_and_match_current_product_defaults():
    matrix = load_provider_model_matrix()
    defaults = {"openai": OPENAI_LATEST_MODEL, "google": GOOGLE_PRIMARY_MODEL}
    rows = matrix["combinations"]

    assert len(
        {(row["provider"], row["model"], row["workflow"]) for row in rows}
    ) == len(rows)
    assert detect_provider_model_drift(matrix, defaults) == []


def test_pending_installed_and_human_evidence_cannot_approve_release():
    matrix = load_provider_model_matrix()

    assert provider_matrix_release_ready(matrix) is False
    assert matrix["release_ready"] is False
    for row in matrix["combinations"]:
        if row["provider"] in {"openai", "google"}:
            assert row["quarantined"] is True
            assert row["owner_approval"] is False
        if row["quarantined"]:
            assert row["evidence"] is None


def test_status_labels_alone_cannot_approve_the_pending_matrix():
    from backend.llm_gateway.provider_manifest import DEFAULT_MODEL_BY_PROVIDER

    matrix = load_provider_model_matrix()
    assert not detect_provider_model_drift(matrix, DEFAULT_MODEL_BY_PROVIDER)
    rows = matrix["combinations"]
    for row in rows:
        if row["provider"] in DEFAULT_MODEL_BY_PROVIDER:
            assert row["release_required"] and row["quarantined"]
        row.update(
            automated_status="passed",
            human_review_status="passed",
            owner_approval=True,
            quarantined=False,
        )
    # Status labels cannot replace installed evidence or a signed review.
    assert not provider_matrix_release_ready(matrix)
    for provider in DEFAULT_MODEL_BY_PROVIDER:
        assert not provider_matrix_release_ready(
            {"combinations": [r for r in rows if r["provider"] != provider]}
        )


def test_release_helper_requires_each_manifest_model_and_local_control(
    tmp_path, monkeypatch
):
    from copy import deepcopy

    import backend.evaluation.contracts as contracts
    from evals.release_fixtures import build_fixture, sign

    matrix, artifact, key = build_fixture(tmp_path)
    monkeypatch.setattr(contracts, "ROOT", tmp_path)
    monkeypatch.setenv(
        "DLE_EVALUATION_OWNER_PUBLIC_KEY", key.public_key().public_bytes_raw().hex()
    )
    assert provider_matrix_release_ready(matrix)
    for index in range(len(matrix["combinations"])):
        missing = deepcopy(matrix)
        missing["combinations"].pop(index)
        missing["owner_signature"] = sign(missing, key)
        assert not provider_matrix_release_ready(missing)
    artifact.write_bytes(b"different build")
    assert not provider_matrix_release_ready(matrix)


def test_production_gate_reports_blocked_and_passing_evidence(tmp_path, monkeypatch):
    import json
    import backend.evaluation.contracts as contracts
    from evals.release_fixtures import build_fixture
    from scripts import verify_provider_evidence as gate

    matrix, artifact, key = build_fixture(tmp_path)
    path = tmp_path / "docs/evaluation/provider_model_matrix_v1.json"
    path.write_text(json.dumps(matrix), encoding="utf-8")
    monkeypatch.setattr(contracts, "ROOT", tmp_path)
    monkeypatch.setattr(contracts, "PROVIDER_MATRIX_PATH", path)
    monkeypatch.setattr(gate, "ROOT", tmp_path)
    monkeypatch.delenv("DLE_EVALUATION_OWNER_PUBLIC_KEY", raising=False)
    report = tmp_path / "reports/provider_evidence_release.json"
    assert gate.main() == 1
    assert json.loads(report.read_bytes())["provider_evidence_passed"] is False
    monkeypatch.setenv(
        "DLE_EVALUATION_OWNER_PUBLIC_KEY", key.public_key().public_bytes_raw().hex()
    )
    assert gate.main() == 0
    assert json.loads(report.read_bytes()) == {
        "provider_evidence_passed": True,
        "findings": [],
    }
    path.write_text('{"release_ready":false,"release_ready":true}', encoding="utf-8")
    assert gate.main() == 1
    assert json.loads(report.read_bytes())["provider_evidence_passed"] is False


def test_production_gate_runs_after_build_before_upload():
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[2]
        / ".github/workflows/release-installer-signing.yml"
    ).read_text(encoding="utf-8")
    start = workflow.index("    - name: Verify provider evidence")
    finish = workflow.index("    - name:", start + 1)
    step = workflow[start:finish]
    assert "if: steps.release-mode.outputs.value == 'production'" in step
    assert "run: python -m scripts.verify_provider_evidence" in step
    assert "continue-on-error" not in step
    assert (
        workflow.index("Build unsigned installer")
        < start
        < workflow.index("Upload unsigned installer artifacts")
    )
