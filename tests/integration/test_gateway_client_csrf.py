"""Client apps reach the gateway with bearer keys while form CSRF is on.

The shared ``app`` fixture turns CSRF off, so these tests switch it back on
to match the installed desktop app.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from backend.llm_gateway.gateway import GatewayResponse

CHAT = {"messages": [{"role": "user", "content": "hello"}]}


@pytest.fixture
def client_key(authenticated_client) -> str:
    response = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={"name": "client-app", "scopes": ["chat", "stream", "models:read"]},
    )
    assert response.status_code == 201
    return response.get_json()["api_key"]


@pytest.fixture
def installed_csrf(app, monkeypatch):
    monkeypatch.setitem(app.config, "TESTING", False)
    monkeypatch.setitem(app.config, "WTF_CSRF_ENABLED", True)
    monkeypatch.setenv("FLASK_ENV", "production")


def _governed() -> GatewayResponse:
    return GatewayResponse(
        content="governed answer",
        run_id="00000000-0000-0000-0000-000000000778",
        provider_used="google",
        model_used="gemini-4-carbon",
        usage={"prompt_tokens": 3, "completion_tokens": 4},
        completion={"disposition": "complete", "native_reason": "stop"},
        confidence_measurement={"status": "measured", "value": 0.9},
    )


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        ("/v1/chat/completions", {"model": "dle-standard", **CHAT}),
        ("/api/v1/gateway/chat", CHAT),
    ],
)
def test_bearer_client_post_is_not_blocked_by_form_csrf(
    app, client_key, installed_csrf, path, payload
) -> None:
    external_client = app.test_client()  # separate app: no session cookie
    with patch(
        "backend.llm_gateway.api.LLMGateway.process",
        new=AsyncMock(return_value=_governed()),
    ):
        response = external_client.post(
            path, headers={"Authorization": f"Bearer {client_key}"}, json=payload
        )
    assert response.status_code == 200, response.get_data(as_text=True)


def test_cookie_only_cross_site_post_to_v1_is_still_blocked(
    app, authenticated_client, installed_csrf
) -> None:
    response = authenticated_client.post(
        "/v1/chat/completions",
        headers={"Origin": "https://evil.example"},
        json={"model": "dle-standard", **CHAT},
    )
    assert response.status_code == 403
    error = response.get_json()["error"]
    assert error["code"] == "CSRF_ORIGIN_CHECK_FAILED"
    assert error["type"] == "permission_error"
