"""The Algorithms page shows each KA's input schema with a filled-in example."""

from __future__ import annotations

import pytest

from backend.knowledge_algorithms.input_contract import (
    INPUT_CONTRACT_VERSION,
    build_input_example,
    describe_input_contract,
)
from backend.knowledge_algorithms.manifest import load_manifest


@pytest.fixture(scope="module")
def manifest():
    return load_manifest()


def test_schema_backed_ka_gets_schema_and_valid_example(manifest):
    contract = describe_input_contract(manifest.entries["KA-001"])

    assert contract["version"] == INPUT_CONTRACT_VERSION
    assert contract["schema_available"] is True
    assert contract["schema"]["required"] == ["query"]
    assert isinstance(contract["example"]["query"], str)
    assert contract["example"]["query"]
    assert contract["example_validates"] is True


def test_optional_settings_keep_their_defaults(manifest):
    example = describe_input_contract(manifest.entries["KA-014"])["example"]

    assert example["risk_domain"] == "standard"
    assert example["has_contradictions"] is False
    assert "dependency_results" not in example


def test_most_schema_backed_examples_validate(manifest):
    contracts = [describe_input_contract(d) for d in manifest.entries.values()]
    with_schema = [c for c in contracts if c["schema_available"]]

    assert len(with_schema) >= 190
    valid = sum(1 for c in with_schema if c["example_validates"])
    # A handful use custom validators (for example persona allow-lists) and are
    # flagged to the operator instead of silently shown as runnable.
    assert valid / len(with_schema) >= 0.95


def test_ka_without_input_model_falls_back_to_declared_inputs(manifest):
    definition = manifest.entries["L9-KA-001"]

    contract = describe_input_contract(definition, ["claim", "context"])

    assert contract["schema_available"] is False
    assert contract["schema"] is None
    assert contract["source"] == "catalog_declared_inputs"
    assert contract["example"] == {"claim": "", "context": ""}
    assert contract["example_validates"] is False


def test_schema_examples_take_precedence():
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "examples": [{"text": "given"}],
    }

    assert build_input_example(schema) == {"text": "given"}


def test_nested_refs_and_bounds_are_filled():
    schema = {
        "$defs": {
            "Item": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "minLength": 1},
                    "score": {"type": "number", "minimum": 0, "maximum": 1},
                    "digest_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                },
                "required": ["item_id", "score", "digest_sha256"],
            }
        },
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"$ref": "#/$defs/Item"}}},
        "required": ["items"],
    }

    example = build_input_example(schema)

    assert example == {
        "items": [{"item_id": "item-001", "score": 0.5, "digest_sha256": "0" * 64}]
    }


def test_all_published_examples_validate_and_untyped_entries_are_explicit(manifest):
    contracts = {
        key: describe_input_contract(row) for key, row in manifest.entries.items()
    }
    internal = {"KA-Master"} | {
        f"L{layer}-KA-{i:03d}" for layer in (9, 10) for i in range(1, 8)
    }
    assert {
        key for key, row in contracts.items() if not row["schema_available"]
    } == internal
    assert all(
        c["example_validates"] for c in contracts.values() if c["schema_available"]
    )
