"""Describe what input a Knowledge Algorithm expects, with a filled-in example.

The Algorithms page lets an operator run any KA by hand. Each KA validates its
input with a Pydantic model (``input_schema`` on its ``KnowledgeAlgorithm``
class), so this module finds that model for a manifest entry, publishes its
JSON Schema and builds an example object an operator can edit and run.
"""

from __future__ import annotations

import importlib
import inspect
import re
from typing import Any, TypeGuard

from pydantic import BaseModel, ValidationError

from backend.knowledge_algorithms.manifest import KADefinition
from core.knowledge_algorithm.ka_base import KAInput

INPUT_CONTRACT_VERSION = "dle-ka-input-contract.v1"
_MAX_DEPTH = 6
_SHA256_PATTERN = re.compile(r"\[a-fA-F0-9\]\{64\}|\[0-9a-f\]\{64\}|\[a-f0-9\]\{64\}")


def _input_model_for(definition: KADefinition) -> type[BaseModel] | None:
    """Return the Pydantic input model the KA validates against, if it has one."""
    entrypoint = definition.implementation.entrypoint
    if entrypoint is None:
        return None
    module = importlib.import_module(entrypoint.module)
    candidates: list[type[BaseModel]] = []
    if entrypoint.class_name:
        implementation = getattr(module, entrypoint.class_name, None)
        schema = getattr(implementation, "input_schema", None)
        if _is_specific_model(schema):
            return schema
    for obj in vars(module).values():
        if not inspect.isclass(obj) or obj.__module__ != module.__name__:
            continue
        schema = getattr(obj, "input_schema", None)
        if _is_specific_model(schema) and schema not in candidates:
            candidates.append(schema)
    return candidates[0] if len(candidates) == 1 else None


def _is_specific_model(value: Any) -> TypeGuard[type[BaseModel]]:
    return (
        inspect.isclass(value) and issubclass(value, BaseModel) and value is not KAInput
    )


def _resolve(schema: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    ref = schema.get("$ref")
    if isinstance(ref, str) and ref.startswith("#/$defs/"):
        target = defs.get(ref.removeprefix("#/$defs/"), {})
        merged = {**target, **{k: v for k, v in schema.items() if k != "$ref"}}
        return merged
    for key in ("anyOf", "oneOf", "allOf"):
        options = schema.get(key)
        if isinstance(options, list):
            for option in options:
                if isinstance(option, dict) and option.get("type") != "null":
                    return _resolve(
                        {
                            **option,
                            **{
                                k: v
                                for k, v in schema.items()
                                if k not in {key, "type"}
                            },
                        },
                        defs,
                    )
    return schema


def _example_string(name: str, schema: dict[str, Any]) -> str:
    if "enum" in schema and schema["enum"]:
        return str(schema["enum"][0])
    if "const" in schema:
        return str(schema["const"])
    pattern = str(schema.get("pattern") or "")
    if _SHA256_PATTERN.search(pattern) or name.endswith("sha256"):
        return "0" * 64
    fmt = schema.get("format")
    if fmt == "date-time":
        return "2026-01-01T00:00:00Z"
    if fmt == "date":
        return "2026-01-01"
    if fmt in {"uri", "url"}:
        return "https://example.com/resource"
    lowered = name.lower()
    if lowered.endswith("_id") or lowered == "id":
        value = f"{lowered.removesuffix('_id') or 'item'}-001"
    elif "query" in lowered or "question" in lowered or "prompt" in lowered:
        value = "What changed in the 2026 data retention policy?"
    elif "text" in lowered or "content" in lowered or "claim" in lowered:
        value = "The policy requires records to be kept for seven years."
    elif "email" in lowered:
        value = "analyst@example.com"
    elif "domain" in lowered:
        value = "regulatory"
    else:
        value = f"example {lowered.replace('_', ' ')}".strip()
    min_length = schema.get("minLength")
    max_length = schema.get("maxLength")
    if isinstance(min_length, int) and len(value) < min_length:
        value = value.ljust(min_length, "x")
    if isinstance(max_length, int) and len(value) > max_length:
        value = value[:max_length]
    return value


def _example_number(schema: dict[str, Any], integer: bool) -> int | float:
    low = schema.get("minimum", schema.get("exclusiveMinimum"))
    high = schema.get("maximum", schema.get("exclusiveMaximum"))
    if low is not None and high is not None:
        value: float = (float(low) + float(high)) / 2
    elif low is not None:
        value = float(low) + 1
    elif high is not None:
        value = min(float(high), 1.0) if float(high) > 0 else float(high) - 1
    else:
        value = 1 if integer else 0.5
    return int(round(value)) if integer else round(value, 4)


def _example_value(
    name: str, schema: dict[str, Any], defs: dict[str, Any], depth: int
) -> Any:
    schema = _resolve(schema, defs)
    if "default" in schema:
        return schema["default"]
    examples = schema.get("examples")
    if isinstance(examples, list) and examples:
        return examples[0]
    if "enum" in schema or "const" in schema:
        return _example_string(name, schema)
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), None)
    if kind == "string":
        return _example_string(name, schema)
    if kind == "integer":
        return _example_number(schema, integer=True)
    if kind == "number":
        return _example_number(schema, integer=False)
    if kind == "boolean":
        return False
    if kind == "array":
        items = schema.get("items")
        if depth >= _MAX_DEPTH or not isinstance(items, dict) or not items:
            return []
        count = max(1, int(schema.get("minItems") or 1))
        item_name = name[:-1] if name.endswith("s") else name
        return [_example_value(item_name, items, defs, depth + 1) for _ in range(count)]
    if kind == "object" or "properties" in schema:
        if depth >= _MAX_DEPTH:
            return {}
        return _example_object(schema, defs, depth + 1)
    return None


