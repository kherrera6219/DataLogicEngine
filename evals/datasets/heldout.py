"""HD-6 held-out dataset directory validator and deterministic CI fixture loader.

The private external held-out dataset lives outside the repository at
``C:\\Users\\kevin\\.datalogicengine-evals\\heldout_v1\\`` and requires at least
200 human-labeled held-out cases for GA (500 for SOTA), SHA-256 provenance, and
coverage of both ``negation`` and ``numeric_trap`` categories.

The in-repo CI fixture profile (``ci_fixture_v1.json``) is explicitly marked
``mock_only: true`` and ``human_labeled_baseline: false`` and contains zero
fabricated human labels.
"""

from __future__ import annotations

from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from typing import Any, Literal

from .loader import DatasetError, _load_records
from .record import _timestamp


DEFAULT_HELDOUT_DIR = Path(r"C:\Users\kevin\.datalogicengine-evals\heldout_v1")
DEFAULT_CI_FIXTURE_PATH = Path(__file__).with_name("ci_fixture_v1.json")

HELDOUT_MANIFEST_SCHEMA = "dle.heldout-manifest.v1"
HELDOUT_MANIFEST_NAME = "manifest.json"
HELDOUT_CASES_NAME = "cases.jsonl"

CI_FIXTURE_SCHEMA = "dle.synthetic-calibration-fixture.v1"
CI_FIXTURE_KIND = "synthetic_ci_fixture"

GA_MIN_CASES = 200
SOTA_MIN_CASES = 500
REQUIRED_TRAP_CATEGORIES = frozenset({"negation", "numeric_trap"})
_TIER_MINIMUMS: dict[str, int] = {
    "ga": GA_MIN_CASES,
    "sota": SOTA_MIN_CASES,
}


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise DatasetError("duplicate JSON key in manifest")
    return obj


def _reject_constant(value: str) -> Any:
    raise DatasetError("invalid JSON numeric constant")


