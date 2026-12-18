"""Anthropic Messages API adapter using the official asynchronous client.

The Anthropic Python SDK (2.x) is built on ``httpx2``, so the client gets the
``httpx2`` variant of the egress guard. Requests always stream: current Claude
models accept up to 128K output tokens, and the SDK recommends streaming for
large ``max_tokens`` to stay clear of HTTP timeouts.
"""

from __future__ import annotations

import os
from typing import Any, AsyncIterator

from backend.llm_gateway.completion import (
    CompletionDisposition,
    ProviderCompletion,
    native_reason,
)
from backend.llm_gateway.provider_manifest import provider_model_definition
from backend.llm_gateway.providers.base import LLMProvider, LLMResponse
from backend.llm_gateway.web_grounding import (
    ANTHROPIC_WEB_SEARCH_TOOL,
    anthropic_answer_and_grounding,
    max_searches,
)
from backend.security.egress_audit_context import resolve_model_egress_audit
from core.security.egress_guard import (
    EgressDenied,
    model_async_httpx2_client,
    model_endpoint_policy,
)

DEFAULT_ANTHROPIC_ENDPOINT = "https://api.anthropic.com"


class AnthropicProvider(LLMProvider):
    provider_type = "anthropic"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        resolved_key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not resolved_key:
            raise ValueError("Missing ANTHROPIC_API_KEY")
        from anthropic import AsyncAnthropic

        endpoint = (
            base_url
            or os.environ.get("ANTHROPIC_BASE_URL")
            or DEFAULT_ANTHROPIC_ENDPOINT
        )
        self.egress_policy = model_endpoint_policy(
            endpoint, audit_resolver=resolve_model_egress_audit
        )
        # An explicit api_key stops the SDK from reading credential profiles
        # or federation settings from disk or the environment.
        self.client = AsyncAnthropic(
            api_key=resolved_key,
            base_url=endpoint,
            http_client=model_async_httpx2_client(
                self.egress_policy,
                timeout=timeout_seconds,
                audit_resolver=resolve_model_egress_audit,
            ),
            timeout=timeout_seconds,
            max_retries=0,
        )

    @staticmethod
    def _request(
        messages: list[dict[str, Any]],
        model: str,
        max_tokens: int,
        web_search: bool = False,
    ) -> dict[str, Any]:
        """Build a Messages API request.

        System messages become the top-level ``system`` prompt. Temperature is
        not sent: current Claude models reject sampling parameters, and depth
        is controlled with the manifest's effort level instead.
        """
        model_contract = provider_model_definition("anthropic", model)
        system_parts: list[str] = []
        conversation: list[dict[str, str]] = []
        for message in messages:
            role = str(message.get("role") or "user")
            content = str(message.get("content") or "")
            if role == "system":
                system_parts.append(content)
            elif role == "assistant":
                conversation.append({"role": "assistant", "content": content})
            else:
                conversation.append({"role": "user", "content": content})
        if not conversation or conversation[0]["role"] != "user":
            raise ValueError("Claude requests must start with a user message")
        request: dict[str, Any] = {
            "model": model_contract.id,
            "max_tokens": max(
                model_contract.minimum_output_tokens, int(max_tokens or 0)
            ),
            "messages": conversation,
        }
        if system_parts:
            request["system"] = "\n\n".join(system_parts)
        if model_contract.reasoning_effort:
            request["output_config"] = {"effort": model_contract.reasoning_effort}
        if web_search:
            request["tools"] = [
                {
                    "type": ANTHROPIC_WEB_SEARCH_TOOL,
                    "name": "web_search",
                    "max_uses": max_searches(),
                }
            ]
        return request

    def _stream(self, request: dict[str, Any]) -> Any:
        return self.client.messages.stream(**request)

    @staticmethod
    def _reraise_egress_denial(exc: BaseException) -> None:
        if isinstance(exc.__cause__, EgressDenied):
            raise exc.__cause__ from None

    async def complete(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
        web_search: bool = False,
    ) -> LLMResponse:
        from anthropic import APIConnectionError

        request = self._request(messages, model, max_tokens, web_search=web_search)
        try:
            async with self._stream(request) as stream:
                message = await stream.get_final_message()
        except APIConnectionError as exc:
            self._reraise_egress_denial(exc)
            raise
        completion = self._completion_metadata(message)
        text, grounding = anthropic_answer_and_grounding(
            list(getattr(message, "content", None) or [])
        )
        if not text and completion.disposition not in {
            CompletionDisposition.SAFETY_BLOCKED,
            CompletionDisposition.FAILED,
        }:
            raise ValueError("Malformed provider response: missing output text")
        usage_object = getattr(message, "usage", None)
        prompt_tokens = int(getattr(usage_object, "input_tokens", 0) or 0)
        completion_tokens = int(getattr(usage_object, "output_tokens", 0) or 0)
        usage = {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        }
        raw: dict[str, Any] = {"response_id": completion.response_id}
        if web_search:
            raw["web_grounding"] = grounding
        return LLMResponse(
            text=text,
            raw=raw,
            model=request["model"],
            usage=usage,
            completion=completion,
        )

    @staticmethod
    def _completion_metadata(message: Any) -> ProviderCompletion:
        reason = native_reason(getattr(message, "stop_reason", None))
        if reason in {"END_TURN", "STOP_SEQUENCE"}:
            disposition = CompletionDisposition.COMPLETE
        elif reason in {"MAX_TOKENS", "MODEL_CONTEXT_WINDOW_EXCEEDED"}:
            disposition = CompletionDisposition.LENGTH_LIMITED
        elif reason == "REFUSAL":
            disposition = CompletionDisposition.SAFETY_BLOCKED
        else:
            disposition = CompletionDisposition.PROVIDER_INCOMPLETE
        return ProviderCompletion(
            disposition=disposition,
            native_reason=reason,
            response_id=getattr(message, "id", None),
        )

    async def stream(
        self,
        *,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 1024,
    ) -> AsyncIterator[str]:
        from anthropic import APIConnectionError

        request = self._request(messages, model, max_tokens)
        try:
            async with self._stream(request) as stream:
                async for text in stream.text_stream:
                    if text:
                        yield text
        except APIConnectionError as exc:
            self._reraise_egress_denial(exc)
            raise

    async def close(self) -> None:
        await self.client.close()
