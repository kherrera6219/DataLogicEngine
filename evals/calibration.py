"""CR-F3 calibration measurement: ECE, Brier score, and reliability bins.

Usage:
    python -m evals.calibration --dataset evals/datasets/ci_fixture_v1.json \
        --out reports/evals/calibration.json
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

from .scoring import compute_hallucination_rate


CALIBRATION_SCHEMA_VERSION = "dle.calibration-report.v1"
DEFAULT_NUM_BINS = 10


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
        if type(score) not in (int, float):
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
