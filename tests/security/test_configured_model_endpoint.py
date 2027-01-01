"""The selected provider's saved endpoint reaches every guarded client."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.security.egress_guard import EgressDenied


@pytest.mark.parametrize(
    ("provider_type", "model", "class_name"),
    [
        ("openai", "gpt-6.3-astra", "OpenAIProvider"),
        ("google", "gemini-4-carbon", "GoogleProvider"),
    ],
)
def test_optional_model_uses_selected_saved_endpoint(
    monkeypatch, provider_type, model, class_name
):
    import models
    from backend.llm_gateway import active_model, providers

    row = SimpleNamespace(
        provider_type=provider_type,
        model_id=model,
        endpoint="http://127.0.0.1:8765/v1",
        get_api_key=lambda: "test-key",
    )
    provider_model = MagicMock()
    provider_model.query.filter_by.return_value.order_by.return_value.all.return_value = [
        row
    ]
    monkeypatch.setattr(models, "LLMProvider", provider_model)
    monkeypatch.setenv("LLM_DEFAULT_PROVIDER", provider_type)
    monkeypatch.setenv("OPENAI_BASE_URL", "https://other.example/v1")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://other.example/v1")
    calls = []

    class FakeProvider:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        async def complete(self, **_kwargs):
            return SimpleNamespace(text="local answer")

        async def close(self):
            pass

    monkeypatch.setattr(providers, class_name, FakeProvider)
    assert active_model.generate_with_active_model("test") == "local answer"
    assert calls[0]["base_url"] == row.endpoint


def test_invalid_saved_endpoint_does_not_fallback_to_environment(monkeypatch):
    import models
    from backend.llm_gateway import active_model

    row = SimpleNamespace(
        provider_type="openai",
        model_id="gpt-6.3-astra",
        endpoint=123,
        get_api_key=lambda: "test-key",
    )
    provider_model = MagicMock()
    provider_model.query.filter_by.return_value.order_by.return_value.all.return_value = [
        row
    ]
    monkeypatch.setattr(models, "LLMProvider", provider_model)
    monkeypatch.setenv("LLM_DEFAULT_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "other-test-key")
    with pytest.raises(EgressDenied, match="endpoint must be text"):
        active_model.generate_with_active_model("test")


def test_google_gateway_passes_selected_saved_endpoint(monkeypatch):
    from backend.llm_gateway import gateway as gateway_module

    provider = SimpleNamespace(
        provider_type="google",
        endpoint="http://127.0.0.1:8765/v1",
        get_api_key=lambda: "test-key",
        timeout_seconds=30,
    )
    factory = MagicMock()
    monkeypatch.setattr(gateway_module, "GoogleProvider", factory)
    gateway = gateway_module.LLMGateway(db_session=MagicMock())
    gateway._create_sdk_provider(provider)
    assert factory.call_args.kwargs["base_url"] == provider.endpoint


def test_google_provider_guard_uses_saved_endpoint(monkeypatch):
    from backend.llm_gateway.providers.google import GoogleProvider

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://other.example/v1")
    provider = GoogleProvider(api_key="test-key", base_url="http://127.0.0.1:8765/v1")
    try:
        assert provider.egress_policy.origins() == ("http://127.0.0.1:8765",)
    finally:
        provider.client.close()


@pytest.mark.parametrize("provider_type", ["openai", "google"])
def test_saved_remote_endpoint_is_refused_in_experimental_mode(
    monkeypatch, provider_type
):
    from backend.llm_gateway.providers.google import GoogleProvider
    from backend.llm_gateway.providers.openai import OpenAIProvider

    monkeypatch.setenv("DLE_EXPERIMENTAL_AIR_GAP", "true")
    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "false")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://127.0.0.1:8765/v1")
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "http://127.0.0.1:8765/v1")
    provider = {"openai": OpenAIProvider, "google": GoogleProvider}[provider_type]
    with pytest.raises(EgressDenied, match="loopback IP"):
        provider(api_key="test-key", base_url="https://remote.example/v1")


def test_google_provider_syncs_env_base_url_with_whitespace(monkeypatch):
    from backend.llm_gateway.providers.google import GoogleProvider

    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "  http://127.0.0.1:8765/v1  ")
    provider = GoogleProvider(api_key="test-key")
    try:
        assert provider.base_url == "http://127.0.0.1:8765/v1"
        assert provider.egress_policy.origins() == ("http://127.0.0.1:8765",)
    finally:
        provider.client.close()


@pytest.mark.asyncio
async def test_google_provider_unwraps_nested_egress_denied():
    from backend.llm_gateway.providers.google import GoogleProvider

    provider = GoogleProvider.__new__(GoogleProvider)
    provider.types = SimpleNamespace(
        Content=lambda **kw: kw,
        Part=SimpleNamespace(from_text=lambda **kw: kw),
        GenerateContentConfig=lambda **kw: kw,
    )

    def _raise_wrapped(**_kwargs):
        try:
            try:
                raise EgressDenied("blocked origin")
            except EgressDenied as inner:
                raise ConnectionError("transport error") from inner
        except ConnectionError as outer:
            raise RuntimeError("sdk failure") from outer

    async def _gen(**kwargs):
        _raise_wrapped(**kwargs)

    provider.client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(
                generate_content=_gen,
                generate_content_stream=_gen,
            )
        )
    )

    with pytest.raises(EgressDenied, match="blocked origin"):
        await provider.complete(
            messages=[{"role": "user", "content": "hi"}],
            model="gemini-4-carbon",
        )

    with pytest.raises(EgressDenied, match="blocked origin"):
        async for _chunk in provider.stream(
            messages=[{"role": "user", "content": "hi"}],
            model="gemini-4-carbon",
        ):
            pass


def test_google_provider_warns_when_temperature_dropped_for_reasoning_model(
    monkeypatch, caplog
):
    import logging

    from backend.llm_gateway.providers import google as google_module

    provider = google_module.GoogleProvider.__new__(google_module.GoogleProvider)
    provider.types = SimpleNamespace(
        Content=lambda **kw: kw,
        Part=SimpleNamespace(from_text=lambda **kw: kw),
        GenerateContentConfig=lambda **kw: kw,
    )
    monkeypatch.setattr(
        google_module,
        "provider_model_definition",
        lambda _provider, model: SimpleNamespace(id=model, reasoning_effort="high"),
    )

    with caplog.at_level(logging.WARNING, logger=google_module.logger.name):
        request = provider._request(
            [{"role": "user", "content": "reason"}],
            model="gemini-4-carbon",
            temperature=0.4,
            max_tokens=128,
        )

    assert "temperature" not in request["config"]
    assert any(
        "Dropping temperature=0.4" in rec.message
        and "reasoning_effort=high" in rec.message
        for rec in caplog.records
    )
