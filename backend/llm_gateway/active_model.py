"""Resolve the user's selected cloud model and run a single completion.

This is the cloud-only replacement for the former local-Ollama path used by
internal steps (DSQP answer generation, defense-supervisor screening). The app
no longer ships local models, so these steps call the user's configured cloud
model — OpenAI ``gpt-6.3-astra`` or Google ``gemini-4-carbon``.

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
import contextvars
import logging
import os
from typing import Optional

from core.security.egress_guard import EgressDenied

logger = logging.getLogger(__name__)

_CLOUD_TYPES: tuple[str, ...] = ("openai", "google")


def _preferred_env_provider() -> str | None:
    """Return the configured env-provider preference, if one is supported."""
    preferred = (
        (os.environ.get("LLM_DEFAULT_PROVIDER") or os.environ.get("AI_PROVIDER") or "")
        .strip()
        .lower()
    )
    if preferred == "gemini":
        preferred = "google"
    return preferred if preferred in {"openai", "google"} else None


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
                preferred_types = {preferred}
                if preferred == "google":
                    preferred_types.add("gemini")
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
                except Exception:  # noqa: BLE001
                    key = None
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
    except Exception as exc:  # noqa: BLE001
        logger.debug("Active cloud model resolution (DB) failed: %s", exc)

    # 2. Environment fallback.
    google_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    openai_key = os.environ.get("OPENAI_API_KEY")
    providers = {
        "openai": ("openai", openai_key, OPENAI_LATEST_MODEL),
        "google": ("google", google_key, GOOGLE_LATEST_MODEL),
    }
    provider_order = [preferred] if preferred else []
    # Gemini is the everyday default; OpenAI is used when it is the only key
    # or when the operator prefers it explicitly.
    provider_order.extend(
        provider for provider in ("google", "openai") if provider != preferred
    )
    for provider in provider_order:
        provider_type, api_key, model = providers[provider]
        if api_key:
            return (provider_type, api_key, model, None)
    return None


def resolve_active_cloud_model() -> Optional[tuple[str, str, str]]:
    """Return the established provider, key and model tuple for callers."""
    configured = _resolve_active_cloud_configuration()
    return configured[:3] if configured else None


def _run_coro_sync(coro):
    """Run *coro* to completion from sync code, even inside a running loop."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None and loop.is_running():
        context = contextvars.copy_context()
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(context.run, asyncio.run, coro).result()
    return asyncio.run(coro)


def generate_with_active_model(
    prompt: str,
    *,
    system: Optional[str] = None,
    temperature: float = 0.0,
    max_tokens: int = 512,
) -> Optional[str]:
    """Run one completion on the active cloud model. Returns text or ``None``.

    Policy denials propagate; other resolution/SDK/network failures return
    ``None`` so the caller can fall back to its deterministic path.
    """
    resolved = _resolve_active_cloud_configuration()
    if not resolved:
        return None
    provider_type, api_key, model, endpoint = resolved

    try:
        from backend.llm_gateway.providers import GoogleProvider, OpenAIProvider

        provider: GoogleProvider | OpenAIProvider
        if provider_type == "google":
            provider = GoogleProvider(api_key=api_key, base_url=endpoint)
        else:
            provider = OpenAIProvider(api_key=api_key, base_url=endpoint)

        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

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

        response = _run_coro_sync(_call())
        text = getattr(response, "text", None)
        return text if text else None
    except EgressDenied:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.debug("generate_with_active_model failed: %s", exc)
        return None
