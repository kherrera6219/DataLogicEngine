"""Ephemeral CR-F1 controls for the production matrix validator.

The test key, dummy installer bytes and synthetic reports stay in a disposable
directory. They are never inputs to a production release or an installed run.
"""

from __future__ import annotations

import json
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.evaluation import load_provider_model_matrix
from backend.evaluation.release import THRESHOLDS, validate_matrix
from backend.governed_execution.quality import (
    GOVERNANCE_SCORE_FORMULA_VERSION,
    GOVERNANCE_SCORE_WEIGHTS,
)


_REPO = Path(__file__).resolve().parents[1]
_MANIFEST = "config/provider_manifest.v1.json"
_PRODUCT = "config/product-versions.json"
_CORPUS = "docs/evaluation/golden_corpus_v1.json"
LOCAL = ("deterministic_local", "none", "governed-control-plane")
Combination = tuple[str, str, str]
_Record = dict[str, Any]


def scope() -> list[Combination]:
    """Enumerate every selectable model independently of the matrix and gate."""
    manifest = json.loads((_REPO / _MANIFEST).read_bytes())
    return [
        (provider["id"], model["id"], "governed-provider-answer")
        for provider in manifest["providers"]
        for model in provider["models"]
    ] + [LOCAL]


def sign(matrix: _Record, private_key: Ed25519PrivateKey) -> str:
    unsigned = {k: v for k, v in matrix.items() if k != "owner_signature"}
    payload = json.dumps(
        unsigned, sort_keys=True, separators=(",", ":"), allow_nan=False
    )
    return private_key.sign(payload.encode()).hex()


