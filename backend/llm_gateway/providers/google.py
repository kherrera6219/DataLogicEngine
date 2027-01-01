"""Google Gemini adapter using the official asynchronous client surface."""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from typing import Any, AsyncIterator
import weakref

from backend.llm_gateway.completion import (
    CompletionDisposition,
    ProviderCompletion,
    native_reason,
)
from backend.llm_gateway.provider_manifest import provider_model_definition
from backend.llm_gateway.usage_counts import measured_tokens, provider_usage
from backend.llm_gateway.providers.base import LLMProvider, LLMResponse
from backend.llm_gateway.web_grounding import google_grounding
from backend.security.egress_audit_context import resolve_model_egress_audit
from core.security.egress_guard import (
    EgressDenied,
    EgressPolicy,
    model_async_client,
    model_endpoint_policy,
    model_sync_client,
)

logger = logging.getLogger(__name__)

# Client pools keyed only by (origins, timeout_seconds); API keys are sent per
# request by the SDK and are never stored on the shared HTTP clients.
_SYNC_POOL_LOCK = threading.Lock()
_SYNC_CLIENT_POOL: dict[tuple[tuple[str, ...], float], Any] = {}
_ASYNC_CLIENT_POOLS: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, dict[tuple[tuple[str, ...], float], Any]
] = weakref.WeakKeyDictionary()


def _acquire_pooled_sync_client(policy: EgressPolicy, timeout_seconds: float) -> Any:
    key = (policy.origins(), float(timeout_seconds))
    with _SYNC_POOL_LOCK:
        client = _SYNC_CLIENT_POOL.get(key)
        if client is None or client.is_closed:
            client = model_sync_client(
                policy,
                timeout=timeout_seconds,
                audit_resolver=resolve_model_egress_audit,
            )
            _SYNC_CLIENT_POOL[key] = client
        return client


def _acquire_pooled_async_client(policy: EgressPolicy, timeout_seconds: float) -> Any:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return model_async_client(
            policy,
            timeout=timeout_seconds,
            audit_resolver=resolve_model_egress_audit,
        )
    pool = _ASYNC_CLIENT_POOLS.setdefault(loop, {})
    key = (policy.origins(), float(timeout_seconds))
    client = pool.get(key)
    if client is None or client.is_closed:
        client = model_async_client(
            policy,
            timeout=timeout_seconds,
            audit_resolver=resolve_model_egress_audit,
        )
        pool[key] = client
    return client


class GoogleMissingOutputError(ValueError):
    """Keep measured usage when Gemini returns no written answer."""

    def __init__(self, usage: dict[str, int]) -> None:
        super().__init__("Malformed provider response: missing output text")
        self.usage = usage
        tokens_in, tokens_out = measured_tokens(usage)
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out


