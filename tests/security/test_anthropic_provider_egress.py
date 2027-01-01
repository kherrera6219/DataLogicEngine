"""The Anthropic adapter (httpx2-based SDK) is held to the same egress guard."""

from __future__ import annotations

import asyncio

import httpx2
import pytest

from backend.llm_gateway.provider_errors import (
    ProviderFailureClass,
    classify_provider_failure,
)
from backend.llm_gateway.providers.anthropic import AnthropicProvider
from core.security.egress_guard import (
    EgressDenied,
    EgressPolicy,
    GuardedAsyncHTTPX2Transport,
    model_async_httpx2_client,
)

PING = [{"role": "user", "content": "ping"}]


def test_default_and_configured_origins_build_the_policy(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    default = AnthropicProvider(api_key="test-key")
    configured = AnthropicProvider(
        api_key="test-key", base_url="http://127.0.0.1:9002/"
    )
    try:
        assert default.egress_policy.origins() == ("https://api.anthropic.com",)
        assert configured.egress_policy.origins() == ("http://127.0.0.1:9002",)
    finally:
        asyncio.run(default.close())
        asyncio.run(configured.close())


def test_missing_key_fails_before_any_client_is_built(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        AnthropicProvider()


@pytest.mark.asyncio
async def test_denial_happens_before_network_and_stays_typed(monkeypatch):
    async def fail_if_called(_transport, _request):
        pytest.fail("Denied provider request reached HTTP transport")

    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "false")
    monkeypatch.setattr(
        httpx2.AsyncHTTPTransport, "handle_async_request", fail_if_called
    )
    monkeypatch.setattr(EgressPolicy, "for_endpoint", classmethod(lambda cls, _: cls()))
    provider = AnthropicProvider(api_key="test-key")
    try:
        with pytest.raises(EgressDenied) as denied:
            await provider.complete(messages=PING, model="claude-opus-5-5")
        classified = classify_provider_failure(denied.value)
        assert classified.failure_class is ProviderFailureClass.POLICY_BLOCK
        assert not classified.retryable
        assert not classified.replayable
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_stream_denial_is_typed(monkeypatch):
    async def fail_if_called(_transport, _request):
        pytest.fail("Denied provider request reached HTTP transport")

    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "false")
    monkeypatch.setattr(
        httpx2.AsyncHTTPTransport, "handle_async_request", fail_if_called
    )
    monkeypatch.setattr(EgressPolicy, "for_endpoint", classmethod(lambda cls, _: cls()))
    provider = AnthropicProvider(api_key="test-key")
    try:
        with pytest.raises(EgressDenied):
            async for _ in provider.stream(messages=PING, model="claude-haiku-5-5"):
                pass
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_provider_does_not_follow_redirect_or_use_proxy(monkeypatch):
    requests: list[httpx2.URL] = []

    async def redirect(_transport, request):
        requests.append(request.url)
        return httpx2.Response(
            307, headers={"location": "https://other.example/destination"}
        )

    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "false")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://models.example")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:8080")
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", redirect)
    provider = AnthropicProvider(api_key="test-key")
    try:
        from anthropic import APIStatusError

        with pytest.raises(APIStatusError):
            await provider.complete(messages=PING, model="claude-sonnet-5-5")
    finally:
        await provider.close()

    assert len(requests) == 1
    assert requests[0].host == "models.example"
    assert requests[0].path == "/v1/messages"


@pytest.mark.asyncio
async def test_httpx2_transport_records_one_metadata_only_event(monkeypatch):
    events: list[dict[str, object]] = []
    prompt = b"private prompt"

    async def respond(_transport, request):
        body = b"".join([chunk async for chunk in request.stream])
        assert body == prompt
        return httpx2.Response(200, content=b"ok")

    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", respond)
    transport = GuardedAsyncHTTPX2Transport(
        EgressPolicy.for_endpoint("https://models.example"),
        audit_sink=lambda **event: events.append(event),
        request_id="request-123",
    )
    async with httpx2.AsyncClient(transport=transport, trust_env=False) as client:
        response = await client.post("https://models.example/v1", content=prompt)
        assert response.content == b"ok"

    assert events == [
        {
            "destination_host": "models.example",
            "bytes_out": len(prompt),
            "bytes_in": 2,
            "result": "allow",
            "request_id": "request-123",
        }
    ]


@pytest.mark.asyncio
async def test_httpx2_client_denies_other_origins_and_audits_the_denial():
    events: list[dict[str, object]] = []
    policy = EgressPolicy.for_endpoint("https://api.anthropic.com")

    def resolver():
        return (lambda **event: events.append(event), "request-9")

    async with model_async_httpx2_client(
        policy, timeout=5, audit_resolver=resolver
    ) as client:
        with pytest.raises(EgressDenied):
            await client.post("https://evil.example/v1/messages", content=b"x")

    assert events == [
        {
            "destination_host": "evil.example",
            "bytes_out": 0,
            "bytes_in": 0,
            "result": "deny",
            "request_id": "request-9",
        }
    ]
