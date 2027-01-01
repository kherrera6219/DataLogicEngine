"""Request shaping and completion mapping for the Anthropic Messages adapter."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.llm_gateway.completion import CompletionDisposition
from backend.llm_gateway.providers.anthropic import (
    AnthropicMissingOutputError,
    AnthropicProvider,
    ProviderRequestError,
)


def test_system_messages_become_the_system_prompt_and_effort_comes_from_manifest():
    request = AnthropicProvider._request(
        [
            {"role": "system", "content": "Be precise."},
            {"role": "system", "content": "Cite evidence."},
            {"role": "user", "content": "Question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "Follow-up"},
        ],
        "claude-fable-5-2",
        2048,
    )

    assert request == {
        "model": "claude-fable-5-2",
        "max_tokens": 2048,
        "system": "Be precise.\n\nCite evidence.",
        "messages": [
            {"role": "user", "content": "Question"},
            {"role": "assistant", "content": "Earlier answer"},
            {"role": "user", "content": "Follow-up"},
        ],
        "output_config": {"effort": "high"},
    }


def test_no_sampling_parameters_are_sent():
    request = AnthropicProvider._request(
        [{"role": "user", "content": "Hi"}], "claude-opus-5-5", 64
    )
    assert "temperature" not in request
    assert "thinking" not in request
    assert request["output_config"] == {"effort": "medium"}


def test_undeclared_model_and_leading_assistant_turn_fail_closed():
    with pytest.raises(ValueError, match="Unsupported model"):
        AnthropicProvider._request(
            [{"role": "user", "content": "Hi"}], "claude-3-opus", 64
        )
    with pytest.raises(ValueError, match="start with a user message"):
        AnthropicProvider._request(
            [{"role": "assistant", "content": "Hi"}], "claude-opus-5-5", 64
        )


@pytest.mark.parametrize(
    ("stop_reason", "expected"),
    [
        ("end_turn", CompletionDisposition.COMPLETE),
        ("stop_sequence", CompletionDisposition.COMPLETE),
        ("max_tokens", CompletionDisposition.LENGTH_LIMITED),
        (
            "model_context_window_exceeded",
            CompletionDisposition.LENGTH_LIMITED,
        ),
        ("refusal", CompletionDisposition.SAFETY_BLOCKED),
        ("pause_turn", CompletionDisposition.PROVIDER_INCOMPLETE),
        (None, CompletionDisposition.PROVIDER_INCOMPLETE),
    ],
)
def test_stop_reason_maps_to_shared_disposition(stop_reason, expected):
    completion = AnthropicProvider._completion_metadata(
        SimpleNamespace(id="msg_1", stop_reason=stop_reason)
    )
    assert completion.disposition is expected
    assert completion.response_id == "msg_1"


class _FakeStream:
    def __init__(self, message, deltas):
        self._message, self._deltas = message, deltas

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def get_final_message(self):
        return self._message

    @property
    def text_stream(self):
        async def _iterate():
            for delta in self._deltas:
                yield delta

        return _iterate()


def _provider(monkeypatch, message=None, deltas=()):
    provider = AnthropicProvider(api_key="test-key")
    sent: list[dict] = []

    def fake_stream(request):
        sent.append(request)
        return _FakeStream(message, list(deltas))

    monkeypatch.setattr(provider, "_stream", fake_stream)
    return provider, sent


@pytest.mark.asyncio
async def test_complete_joins_text_blocks_and_reports_usage(monkeypatch):
    message = SimpleNamespace(
        id="msg_42",
        stop_reason="end_turn",
        content=[
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text="Hello "),
            SimpleNamespace(type="text", text="world"),
        ],
        usage=SimpleNamespace(input_tokens=11, output_tokens=7),
    )
    provider, sent = _provider(monkeypatch, message)
    try:
        response = await provider.complete(
            messages=[{"role": "user", "content": "Hi"}],
            model="claude-sonnet-5-5",
            max_tokens=128,
        )
    finally:
        await provider.close()

    assert response.text == "Hello world"
    assert response.model == "claude-sonnet-5-5"
    assert response.usage == {
        "prompt_tokens": 11,
        "completion_tokens": 7,
        "total_tokens": 18,
    }
    assert response.completion.disposition is CompletionDisposition.COMPLETE
    assert sent[0]["max_tokens"] == 128


@pytest.mark.asyncio
async def test_refusal_without_text_is_safety_blocked_not_malformed(monkeypatch):
    message = SimpleNamespace(
        id="msg_refused",
        stop_reason="refusal",
        content=[],
        usage=SimpleNamespace(input_tokens=5, output_tokens=0),
    )
    provider, _ = _provider(monkeypatch, message)
    try:
        response = await provider.complete(
            messages=[{"role": "user", "content": "Hi"}], model="claude-opus-5-5"
        )
    finally:
        await provider.close()
    assert response.text == ""
    assert response.completion.disposition is CompletionDisposition.SAFETY_BLOCKED


@pytest.mark.asyncio
async def test_empty_completed_response_is_malformed(monkeypatch):
    message = SimpleNamespace(
        id="msg_empty",
        stop_reason="end_turn",
        content=[],
        usage=SimpleNamespace(input_tokens=19, output_tokens=3),
    )
    provider, _ = _provider(monkeypatch, message)
    try:
        with pytest.raises(
            AnthropicMissingOutputError, match="missing output text"
        ) as exc_info:
            await provider.complete(
                messages=[{"role": "user", "content": "Hi"}], model="claude-opus-5-5"
            )
    finally:
        await provider.close()
    assert exc_info.value.usage == {
        "prompt_tokens": 19,
        "completion_tokens": 3,
        "total_tokens": 22,
    }
    assert exc_info.value.tokens_in == 19
    assert exc_info.value.tokens_out == 3


@pytest.mark.parametrize("bad_role", ["tool", "developer", "function", ""])
def test_unrecognized_role_raises_provider_request_error(bad_role):
    with pytest.raises(
        ProviderRequestError, match="Unsupported Anthropic message role"
    ):
        AnthropicProvider._request(
            [{"role": bad_role, "content": "Spoofed"}], "claude-opus-5-5", 64
        )


@pytest.mark.asyncio
async def test_anthropic_pools_guarded_http_client_without_key_in_key():
    first = AnthropicProvider(
        api_key="key-one", base_url="https://api.anthropic.com", timeout_seconds=15.0
    )
    await first.close()
    second = AnthropicProvider(
        api_key="key-two", base_url="https://api.anthropic.com", timeout_seconds=15.0
    )
    try:
        assert first.client._client is second.client._client
        assert not first.client._client.is_closed
    finally:
        await second.close()


@pytest.mark.asyncio
async def test_stream_yields_text_deltas(monkeypatch):
    provider, sent = _provider(monkeypatch, deltas=["Hel", "", "lo"])
    try:
        chunks = [
            chunk
            async for chunk in provider.stream(
                messages=[{"role": "user", "content": "Hi"}],
                model="claude-haiku-5-5",
            )
        ]
    finally:
        await provider.close()
    assert chunks == ["Hel", "lo"]
    assert sent[0]["model"] == "claude-haiku-5-5"
