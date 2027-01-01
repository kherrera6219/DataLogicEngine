"""UP-7.24 deterministic 3-provider chaos failover drills (zero outbound sockets).

Exercises OpenAI, Google, and Anthropic adapters and gateway selection against:
- HTTP 429 rate limiting
- HTTP 5xx provider outages
- Hung timeouts and TLS/network errors
- Truncated outputs (`LENGTH_LIMITED`)
- Empty outputs (typed `*MissingOutputError` preserving measured usage)
- `EgressDenied` propagation
- Zero silent cross-provider swaps under failure or policy restriction
"""

from __future__ import annotations

import socket
import ssl
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from backend.llm_gateway.completion import CompletionDisposition
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.provider_errors import (
    ProviderFailureClass,
    classify_provider_failure,
    gateway_failure_http_status,
)
from backend.llm_gateway.provider_manifest import default_model_for_provider
from backend.llm_gateway.providers.anthropic import (
    AnthropicMissingOutputError,
    AnthropicProvider,
)
from backend.llm_gateway.providers.google import (
    GoogleMissingOutputError,
    GoogleProvider,
)
from backend.llm_gateway.providers.openai import (
    OpenAIMissingOutputError,
    OpenAIProvider,
)
from core.security.egress_guard import EgressDenied


ALL_PROVIDERS = ("openai", "google", "anthropic")
TEST_MESSAGES = [{"role": "user", "content": "Verify governed chaos behavior."}]


