"""Fail CI when dle-gateway.v1 loses a published compatible contract."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPEC = ROOT / "docs" / "openapi.yaml"
DEFAULT_BASELINE = ROOT / "docs" / "contracts" / "gateway-v1-compatibility.json"


def _load_yaml(path: Path) -> dict[str, Any]:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"OpenAPI document is not an object: {path}")
    return value


def _load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Compatibility baseline is not an object: {path}")
    return value


def _check_shape(
    name: str,
    expected: dict[str, Any],
    actual: Any,
    findings: list[str],
    *,
    output: bool,
) -> None:
    if not isinstance(actual, dict):
        findings.append(f"removed schema or property: {name}")
        return
    for key in (
        "type",
        "$ref",
        "minLength",
        "minimum",
        "maximum",
        "default",
        "nullable",
    ):
        if key in expected and expected[key] != actual.get(key):
            findings.append(f"changed {key}: {name}")
    if "oneOf" in expected:
        variants = actual.get("oneOf")
        if not isinstance(variants, list) or len(variants) != len(expected["oneOf"]):
            findings.append(f"changed response alternatives: {name}")
            return
        # Match each published envelope exactly once, independently of order.
        remaining = list(variants)
        for index, published in enumerate(expected["oneOf"]):
            for variant in remaining:
                errors: list[str] = []
                _check_shape(name, published, variant, errors, output=output)
                if not errors:
                    remaining.remove(variant)
                    break
            else:
                findings.append(f"lost response alternative: {name}.oneOf[{index}]")
    required = set(expected.get("required", []))
    current = set(actual.get("required", []))
    if output and required - current:
        findings.append(f"removed required output: {name} {sorted(required - current)}")
    if not output and current - required:
        findings.append(f"new required input: {name} {sorted(current - required)}")
    old_values = set(expected.get("enum", []))
    new_values = set(actual.get("enum", []))
    if old_values and (old_values - new_values or (output and new_values - old_values)):
        findings.append(f"changed enum: {name}")
    fields = actual.get("properties", {})
    published = expected.get("properties", {})
    if expected.get("additionalProperties") is False:
        if actual.get("additionalProperties") is not False:
            findings.append(f"{name} no longer rejects unknown fields")
        if output and set(fields) - set(published):
            findings.append(f"added field to closed response: {name}")
    for key, previous in published.items():
        _check_shape(
            f"{name}.{key}", previous, fields.get(key), findings, output=output
        )
    if "items" in expected:
        _check_shape(
            f"{name}[]", expected["items"], actual.get("items"), findings, output=output
        )
    for i, component in enumerate(expected.get("allOf", [])):
        parts = actual.get("allOf", [])
        _check_shape(
            f"{name}.allOf[{i}]",
            component,
            parts[i] if i < len(parts) else None,
            findings,
            output=output,
        )


def find_breaking_changes(spec: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Compare each verb and response independently, including wire format."""
    findings: list[str] = []
    paths = spec.get("paths", {})
    for path, methods in baseline["operations"].items():
        for method, statuses in methods.items():
            operation = paths.get(path, {}).get(method)
            label = f"{method.upper()} {path}"
            if not isinstance(operation, dict):
                findings.append(f"removed operation: {label}")
                continue
            published_query = (
                baseline.get("query_parameters", {}).get(path, {}).get(method)
            )
            if published_query is not None:
                query = {
                    param["name"]: param
                    for param in operation.get("parameters", [])
                    if param.get("in") == "query"
                }
                for key, param in query.items():
                    if param.get("required"):
                        findings.append(f"new required query parameter: {label} {key}")
                for key, expected in published_query.items():
                    _check_shape(
                        f"{label} query {key}",
                        expected,
                        query.get(key, {}).get("schema"),
                        findings,
                        output=False,
                    )
            for status, formats in statuses.items():
                response = operation.get("responses", {}).get(status)
                name = f"{label} {status}"
                if not isinstance(response, dict):
                    findings.append(f"removed response: {name}")
                    continue
                for mime, contract in formats.items():
                    if mime == "x-event-types":
                        if set(contract) != set(response.get(mime, [])):
                            findings.append(f"changed stream events: {name}")
                        continue
                    schema = response.get("content", {}).get(mime, {}).get("schema")
                    _check_shape(
                        f"{name} {mime}", contract, schema, findings, output=True
                    )
    schemas = spec.get("components", {}).get("schemas", {})
    for name, expected in baseline["schemas"].items():
        _check_shape(
            name,
            expected,
            schemas.get(name),
            findings,
            output=expected.get("output", False),
        )
    return findings


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--baseline", type=Path, default=DEFAULT_BASELINE)
    args = parser.parse_args()
    findings = find_breaking_changes(_load_yaml(args.spec), _load_json(args.baseline))
    if findings:
        print("Breaking dle-gateway.v1 contract changes detected:")
        for finding in findings:
            print(f"- {finding}")
        return 1
    print("dle-gateway.v1 compatibility baseline passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
