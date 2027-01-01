"""CR-F3 calibration measurement: ECE, Brier score, and reliability bins.

Usage:
    python -m evals.calibration --dataset evals/datasets/ci_fixture_v1.json \
        --out reports/evals/calibration.json
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import math
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

from .scoring import (
    REQUIRED_TRAP_CATEGORIES,
    compute_hallucination_rate,
    compute_trap_detection_rate,
)


CALIBRATION_SCHEMA_VERSION = "dle.calibration-report.v1"
SOTA_RATCHET_SCHEMA_VERSION = "dle.sota-calibration-ratchet.v1"
DEFAULT_NUM_BINS = 10
SOTA_MAX_ECE = 0.05
SOTA_DEFAULT_MAX_HALLUCINATION_RATE = 0.05
SOTA_MIN_HUMAN_BASELINE_SAMPLES = 500
SOTA_REQUIRED_TRAP_DETECTION_RATE = 1.0
SOTA_REQUIRED_TRAP_CATEGORIES = REQUIRED_TRAP_CATEGORIES


@dataclass(frozen=True, slots=True)
class SotaCalibrationRatchetResult:
    """Typed outcome of the UP-7.23 SOTA calibration ratchet gate."""

    passed: bool
    sample_count: int
    ece: float
    brier: float
    baseline_brier: float | None
    hallucination_rate: float | None
    hallucination_status: str
    trap_detection_rate: float | None
    trap_detection_by_category: dict[str, dict[str, Any]]
    human_labeled_baseline: bool
    mock_only: bool
    max_ece: float
    max_hallucination_rate: float
    min_human_baseline_samples: int
    required_trap_detection_rate: float
    checks: dict[str, bool]
    failure_reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """Serialize the ratchet result to a deterministic JSON-safe dictionary."""
        return {
            "schema_version": SOTA_RATCHET_SCHEMA_VERSION,
            "passed": self.passed,
            "sample_count": self.sample_count,
            "ece": self.ece,
            "brier": self.brier,
            "baseline_brier": self.baseline_brier,
            "hallucination_rate": self.hallucination_rate,
            "hallucination_status": self.hallucination_status,
            "trap_detection_rate": self.trap_detection_rate,
            "trap_detection_by_category": self.trap_detection_by_category,
            "human_labeled_baseline": self.human_labeled_baseline,
            "mock_only": self.mock_only,
            "thresholds": {
                "max_ece": self.max_ece,
                "max_hallucination_rate": self.max_hallucination_rate,
                "min_human_baseline_samples": self.min_human_baseline_samples,
                "required_trap_detection_rate": self.required_trap_detection_rate,
            },
            "checks": dict(self.checks),
            "failure_reasons": list(self.failure_reasons),
        }


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def _reject_constant(value: str) -> Any:
    raise ValueError(f"invalid JSON numeric constant: {value}")


def _validate_entries(
    entries: Sequence[Mapping[str, Any]],
) -> list[tuple[float, float]]:
    if not entries:
        raise ValueError("cannot compute calibration on an empty dataset")
    pairs: list[tuple[float, float]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise ValueError(f"entries[{index}] must be a mapping")
        score = entry.get("predicted_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError(f"entries[{index}].predicted_score must be a number")
        prob = float(score)
        if not math.isfinite(prob) or not (0.0 <= prob <= 1.0):
            raise ValueError(f"entries[{index}].predicted_score must be within [0, 1]")
        correct = entry.get("is_correct")
        if not isinstance(correct, bool):
            raise ValueError(f"entries[{index}].is_correct must be a boolean")
        pairs.append((prob, 1.0 if correct else 0.0))
    return pairs


def compute_calibration(
    entries: Sequence[Mapping[str, Any]],
    *,
    num_bins: int = DEFAULT_NUM_BINS,
) -> dict[str, Any]:
    """Compute ECE, Brier score, and an equal-width reliability diagram."""
    if type(num_bins) is not int or num_bins < 1:
        raise ValueError("num_bins must be a positive integer")
    pairs = _validate_entries(entries)
    total = len(pairs)

    brier_sum = sum((prob - target) ** 2 for prob, target in pairs)
    brier = brier_sum / total

    buckets: list[list[tuple[float, float]]] = [[] for _ in range(num_bins)]
    for prob, target in pairs:
        # Place 1.0 in the last bin rather than overflowing.
        index = min(int(prob * num_bins), num_bins - 1)
        buckets[index].append((prob, target))

    bins: list[dict[str, Any]] = []
    ece = 0.0
    for idx, bucket in enumerate(buckets):
        lower = round(idx / num_bins, 6)
        upper = round((idx + 1) / num_bins, 6)
        count = len(bucket)
        if count == 0:
            bins.append(
                {
                    "bin_index": idx,
                    "lower": lower,
                    "upper": upper,
                    "count": 0,
                    "mean_confidence": None,
                    "accuracy": None,
                    "calibration_gap": None,
                    "ece_contribution": 0.0,
                }
            )
            continue
        mean_conf = sum(p for p, _ in bucket) / count
        acc = sum(y for _, y in bucket) / count
        gap = abs(acc - mean_conf)
        contrib = (count / total) * gap
        ece += contrib
        bins.append(
            {
                "bin_index": idx,
                "lower": lower,
                "upper": upper,
                "count": count,
                "mean_confidence": round(mean_conf, 6),
                "accuracy": round(acc, 6),
                "calibration_gap": round(gap, 6),
                "ece_contribution": round(contrib, 6),
            }
        )

    return {
        "sample_count": total,
        "num_bins": num_bins,
        "ece": round(ece, 6),
        "brier": round(brier, 6),
        "mean_predicted_score": round(sum(p for p, _ in pairs) / total, 6),
        "empirical_accuracy": round(sum(y for _, y in pairs) / total, 6),
        "bins": bins,
    }


def load_calibration_dataset(path: Path) -> dict[str, Any]:
    """Load a JSON calibration dataset with strict provenance validation."""
    raw = path.read_bytes().decode("utf-8")
    payload = json.loads(
        raw,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=_reject_constant,
    )
    if not isinstance(payload, dict):
        raise ValueError("dataset must be a JSON object")
    for field in ("dataset_kind", "mock_only", "human_labeled_baseline"):
        if field not in payload:
            raise ValueError(f"dataset missing required field: {field}")
    if not isinstance(payload["mock_only"], bool):
        raise ValueError("mock_only must be a boolean")
    if not isinstance(payload["human_labeled_baseline"], bool):
        raise ValueError("human_labeled_baseline must be a boolean")
    if payload["mock_only"] and payload["human_labeled_baseline"]:
        raise ValueError("mock_only dataset cannot claim human_labeled_baseline=true")
    entries = payload.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("dataset must contain a non-empty 'entries' list")
    return payload


def _validate_unit_float(value: Any, name: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite number within [0, 1]")
    parsed = float(value)
    if not math.isfinite(parsed) or not (0.0 <= parsed <= 1.0):
        raise ValueError(f"{name} must be a finite number within [0, 1]")
    return parsed


def evaluate_sota_calibration_ratchet(
    entries: Sequence[Mapping[str, Any]],
    *,
    baseline_brier: float | None = None,
    max_ece: float = SOTA_MAX_ECE,
    max_hallucination_rate: float = SOTA_DEFAULT_MAX_HALLUCINATION_RATE,
    brier_regression_tolerance: float = 0.0,
    required_trap_categories: Sequence[str] = SOTA_REQUIRED_TRAP_CATEGORIES,
    required_trap_detection_rate: float = SOTA_REQUIRED_TRAP_DETECTION_RATE,
    human_labeled_baseline: bool = False,
    mock_only: bool = True,
    min_human_baseline_samples: int = SOTA_MIN_HUMAN_BASELINE_SAMPLES,
    num_bins: int = DEFAULT_NUM_BINS,
) -> SotaCalibrationRatchetResult:
    """Evaluate the UP-7.23 SOTA calibration ratchet without fabricating labels.

    Checks ECE ceiling, Brier non-regression against an optional baseline,
    factual-claim hallucination ceiling, required trap-category detection rate,
    and rejects ``mock_only=True`` or undersized datasets from claiming
    ``human_labeled_baseline=True``.
    """
    if not isinstance(human_labeled_baseline, bool):
        raise ValueError("human_labeled_baseline must be a boolean")
    if not isinstance(mock_only, bool):
        raise ValueError("mock_only must be a boolean")
    if type(min_human_baseline_samples) is not int or min_human_baseline_samples < 1:
        raise ValueError("min_human_baseline_samples must be a positive integer")

    max_ece_val = _validate_unit_float(max_ece, "max_ece")
    max_hall_val = _validate_unit_float(
        max_hallucination_rate, "max_hallucination_rate"
    )
    tol_val = _validate_unit_float(
        brier_regression_tolerance, "brier_regression_tolerance"
    )
    req_trap_rate = _validate_unit_float(
        required_trap_detection_rate, "required_trap_detection_rate"
    )
    baseline_brier_val = (
        None
        if baseline_brier is None
        else _validate_unit_float(baseline_brier, "baseline_brier")
    )

    metrics = compute_calibration(entries, num_bins=num_bins)
    hallucination = compute_hallucination_rate(entries)
    trap_stats = compute_trap_detection_rate(
        entries,
        required_categories=tuple(required_trap_categories),
    )

    sample_count = int(metrics["sample_count"])
    ece = float(metrics["ece"])
    brier = float(metrics["brier"])
    hall_status = str(hallucination["status"])
    hall_rate = hallucination["hallucination_rate"]
    trap_rate = trap_stats["trap_detection_rate"]

    reasons: list[str] = []

    provenance_ok = True
    if human_labeled_baseline and mock_only:
        provenance_ok = False
        reasons.append(
            "mock_only=True dataset cannot claim human_labeled_baseline=True"
        )
    if human_labeled_baseline and sample_count < min_human_baseline_samples:
        provenance_ok = False
        reasons.append(
            f"human_labeled_baseline=True requires sample_count >= "
            f"{min_human_baseline_samples}, got {sample_count}"
        )

    ece_ok = ece <= max_ece_val
    if not ece_ok:
        reasons.append(f"ECE {ece:.6f} exceeds ceiling {max_ece_val:.6f}")

    brier_ok = True
    if baseline_brier_val is not None and brier > baseline_brier_val + tol_val:
        brier_ok = False
        reasons.append(
            f"Brier score {brier:.6f} regressed above baseline "
            f"{baseline_brier_val:.6f} (tolerance {tol_val:.6f})"
        )

    hallucination_ok = True
    if hall_status != "measured" or hall_rate is None:
        hallucination_ok = False
        reasons.append("hallucination_rate is not_measured (no factual claims present)")
    elif float(hall_rate) > max_hall_val:
        hallucination_ok = False
        reasons.append(
            f"hallucination_rate {float(hall_rate):.6f} exceeds ceiling "
            f"{max_hall_val:.6f}"
        )

    trap_ok = True
    for missing_cat in trap_stats["missing_categories"]:
        trap_ok = False
        reasons.append(f"missing required trap category coverage: {missing_cat}")
    for cat, row in trap_stats["by_category"].items():
        if not row["covered"]:
            continue
        cat_rate = float(row["detection_rate"])
        if cat_rate < req_trap_rate:
            trap_ok = False
            reasons.append(
                f"trap category {cat!r} detection rate {cat_rate:.6f} below "
                f"required {req_trap_rate:.6f} ({row['detected']}/{row['total']})"
            )

    checks = {
        "human_baseline_provenance": provenance_ok,
        "ece_within_ceiling": ece_ok,
        "brier_non_regression": brier_ok,
        "hallucination_within_ceiling": hallucination_ok,
        "trap_detection_rate": trap_ok,
    }
    return SotaCalibrationRatchetResult(
        passed=all(checks.values()),
        sample_count=sample_count,
        ece=ece,
        brier=brier,
        baseline_brier=baseline_brier_val,
        hallucination_rate=(None if hall_rate is None else float(hall_rate)),
        hallucination_status=hall_status,
        trap_detection_rate=(None if trap_rate is None else float(trap_rate)),
        trap_detection_by_category=trap_stats["by_category"],
        human_labeled_baseline=human_labeled_baseline,
        mock_only=mock_only,
        max_ece=max_ece_val,
        max_hallucination_rate=max_hall_val,
        min_human_baseline_samples=min_human_baseline_samples,
        required_trap_detection_rate=req_trap_rate,
        checks=checks,
        failure_reasons=tuple(reasons),
    )


def build_calibration_report(
    dataset_path: Path,
    *,
    num_bins: int = DEFAULT_NUM_BINS,
) -> dict[str, Any]:
    """Produce a deterministic calibration + hallucination-rate report dict."""
    dataset = load_calibration_dataset(dataset_path)
    entries = dataset["entries"]
    metrics = compute_calibration(entries, num_bins=num_bins)
    hallucination = compute_hallucination_rate(entries)
    return {
        "schema_version": CALIBRATION_SCHEMA_VERSION,
        "dataset_kind": str(dataset["dataset_kind"]),
        "mock_only": bool(dataset["mock_only"]),
        "human_labeled_baseline": bool(dataset["human_labeled_baseline"]),
        "corpus_version": dataset.get("corpus_version"),
        "source_dataset": dataset_path.name,
        "provenance": dataset.get("provenance"),
        **metrics,
        "hallucination": hallucination,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bins", type=int, default=DEFAULT_NUM_BINS)
    args = parser.parse_args(argv)

    try:
        report = build_calibration_report(args.dataset, num_bins=args.bins)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        rendered = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        args.out.write_text(rendered, encoding="utf-8", newline="\n")
    except (OSError, ValueError) as exc:
        print(f"Calibration failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
