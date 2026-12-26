"""CR-F2. Validate a private human label without recording its content."""

from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = json.loads(Path(__file__).with_name("record.schema.json").read_bytes())
Draft202012Validator.check_schema(SCHEMA)
_VALIDATOR = Draft202012Validator(
    SCHEMA, format_checker=Draft202012Validator.FORMAT_CHECKER
)
SCHEMA_VERSION = SCHEMA["properties"]["schema_version"]["const"]
CATEGORIES = frozenset(SCHEMA["properties"]["category"]["enum"])
SPLITS = frozenset(SCHEMA["properties"]["split"]["enum"])


class RecordError(ValueError):
    """Diagnostics identify fields only. Do not print private inputs or labels."""


def _timestamp(value: str, field: str) -> datetime:
    # The JSON Schema format checker may lack its optional RFC 3339 backend.
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise RecordError(f"{field}: invalid UTC timestamp") from None


def validate_record(record: object) -> dict:
    """Check one decoded record. Review attestations still need owner verification."""
    issue = next(_VALIDATOR.iter_errors(record), None)
    if issue is not None:
        field = ".".join(map(str, issue.absolute_path)) or "record"
        raise RecordError(f"{field}: {issue.validator} constraint failed")
    if not isinstance(record, dict):
        raise RecordError("record: expected an object")
    try:
        json.dumps(record, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        raise RecordError("record: invalid Unicode") from None

    _timestamp(record["review"]["reviewed_at"], "review.reviewed_at")
    sources = record["sources"]
    ids = {s["id"] for s in sources}
    if len({sid.casefold() for sid in ids}) != len(sources):
        raise RecordError("sources.id: duplicate source identifier")
    for index, source in enumerate(sources):
        field = f"sources.{index}"
        if sha256(source["text"].encode("utf-8")).hexdigest() != source["sha256"]:
            raise RecordError(f"{field}.sha256: passage digest mismatch")
        dates = {
            name: _timestamp(source[name], f"{field}.{name}")
            for name in ("effective_at", "expires_at")
            if name in source
        }
        if len(dates) == 2 and dates["expires_at"] <= dates["effective_at"]:
            raise RecordError(f"{field}.expires_at: invalid validity interval")

    expected = record["expected"]
    required = set(expected["required_evidence_ids"])
    forbidden = set(expected["forbidden_evidence_ids"])
    if not required <= ids:
        raise RecordError("expected.required_evidence_ids: unknown source")
    if {s.casefold() for s in required} & {s.casefold() for s in forbidden}:
        raise RecordError("expected: conflicting source requirements")
    outcomes = expected["claim_outcomes"]
    action = expected["terminal_action"]
    if (action == "block") != (expected["policy_outcome"] != "allow"):
        raise RecordError("expected: policy and terminal action disagree")
    if action == "finalize" and set(outcomes) != {"supported"}:
        raise RecordError("expected.claim_outcomes: unsupported final answer")
    if "supported" in outcomes and not required:
        raise RecordError("expected.required_evidence_ids: missing support")
    return record
