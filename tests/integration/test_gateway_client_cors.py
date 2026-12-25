"""Browser client apps on any local port can call the /v1 client API."""

from __future__ import annotations

import pytest

from app import LOOPBACK_ORIGIN_PATTERN, _gateway_cors_origins


def _preflight(app, origin: str):
    return app.test_client().options(
        "/v1/chat/completions",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )


@pytest.mark.parametrize(
    "origin", ["http://localhost:5173", "http://127.0.0.1:8080", "http://localhost"]
)
def test_loopback_browser_origins_pass_preflight_without_credentials(
    app, origin
) -> None:
    response = _preflight(app, origin)
    assert response.headers.get("Access-Control-Allow-Origin") == origin
    assert "authorization" in response.headers["Access-Control-Allow-Headers"].lower()
    assert "Access-Control-Allow-Credentials" not in response.headers


def test_remote_origin_is_not_allowed(app) -> None:
    response = _preflight(app, "https://evil.example")
    assert "Access-Control-Allow-Origin" not in response.headers


def test_gateway_cors_setting_parses_loopback_and_explicit_origins() -> None:
    assert _gateway_cors_origins(None) == [LOOPBACK_ORIGIN_PATTERN]
    assert _gateway_cors_origins("loopback, https://tool.example") == [
        LOOPBACK_ORIGIN_PATTERN,
        "https://tool.example",
    ]
