"""MCP contracts must reject a malformed item before a tool consumes it."""

import pytest

from core.mcp.contract_validation import (
    ContractValidationError,
    validate_tool_arguments,
    validate_tool_result,
)


_BATCH = {
    "type": "object",
    "required": ["records"],
    "properties": {
        "records": {
            "type": "array",
            "minItems": 1,
            "maxItems": 2,
            "items": {
                "type": "object",
                "required": ["id", "score"],
                "properties": {
                    "id": {"type": "string", "minLength": 2, "maxLength": 4},
                    "score": {
                        "allOf": [{"type": "number"}, {"minimum": 0}, {"maximum": 1}]
                    },
                    "state": {"enum": ["draft", "published"]},
                    "reviewed": {"type": ["boolean", "null"]},
                },
                "additionalProperties": False,
            },
        }
    },
    "additionalProperties": {"type": "integer", "minimum": 0},
}


def test_connector_accepts_inclusive_limits_null_and_typed_extensions():
    payload = {
        "records": [
            {"id": "ab", "score": 0, "reviewed": None},
            {"id": "abcd", "score": 1.0, "state": "published", "reviewed": True},
        ],
        "page": 0,
    }
    validate_tool_arguments("normalize", _BATCH, payload)
    validate_tool_result("normalize", _BATCH, payload)
    assert payload["records"][0]["reviewed"] is None
    assert payload["records"][1]["score"] == 1


@pytest.mark.parametrize(
    ("payload", "field", "reason"),
    [
        ({}, ".records", "required"),
        ({"records": []}, ".records", "at least 1"),
        ({"records": [{}, {}, {}]}, ".records", "at most 2"),
        ({"records": [{"id": "a", "score": 0}]}, ".records[0].id", "at least 2"),
        ({"records": [{"id": "abcde", "score": 1}]}, ".records[0].id", "at most 4"),
        ({"records": [{"id": "ab", "score": -0.01}]}, ".records[0].score", ">= 0"),
        ({"records": [{"id": "ab", "score": 1.01}]}, ".records[0].score", "<= 1"),
        ({"records": [{"id": "ab", "score": True}]}, ".records[0].score", "type"),
        (
            {"records": [{"id": "ab", "score": 1, "state": "x"}]},
            ".records[0].state",
            "one of",
        ),
        (
            {"records": [{"id": "ab", "score": 1, "extra": "x"}]},
            ".records[0].extra",
            "not allowed",
        ),
        ({"records": [{"id": "ab", "score": 1}], "page": False}, ".page", "type"),
    ],
)
def test_contract_error_points_to_invalid_value_in_each_direction(
    payload, field, reason
):
    for validator, prefix in (
        (validate_tool_arguments, "arguments"),
        (validate_tool_result, "result"),
    ):
        with pytest.raises(ContractValidationError) as exc:
            validator("normalize", _BATCH, payload)
        message = str(exc.value)
        assert (
            "normalize" in message and prefix + field in message and reason in message
        )


def test_schema_alternatives_distinguish_overlap_from_no_match():
    choices = [{"type": "integer"}, {"type": "number", "minimum": 0}]
    validate_tool_result("measure", {"anyOf": choices}, 3)
    validate_tool_result("measure", {"anyOf": choices}, 0.5)
    validate_tool_result("measure", {"oneOf": choices}, -1)
    with pytest.raises(ContractValidationError, match="oneOf.*got 2"):
        validate_tool_result("measure", {"oneOf": choices}, 3)
    with pytest.raises(ContractValidationError, match="oneOf.*got 0"):
        validate_tool_result("measure", {"oneOf": choices}, False)
    with pytest.raises(
        ContractValidationError, match="anyOf.*2 schema options rejected"
    ):
        validate_tool_result("measure", {"anyOf": choices}, "3")


def test_schema_free_tool_keeps_opaque_payload_unchanged():
    opaque = {"report": {"data": [True, "fixture", None]}}
    validate_tool_arguments("passthrough", None, opaque)
    validate_tool_result("passthrough", {"properties": {"report": {}}}, opaque)
    assert opaque["report"]["data"] == [True, "fixture", None]
