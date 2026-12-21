"""OpenAI-compatible facade accepts the fields common clients send.

Sampling fields are accepted but not applied (the governed pipeline owns
sampling) and are reported back in ``dle.ignored_parameters``. Every /v1
error uses OpenAI's error envelope.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import pytest

from backend.llm_gateway.gateway import GatewayResponse

URL = "/v1/chat/completions"


@pytest.fixture
def client_key(authenticated_client) -> str:
    response = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={"name": "openai-client", "scopes": ["chat", "stream"]},
    )
    assert response.status_code == 201
    return response.get_json()["api_key"]


def _governed() -> GatewayResponse:
    return GatewayResponse(
        content="ok",
        run_id="00000000-0000-0000-0000-000000000779",
        provider_used="google",
        model_used="gemini-4-carbon",
        usage={"prompt_tokens": 2, "completion_tokens": 3},
        completion={"disposition": "complete", "native_reason": "stop"},
        confidence_measurement={"status": "measured", "value": 0.9},
    )


def test_common_client_fields_are_accepted_and_reported(app, client_key) -> None:
    payload = {
        "model": "dle-standard",
        "messages": [
            {"role": "developer", "content": "Be brief.", "name": "setup"},
            {"role": "user", "content": "hello", "name": "kevin"},
        ],
        "top_p": 0.9,
        "presence_penalty": 0.1,
        "frequency_penalty": 0.2,
        "seed": 7,
        "stop": ["END"],
        "logprobs": False,
        "response_format": {"type": "text"},
    }
    with patch(
        "backend.llm_gateway.api.LLMGateway.process",
        new=AsyncMock(return_value=_governed()),
    ) as process:
        response = app.test_client().post(
            URL, headers={"Authorization": f"Bearer {client_key}"}, json=payload
        )
    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    assert body["dle"]["ignored_parameters"] == [
        "top_p",
        "presence_penalty",
        "frequency_penalty",
        "seed",
        "stop",
    ]
    assert response.headers["X-DLE-Ignored-Parameters"].startswith("top_p,")
    assert body["usage"] == {
        "prompt_tokens": 2,
        "completion_tokens": 3,
        "total_tokens": 5,
    }
    governed_request = process.await_args.args[0]
    assert [m["role"] for m in governed_request.messages] == ["system", "user"]
    assert all("name" not in m for m in governed_request.messages)


def test_stream_include_usage_sends_a_final_usage_chunk(app, client_key) -> None:
    async def fake_stream(self, request):
        yield {
            "type": "validation",
            "governance_score_measurement": {"status": "measured", "value": 0.0},
        }
        yield {"type": "chunk", "content": "hi", "run_id": "r1"}
        yield {
            "type": "done",
            "run_id": "r1",
            "usage": {"prompt_tokens": 4, "completion_tokens": 1},
            "completion": {"disposition": "complete"},
        }

    with patch("backend.llm_gateway.api.LLMGateway.process_stream", new=fake_stream):
        response = app.test_client().post(
            URL,
            headers={"Authorization": f"Bearer {client_key}"},
            json={
                "model": "dle-standard",
                "messages": [{"role": "user", "content": "hello"}],
                "stream": True,
                "stream_options": {"include_usage": True},
            },
        )
        events = [
            line[len("data: ") :]
            for line in response.get_data(as_text=True).splitlines()
            if line.startswith("data: ")
        ]
    assert events[-1] == "[DONE]"
    assert json.loads(events[-3])["dle"]["governance_score"] == 0.0
    usage_chunk = json.loads(events[-2])
    assert usage_chunk["choices"] == []
    assert usage_chunk["usage"]["total_tokens"] == 5


@pytest.mark.parametrize(
    ("payload_extra", "param"),
    [
        ({"tools": []}, "tools"),
        ({"logprobs": True}, "logprobs"),
        ({"response_format": {"type": "json_object"}}, "response_format.type"),
        ({"stop": ["a", "b", "c", "d", "e"]}, "stop"),
    ],
)
def test_unsupported_fields_still_fail_closed(
    app, client_key, payload_extra, param
) -> None:
    response = app.test_client().post(
        URL,
        headers={"Authorization": f"Bearer {client_key}"},
        json={
            "model": "dle-standard",
            "messages": [{"role": "user", "content": "hello"}],
            **payload_extra,
        },
    )
    assert response.status_code == 422
    error = response.get_json()["error"]
    assert error["type"] == "invalid_request_error"
    assert error["param"] == param


def test_auth_and_scope_errors_use_the_openai_envelope(
    app, authenticated_client
) -> None:
    bad = app.test_client().post(
        URL,
        headers={"Authorization": "Bearer ukg_nope_nope"},
        json={"model": "dle-standard", "messages": [{"role": "user", "content": "x"}]},
    )
    assert bad.status_code == 401
    assert bad.get_json()["error"] == {
        "message": "Invalid API key",
        "type": "authentication_error",
        "param": None,
        "code": None,
    }

    created = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={"name": "models-only", "scopes": ["models:read"]},
    )
    key = created.get_json()["api_key"]
    denied = app.test_client().post(
        URL,
        headers={"Authorization": f"Bearer {key}"},
        json={"model": "dle-standard", "messages": [{"role": "user", "content": "x"}]},
    )
    assert denied.status_code == 403
    assert denied.get_json()["error"]["type"] == "permission_error"
    assert denied.get_json()["error"]["message"]


@pytest.mark.parametrize("stream", [False, True])
def test_unmeasured_completion_keeps_nulls_on_wire(app, client_key, stream):
    from dataclasses import replace

    measurement = {"status": "not_measured", "value": None}

    async def events(self, request):
        yield {"type": "validation", "governance_score_measurement": measurement}
        yield {
            "type": "done",
            "run_id": "fixture",
            "usage": {},
            "completion": {"disposition": "complete"},
        }

    target = "backend.llm_gateway.api.LLMGateway."
    payload = {
        "model": "dle-standard",
        "messages": [{"role": "user", "content": "hello"}],
        "stream": stream,
    }
    if stream:
        payload["stream_options"] = {"include_usage": True}
    with (
        patch(target + "process_stream", new=events),
        patch(
            target + "process",
            new=AsyncMock(
                return_value=replace(
                    _governed(), usage={}, confidence_measurement=measurement
                )
            ),
        ),
    ):
        response = app.test_client().post(
            URL, headers={"Authorization": f"Bearer {client_key}"}, json=payload
        )
        assert response.status_code == 200
        if stream:
            chunks = [
                json.loads(line[6:])
                for line in response.get_data(as_text=True).splitlines()
                if line.startswith("data: ") and line != "data: [DONE]"
            ]
            assert chunks[-1]["usage"] is None
            dle = chunks[-2]["dle"]
        else:
            assert response.get_json()["usage"] is None
            dle = response.get_json()["dle"]
    assert dle["governance_score"] is None
    assert dle["governance_score_measurement"]["status"] == "not_measured"
