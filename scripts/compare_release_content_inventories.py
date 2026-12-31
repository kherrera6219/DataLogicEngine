#!/usr/bin/env python3
"""Compare normalized release payload inventories from two isolated builds."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


_LABELS = {"installer", "backend", "portable"}
_SUMMARY_FIELDS = {"label", "normalized_sha256", "file_count"}


def _index(
    manifest: dict[str, Any], *, compact: bool
) -> tuple[dict[str, dict[str, Any]], bool]:
    """Keep labels for diagnostics even when a manifest cannot be compared."""
    rows: dict[str, dict[str, Any]] = {}
    if not isinstance(manifest, dict) or not isinstance(
        manifest.get("inventories"), list
    ):
        return rows, False
    valid = True
    for row in manifest["inventories"]:
        label = row.get("label") if isinstance(row, dict) else None
        if not isinstance(label, str) or label not in _LABELS or label in rows:
            valid = False
            continue
        rows[label] = row
    if not compact:
        valid = (
            valid
            and manifest.get("schema_version") == "dle.release-content-inventory.v1"
            and manifest.get("status") == "pass"
            and manifest.get("missing") == []
            and rows.keys() == _LABELS
        )
    return rows, valid


def _is_digest(value: Any) -> bool:
    return (
        isinstance(value, str) and re.fullmatch(r"[a-fA-F0-9]{64}", value) is not None
    )


def _valid_row(row: dict[str, Any], *, compact: bool) -> bool:
    count = row.get("file_count")
    if (
        type(count) is not int
        or count <= 0
        or not _is_digest(row.get("normalized_sha256"))
    ):
        return False
    if compact:
        return row.keys() == _SUMMARY_FIELDS
    files = row.get("files")
    if (
        row.get("present") is not True
        or not isinstance(files, list)
        or len(files) != count
    ):
        return False

    # Verify the generator's summary against the embedded records, never against
    # the build machine's original paths.
    normalized = hashlib.sha256()
    paths: set[str] = set()
    total = 0
    for item in files:
        if not isinstance(item, dict):
            return False
        path, size, digest = (
            item.get("path"),
            item.get("size_bytes"),
            item.get("sha256"),
        )
        if (
            not isinstance(path, str)
            or not path.strip()
            or path in paths
            or type(size) is not int
            or size < 0
            or not _is_digest(digest)
        ):
            return False
        paths.add(path)
        total += size
        normalized.update(f"{path}\0{size}\0{digest}\n".encode())
    return (
        type(row.get("size_bytes")) is int
        and row["size_bytes"] == total > 0
        and row["normalized_sha256"] == normalized.hexdigest()
    )


def compare_inventories(
    first: dict[str, Any], second: dict[str, Any]
) -> dict[str, Any]:
    # Only two legacy summary inputs can use the compact comparison.
    compact = all(
        isinstance(manifest, dict) and manifest.keys() == {"inventories"}
        for manifest in (first, second)
    )
    first_rows, first_valid = _index(first, compact=compact)
    second_rows, second_valid = _index(second, compact=compact)
    labels = sorted(set(first_rows) | set(second_rows))
    comparisons = []
    for label in labels:
        left = first_rows.get(label, {})
        right = second_rows.get(label, {})
        comparisons.append(
            {
                "label": label,
                "first_normalized_sha256": left.get("normalized_sha256"),
                "second_normalized_sha256": right.get("normalized_sha256"),
                "first_file_count": left.get("file_count"),
                "second_file_count": right.get("file_count"),
                "matched": first_valid
                and second_valid
                and _valid_row(left, compact=compact)
                and _valid_row(right, compact=compact)
                and left.get("normalized_sha256") == right.get("normalized_sha256")
                and left.get("file_count") == right.get("file_count"),
            }
        )
    return {
        "schema_version": "dle.release-reproducibility-comparison.v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "status": "pass"
        if comparisons and all(row["matched"] for row in comparisons)
        else "fail",
        "comparisons": comparisons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    first = json.loads(args.first.read_text(encoding="utf-8"))
    second = json.loads(args.second.read_text(encoding="utf-8"))
    result = compare_inventories(first, second)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for row in result["comparisons"]:
        print(f"[{'PASS' if row['matched'] else 'FAIL'}] {row['label']}")
    print(f"Report: {args.output}")
    return 0 if result["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