@pytest.fixture(autouse=True)
def _block_outbound_sockets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guarantee zero non-loopback outbound sockets during offline chaos drills.

    Loopback (127.0.0.1 / ::1) is permitted solely for Windows asyncio
    ProactorEventLoop's internal wakeup self-pipe.
    """
    real_connect = socket.socket.connect
    real_create_connection = socket.create_connection

    def _is_loopback(address: object) -> bool:
        if isinstance(address, tuple) and address:
            host = str(address[0]).strip().lower()
            return host in {"127.0.0.1", "::1", "localhost"}
        return False

    def _guarded_connect(self: socket.socket, address: Any) -> Any:
        if _is_loopback(address):
            return real_connect(self, address)
        raise AssertionError(
            f"Outbound socket attempted during offline chaos drill: {address!r}"
        )

    def _guarded_create_connection(
        address: tuple[str, int], *args: Any, **kwargs: Any
    ) -> socket.socket:
        if _is_loopback(address):
            return real_create_connection(address, *args, **kwargs)
        raise AssertionError(
            f"Outbound socket attempted during offline chaos drill: {address!r}"
        )

    monkeypatch.setattr(socket.socket, "connect", _guarded_connect)
    monkeypatch.setattr(socket, "create_connection", _guarded_create_connection)


def _mock_status_error(
    status_code: int, message: str, retry_after: str | None = None
) -> Exception:
    headers = {"Retry-After": retry_after} if retry_after is not None else {}
    request = httpx.Request("POST", "https://example.invalid/v1/test")
    response = httpx.Response(status_code=status_code, headers=headers, request=request)
    return httpx.HTTPStatusError(message, request=request, response=response)


def _make_stub_provider(
    provider_type: str,
) -> OpenAIProvider | GoogleProvider | AnthropicProvider:
    if provider_type == "openai":
        provider = OpenAIProvider.__new__(OpenAIProvider)
        provider.provider_type = "openai"
        provider.client = MagicMock()
        provider._pooled_http_client = True
        return provider
    if provider_type == "google":
        provider = GoogleProvider.__new__(GoogleProvider)
        provider.provider_type = "google"
        provider.client = MagicMock()
        provider.types = SimpleNamespace(
            Content=lambda role, parts: {"role": role, "parts": parts},
            Part=SimpleNamespace(from_text=lambda text: {"text": text}),
            GenerateContentConfig=lambda **kwargs: kwargs,
            Tool=lambda **kwargs: kwargs,
            GoogleSearch=lambda: {},
        )
        return provider
    if provider_type == "anthropic":
        provider = AnthropicProvider.__new__(AnthropicProvider)
        provider.provider_type = "anthropic"
        provider.client = MagicMock()
        provider._pooled_http_client = True
        return provider
    raise AssertionError(f"Unexpected provider_type: {provider_type}")


def _attach_completion_outcome(
    provider_type: str,
    provider: Any,
    *,
    response: object | None = None,
    error: BaseException | None = None,
) -> None:
    if provider_type == "openai":
        mock = (
            AsyncMock(side_effect=error)
            if error is not None
            else AsyncMock(return_value=response)
        )
        provider.client.responses.create = mock
        return
    if provider_type == "google":
        mock = (
            AsyncMock(side_effect=error)
            if error is not None
            else AsyncMock(return_value=response)
        )
        provider.client.aio.models.generate_content = mock
        return
    if provider_type == "anthropic":

        class _FakeStreamContext:
            async def __aenter__(self) -> _FakeStreamContext:
                if error is not None:
                    raise error
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

            async def get_final_message(self) -> object:
                return response

        provider._stream = lambda _request: _FakeStreamContext()
        return
    raise AssertionError(f"Unexpected provider_type: {provider_type}")


def _fake_gateway_response(failure_class: ProviderFailureClass) -> SimpleNamespace:
    return SimpleNamespace(
        failure={
            "kind": failure_class.value,
            "details": {"provider_failure": {"class": failure_class.value}},
        }
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type", ALL_PROVIDERS)
@pytest.mark.parametrize(
    "scenario,expected_class,expected_retryable,expected_http",
    [
        ("http_429", ProviderFailureClass.RATE_LIMITED, False, 429),
        ("http_500", ProviderFailureClass.PROVIDER_OUTAGE, True, 503),
        ("http_503", ProviderFailureClass.PROVIDER_OUTAGE, True, 503),
        ("timeout", ProviderFailureClass.TIMEOUT, True, 504),
        ("tls_error", ProviderFailureClass.NETWORK, True, 503),
    ],
)
async def test_three_provider_transport_chaos_yields_typed_classification(
    provider_type: str,
    scenario: str,
    expected_class: ProviderFailureClass,
    expected_retryable: bool,
    expected_http: int,
) -> None:
    error_map: dict[str, BaseException] = {
        "http_429": _mock_status_error(429, "rate limit exceeded", retry_after="7"),
        "http_500": _mock_status_error(500, "internal server error"),
        "http_503": _mock_status_error(503, "service unavailable"),
        "timeout": httpx.ReadTimeout("request timed out"),
        "tls_error": ssl.SSLError("TLS handshake failed"),
    }
    provider = _make_stub_provider(provider_type)
    _attach_completion_outcome(provider_type, provider, error=error_map[scenario])

    with pytest.raises(type(error_map[scenario])) as exc_info:
        await provider.complete(
            messages=TEST_MESSAGES,
            model=default_model_for_provider(provider_type),
        )

    classified = classify_provider_failure(exc_info.value)
    assert classified.failure_class == expected_class
    assert classified.retryable is expected_retryable
    if scenario == "http_429":
        assert classified.http_status == 429
        assert classified.retry_after_seconds == 7.0
    http_status, _code = gateway_failure_http_status(
        _fake_gateway_response(classified.failure_class)
    )
    assert http_status == expected_http


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type", ALL_PROVIDERS)
async def test_three_provider_truncated_output_reports_length_limited(
    provider_type: str,
) -> None:
    if provider_type == "openai":
        response = SimpleNamespace(
            id="resp-trunc-1",
            status="incomplete",
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text="Partial answer cut off",
            usage=SimpleNamespace(input_tokens=12, output_tokens=64),
        )
    elif provider_type == "google":
        response = SimpleNamespace(
            response_id="gem-trunc-1",
            candidates=[SimpleNamespace(finish_reason="MAX_TOKENS")],
            prompt_feedback=None,
            text="Partial answer cut off",
            usage_metadata=SimpleNamespace(
                prompt_token_count=12,
                candidates_token_count=64,
                total_token_count=76,
            ),
        )
    else:
        response = SimpleNamespace(
            id="msg-trunc-1",
            stop_reason="max_tokens",
            content=[SimpleNamespace(type="text", text="Partial answer cut off")],
            usage=SimpleNamespace(input_tokens=12, output_tokens=64),
        )

    provider = _make_stub_provider(provider_type)
    _attach_completion_outcome(provider_type, provider, response=response)

    result = await provider.complete(
        messages=TEST_MESSAGES,
        model=default_model_for_provider(provider_type),
    )
    assert result.completion.disposition == CompletionDisposition.LENGTH_LIMITED
    assert result.completion.disposition != CompletionDisposition.COMPLETE
    assert result.usage["prompt_tokens"] == 12
    assert result.usage["completion_tokens"] == 64
    assert result.usage["total_tokens"] == 76


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "provider_type,expected_error",
    [
        ("openai", OpenAIMissingOutputError),
        ("google", GoogleMissingOutputError),
        ("anthropic", AnthropicMissingOutputError),
    ],
)
async def test_three_provider_empty_output_raises_typed_malformed_error(
    provider_type: str,
    expected_error: type[ValueError],
) -> None:
    if provider_type == "openai":
        response = SimpleNamespace(
            id="resp-empty-1",
            status="completed",
            incomplete_details=None,
            output_text="",
            usage=SimpleNamespace(input_tokens=9, output_tokens=0),
        )
    elif provider_type == "google":
        response = SimpleNamespace(
            response_id="gem-empty-1",
            candidates=[SimpleNamespace(finish_reason="STOP")],
            prompt_feedback=None,
            text="   ",
            usage_metadata=SimpleNamespace(
                prompt_token_count=9,
                candidates_token_count=0,
                total_token_count=9,
            ),
        )
    else:
        response = SimpleNamespace(
            id="msg-empty-1",
            stop_reason="end_turn",
            content=[],
            usage=SimpleNamespace(input_tokens=9, output_tokens=0),
        )

    provider = _make_stub_provider(provider_type)
    _attach_completion_outcome(provider_type, provider, response=response)

    with pytest.raises(expected_error) as exc_info:
        await provider.complete(
            messages=TEST_MESSAGES,
            model=default_model_for_provider(provider_type),
        )

    exc = exc_info.value
    assert isinstance(
        exc,
        (
            OpenAIMissingOutputError,
            GoogleMissingOutputError,
            AnthropicMissingOutputError,
        ),
    )
    assert exc.tokens_in == 9
    assert exc.tokens_out == 0
    classified = classify_provider_failure(exc)
    assert classified.failure_class == ProviderFailureClass.MALFORMED_RESPONSE
    assert classified.retryable is False
    http_status, code = gateway_failure_http_status(
        _fake_gateway_response(classified.failure_class)
    )
    assert (http_status, code) == (502, "MALFORMED_PROVIDER_RESPONSE")


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_type", ALL_PROVIDERS)
async def test_three_provider_egress_denied_propagates_without_wrapping(
    provider_type: str,
) -> None:
    denial = EgressDenied("blocked host during chaos drill")
    if provider_type == "openai":
        from openai import APIConnectionError

        wrapped: BaseException = APIConnectionError(
            request=httpx.Request("POST", "https://api.openai.com/v1/responses")
        )
        wrapped.__cause__ = denial
    elif provider_type == "google":
        wrapped = RuntimeError("sdk transport error")
        wrapped.__cause__ = denial
    else:
        from anthropic import APIConnectionError as AnthropicConnectionError

        wrapped = AnthropicConnectionError(
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        )
        wrapped.__cause__ = denial

    provider = _make_stub_provider(provider_type)
    _attach_completion_outcome(provider_type, provider, error=wrapped)

    with pytest.raises(EgressDenied, match="blocked host during chaos drill"):
        await provider.complete(
            messages=TEST_MESSAGES,
            model=default_model_for_provider(provider_type),
        )


@pytest.mark.asyncio
async def test_gateway_never_silently_swaps_cross_provider(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even with all 3 provider keys set, selection returns only the requested provider."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-openai")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-google")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")

    gateway: Any = LLMGateway.__new__(LLMGateway)
    gateway._preferred_env_provider = lambda: None
    gateway._env_provider_sort_key = lambda p: p.priority

    for target in ALL_PROVIDERS:
        selected = await gateway._get_eligible_providers(preferred_name=target)
        assert [p.provider_type for p in selected] == [target]

        other_providers = {p for p in ALL_PROVIDERS if p != target}
        blocked = await gateway._get_eligible_providers(
            preferred_name=target,
            allowed_provider_types=other_providers,
        )
        assert blocked == []

    # Unknown provider must fail closed (never silently swap to openai).
    assert await gateway._get_eligible_providers(preferred_name="unknown-llm") == []
