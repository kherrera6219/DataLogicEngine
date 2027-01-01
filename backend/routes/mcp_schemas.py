"""
MCP API Request/Response Schemas and Pure Validation Helpers.

Extracted from ``backend.routes.mcp_routes`` to keep the route module cohesive.
All symbols remain re-exported from ``backend.routes.mcp_routes``.
"""

from __future__ import annotations

import re
from typing import Any

from flask import jsonify
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from backend.mcp_server.policy import MCPPolicyError

_SEMVER_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)

_CALLER_IDENTITY_CONTEXT_FIELDS = {
    "user_id",
    "tenant_id",
    "role",
    "roles",
    "scope",
    "scopes",
    "is_admin",
}


def _validate_non_empty_schema(value: Any, *, field_name: str) -> dict[str, Any]:
    if not isinstance(value, dict) or not value:
        raise MCPPolicyError(
            "MCP_SCHEMA_INVALID",
            f"{field_name} must be a non-empty JSON schema object",
        )
    return value


class _MCPServerCreateDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=128)
    version: str = Field(default="1.0.0")
    description: str = Field(default="")
    config: dict[str, Any] | None = None
    credentials: dict[str, Any] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    tools: list[dict[str, Any]] | None = None
    input_schema: dict[str, Any] | None = None
    inputSchema: dict[str, Any] | None = None
    # Optional flat stdio definition fields (legacy flat registration payloads).
    transport: str | None = None
    protocol_version: str | None = None
    command: str | None = None
    args: list[str] | None = None
    cwd: str | None = None
    env: dict[str, Any] | None = None
    credential_env: dict[str, Any] | None = None
    file_roots: list[str] | None = None
    allowed_executables: list[str] | None = None
    network_destinations: list[str] | None = None
    requested_scopes: list[str] | None = None
    limits: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Server name is required")
        return stripped

    @field_validator("version")
    @classmethod
    def _check_semver(cls, v: str) -> str:
        stripped = v.strip()
        if not _SEMVER_RE.fullmatch(stripped):
            raise ValueError("version must be a valid semantic version string")
        return stripped


class _MCPClientCreateDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="DataLogicEngine", min_length=1, max_length=128)
    version: str = Field(default="1.0.0")

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("Client name is required")
        return stripped

    @field_validator("version")
    @classmethod
    def _check_semver(cls, v: str) -> str:
        stripped = v.strip()
        if not _SEMVER_RE.fullmatch(stripped):
            raise ValueError("version must be a valid semantic version string")
        return stripped


class _MCPConsentApproveDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command_fingerprint: str = Field(..., min_length=1)
    approved_scopes: list[str] = Field(default_factory=list)


class _MCPToolCallDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any] = Field(default_factory=dict)
    context: dict[str, Any] | None = None


class _MCPPromptGetDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    arguments: dict[str, Any] = Field(default_factory=dict)


class _MCPConsoleDTO(BaseModel):
    model_config = ConfigDict(extra="forbid")

    command: str = Field(..., min_length=1)


def validate_server_create_schemas(dto: _MCPServerCreateDTO) -> None:
    """Validate optional top-level and nested tool input schemas on create."""
    if dto.input_schema is not None:
        _validate_non_empty_schema(dto.input_schema, field_name="input_schema")
    if dto.inputSchema is not None:
        _validate_non_empty_schema(dto.inputSchema, field_name="inputSchema")
    if dto.tools is not None:
        for idx, tool_def in enumerate(dto.tools):
            if (
                not isinstance(tool_def, dict)
                or not str(tool_def.get("name") or "").strip()
            ):
                raise MCPPolicyError(
                    "MCP_SCHEMA_INVALID",
                    f"tools[{idx}] must be an object with a non-empty name",
                )
            tool_schema = tool_def.get("inputSchema", tool_def.get("input_schema"))
            _validate_non_empty_schema(
                tool_schema, field_name=f"tools[{idx}].inputSchema"
            )
    if isinstance(dto.config, dict):
        if "input_schema" in dto.config:
            _validate_non_empty_schema(
                dto.config["input_schema"], field_name="config.input_schema"
            )
        if "inputSchema" in dto.config:
            _validate_non_empty_schema(
                dto.config["inputSchema"], field_name="config.inputSchema"
            )
        if "tools" in dto.config:
            if not isinstance(dto.config["tools"], list):
                raise MCPPolicyError(
                    "MCP_SCHEMA_INVALID",
                    "config.tools must be a list of tool definitions",
                )
            for idx, tool_def in enumerate(dto.config["tools"]):
                if (
                    not isinstance(tool_def, dict)
                    or not str(tool_def.get("name") or "").strip()
                ):
                    raise MCPPolicyError(
                        "MCP_SCHEMA_INVALID",
                        f"config.tools[{idx}] must be an object with a non-empty name",
                    )
                tool_schema = tool_def.get("inputSchema", tool_def.get("input_schema"))
                _validate_non_empty_schema(
                    tool_schema, field_name=f"config.tools[{idx}].inputSchema"
                )


def _validation_error_response(
    exc: ValidationError, *, default_code: str = "MCP_REQUEST_INVALID"
):
    errors = exc.errors(include_url=False)
    has_version_error = any(
        err.get("loc") and "version" in err["loc"] for err in errors
    )
    code = "MCP_VERSION_INVALID" if has_version_error else default_code
    message = (
        errors[0].get("msg", "Invalid MCP request payload")
        if errors
        else "Invalid MCP request payload"
    )
    return jsonify({"success": False, "error": message, "code": code}), 400


def _caller_supplied_identity_context(payload: dict) -> bool:
    params = payload.get("params") if isinstance(payload, dict) else None
    context = params.get("context") if isinstance(params, dict) else None
    return isinstance(context, dict) and bool(
        _CALLER_IDENTITY_CONTEXT_FIELDS & context.keys()
    )


def _without_caller_context(payload: dict) -> dict:
    sanitized = dict(payload)
    params = payload.get("params")
    if isinstance(params, dict):
        sanitized_params = dict(params)
        sanitized_params.pop("context", None)
        sanitized["params"] = sanitized_params
    return sanitized


__all__ = [
    "_CALLER_IDENTITY_CONTEXT_FIELDS",
    "_MCPClientCreateDTO",
    "_MCPConsentApproveDTO",
    "_MCPConsoleDTO",
    "_MCPPromptGetDTO",
    "_MCPServerCreateDTO",
    "_MCPToolCallDTO",
    "_SEMVER_RE",
    "_caller_supplied_identity_context",
    "_validate_non_empty_schema",
    "_validation_error_response",
    "_without_caller_context",
    "validate_server_create_schemas",
]
