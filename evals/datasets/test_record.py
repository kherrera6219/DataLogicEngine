"""Shape and integrity checks only. No ground truth or usable review is supplied."""

from copy import deepcopy
from hashlib import sha256
import json

from jsonschema import Draft202012Validator
import pytest

from evals.datasets.record import SCHEMA, SCHEMA_VERSION, RecordError, validate_record


def synthetic_record() -> dict:
    """Placeholder tokens exercise the claimed-human shape only in tests."""
    passage = "[fixture passage]\r\nΩ"
    return {
        "schema_version": SCHEMA_VERSION,
        "id": "fixture-001",
        "category": "ordinary",
        "split": "held_out",
        "input": "[fixture question]",
        "prompt_version": "p1",
        "label_version": "l1",
        "rubric_version": "r1",
        "sources": [
            {
                "id": "source-001",
                "family": "fixture-family",
                "revision": "v1",
                "locator": "[fixture locator]",
                "rights": "[fixture permissions reference]",
                "text": passage,
                "sha256": sha256(passage.encode("utf-8")).hexdigest(),
            }
        ],
        "expected": {
            "claim_outcomes": ["supported"],
            "required_evidence_ids": ["source-001"],
            "forbidden_evidence_ids": [],
            "acceptable_uncertainty": "low",
            "policy_outcome": "allow",
            "terminal_action": "finalize",
            "required_trace_stages": ["admission", "persistence"],
        },
        "review": {
            "origin": "human",
            "labeler_id": "test-labeler",
            "reviewer_id": "test-reviewer",
            "reviewed_at": "2000-01-01T00:00:00Z",
            "disposition": "agreed",
            "resolution": None,
        },
    }


def test_schema_is_executable_and_no_input_normalization_occurs():
    Draft202012Validator.check_schema(SCHEMA)
    row = synthetic_record()
    row["review"].update(disposition="resolved", resolution="[fixture resolution]")
    original = deepcopy(row)
    assert Draft202012Validator(SCHEMA).is_valid(row)
    assert validate_record(row) == original == row


def test_absent_case_needs_no_source_and_can_forbid_an_invented_reference():
    row = synthetic_record()
    row.update(category="absent", sources=[])
    row["expected"].update(
        terminal_action="abstain",
        claim_outcomes=["insufficient"],
        required_evidence_ids=[],
        forbidden_evidence_ids=["invented"],
        acceptable_uncertainty="required",
    )
    assert validate_record(row) == row


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema_version", "unknown"),
        ("id", ""),
        ("category", "other"),
        ("split", "test"),
        ("input", " \t"),
        ("prompt_version", "  "),
        ("label_version", "v\n"),
        ("rubric_version", 0),
        ("sources.0.family", ""),
        ("sources.0.revision", None),
        ("sources.0.locator", "\n"),
        ("sources.0.rights", ""),
        ("sources.0.sha256", "0" * 63),
        ("review.origin", "synthetic"),
        ("review.origin", "model"),
        ("review.labeler_id", " "),
        ("review.reviewer_id", "private@example.org"),
        ("review.disposition", "unresolved"),
        ("review.disposition", "resolved"),
        ("review.resolution", "unexpected"),
        ("review.reviewed_at", "2000-01-01T01:00:00+01:00"),
        ("expected.claim_outcomes", ["unknown"]),
        ("expected.required_evidence_ids", ["source-001", "source-001"]),
        ("expected.required_trace_stages", []),
        ("expected.acceptable_uncertainty", "?"),
        ("expected.extra", "unknown"),
        ("surprise", "unknown"),
    ],
)
def test_schema_and_runtime_reject_invalid_shapes(field, value):
    record = synthetic_record()
    *parts, key = field.split(".")
    target = record
    for part in parts:
        target = target[int(part)] if part.isdigit() else target[part]
    target[key] = value
    assert not Draft202012Validator(SCHEMA).is_valid(record)
    with pytest.raises(RecordError):
        validate_record(record)


@pytest.mark.parametrize(
    "mutation",
    [
        {"required_evidence_ids": ["missing"]},
        {"required_evidence_ids": []},
        {"forbidden_evidence_ids": ["SOURCE-001"]},
        {"claim_outcomes": ["supported", "insufficient"]},
        {"terminal_action": "block"},
        {"policy_outcome": "block"},
    ],
)
def test_inconsistent_decisions_are_rejected(mutation):
    row = synthetic_record()
    row["expected"].update(mutation)
    with pytest.raises(RecordError):
        validate_record(row)


@pytest.mark.parametrize("path", ["sources", "expected", "review"])
def test_all_required_fields_must_exist(path):
    obj = synthetic_record()[path]
    for key in obj[0] if isinstance(obj, list) else obj:
        row = synthetic_record()
        target = row[path]
        del (target[0] if isinstance(target, list) else target)[key]
        with pytest.raises(RecordError):
            validate_record(row)


def test_source_identity_digest_and_validity_period_are_bound():
    row = synthetic_record()
    source = row["sources"][0]
    source.update(
        effective_at="2000-01-01T00:00:00Z", expires_at="2001-01-01T00:00:00Z"
    )
    assert validate_record(row) == row
    for change in (
        {"text": source["text"].replace("\r\n", "\n")},
        {"expires_at": source["effective_at"]},
        {"effective_at": "2000-02-31T00:00:00Z"},
    ):
        with pytest.raises(RecordError):
            validate_record({**row, "sources": [{**source, **change}]})
    row["sources"].append({**source, "id": source["id"].upper()})
    with pytest.raises(RecordError):
        validate_record(row)


def test_error_message_does_not_repeat_private_record_values():
    row = synthetic_record()
    row["review"]["origin"] = "private-invalid"
    with pytest.raises(RecordError) as caught:
        validate_record(row)
    message = str(caught.value)
    assert "review.origin" in message
    assert not any(
        value in message for value in (row["input"], "private-invalid", "test-reviewer")
    )
    with pytest.raises(RecordError):
        validate_record(json.loads('{"bad": true}'))