class GoogleProvider(LLMProvider):
    provider_type = "google"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        resolved_key = (
            api_key
            or os.environ.get("GOOGLE_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
        )
        if not resolved_key:
            raise ValueError("Missing GOOGLE_API_KEY/GEMINI_API_KEY")
        from google import genai
        from google.genai import types

        raw_endpoint = (
            base_url
            if base_url is not None
            else (os.environ.get("GOOGLE_GEMINI_BASE_URL") or "").strip()
        )
        endpoint = raw_endpoint or "https://generativelanguage.googleapis.com/"
        self.base_url = endpoint
        self.egress_policy = model_endpoint_policy(
            endpoint, audit_resolver=resolve_model_egress_audit
        )
        self.client = genai.Client(
            api_key=resolved_key,
            vertexai=False,
            http_options=types.HttpOptions(
                base_url=endpoint,
                timeout=int(timeout_seconds * 1000),
                httpx_client=_acquire_pooled_sync_client(
                    self.egress_policy, timeout_seconds
                ),
                httpx_async_client=_acquire_pooled_async_client(
                    self.egress_policy, timeout_seconds
                ),
            ),
        )
        self.types = types

    @staticmethod
    def _reraise_egress_denial(exc: BaseException) -> None:
        """Unwrap and propagate EgressDenied instead of burying it in SDK errors."""
        if isinstance(exc, EgressDenied):
            raise exc
        seen: set[int] = {id(exc)}
        pending: list[BaseException | None] = [exc.__cause__, exc.__context__]
        while pending:
            candidate = pending.pop(0)
            if candidate is None or id(candidate) in seen:
                continue
            if isinstance(candidate, EgressDenied):
                raise candidate from None
            seen.add(id(candidate))
            pending.append(candidate.__cause__)
            pending.append(candidate.__context__)

    def _request(
        self,
        messages: list[dict[str, Any]],
        model: str,
        temperature: float,
        max_tokens: int,
        web_search: bool = False,
    ) -> dict[str, Any]:
        system_parts: list[str] = []
        contents: list[Any] = []
        for message in messages:
            role = str(message.get("role") or "").strip().lower()
            content = str(message.get("content") or "")
            if role == "system":
                system_parts.append(content)
            elif role == "user":
                contents.append(
                    self.types.Content(
                        role="user",
                        parts=[self.types.Part.from_text(text=content)],
                    )
                )
            elif role in {"assistant", "model"}:
                contents.append(
                    self.types.Content(
                        role="model",
                        parts=[self.types.Part.from_text(text=content)],
                    )
                )
            else:
                raise ValueError(f"Unsupported Google message role: {role!r}")
        if not contents:
            raise ValueError("Google requests must include at least one message")
        model_contract = provider_model_definition("google", model)
        config_kwargs: dict[str, Any] = {
            "max_output_tokens": max(1, int(max_tokens or 0)),
            "system_instruction": "\n\n".join(system_parts) or None,
            "tools": (
                [self.types.Tool(google_search=self.types.GoogleSearch())]
                if web_search
                else None
            ),
        }
        if model_contract.reasoning_effort:
            if temperature is not None:
                logger.warning(
                    "Dropping temperature=%r for Google reasoning model %s "
                    "(reasoning_effort=%s)",
                    temperature,
                    model_contract.id,
                    model_contract.reasoning_effort,
                )
        else:
            config_kwargs["temperature"] = temperature
        return {
            "model": model_contract.id,
            "contents": contents,
            "config": self.types.GenerateContentConfig(**config_kwargs),
        }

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
        try:
            response = await self.client.aio.models.generate_content(**request)
        except Exception as exc:
            self._reraise_egress_denial(exc)
            raise
        completion = self._completion_metadata(response)
        try:
            value = getattr(response, "text", None)
            text = value if isinstance(value, str) else ""
        except (AttributeError, ValueError):
            text = ""
        usage_object = getattr(response, "usage_metadata", None)
        usage = provider_usage(
            usage_object,
            "prompt_token_count",
            "candidates_token_count",
            "total_token_count",
        )
        if not text.strip() and completion.disposition not in {
            CompletionDisposition.SAFETY_BLOCKED,
            CompletionDisposition.FAILED,
        }:
            raise GoogleMissingOutputError(usage)
        raw: dict[str, Any] = {"response_id": completion.response_id}
        if web_search:
            raw["web_grounding"] = google_grounding(response, text)
        return LLMResponse(
            text=text,
            raw=raw,
            model=request["model"],
            usage=usage,
            completion=completion,
        )

    @staticmethod
    def _completion_metadata(response: Any) -> ProviderCompletion:
        candidates = getattr(response, "candidates", None) or []
        finish_reason = native_reason(
            getattr(candidates[0], "finish_reason", None) if candidates else None
        )
        prompt_feedback = getattr(response, "prompt_feedback", None)
        block_reason = native_reason(
            getattr(prompt_feedback, "block_reason", None)
            if prompt_feedback is not None
            else None
        )
        reason = block_reason or finish_reason
        safety_reasons = {
            "SAFETY",
            "BLOCKLIST",
            "PROHIBITED_CONTENT",
            "SPII",
            "RECITATION",
        }
        if reason == "STOP":
            disposition = CompletionDisposition.COMPLETE
        elif reason in {"MAX_TOKENS", "MAX_OUTPUT_TOKENS"}:
            disposition = CompletionDisposition.LENGTH_LIMITED
        elif reason in safety_reasons:
            disposition = CompletionDisposition.SAFETY_BLOCKED
        else:
            disposition = CompletionDisposition.PROVIDER_INCOMPLETE
        return ProviderCompletion(
            disposition=disposition,
            native_reason=reason,
            response_id=getattr(response, "response_id", None),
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
        try:
            stream = await self.client.aio.models.generate_content_stream(**request)
            async for chunk in stream:
                text = str(getattr(chunk, "text", "") or "")
                if text:
                    yield text
        except Exception as exc:
            self._reraise_egress_denial(exc)
            raise

    async def close(self) -> None:
        await self.client.aio.aclose()
