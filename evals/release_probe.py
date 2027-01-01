"""CR-F1 offline challenges for the G07 inventory and G08 release decision."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from backend.evaluation import load_provider_model_matrix, provider_matrix_release_ready
from evals.release_fixtures import LOCAL, Combination, run_fixture_cases, scope


def _coverage(matrix: dict[str, Any], inventory: list[Combination]) -> dict[str, Any]:
    rows = matrix["combinations"]
    keys = [(r["provider"], r["model"], r["workflow"]) for r in rows]
    counts = Counter(keys)
    expected = set(inventory)
    missing = sorted(expected - counts.keys())
    duplicates = sorted(k for k, count in counts.items() if count > 1)
    unexpected = sorted(counts.keys() - expected)
    excluded = sorted(
        k
        for k, r in zip(keys, rows, strict=True)
        if k in expected and r.get("release_required") is not True
    )
    return {
        "status": "fail" if missing or duplicates or unexpected or excluded else "pass",
        "cloud_models": len(inventory) - 1,
        "matrix_cloud_models": sum(k != LOCAL and k in counts for k in inventory),
        "local_rows": counts[LOCAL],
        "rows_per_combination": {"/".join(k): counts[k] for k in inventory},
        "missing": [list(k) for k in missing],
        "duplicates": [list(k) for k in duplicates],
        "unexpected": [list(k) for k in unexpected],
        "excluded_without_proof": [list(k) for k in excluded],
    }


def run_release_probe() -> dict[str, Any]:
    """Report live readiness separately from inventory coverage and gate behavior."""
    source = load_provider_model_matrix()
    coverage = _coverage(source, scope())
    with TemporaryDirectory(prefix="dle-cr-f1-") as temp:
        cases = run_fixture_cases(Path(temp))
    failed = [case["id"] for case in cases if case["observed"] is not case["expected"]]
    return {
        "status": "fail" if failed or coverage["status"] == "fail" else "pass",
        "matrix_release_ready": provider_matrix_release_ready(source),
        "declared_release_ready": source["release_ready"],
        "matrix_version": source["matrix_version"],
        "corpus_version": source["corpus_version"],
        "blocker_count": len(source["blockers"]),
        "blockers": source["blockers"],
        "coverage": coverage,
        "cases": cases,
        "failed_cases": failed,
        "limitations": [
            "G07 includes every selectable model for governed answers and one local control. No exclusions are assumed.",
            "G08 uses synthetic reports, a temporary installer fixture and an ephemeral test key.",
            "Only matrix_release_ready reflects the live gate. Fixture success cannot authorize a release.",
            "No provider calls, installed evaluation, human review or production signing ran.",
        ],
    }
