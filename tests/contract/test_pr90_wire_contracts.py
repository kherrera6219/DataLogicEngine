"""Acceptance fixtures for the desktop upload and public gateway contracts."""

from pathlib import Path
import json

import pytest
import yaml

from scripts.check_gateway_openapi_compatibility import find_breaking_changes

ROOT = Path(__file__).resolve().parents[2]


def test_desktop_picker_matches_enforced_upload_limits():
    from backend.routes.multimodal_routes import (
        DOCUMENT_UPLOAD_POLICY,
        VIDEO_UPLOAD_POLICY,
    )

    hints = json.loads((ROOT / "frontend/lib/chat-upload-policy.json").read_text())
    for kind, policy in (
        ("document", DOCUMENT_UPLOAD_POLICY),
        ("video", VIDEO_UPLOAD_POLICY),
    ):
        assert hints[kind]["max_bytes"] == policy.max_bytes
        assert hints[kind]["mime_by_extension"] == policy.mime_by_extension
        assert set(hints[kind]["mime_by_extension"]) == policy.extensions


@pytest.mark.parametrize(
    "change", ["moved", "required", "closed", "mime", "events", "additive"]
)
def test_public_response_compatibility(change):
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text(encoding="utf-8"))
    baseline = json.loads(
        (ROOT / "docs/contracts/gateway-v1-compatibility.json").read_text()
    )
    schemas = spec["components"]["schemas"]
    runs = spec["paths"]["/gateway/runs"]
    stream = spec["paths"]["/gateway/chat/stream"]["post"]["responses"]["200"]
    if change == "moved":
        runs["get"]["responses"]["202"] = runs["post"]["responses"].pop("202")
    elif change == "required":
        schemas["GatewayJob"]["required"].remove("status_url")
    elif change == "closed":
        schemas["GatewayCapabilities"]["properties"]["unexpected"] = {"type": "string"}
    elif change == "mime":
        stream["content"]["application/json"] = stream["content"].pop(
            "text/event-stream"
        )
    elif change == "events":
        stream["x-event-types"].remove("done")
    else:
        schemas["ChatResponse"]["properties"]["optional_hint"] = {"type": "string"}
    assert bool(find_breaking_changes(spec, baseline)) == (change != "additive")


def test_run_list_keeps_the_original_v1_envelope(authenticated_client):
    from jsonschema import Draft4Validator

    # Pinned from 2ab5866e, independent of edits to the compatibility baseline.
    original = {
        "type": "object",
        "required": ["jobs"],
        "properties": {
            "jobs": {
                "type": "array",
                "items": {"$ref": "#/components/schemas/GatewayJob"},
            }
        },
        "additionalProperties": False,
    }
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text(encoding="utf-8"))
    published = spec["paths"]["/gateway/runs"]["get"]["responses"]["200"]
    variants = published["content"]["application/json"]["schema"]["oneOf"]
    legacy = next(item for item in variants if "next_cursor" not in item["properties"])
    assert {k: v for k, v in legacy.items() if k != "title"} == original
    validator = Draft4Validator(original)
    endpoint = "/api/v1/gateway/runs"
    for params in ({}, {"limit": 20}):
        reply = authenticated_client.get(endpoint, query_string=params)
        assert reply.status_code == 200
        validator.validate(reply.get_json())
    paged = authenticated_client.get(endpoint, query_string={"include_cursor": "true"})
    assert paged.status_code == 200
    assert paged.get_json() == {"jobs": [], "next_cursor": None}
    assert not validator.is_valid(paged.get_json())


@pytest.mark.parametrize(
    "change",
    [
        "drop_legacy",
        "open_legacy",
        "extend_legacy",
        "omit_cursor",
        "reject_final_page",
        "extra_variant",
        "flag_missing",
        "opt_out",
        "required_filter",
    ],
)
def test_run_list_contract_detects_pagination_drift(change):
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text(encoding="utf-8"))
    baseline = json.loads(
        (ROOT / "docs/contracts/gateway-v1-compatibility.json").read_text()
    )
    operation = spec["paths"]["/gateway/runs"]["get"]
    response = operation["responses"]["200"]["content"]["application/json"]
    variants = response["schema"]["oneOf"]
    legacy, page = variants
    parameters = {param["name"]: param for param in operation["parameters"]}
    if change == "drop_legacy":
        response["schema"] = page
    elif change == "open_legacy":
        del legacy["additionalProperties"]
    elif change == "extend_legacy":
        legacy["properties"]["next_cursor"] = page["properties"]["next_cursor"]
    elif change == "omit_cursor":
        page["required"].remove("next_cursor")
    elif change == "reject_final_page":
        del page["properties"]["next_cursor"]["nullable"]
    elif change == "extra_variant":
        variants.append({"type": "array"})
    elif change == "flag_missing":
        operation["parameters"].remove(parameters["include_cursor"])
    elif change == "opt_out":
        parameters["include_cursor"]["schema"]["default"] = True
    elif change == "required_filter":
        parameters["status"]["required"] = True
    findings = find_breaking_changes(spec, baseline)
    assert any("GET /gateway/runs" in finding for finding in findings)