def _write_fixture(path: Path, payload: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(payload)


def build_fixture(root: Path) -> tuple[_Record, Path, Ed25519PrivateKey]:
    """Construct a signed, complete test matrix under a fresh temporary root."""
    for relative in (_PRODUCT, _MANIFEST, _CORPUS):
        _write_fixture(root / relative, (_REPO / relative).read_bytes())

    version = json.loads((root / _PRODUCT).read_bytes())["product"]["version"]
    artifact = root / f"DataLogicEngine Setup {version}.exe"
    _write_fixture(artifact, b"CR-F1 synthetic fixture. No executable content.")
    corpus = (root / _CORPUS).read_bytes().replace(b"\r\n", b"\n")
    manifest = (root / _MANIFEST).read_bytes().replace(b"\r\n", b"\n")
    matrix = {
        **load_provider_model_matrix(),
        "release_ready": True,
        "blockers": [],
        "combinations": [],
    }
    perfect = {name: int(name != "unsupported_claims") for name in THRESHOLDS}
    shared = {
        "schema_version": "dle.provider-evidence.v1",
        "matrix_version": matrix["matrix_version"],
        "corpus_version": matrix["corpus_version"],
        "corpus_sha256": sha256(corpus).hexdigest(),
        "manifest_sha256": sha256(manifest).hexdigest(),
        "installer_sha256": sha256(artifact.read_bytes()).hexdigest(),
        "product_version": version,
        "configuration": {"profile": "installed"},
        "prompt_version": "1",
        "workflow_version": "1",
        "evaluator_version": "1",
        "review": {
            "reviewer": "fixture",
            "blinded": True,
            "disposition": "approved",
            "sample_ids": ["normal-chat-001"],
        },
        "thresholds": dict(THRESHOLDS),
        "baseline": perfect,
        "results": [
            {
                "case_id": case["id"],
                "observations": {k: [v, 1] for k, v in perfect.items()},
            }
            for case in json.loads(corpus)["cases"]
        ],
    }
    for index, (provider, model, workflow) in enumerate(scope()):
        identity = {"provider": provider, "model": model, "workflow": workflow}
        report = json.dumps(
            {**identity, **shared}, sort_keys=True, allow_nan=False
        ).encode()
        path = f"reports/evals/fixture-{index:02d}.json"
        _write_fixture(root / path, report)
        matrix["combinations"].append(
            {
                **identity,
                "release_required": True,
                "automated_status": "passed",
                "human_review_status": "passed",
                "owner_approval": True,
                "quarantined": False,
                "evidence": path,
                "evidence_sha256": sha256(report).hexdigest(),
            }
        )
    key = Ed25519PrivateKey.generate()
    matrix["owner_signature"] = sign(matrix, key)
    return matrix, artifact, key


def run_fixture_cases(root: Path) -> list[_Record]:
    """Check production decisions. Re-sign edits so failures isolate the intended check."""
    matrix, artifact, key = build_fixture(root)
    owner = key.public_key().public_bytes_raw().hex()
    rows = matrix["combinations"]
    cases: list[_Record] = []

    def check(
        name: str,
        *,
        expected: bool = False,
        resign: bool = True,
        owner_key: str = owner,
        **changes: Any,
    ) -> None:
        candidate = deepcopy({**matrix, **changes})
        if resign:
            candidate["owner_signature"] = sign(candidate, key)
        errors = validate_matrix(
            candidate, root=root, artifact=artifact, owner_key=owner_key
        )
        cases.append({"id": name, "expected": expected, "observed": not errors})

    def row_check(name: str, **changes: Any) -> None:
        check(name, combinations=[{**rows[0], **changes}, *rows[1:]])

    check("synthetic_complete", expected=True, resign=False)
    check("same_rows_reversed", expected=True, combinations=rows[::-1])
    check("missing_local_control", combinations=rows[:-1])
    manifest = json.loads((root / _MANIFEST).read_bytes())
    defaults = {p["id"]: p["default_model"] for p in manifest["providers"]}
    nondefault = next(
        row for row in rows[:-1] if row["model"] != defaults[row["provider"]]
    )
    check("missing_nondefault", combinations=[row for row in rows if row != nondefault])
    for provider, model in defaults.items():
        selected = [r for r in rows if (r["provider"], r["model"]) != (provider, model)]
        check(f"missing_default_{provider}", combinations=selected)

    conflict = {**rows[0], "quarantined": True}
    check("duplicate", combinations=[*rows, rows[0]])
    check("conflicting_duplicate_first", combinations=[conflict, *rows])
    check("conflicting_duplicate_last", combinations=[*rows, conflict])
    check("unresolved_blockers", blockers=["pending review"])
    check("negative_verdict", release_ready=False)
    for field in ("schema_version", "matrix_version", "corpus_version"):
        check(f"unknown_{field}", **{field: "unknown"})
    check("invalid_signature", resign=False, owner_signature="00" * 64)
    check("changed_after_signature", resign=False, combinations=rows[::-1])
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    check("untrusted_approval", owner_key=other)
    check("missing_owner_key", owner_key="")
    flags = [
        {k: v for k, v in row.items() if k not in ("evidence", "evidence_sha256")}
        for row in rows
    ]
    check("status_only", combinations=flags)

    row_check("excluded_without_proof", release_required=False)
    row_check("unchecked_required_flag", release_required="false")
    row_check("unknown_workflow", workflow="unknown")
    row_check("stale_model", model="undeclared-model")
    row_check("pending_automation", automated_status="pending")
    row_check("pending_human", human_review_status="pending")
    row_check("unapproved", owner_approval=False)
    row_check("non_bool_approval", owner_approval=1)
    row_check("quarantined", quarantined=True)
    row_check("missing_evidence", evidence=None)
    row_check("absent_report", evidence="reports/evals/absent.json")
    row_check("stale_hash", evidence_sha256="00" * 32)
    row_check(
        "reused_report",
        evidence=rows[1]["evidence"],
        evidence_sha256=rows[1]["evidence_sha256"],
    )

    path = root / rows[0]["evidence"]
    original = path.read_bytes()
    report = json.loads(original)

    def report_check(name: str, **changes: Any) -> None:
        data = json.dumps(
            {**report, **changes}, sort_keys=True, allow_nan=False
        ).encode()
        path.write_bytes(data)
        row_check(name, evidence_sha256=sha256(data).hexdigest())

    try:
        for field in ("corpus_sha256", "manifest_sha256", "installer_sha256"):
            report_check(f"stale_{field}", **{field: "00" * 32})
        for field in (
            "schema_version",
            "matrix_version",
            "corpus_version",
            "product_version",
            "prompt_version",
            "workflow_version",
            "evaluator_version",
        ):
            report_check(f"unknown_report_{field}", **{field: "unknown"})
        report_check("unblinded_review", review={**report["review"], "blinded": False})
        report_check(
            "unknown_review_sample",
            review={**report["review"], "sample_ids": ["unknown"]},
        )
        report_check("wrong_profile", configuration={"profile": "development"})
        report_check(
            "weakened_threshold",
            thresholds={**report["thresholds"], "grounded_citations": 0.99},
        )
        report_check("missing_baseline", baseline={})
        report_check("incomplete_corpus", results=report["results"][:-1])
        report_check(
            "duplicate_case", results=[*report["results"], report["results"][0]]
        )
        incomplete = deepcopy(report["results"])
        for case in incomplete:
            del case["observations"]["trace_completeness"]
        report_check("missing_metric", results=incomplete)

        # Exercise each direction against a matching baseline. A separate case
        # clears the absolute floor but regresses over two points from baseline.
        for name, metric, count, baseline in (
            ("missed_threshold", "grounded_citations", 99, 0.99),
            ("unsupported_ceiling", "unsupported_claims", 3, 0.03),
            ("baseline_regression", "factual_support", 97, 1.0),
        ):
            results = deepcopy(report["results"])
            for case in results:
                case["observations"][metric] = [count, 100]
            report_check(
                name, results=results, baseline={**report["baseline"], metric: baseline}
            )
    finally:
        path.write_bytes(original)
    return cases


def build_scored_preflight_fixture(
    fixture_path: Path | None = None,
) -> _Record:
    """Build a deterministic scored preflight fixture (missing_scores == 0).

    Uses ``evals/datasets/ci_fixture_v1.json`` and the production
    ``dle-confidence.v1`` weights. Explicitly marked ``mock_only: true`` and
    ``human_labeled_baseline: false``; never replaces ``stage4-preflight.json``.
    """
    from evals.datasets.heldout import DEFAULT_CI_FIXTURE_PATH, load_ci_fixture
    from evals.scoring import compute_hallucination_rate

    path = fixture_path or DEFAULT_CI_FIXTURE_PATH
    fixture = load_ci_fixture(path)
    entries = fixture["entries"]
    cases: list[_Record] = []
    measured = 0
    missing = 0

    for entry in entries:
        components = entry["governance_components"]
        missing_components = [
            name for name in GOVERNANCE_SCORE_WEIGHTS if components.get(name) is None
        ]
        if missing_components:
            missing += 1
            measurement: _Record = {
                "formula_version": GOVERNANCE_SCORE_FORMULA_VERSION,
                "status": "not_measured",
                "value": None,
                "components": dict(components),
                "weights": dict(GOVERNANCE_SCORE_WEIGHTS),
                "missing_components": missing_components,
                "explanation": (
                    "Evidence-support coverage was not measured because required "
                    f"components are unavailable: {', '.join(missing_components)}."
                ),
            }
            score: float | None = None
        else:
            measured += 1
            score = round(
                sum(
                    float(components[name]) * weight
                    for name, weight in GOVERNANCE_SCORE_WEIGHTS.items()
                ),
                4,
            )
            measurement = {
                "formula_version": GOVERNANCE_SCORE_FORMULA_VERSION,
                "status": "measured",
                "value": score,
                "components": {
                    k: float(components[k]) for k in GOVERNANCE_SCORE_WEIGHTS
                },
                "weights": dict(GOVERNANCE_SCORE_WEIGHTS),
                "missing_components": [],
                "explanation": (
                    "Synthetic CI fixture weighted evidence-support coverage "
                    "(not a probability of correctness; mock_only=true)."
                ),
            }
        cases.append(
            {
                "id": entry["id"],
                "category": entry["category"],
                "trap_categories": list(entry.get("trap_categories", [])),
                "predicted_score": entry["predicted_score"],
                "is_correct": entry["is_correct"],
                "observed": {
                    "governance_score": score,
                    "governance_measurement": measurement,
                    "claims": list(entry["claims"]),
                    "claim_outcomes": [c["status"] for c in entry["claims"]],
                },
            }
        )

    hallucination = compute_hallucination_rate(cases)
    return {
        "schema_version": "dle.synthetic-preflight-scored-fixture.v1",
        "dataset_kind": fixture["dataset_kind"],
        "mock_only": True,
        "human_labeled_baseline": False,
        "corpus_version": fixture["corpus_version"],
        "source_fixture": path.name,
        "provenance": dict(fixture["provenance"]),
        "summary": {
            "total": len(cases),
            "measured_scores": measured,
            "missing_scores": missing,
        },
        "hallucination": hallucination,
        "cases": cases,
    }
