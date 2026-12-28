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
