"""OpenAI Responses API adapter using the official asynchronous client."""

from __future__ import annotations

import asyncio
import os
from typing import Any, AsyncIterator
import weakref

import httpx

from backend.llm_gateway.completion import (
    CompletionDisposition,
    ProviderCompletion,
    native_reason,
)
from backend.llm_gateway.provider_manifest import provider_model_definition
from backend.llm_gateway.usage_counts import measured_tokens, provider_usage
from backend.llm_gateway.providers.base import LLMProvider, LLMResponse
from backend.llm_gateway.web_grounding import openai_grounding
from backend.security.egress_audit_context import resolve_model_egress_audit
from core.security.egress_guard import (
    EgressDenied,
    EgressPolicy,
    model_async_client,
    model_endpoint_policy,
)

# Event-loop-scoped pool keyed only by (origins, timeout_seconds); API keys are
# sent per request by the SDK and are never stored on the shared HTTP client.
_HTTP_CLIENT_POOLS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[tuple[tuple[str, ...], float], httpx.AsyncClient]
] = weakref.WeakKeyDictionary()


def _acquire_pooled_http_client(
    policy: EgressPolicy, timeout_seconds: float
) -> tuple[httpx.AsyncClient, bool]:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return (
            model_async_client(
                policy,
                timeout=timeout_seconds,
                audit_resolver=resolve_model_egress_audit,
            ),
            False,
        )
    pool = _HTTP_CLIENT_POOLS.setdefault(loop, {})
    key = (policy.origins(), float(timeout_seconds))
    client = pool.get(key)
    if client is None or client.is_closed:
        client = model_async_client(
            policy,
            timeout=timeout_seconds,
            audit_resolver=resolve_model_egress_audit,
        )
        pool[key] = client
    return client, True


class OpenAIMissingOutputError(ValueError):
    """Keep measured usage when OpenAI returns no written answer."""

    def __init__(self, usage: dict[str, int]) -> None:
        super().__init__("Malformed provider response: missing output text")
        self.usage = usage
        tokens_in, tokens_out = measured_tokens(usage)
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out


class OpenAIProvider(LLMProvider):
    provider_type = "openai"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        resolved_key = api_key or os.environ.get("OPENAI_API_KEY")
        if not resolved_key:
            raise ValueError("Missing OPENAI_API_KEY")
        from openai import AsyncOpenAI

        endpoint = (
            base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        )
        self.egress_policy = model_endpoint_policy(
            endpoint, audit_resolver=resolve_model_egress_audit
        )
        http_client, self._pooled_http_client = _acquire_pooled_http_client(
            self.egress_policy, timeout_seconds
        )
        self.client = AsyncOpenAI(
            api_key=resolved_key,
            base_url=endpoint,
            http_client=http_client,
            timeout=timeout_seconds,
            max_retries=0,
        )

    async def _create_response(self, **request: Any) -> Any:
        from openai import APIConnectionError

        try:
            return await self.client.responses.create(**request)
        except APIConnectionError as exc:
            if isinstance(exc.__cause__, EgressDenied):
                raise exc.__cause__ from None
            raise

    @staticmethod
    def _request(
        messages: list[dict[str, Any]],
        model: str,
        temperature: float,
        max_tokens: int,
        web_search: bool = False,
    ) -> dict[str, Any]:
        model_contract = provider_model_definition("openai", model)
        target_model = model_contract.id
        output_budget = max(16, int(max_tokens or 0))
        request: dict[str, Any] = {
            "model": target_model,
            "input": messages,
            "max_output_tokens": output_budget,
        }
        if model_contract.reasoning_effort:
            request["reasoning"] = {"effort": model_contract.reasoning_effort}
        else:
            request["temperature"] = temperature
        if web_search:
            request["tools"] = [{"type": "web_search"}]
        return request

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        web_search: bool = False,
    ) -> LLMResponse:
        request = self._request(
            messages, model, temperature, max_tokens, web_search=web_search
        )
        response = await self._create_response(**request)
        completion = self._completion_metadata(response)
        text = str(getattr(response, "output_text", "") or "")
        usage_object = getattr(response, "usage", None)
        usage = provider_usage(usage_object, "input_tokens", "output_tokens")
        if not text and completion.disposition not in {
            CompletionDisposition.SAFETY_BLOCKED,
            CompletionDisposition.FAILED,
        }:
            raise OpenAIMissingOutputError(usage)
        raw: dict[str, Any] = {"response_id": completion.response_id}
        if web_search:
            raw["web_grounding"] = openai_grounding(response)
        return LLMResponse(
            text=text,
            raw=raw,
            model=request["model"],
            usage=usage,
            completion=completion,
        )

    @staticmethod
    def _completion_metadata(response: Any) -> ProviderCompletion:
        status = native_reason(getattr(response, "status", None))
        incomplete = getattr(response, "incomplete_details", None)
        reason = native_reason(
            getattr(incomplete, "reason", None) if incomplete is not None else None
        )
        if status == "COMPLETED":
            disposition = CompletionDisposition.COMPLETE
        elif status == "INCOMPLETE" and reason in {
            "MAX_OUTPUT_TOKENS",
            "MAX_TOKENS",
        }:
            disposition = CompletionDisposition.LENGTH_LIMITED
        elif status == "INCOMPLETE" and reason in {
            "CONTENT_FILTER",
            "SAFETY",
            "REFUSAL",
        }:
            disposition = CompletionDisposition.SAFETY_BLOCKED
        elif status in {"FAILED", "CANCELLED"}:
            disposition = CompletionDisposition.FAILED
            error = getattr(response, "error", None)
            reason = reason or native_reason(
                getattr(error, "code", None) if error is not None else None
            )
        else:
            disposition = CompletionDisposition.PROVIDER_INCOMPLETE
        return ProviderCompletion(
            disposition=disposition,
            native_reason=reason or status,
            response_id=getattr(response, "id", None),
        )

    async def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        request = self._request(messages, model, temperature, max_tokens)
        stream = await self._create_response(**request, stream=True)
        async for event in stream:
            if getattr(event, "type", "") == "response.output_text.delta":
                delta = str(getattr(event, "delta", "") or "")
                if delta:
                    yield delta

    async def close(self) -> None:
        if not self._pooled_http_client:
            await self.client.close()