def _read_json_object(path: Path) -> dict[str, Any]:
    try:
        raw = path.read_bytes().decode("utf-8")
        data = json.loads(
            raw,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except DatasetError:
        raise
    except (OSError, ValueError, RecursionError):
        raise DatasetError(f"cannot read valid UTF-8 JSON from {path.name}") from None
    if not isinstance(data, dict):
        raise DatasetError(f"{path.name}: expected a JSON object")
    return data


def _require_nonempty_str(mapping: dict[str, Any], key: str, label: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise DatasetError(f"{label}: non-empty string required")
    return value


def _validate_trap_categories(
    manifest: dict[str, Any],
    case_splits: dict[str, str],
) -> dict[str, int]:
    trap_map = manifest.get("trap_categories")
    if not isinstance(trap_map, dict):
        raise DatasetError("manifest.trap_categories: mapping required")
    counts: Counter[str] = Counter()
    for case_id, tags in trap_map.items():
        if not isinstance(case_id, str) or case_id not in case_splits:
            raise DatasetError("manifest.trap_categories: unknown case identifier")
        if not isinstance(tags, list) or not all(
            isinstance(tag, str) and tag.strip() for tag in tags
        ):
            raise DatasetError(
                "manifest.trap_categories: list of non-empty tags required"
            )
        if len(tags) != len(set(tags)):
            raise DatasetError("manifest.trap_categories: duplicate tag for case")
        if case_splits[case_id] == "held_out":
            counts.update(tags)
    missing = sorted(REQUIRED_TRAP_CATEGORIES - set(counts))
    if missing:
        raise DatasetError(
            f"manifest.trap_categories: missing required categories {missing} in held_out"
        )
    declared = manifest.get("trap_counts")
    if not isinstance(declared, dict):
        raise DatasetError("manifest.trap_counts: mapping required")
    for category in sorted(REQUIRED_TRAP_CATEGORIES):
        count = declared.get(category)
        if type(count) is not int or count != counts[category] or count < 1:
            raise DatasetError(
                f"manifest.trap_counts.{category}: count mismatch or zero"
            )
    return {category: counts[category] for category in sorted(counts)}


def validate_heldout_directory(
    directory: Path = DEFAULT_HELDOUT_DIR,
    *,
    tier: Literal["ga", "sota"] = "ga",
) -> dict[str, Any]:
    """Validate a private external held-out dataset directory without leaking content.

    Checks manifest schema, honest human-labeled flags, SHA-256 binding to
    ``cases.jsonl``, provenance fields, record schema and cross-split leakage
    via the shared dataset loader, held-out trap-category coverage
    (``negation`` and ``numeric_trap``), and minimum held-out size
    (``>=200`` for GA, ``>=500`` for SOTA).
    """
    if tier not in _TIER_MINIMUMS:
        raise DatasetError(f"unsupported tier {tier!r}; expected 'ga' or 'sota'")
    min_cases = _TIER_MINIMUMS[tier]
    if not directory.is_dir():
        raise DatasetError("held-out directory does not exist")

    manifest_path = directory / HELDOUT_MANIFEST_NAME
    cases_path = directory / HELDOUT_CASES_NAME
    if not manifest_path.is_file():
        raise DatasetError(f"missing {HELDOUT_MANIFEST_NAME}")
    if not cases_path.is_file():
        raise DatasetError(f"missing {HELDOUT_CASES_NAME}")

    manifest = _read_json_object(manifest_path)
    if manifest.get("schema_version") != HELDOUT_MANIFEST_SCHEMA:
        raise DatasetError("manifest.schema_version: unsupported schema")
    if manifest.get("dataset_kind") != "human_labeled_heldout":
        raise DatasetError("manifest.dataset_kind: expected human_labeled_heldout")
    if manifest.get("mock_only") is not False:
        raise DatasetError("manifest.mock_only: must be false for held-out set")
    if manifest.get("human_labeled_baseline") is not True:
        raise DatasetError(
            "manifest.human_labeled_baseline: must be true for held-out set"
        )

    provenance = manifest.get("provenance")
    if not isinstance(provenance, dict):
        raise DatasetError("manifest.provenance: object required")
    _require_nonempty_str(provenance, "curator_id", "manifest.provenance.curator_id")
    created_at = _require_nonempty_str(
        provenance, "created_at", "manifest.provenance.created_at"
    )
    try:
        _timestamp(created_at, "manifest.provenance.created_at")
    except ValueError:
        raise DatasetError(
            "manifest.provenance.created_at: invalid timestamp"
        ) from None
    _require_nonempty_str(
        provenance, "source_register_ref", "manifest.provenance.source_register_ref"
    )
    _require_nonempty_str(
        provenance, "license_basis", "manifest.provenance.license_basis"
    )

    expected_sha256 = manifest.get("cases_sha256")
    if (
        not isinstance(expected_sha256, str)
        or len(expected_sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in expected_sha256)
    ):
        raise DatasetError("manifest.cases_sha256: lowercase hex SHA-256 required")
    cases_bytes = cases_path.read_bytes()
    actual_sha256 = sha256(cases_bytes).hexdigest()
    if actual_sha256 != expected_sha256:
        raise DatasetError("manifest.cases_sha256: digest mismatch against cases.jsonl")

    # Validate the exact snapshot bound to the manifest, even if the path changes.
    records = _load_records(BytesIO(cases_bytes))
    case_splits = {row["id"]: row["split"] for row in records}
    category_counts = Counter(
        row["category"] for row in records if row["split"] == "held_out"
    )
    held_out_count = sum(category_counts.values())
    if manifest.get("total_cases") != len(records):
        raise DatasetError("manifest.total_cases: mismatch against cases.jsonl")
    if manifest.get("held_out_cases") != held_out_count:
        raise DatasetError("manifest.held_out_cases: mismatch against cases.jsonl")
    if held_out_count < min_cases:
        raise DatasetError(
            f"insufficient held_out cases for tier={tier}: "
            f"got {held_out_count}, require >= {min_cases}"
        )

    trap_counts = _validate_trap_categories(manifest, case_splits)
    return {
        "schema_version": HELDOUT_MANIFEST_SCHEMA,
        "dataset_kind": "human_labeled_heldout",
        "mock_only": False,
        "human_labeled_baseline": True,
        "tier": tier,
        "min_cases_required": min_cases,
        "total_cases": len(records),
        "held_out_cases": held_out_count,
        "cases_sha256": actual_sha256,
        "category_counts": {k: category_counts[k] for k in sorted(category_counts)},
        "trap_counts": trap_counts,
        "status": "validated",
    }


def load_ci_fixture(path: Path = DEFAULT_CI_FIXTURE_PATH) -> dict[str, Any]:
    """Load the deterministic in-repo CI fixture profile (never human ground truth)."""
    payload = _read_json_object(path)
    if payload.get("schema_version") != CI_FIXTURE_SCHEMA:
        raise DatasetError("ci_fixture.schema_version: unsupported schema")
    if payload.get("dataset_kind") != CI_FIXTURE_KIND:
        raise DatasetError("ci_fixture.dataset_kind: must be synthetic_ci_fixture")
    if payload.get("mock_only") is not True:
        raise DatasetError("ci_fixture.mock_only: must be true")
    if payload.get("human_labeled_baseline") is not False:
        raise DatasetError("ci_fixture.human_labeled_baseline: must be false")
    provenance = payload.get("provenance")
    if not isinstance(provenance, dict) or provenance.get("human_labeled") is not False:
        raise DatasetError("ci_fixture.provenance: must declare human_labeled=false")
    entries = payload.get("entries")
    if not isinstance(entries, list) or not entries:
        raise DatasetError("ci_fixture.entries: non-empty list required")
    seen_ids: set[str] = set()
    trap_tags: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise DatasetError(f"ci_fixture.entries[{index}]: object required")
        entry_id = _require_nonempty_str(entry, "id", f"ci_fixture.entries[{index}].id")
        if entry_id in seen_ids:
            raise DatasetError(f"ci_fixture.entries[{index}].id: duplicate id")
        seen_ids.add(entry_id)
        score = entry.get("predicted_score")
        if type(score) not in (int, float) or not (0.0 <= float(score) <= 1.0):
            raise DatasetError(
                f"ci_fixture.entries[{index}].predicted_score: float in [0, 1] required"
            )
        if not isinstance(entry.get("is_correct"), bool):
            raise DatasetError(
                f"ci_fixture.entries[{index}].is_correct: boolean required"
            )
        tags = entry.get("trap_categories", [])
        if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
            raise DatasetError(
                f"ci_fixture.entries[{index}].trap_categories: string list required"
            )
        trap_tags.update(tags)
    missing_traps = sorted(REQUIRED_TRAP_CATEGORIES - trap_tags)
    if missing_traps:
        raise DatasetError(
            f"ci_fixture: missing required trap categories {missing_traps}"
        )
    return payload