def test_flask_discovery_matches_published_schema_and_both_sdks(
    authenticated_client, monkeypatch
):
    import asyncio
    import httpx
    from jsonschema import Draft4Validator

    monkeypatch.syspath_prepend(str(ROOT / "sdk/UKG_Python_SDK"))
    from ukg_sdk import UKGAsyncClient, UKGClient

    response = authenticated_client.get("/api/v1/gateway/capabilities")
    assert response.status_code == 200
    data = response.get_json()
    spec = yaml.safe_load((ROOT / "docs/openapi.yaml").read_text(encoding="utf-8"))
    Draft4Validator(spec["components"]["schemas"]["GatewayCapabilities"]).validate(data)
    assert data["provider_credentials_exposed"] is False

    def handler(request):
        assert request.url.path == "/api/v1/gateway/capabilities"
        return httpx.Response(200, json=data)

    with UKGClient(base_url="http://test/api/v1") as client:
        client._client.close()
        client._client = httpx.Client(transport=httpx.MockTransport(handler))
        parsed = client.gateway.capabilities()

    async def read_async():
        async with UKGAsyncClient(base_url="http://test/api/v1") as async_client:
            await async_client._client.aclose()
            async_client._client = httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            )
            return await async_client.gateway.capabilities()

    async_parsed = asyncio.run(read_async())
    assert parsed.model_dump() == async_parsed.model_dump() == data


def test_picker_extensions_match_accepted_flask_uploads():
    from io import BytesIO
    from flask import Flask
    from backend.routes.multimodal_routes import (
        DOCUMENT_UPLOAD_POLICY,
        VIDEO_UPLOAD_POLICY,
        _read_validated_upload,
    )

    app = Flask(__name__)
    hints = json.loads((ROOT / "frontend/lib/chat-upload-policy.json").read_text())
    signatures = {
        ".pdf": b"%PDF-",
        ".docx": b"PK\x03\x04",
        ".txt": b"example",
        ".png": b"\x89PNG\r\n\x1a\n",
        ".jpg": b"\xff\xd8\xff",
        ".jpeg": b"\xff\xd8\xff",
        ".mp4": b"\x00\x00\x00",
        ".mov": b"\x00\x00\x00",
        ".webm": b"\x1aE\xdf\xa3",
        ".avi": b"RIFF",
    }
    for kind, policy in (
        ("document", DOCUMENT_UPLOAD_POLICY),
        ("video", VIDEO_UPLOAD_POLICY),
    ):
        for ext, expected in hints[kind]["mime_by_extension"].items():
            raw = signatures[ext] + b"example"
            with app.test_request_context(
                "/",
                method="POST",
                data={"file": (BytesIO(raw), "test" + ext, expected)},
            ):
                body, name, mime, error = _read_validated_upload("file", policy)
                assert error is None
                assert (body, name, mime) == (raw, "test" + ext, expected)
        with app.test_request_context(
            "/", method="POST", data={"file": (BytesIO(b"unsupported"), "test.xlsx")}
        ):
            assert _read_validated_upload("file", policy)[3][1] == 415


@pytest.mark.parametrize("size,expected", [(16, None), (17, 413)])
def test_file_limit_counts_file_bytes_only(size, expected):
    from dataclasses import replace
    from io import BytesIO
    from flask import Flask
    from backend.routes.multimodal_routes import (
        DOCUMENT_UPLOAD_POLICY,
        VIDEO_UPLOAD_POLICY,
        _read_validated_upload,
    )

    app = Flask(__name__)
    for policy, ext, header in [
        (DOCUMENT_UPLOAD_POLICY, ".txt", b"test"),
        (VIDEO_UPLOAD_POLICY, ".avi", b"RIFF"),
    ]:
        raw = header.ljust(size, b"a")
        with app.test_request_context(
            "/", method="POST", data={"file": (BytesIO(raw), "test" + ext)}
        ):
            body, _, _, error = _read_validated_upload(
                "file", replace(policy, max_bytes=16)
            )
            if expected:
                assert error[1] == expected and body is None
            else:
                assert error is None and body == raw