def _example_object(
    schema: dict[str, Any], defs: dict[str, Any], depth: int
) -> dict[str, Any]:
    properties = schema.get("properties") or {}
    required = set(schema.get("required") or [])
    example: dict[str, Any] = {}
    for name, prop in properties.items():
        if not isinstance(prop, dict):
            continue
        resolved = _resolve(prop, defs)
        if name == "dependency_results":
            continue
        if name not in required and "default" in resolved:
            # Optional settings keep their defaults; show them so they can be tuned.
            example[name] = resolved["default"]
            continue
        value = _example_value(name, prop, defs, depth)
        if name in required or value not in (None, [], {}):
            example[name] = value
    return example


def build_input_example(json_schema: dict[str, Any]) -> dict[str, Any]:
    """Build a filled-in example object from a JSON Schema."""
    examples = json_schema.get("examples")
    if isinstance(examples, list) and examples and isinstance(examples[0], dict):
        return dict(examples[0])
    defs = json_schema.get("$defs") or {}
    return _example_object(json_schema, defs, 0)


_CONTRACT_CACHE: dict[str, dict[str, Any] | None] = {}


def _contract_for(definition: KADefinition) -> dict[str, Any] | None:
    """Return the schema-backed contract, or None when the KA has no input model.

    Import errors are not swallowed here: the detail route reports them as an
    explicit failure rather than a silently empty contract.
    """
    canonical_id = definition.canonical_id
    if canonical_id in _CONTRACT_CACHE:
        return _CONTRACT_CACHE[canonical_id]
    model = _input_model_for(definition)
    contract: dict[str, Any] | None = None
    if model is not None:
        json_schema = model.model_json_schema()
        example = build_input_example(json_schema)
        # Cross-field and allow-list validators are not described by JSON Schema.
        if canonical_id in {"KA-012", "KA-013"}:
            field = (
                "active_personas" if canonical_id == "KA-012" else "required_personas"
            )
            example[field] = model.model_fields[field].get_default(
                call_default_factory=True
            )
            if canonical_id == "KA-013":
                example["persona_results"] = []
        elif canonical_id == "KA-060":
            example["branches"] = [{"id": "branch-1"}, {"id": "branch-2"}]
        elif canonical_id == "KA-082":
            example.update(
                predictions=["approved", "review"], labels=["approved", "review"]
            )
        try:
            model.model_validate(example)
            example_validates = True
        except ValidationError:
            example_validates = False
        contract = {
            "version": INPUT_CONTRACT_VERSION,
            "source": f"{model.__module__}.{model.__qualname__}",
            "schema": json_schema,
            "example": example,
            "example_validates": example_validates,
        }
    _CONTRACT_CACHE[canonical_id] = contract
    return contract


def describe_input_contract(
    definition: KADefinition, declared_inputs: list[str] | None = None
) -> dict[str, Any]:
    """Return the input schema and a filled-in example for one KA definition.

    When the KA has no Pydantic input model, the catalog's declared input names
    are used to build a best-effort example and the result says so.
    """
    contract = _contract_for(definition)
    if contract is not None:
        return {**contract, "schema_available": True}
    names = [name for name in (declared_inputs or []) if name]
    return {
        "version": INPUT_CONTRACT_VERSION,
        "source": "catalog_declared_inputs" if names else None,
        "schema": None,
        "schema_available": False,
        "example": {name: "" for name in names} if names else {"query": ""},
        "example_validates": False,
    }
