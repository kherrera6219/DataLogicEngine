"""UP-3.10 provider parity contract checks across OpenAPI, baseline, and Python SDK."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[2]
ROOT_OPENAPI_PATH = ROOT / "docs" / "openapi.yaml"
SDK_OPENAPI_PATH = ROOT / "sdk" / "UKG_Python_SDK" / "ukg_sdk" / "data" / "openapi.yaml"
COMPAT_BASELINE_PATH = ROOT / "docs" / "contracts" / "gateway-v1-compatibility.json"

REQUIRED_PROVIDERS = {"openai", "google", "anthropic"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _load_yaml(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _provider_enums(spec: dict[str, Any]) -> dict[str, list[str]]:
    schemas = spec["components"]["schemas"]
    return {
        "ChatRequest.provider": schemas["ChatRequest"]["properties"]["provider"][
            "enum"
        ],
        "ClientKeyCreate.allowed_providers": schemas["ClientKeyCreate"]["properties"][
            "allowed_providers"
        ]["items"]["enum"],
        "AISettings.preferred_provider": schemas["AISettings"]["properties"][
            "preferred_provider"
        ]["enum"],
        "/gateway/keys.post.provider": spec["paths"]["/gateway/keys"]["post"][
            "requestBody"
        ]["content"]["application/json"]["schema"]["properties"]["provider"]["enum"],
    }


def test_root_and_python_sdk_openapi_are_byte_identical() -> None:
    assert _sha256(ROOT_OPENAPI_PATH) == _sha256(SDK_OPENAPI_PATH)


def test_all_provider_enums_include_openai_google_and_anthropic() -> None:
    root_spec = _load_yaml(ROOT_OPENAPI_PATH)
    sdk_spec = _load_yaml(SDK_OPENAPI_PATH)
    baseline = json.loads(COMPAT_BASELINE_PATH.read_text(encoding="utf-8"))

    root_enums = _provider_enums(root_spec)
    sdk_enums = _provider_enums(sdk_spec)
    assert root_enums == sdk_enums

    for name, values in root_enums.items():
        assert REQUIRED_PROVIDERS.issubset(values), (
            f"{name} missing providers: {REQUIRED_PROVIDERS - set(values)}"
        )

    baseline_provider_enum = baseline["schemas"]["ChatRequest"]["properties"][
        "provider"
    ]["enum"]
    assert REQUIRED_PROVIDERS.issubset(baseline_provider_enum)
    assert baseline_provider_enum == root_enums["ChatRequest.provider"]
