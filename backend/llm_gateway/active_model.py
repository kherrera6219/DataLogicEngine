"""Resolve the user's selected cloud model and run a single completion.

This is the cloud-only replacement for the former local-Ollama path used by
internal steps (DSQP answer generation, defense-supervisor screening). The app
no longer ships local models, so these steps call the user's configured cloud
model — the OpenAI, Google or Anthropic model the operator selected (Google
``gemini-4-carbon`` by default).

Design contract
---------------
- **Best-effort except policy denial.** Returns ``None`` when no cloud provider/key is
  configured or the call fails, so optional DSQP assistance falls back to its
  deterministic behavior.
- **Synchronous.** Callers run inside the async gateway pipeline, so the async
  SDK ``complete()`` is bridged to a sync call (using a worker thread when an
  event loop is already running).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
from contextlib import ExitStack
import contextvars
import logging
import os
from types import SimpleNamespace
from typing import Optional
import uuid

from core.security.egress_guard import EgressDenied, model_endpoint_policy

logger = logging.getLogger(__name__)

DEFAULT_ACTIVE_MODEL_SYNC_TIMEOUT_SECONDS = 130.0

_DEFAULT_ENDPOINTS: dict[str, tuple[str, str]] = {
    "openai": ("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "google": ("GOOGLE_GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/"),
    "anthropic": ("ANTHROPIC_BASE_URL", "https://api.anthropic.com"),
}


def _active_model_sync_timeout() -> float:
    raw = str(os.environ.get("ACTIVE_MODEL_SYNC_TIMEOUT_SECONDS", "") or "").strip()
    if not raw:
        return DEFAULT_ACTIVE_MODEL_SYNC_TIMEOUT_SECONDS
    try:
        parsed = float(raw)
    except ValueError:
        return DEFAULT_ACTIVE_MODEL_SYNC_TIMEOUT_SECONDS
    return parsed if parsed > 0 else DEFAULT_ACTIVE_MODEL_SYNC_TIMEOUT_SECONDS


def _preferred_env_provider() -> str | None:
    """Return the configured env-provider preference, if one is supported."""
    preferred = (
        (os.environ.get("LLM_DEFAULT_PROVIDER") or os.environ.get("AI_PROVIDER") or "")
        .strip()
        .lower()
    )
    from backend.llm_gateway.provider_manifest import PROVIDER_ALIASES

    return PROVIDER_ALIASES.get(preferred)


def _resolve_active_cloud_configuration() -> Optional[tuple[str, str, str, str | None]]:
    """Resolve the active provider and its configured endpoint together.

    Resolution order:
    1. The first active ``LLMProvider`` DB record of a cloud type with a stored
       key (keys saved through Settings).
    2. Environment keys (``OPENAI_API_KEY`` / ``GOOGLE_API_KEY`` /
       ``GEMINI_API_KEY``).

    Returns ``None`` when nothing is configured.
    """
    from backend.llm_gateway.model_defaults import (
        GOOGLE_LATEST_MODEL,
        OPENAI_LATEST_MODEL,
        default_model_for_provider,
    )
    from backend.llm_gateway.provider_manifest import (
        normalize_provider_type,
        validate_provider_model,
    )

    preferred = _preferred_env_provider()

    # 1. DB-configured providers (best-effort, context-safe). An operator
    # default is authoritative for every internal model call, not only the
    # final gateway completion.
    try:
        from models import LLMProvider

        def _query() -> Optional[tuple[str, str, str, str | None]]:
            rows = (
                LLMProvider.query.filter_by(is_active=True)
                .order_by(LLMProvider.priority)
                .all()
            )
            if preferred:
                from backend.llm_gateway.provider_manifest import PROVIDER_ALIASES

                preferred_types = {
                    name
                    for name, canonical in PROVIDER_ALIASES.items()
                    if canonical == preferred
                }
                rows = [
                    row
                    for row in rows
                    if str(getattr(row, "provider_type", "") or "").strip().lower()
                    in preferred_types
                ]
            for row in rows:
                try:
                    ptype = normalize_provider_type(getattr(row, "provider_type", None))
                except ValueError:
                    continue
                try:
                    key = row.get_api_key()
                except (ValueError, TypeError, RuntimeError) as exc:
                    logger.warning(
                        "Active cloud provider key could not be loaded (%s)",
                        type(exc).__name__,
                    )
                    continue
                if not key:
                    continue
                model = validate_provider_model(
                    ptype,
                    str(getattr(row, "model_id", "") or "")
                    or default_model_for_provider(ptype),
                )
                endpoint = getattr(row, "endpoint", None)
                if endpoint is not None and not isinstance(endpoint, str):
                    raise EgressDenied("Configured model endpoint must be text")
                return (ptype, key, model, endpoint)
            return None

        from backend.utils.flask_app import current_flask_app

        try:
            app = current_flask_app()
        except RuntimeError:
            app = None
        if app is not None:
            with app.app_context():
                hit = _query()
        else:
            hit = _query()
        if hit:
            return hit
    except EgressDenied:
        raise
    except (ImportError, RuntimeError, AttributeError, ValueError, OSError) as exc:
        logger.debug("Active cloud model resolution (DB) failed: %s", exc)

    # 2. Environment fallback.
    from backend.llm_gateway.provider_manifest import PROVIDERS

    def _env_key(provider_type: str) -> str | None:
        definition = next(p for p in PROVIDERS if p.id == provider_type)
        return next(
            (
                os.environ[name]
                for name in definition.api_key_environment
                if os.environ.get(name)
            ),
            None,
        )

    providers = {
        "google": ("google", _env_key("google"), GOOGLE_LATEST_MODEL),
        "openai": ("openai", _env_key("openai"), OPENAI_LATEST_MODEL),
        "anthropic": (
            "anthropic",
            _env_key("anthropic"),
            default_model_for_provider("anthropic"),
        ),
    }
    provider_order = [preferred] if preferred else []
    # Gemini is the everyday default; OpenAI and Anthropic are used when one
    # is the only key or when the operator prefers it explicitly.
    provider_order.extend(provider for provider in providers if provider != preferred)
    for provider in provider_order:
        provider_type, api_key, model = providers[provider]
        if api_key:
            return (provider_type, api_key, model, None)
    return None


def resolve_active_cloud_model() -> Optional[tuple[str, str, str]]:
    """Return the established provider, key and model tuple for callers."""
    configured = _resolve_active_cloud_configuration()
    return configured[:3] if configured else None


def _run_coro_sync(coro, *, timeout: float | None = None):
    """Run *coro* to completion from sync code, even inside a running loop."""
    resolved_timeout = _active_model_sync_timeout() if timeout is None else timeout
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        context = contextvars.copy_context()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(context.run, asyncio.run, coro).result(
                timeout=resolved_timeout
            )
    return asyncio.run(coro)


def _resolve_endpoint(provider_type: str, endpoint: str | None) -> str:
    if endpoint:
        return endpoint
    env_var, default = _DEFAULT_ENDPOINTS.get(
        provider_type, ("OPENAI_BASE_URL", "https://api.openai.com/v1")
    )
    return os.environ.get(env_var) or default


def generate_with_active_model(
    prompt: str,
    *,
    system: Optional[str] = None,
    temperature: float = 0.0,
    max_tokens: int = 512,
) -> Optional[str]:
    """Run one completion on the active cloud model via gateway hooks.

    Routes through egress policy verification, circuit breaker admission, and
    provider budget checks. ``EgressDenied`` always propagates loudly.
    """
    resolved = _resolve_active_cloud_configuration()
    if not resolved:
        return None
    provider_type, api_key, model, endpoint = resolved

    from backend.llm_gateway.gateway import get_gateway
    from backend.llm_gateway.provider_budget import (
        AttemptEstimate,
        ProviderBudgetPolicy,
        estimate_messages_tokens,
    )
    from backend.llm_gateway.provider_errors import (
        ProviderFailureClass,
        classify_provider_failure,
    )
    from backend.security.egress_audit_context import resolve_model_egress_audit

    # Enforce egress policy before opening any client or reserving budget.
    resolved_endpoint = _resolve_endpoint(provider_type, endpoint)
    model_endpoint_policy(resolved_endpoint, audit_resolver=resolve_model_egress_audit)

    messages: list[dict[str, str]] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})

    gateway = get_gateway()
    breaker = gateway._get_circuit_breaker(f"{provider_type}:{model}")
    estimated_in = estimate_messages_tokens(messages)
    trace_id = str(uuid.uuid4())
    pseudo_context = SimpleNamespace(
        request=SimpleNamespace(
            mode="standard",
            constraints={},
            user_id=None,
            api_key_id=None,
            session_id=None,
            metadata={},
        ),
        trace_id=trace_id,
        provider_call_count=0,
    )

    budget_policy: ProviderBudgetPolicy | None = None
    reservation_id = None
    try:
        from flask import current_app, has_app_context

        if has_app_context() and "sqlalchemy" in current_app.extensions:
            budget_policy = ProviderBudgetPolicy.for_gateway(gateway)
        else:
            budget_policy = ProviderBudgetPolicy(None)
    except ImportError:
        budget_policy = ProviderBudgetPolicy(None)

    attempt = AttemptEstimate(
        provider_id=None,
        provider_type=provider_type,
        model=model,
        purpose="active_model_helper",
        request_stage="active_model",
        attempt_number=1,
        idempotency_key=f"active-model:{trace_id}",
        tokens_in=estimated_in,
        tokens_out=max(1, int(max_tokens)),
        cost_usd=None,
    )
    decision, reservations = budget_policy.reserve(
        context=pseudo_context, attempts=[attempt]
    )
    if not decision.allowed:
        logger.warning(
            "generate_with_active_model blocked by budget policy: %s", decision.code
        )
        return None
    reservation_id = reservations[0] if reservations else None

    with ExitStack() as stack:
        admission = breaker.acquire_attempt(stack)
        if admission is None:
            budget_policy.cancel(reservation_id)
            logger.warning(
                "generate_with_active_model blocked by open circuit: %s:%s",
                provider_type,
                model,
            )
            return None

        from backend.llm_gateway.providers import (
            AnthropicProvider,
            GoogleProvider,
            OpenAIProvider,
        )

        provider: AnthropicProvider | GoogleProvider | OpenAIProvider
        if provider_type == "google":
            provider = GoogleProvider(api_key=api_key, base_url=endpoint)
        elif provider_type == "anthropic":
            provider = AnthropicProvider(api_key=api_key, base_url=endpoint)
        else:
            provider = OpenAIProvider(api_key=api_key, base_url=endpoint)

        async def _call():
            try:
                return await provider.complete(
                    messages=messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            finally:
                await provider.close()

        try:
            response = _run_coro_sync(_call())
        except EgressDenied:
            budget_policy.cancel(reservation_id)
            raise
        except (
            TimeoutError,
            concurrent.futures.TimeoutError,
            ConnectionError,
            OSError,
            RuntimeError,
            ValueError,
        ) as exc:
            budget_policy.cancel(reservation_id)
            failure = classify_provider_failure(exc)
            if failure.failure_class in {
                ProviderFailureClass.NETWORK,
                ProviderFailureClass.PROVIDER_OUTAGE,
                ProviderFailureClass.TIMEOUT,
            }:
                admission.record_failure()
            logger.warning(
                "generate_with_active_model failed (%s): %s",
                failure.failure_class.value,
                exc,
            )
            return None

        admission.record_success()
        if reservation_id is not None and budget_policy.db is not None:
            from datetime import UTC, datetime
            from sqlalchemy import update
            from models import LLMProviderUsage

            usage = getattr(response, "usage", None) or {}
            tokens_in = usage.get("prompt_tokens")
            tokens_out = usage.get("completion_tokens")
            update_values = {
                "status": "completed",
                "success": True,
                "ended_at": datetime.now(UTC),
            }
            if isinstance(tokens_in, int) and not isinstance(tokens_in, bool):
                update_values["tokens_in"] = max(0, tokens_in)
            if isinstance(tokens_out, int) and not isinstance(tokens_out, bool):
                update_values["tokens_out"] = max(0, tokens_out)
            with budget_policy.db.get_bind().begin() as conn:
                conn.execute(
                    update(LLMProviderUsage)
                    .where(
                        LLMProviderUsage.id == reservation_id,
                        LLMProviderUsage.status == "reserved",
                    )
                    .values(**update_values)
                )
        text = getattr(response, "text", None)
        return text if text else None
