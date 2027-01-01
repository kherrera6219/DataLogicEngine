"""
Runtime contract validation helpers for MCP connector tools.

Validation delegates to ``jsonschema.Draft202012Validator`` with a local-only
``referencing.Registry`` so external/remote ``$ref`` retrieval is explicitly
disabled (zero outbound network egress).
"""

from __future__ import annotations

import re
from typing import Any, Callable, Mapping, Protocol, Sequence, cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError
from referencing import Registry
from referencing.exceptions import NoSuchResource, Unresolvable


class ContractValidationError(ValueError):
    """Raised when a tool input/output violates its declared contract."""


def _deny_external_ref(uri: str) -> Any:
    """Block every external $ref lookup so validation performs zero egress."""
    raise ContractValidationError(
        f"External schema $ref retrieval is disabled: {uri!r}"
    )


class _RegistryFactory(Protocol):
    """Runtime signature of ``referencing.Registry`` (uses attrs ``alias='retrieve'``)."""

    def __call__(self, *, retrieve: Callable[[str], Any]) -> Registry[Any]: ...


_NO_REMOTE_REGISTRY: Registry[Any] = cast(_RegistryFactory, Registry)(
    retrieve=_deny_external_ref
)

_MISSING_PROPERTY_RE = re.compile(r"'([^']+)' is a required property")
_ADDITIONAL_PROPERTY_RE = re.compile(r"'([^']+)' was unexpected")


def validate_tool_arguments(
    tool_name: str, schema: Mapping[str, Any] | None, arguments: Any
) -> None:
    """Validate tool input payload against the declared input contract."""
    if not schema:
        return
    _validate_with_jsonschema(
        arguments, dict(schema), base_path="arguments", tool_name=tool_name
    )


def validate_tool_result(
    tool_name: str, schema: Mapping[str, Any] | None, result: Any
) -> None:
    """Validate tool result payload against the declared output contract."""
    if not schema:
        return
    _validate_with_jsonschema(
        result, dict(schema), base_path="result", tool_name=tool_name
    )


def _validate_with_jsonschema(
    value: Any, schema: dict[str, Any], *, base_path: str, tool_name: str
) -> None:
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        _raise(tool_name, f"invalid schema: {exc.message}")

    validator = Draft202012Validator(schema, registry=_NO_REMOTE_REGISTRY)
    try:
        errors = sorted(
            validator.iter_errors(value),
            key=lambda err: [str(part) for part in err.path],
        )
    except (Unresolvable, NoSuchResource) as exc:
        _raise(
            tool_name,
            f"external schema $ref retrieval is disabled ({exc}).",
        )
    except ContractValidationError:
        raise

    if not errors:
        return

    _raise(
        tool_name,
        _format_validation_error(errors[0], base_path=base_path, validator=validator),
    )


def _format_validation_error(
    error: ValidationError, *, base_path: str, validator: Draft202012Validator
) -> str:
    path = _format_path(base_path, list(error.path))
    keyword = error.validator
    expected = error.validator_value

    if keyword == "required":
        missing = _missing_required_key(error)
        if missing is not None:
            return f"{_format_path(base_path, [*error.path, missing])} is required."
        return f"{path}: {error.message}"

    if keyword == "additionalProperties" and expected is False:
        unexpected = _unexpected_property_key(error)
        if unexpected is not None:
            return (
                f"{_format_path(base_path, [*error.path, unexpected])} "
                "is not allowed by contract."
            )
        return f"{path} contains properties not allowed by contract."

    if keyword == "type":
        expected_types = expected if isinstance(expected, list) else [expected]
        normalized = [str(item).strip().lower() for item in expected_types]
        return (
            f"{path} must be type {normalized}; "
            f"received {type(error.instance).__name__}."
        )

    if keyword == "enum":
        return f"{path} must be one of {expected}; received {error.instance!r}."

    if keyword == "minItems":
        return f"{path} must contain at least {expected} items."

    if keyword == "maxItems":
        return f"{path} must contain at most {expected} items."

    if keyword == "minLength":
        return f"{path} must be at least {expected} characters."

    if keyword == "maxLength":
        return f"{path} must be at most {expected} characters."

    if keyword == "minimum":
        return f"{path} must be >= {expected}."

    if keyword == "maximum":
        return f"{path} must be <= {expected}."

    if keyword == "exclusiveMinimum":
        return f"{path} must be > {expected}."

    if keyword == "exclusiveMaximum":
        return f"{path} must be < {expected}."

    if keyword == "oneOf" and isinstance(expected, list):
        match_count = _count_subschema_matches(validator, expected, error.instance)
        return (
            f"{path} failed oneOf validation; expected exactly 1 schema match, "
            f"got {match_count}."
        )

    if keyword == "anyOf" and isinstance(expected, list):
        return (
            f"{path} failed anyOf validation ({len(expected)} schema options rejected)."
        )

    return f"{path}: {error.message}"


def _count_subschema_matches(
    validator: Draft202012Validator, schemas: list[Any], instance: Any
) -> int:
    count = 0
    for candidate in schemas:
        try:
            sub_validator = validator.evolve(schema=candidate)
            if sub_validator.is_valid(instance):
                count += 1
        except (Unresolvable, NoSuchResource, ContractValidationError):
            continue
    return count


def _missing_required_key(error: ValidationError) -> str | None:
    if isinstance(error.validator_value, list) and isinstance(error.instance, Mapping):
        for key in error.validator_value:
            if key not in error.instance:
                return str(key)
    match = _MISSING_PROPERTY_RE.search(error.message)
    return match.group(1) if match else None


def _unexpected_property_key(error: ValidationError) -> str | None:
    match = _ADDITIONAL_PROPERTY_RE.search(error.message)
    if match:
        return match.group(1)
    if isinstance(error.instance, Mapping) and isinstance(error.schema, Mapping):
        properties = error.schema.get("properties")
        known = set(properties.keys()) if isinstance(properties, Mapping) else set()
        for key in error.instance:
            if key not in known:
                return str(key)
    return None


def _format_path(base_path: str, parts: Sequence[Any]) -> str:
    path = base_path
    for component in parts:
        if isinstance(component, int):
            path = f"{path}[{component}]"
        elif not path:
            path = str(component)
        else:
            path = f"{path}.{component}"
    return path


def _raise(tool_name: str, message: str) -> None:
    raise ContractValidationError(
        f"Tool '{tool_name}' contract validation failed: {message}"
    )
