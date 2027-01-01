# ruff: noqa: E402
"""Provider boundary and compatibility adapter for governed execution.

The backend-owned :class:`GovernedExecutionOrchestrator` is the only product
request pipeline. This module owns provider selection, bounded calls, usage, and
the legacy ``GatewayRequest``/``GatewayResponse`` transport adapter.
"""

import asyncio
from contextlib import ExitStack
from contextvars import ContextVar
from threading import Lock
from backend.llm_gateway.score_fields import measured_score
import logging
import math
import os
import uuid
from datetime import datetime, UTC, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator, Optional
from dataclasses import dataclass, field
from sqlalchemy import update
from backend.llm_gateway.provider_budget import ProviderBudgetPolicy
from sqlalchemy.exc import SQLAlchemyError

from models import LLMProvider, LLMProviderUsage, ChatSession, ChatMessage

if TYPE_CHECKING:
    from backend.governed_execution.contracts import GovernedRequest
from backend.llm_gateway.completion import (
    CompletionDisposition,
    ProviderCompletion,
)
from backend.utils.error_normalization import normalize_public_error_message
from backend.llm_gateway.governance import AIGovernanceEngine
from backend.llm_gateway.model_defaults import (
    default_model_for_provider,
)
from backend.llm_gateway.provider_errors import (
    classify_provider_failure,
    gateway_failure_http_status,
)
from backend.llm_gateway.provider_manifest import (
    PROVIDER_ALIASES,
    PROVIDERS,
    normalize_provider_type,
    provider_definition,
    validate_provider_model,
)
from backend.llm_gateway.providers import (
    AnthropicProvider,
    GoogleProvider,
    OpenAIProvider,
)
from backend.llm_gateway.providers.anthropic import AnthropicMissingOutputError
from backend.llm_gateway.providers.google import GoogleMissingOutputError
from backend.llm_gateway.providers.openai import OpenAIMissingOutputError
from backend.runtime.metrics import GATEWAY_PROMETHEUS_METRICS

logger = logging.getLogger(__name__)

# Reasoning models (Gemini 4, GPT-6, Claude) routinely take 30-90s on governed
# prompts. Gemini enforces this value server-side via X-Server-Timeout and
# answers 504 when it expires, so it must cover a full reasoning turn.
DEFAULT_PROVIDER_TIMEOUT_SECONDS = 120
# Keep HTTP/socket timeouts strictly above the application provider timeout so
# asyncio.wait_for owns timeout handling instead of premature socket resets.
PROVIDER_SOCKET_TIMEOUT_HEADROOM_SECONDS = 15.0
MODE_RETRY_CAPS: dict[str, int] = {
    "standard": 1,
    "enhanced": 2,
    "local_review": 0,
}


def _missing_output_failure(usage: dict[str, Any]) -> dict[str, Any]:
    error = "Malformed provider response: missing output text"
    failure = classify_provider_failure(error)
    return {
        "ok": False,
        "error": error,
        "error_class": "empty_answer",
        "retryable": failure.retryable,
        "usage": usage,
        "failure": failure.to_dict(),
    }


@dataclass
class GatewayRequest:
    """Incoming gateway request."""

    messages: list[dict[str, Any]]
    provider: Optional[str] = None
    model: Optional[str] = None
    mode: str = "chat"  # chat, explain, trace
    constraints: dict[str, Any] = field(default_factory=dict)
    run_ukg_pipeline: bool = True
    temperature: float = 0.7
    max_tokens: Optional[int] = None
    user_id: Optional[int] = None
    session_id: Optional[str] = None
    api_key_id: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)  # For 17-axis coordinate hints


def cited_sources(answer: str, evidence: list[Any]) -> list[dict[str, Any]]:
    """List the sources the released answer actually cites, in label order.

    Web sources carry their link and are marked ``provider_reported`` with
    ``independently_verified: False``; local sources leave that field null.
    """

    text = str(answer or "")
    sources: list[dict[str, Any]] = []
    for item in evidence or []:
        label = str(getattr(item, "citation_label", "") or "")
        if not label or f"[{label}]" not in text:
            continue
        locator = getattr(item, "locator", None) or {}
        metadata = getattr(item, "metadata", None) or {}
        sources.append(
            {
                "label": label,
                "title": getattr(item, "title", None),
                "url": locator.get("url") if isinstance(locator, dict) else None,
                "source_type": getattr(item, "source_type", None),
                "source_id": getattr(item, "source_id", None),
                "provider_reported": bool(metadata.get("provider_reported", False)),
                "independently_verified": metadata.get("independently_verified"),
            }
        )
    return sources


@dataclass
class GatewayResponse:
    """Gateway response with UKG enhancements."""

    content: str
    run_id: str
    provider_used: str
    model_used: str
    usage: dict[str, Any]
    completion: Optional[dict[str, Any]] = None
    mode: Optional[str] = None
    confidence_display: Optional[dict[str, Any]] = None
    provider_call_budget: Optional[dict[str, Any]] = None
    ok: bool = True
    # UKG enhancements
    coordinate: Any = None
    tier: Optional[str] = None
    layers: Optional[list[str]] = None
    trace: Optional[list[dict]] = None
    explainability: Optional[dict] = None
    confidence: Optional[float] = None
    confidence_measurement: Optional[dict[str, Any]] = None
    convergence: Optional[dict[str, Any]] = None
    claims: list[dict[str, Any]] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    validators: list[dict[str, Any]] = field(default_factory=list)
    evidence_count: int = 0
    sources: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: Optional[str] = None
    meta: dict[str, Any] = field(default_factory=dict)
    contract_version: str = "governed.v1"
    status: str = "completed"
    failure: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class ChatMessagePersistenceResult:
    """Typed result that distinguishes transcript failure from success."""

    ok: bool
    code: str
    session_id: Optional[str] = None
    message_id: Optional[str] = None
    run_id: Optional[str] = None
    rag_status: str = "not_attempted"


@dataclass
class _CircuitAttempt:
    """One admitted provider attempt. The breaker serializes its settlement."""

    breaker: "CircuitBreaker"
    generation: int
    probing: bool
    settled: bool = False

    def record_success(self) -> None:
        self.breaker._finish(self, True)

    def record_failure(self) -> None:
        self.breaker._finish(self, False)

    def abandon(self) -> None:
        self.breaker._finish(self, None)


_CB_ADMIT_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local recovery = tonumber(ARGV[2])
local state = redis.call('HGET', key, 'state') or 'CLOSED'
local gen = tonumber(redis.call('HGET', key, 'generation') or '0')
local opened_at = tonumber(redis.call('HGET', key, 'opened_at') or '0')
if state == 'CLOSED' then
  return {1, 'CLOSED', gen, 0}
end
if state == 'OPEN' and (now - opened_at) > recovery then
  redis.call('HSET', key, 'state', 'HALF_OPEN')
  redis.call('EXPIRE', key, math.max(recovery * 2, 10))
  return {1, 'HALF_OPEN', gen, 1}
end
return {0, state, gen, 0}
"""

_CB_FINISH_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local recovery = tonumber(ARGV[2])
local threshold = tonumber(ARGV[3])
local outcome = ARGV[4]
local attempt_gen = tonumber(ARGV[5])
local has_attempt = tonumber(ARGV[6])
local probing = tonumber(ARGV[7])
local state = redis.call('HGET', key, 'state') or 'CLOSED'
local gen = tonumber(redis.call('HGET', key, 'generation') or '0')
local failures = tonumber(redis.call('HGET', key, 'failures') or '0')
local ttl = math.max(recovery * 2, 10)
if has_attempt == 0 then
  if state ~= 'CLOSED' then
    return {state, failures, gen}
  end
else
  if attempt_gen ~= gen then
    return {state, failures, gen}
  end
  if outcome == 'abandon' and probing == 0 then
    return {state, failures, gen}
  end
end
if outcome == 'success' then
  if state == 'HALF_OPEN' then
    gen = gen + 1
  end
  redis.call('HSET', key, 'state', 'CLOSED', 'failures', 0, 'generation', gen, 'opened_at', 0)
  redis.call('EXPIRE', key, ttl)
  return {'CLOSED', 0, gen}
end
if outcome == 'failure' then
  failures = failures + 1
end
redis.call('HSET', key, 'failures', failures, 'opened_at', now)
if state == 'HALF_OPEN' or failures >= threshold then
  gen = gen + 1
  state = 'OPEN'
  redis.call('HSET', key, 'state', 'OPEN', 'generation', gen)
end
redis.call('EXPIRE', key, ttl)
return {state, failures, gen}
"""

_CB_REDIS_FALLBACK_ERRORS = (OSError, RuntimeError, ValueError, TypeError)


class CircuitBreaker:
    """Reject late outcomes from before an outage or an earlier recovery probe.

    Optionally backs state with atomic Redis TTL Lua scripts when a Redis client
    is provided, falling back cleanly to local thread-safe state if Redis is
    unconfigured or unreachable.
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: int = 60,
        *,
        redis_client: Any = None,
        key_prefix: str = "dle:cb",
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.failures = 0
        self.state = "CLOSED"
        self.last_failure_time: Optional[datetime] = None
        self._lock = Lock()
        self._generation = 0
        self._redis = redis_client
        self._redis_key = f"{str(key_prefix).strip() or 'dle:cb'}:{name}"
        self._last_redis_error: Optional[str] = None
        self._legacy_attempt: ContextVar[_CircuitAttempt | None] = ContextVar(
            "legacy_circuit_attempt", default=None
        )
        self._legacy_probe: _CircuitAttempt | None = None

    @property
    def backend_mode(self) -> str:
        """Report whether the breaker is local-only, Redis-backed, or in fallback."""
        if self._redis is None:
            return "local"
        if self._last_redis_error is not None:
            return "local_fallback"
        return "redis"

    @property
    def last_redis_error(self) -> Optional[str]:
        return self._last_redis_error

    def _redis_admit(self) -> tuple[bool, _CircuitAttempt | None]:
        if self._redis is None:
            return False, None
        now_ts = datetime.now(UTC).timestamp()
        try:
            allowed_raw, state_raw, gen_raw, probing_raw = self._redis.eval(
                _CB_ADMIT_LUA,
                1,
                self._redis_key,
                now_ts,
                self.recovery_timeout,
            )
            state_str = (
                state_raw.decode("utf-8")
                if isinstance(state_raw, bytes)
                else str(state_raw)
            )
            self.state = state_str
            self._generation = int(gen_raw)
            self._last_redis_error = None
            if not int(allowed_raw):
                return True, None
            return True, _CircuitAttempt(self, self._generation, bool(int(probing_raw)))
        except _CB_REDIS_FALLBACK_ERRORS as exc:
            self._last_redis_error = type(exc).__name__
            logger.warning(
                "CircuitBreaker Redis admit failed for %s (%s); using local state",
                self.name,
                self._last_redis_error,
            )
            return False, None

    def _redis_finish(
        self, attempt: _CircuitAttempt | None, success: bool | None
    ) -> bool:
        if self._redis is None:
            return False
        outcome = (
            "success" if success else ("failure" if success is False else "abandon")
        )
        now_ts = datetime.now(UTC).timestamp()
        try:
            state_raw, failures_raw, gen_raw = self._redis.eval(
                _CB_FINISH_LUA,
                1,
                self._redis_key,
                now_ts,
                self.recovery_timeout,
                self.failure_threshold,
                outcome,
                attempt.generation if attempt is not None else 0,
                1 if attempt is not None else 0,
                1 if (attempt is not None and attempt.probing) else 0,
            )
            state_str = (
                state_raw.decode("utf-8")
                if isinstance(state_raw, bytes)
                else str(state_raw)
            )
            prev_state = self.state
            self.state = state_str
            self.failures = int(failures_raw)
            self._generation = int(gen_raw)
            if outcome == "failure":
                self.last_failure_time = datetime.now(UTC)
            elif outcome == "success":
                self.last_failure_time = None
            self._last_redis_error = None
            if self.state == "OPEN" and prev_state != "OPEN":
                logger.error("Provider circuit opened")
            GATEWAY_PROMETHEUS_METRICS.set_circuit_breaker_state(self.name, self.state)
            return True
        except _CB_REDIS_FALLBACK_ERRORS as exc:
            self._last_redis_error = type(exc).__name__
            logger.warning(
                "CircuitBreaker Redis finish failed for %s (%s); using local state",
                self.name,
                self._last_redis_error,
            )
            return False

    def acquire_attempt(self, stack: ExitStack) -> _CircuitAttempt | None:
        """Admit one call and attach cleanup to that exact attempt."""
        with self._lock:
            attempt = self._admit()
            if attempt is not None:
                stack.callback(attempt.abandon)
            return attempt

    def _admit(self) -> _CircuitAttempt | None:
        handled, redis_attempt = self._redis_admit()
        if handled:
            return redis_attempt
        if self.state == "CLOSED":
            return _CircuitAttempt(self, self._generation, False)
        if (
            self.state == "OPEN"
            and self.last_failure_time
            and (datetime.now(UTC) - self.last_failure_time).total_seconds()
            > self.recovery_timeout
        ):
            self.state = "HALF_OPEN"
            return _CircuitAttempt(self, self._generation, True)
        return None

    def _finish(self, attempt: _CircuitAttempt | None, success: bool | None) -> None:
        with self._lock:
            if attempt is not None:
                if attempt.settled:
                    return
                attempt.settled = True
                if attempt is self._legacy_probe:
                    self._legacy_probe = None
                if success is None and not attempt.probing:
                    return
            if self._redis_finish(attempt, success):
                return
            if attempt is None:
                # Legacy callers can report a failure without a prior admission.
                # They cannot resolve an outage or take over a leased probe.
                if self.state != "CLOSED":
                    return
            else:
                if attempt.generation != self._generation:
                    return
                if success is None and not attempt.probing:
                    return
            if success:
                if self.state == "HALF_OPEN":
                    self._generation += 1
                self.failures = 0
                self.state = "CLOSED"
                GATEWAY_PROMETHEUS_METRICS.set_circuit_breaker_state(
                    self.name, self.state
                )
                return
            if success is False:
                self.failures += 1
            self.last_failure_time = datetime.now(UTC)
            if self.state == "HALF_OPEN" or self.failures >= self.failure_threshold:
                self._generation += 1
                self.state = "OPEN"
                logger.error("Provider circuit opened")
            GATEWAY_PROMETHEUS_METRICS.set_circuit_breaker_state(self.name, self.state)

    # Boolean admission is retained for existing synchronous callers. Governed
    # execution always holds an explicit attempt, including across awaits.
    def can_execute(self) -> bool:
        with self._lock:
            attempt = self._admit()
            if attempt is None:
                return False
            self._legacy_attempt.set(attempt)
            if attempt.probing:
                self._legacy_probe = attempt
            return True

    def register_probe_cleanup(self, stack: ExitStack) -> bool:
        with self._lock:
            if self._legacy_probe is None:
                return False
            stack.callback(self._legacy_probe.abandon)
            return True

    def record_success(self) -> None:
        self._finish(self._legacy_attempt.get(), True)
        self._legacy_attempt.set(None)

    def record_failure(self) -> None:
        self._finish(self._legacy_attempt.get(), False)
        self._legacy_attempt.set(None)


class NetworkState:
    """Cached local-first provider reachability state for desktop/VM status."""

    _last_checked: Optional[datetime] = None
    _last_result: dict[str, Any] = {}
    _ttl_seconds = 30

    @classmethod
    def check(cls, *, force: bool = False) -> dict[str, Any]:
        now = datetime.now(UTC)
        if (
            not force
            and cls._last_checked is not None
            and now - cls._last_checked < timedelta(seconds=cls._ttl_seconds)
            and cls._last_result
        ):
            return dict(cls._last_result)

        providers = cls._configured_providers()
        # A stored key proves configuration, not reachability or entitlement.
        # Only the explicit provider-test path may promote this to available.
        state = "CONFIGURED" if providers else "OFFLINE"
        active_provider = providers[0] if providers else None
        cls._last_checked = now
        cls._last_result = {
            "state": state,
            "last_checked": now.isoformat(),
            "active_provider": active_provider,
            "provider_status": "stored" if providers else "not_configured",
            "details": {
                "configured_providers": providers,
                "ttl_seconds": cls._ttl_seconds,
            },
        }
        return dict(cls._last_result)

    @staticmethod
    def _configured_providers() -> list[str]:
        providers: list[str] = []
        for provider in PROVIDERS:
            if any(
                os.environ.get(env_name) for env_name in provider.api_key_environment
            ):
                providers.append(provider.id)

        # Also count providers configured in the database (keys saved through the
        # Settings UI). Without this the desktop app reports OFFLINE even after a
        # user saves an API key, because no matching *_API_KEY env var is present.
        for provider_type in NetworkState._db_configured_provider_types():
            if provider_type not in providers:
                providers.append(provider_type)
        return providers

    @staticmethod
    def _db_configured_provider_types() -> list[str]:
        """Active LLM provider types that have a stored API key, from the DB.

        Best-effort and context-safe: may be called outside a Flask request, so it
        pushes an app context when one is available and never raises.
        """

        def _query() -> list[str]:
            rows = LLMProvider.query.filter_by(is_active=True).all()
            types: list[str] = []
            for row in rows:
                if getattr(row, "api_key_encrypted", None):
                    provider_type = (
                        str(getattr(row, "provider_type", "") or "").strip().lower()
                    )
                    try:
                        provider_type = normalize_provider_type(provider_type)
                    except ValueError:
                        continue
                    if provider_type not in types:
                        types.append(provider_type)
            return types

        try:
            from backend.utils.flask_app import current_flask_app

            try:
                app = current_flask_app()
            except RuntimeError:
                app = None
            if app is not None:
                with app.app_context():
                    return _query()
            return _query()
        except Exception as exc:  # pragma: no cover - defensive, status path only
            logger.debug("DB provider status lookup failed: %s", exc)
            return []


_default_orchestrator_factory: Any = None


def register_orchestrator_factory(factory: Any) -> None:
    """Register GovernedExecutionOrchestrator factory without a static cycle."""
    global _default_orchestrator_factory
    _default_orchestrator_factory = factory


class LLMGateway:
    """
    Main gateway class that routes requests through UKG SDK.
    """

    # Class-level circuit breaker state
    _breaker_registry_lock = Lock()
    _circuit_breakers: dict[str, CircuitBreaker] = {}
    _last_quad_analysis_status: dict[str, Any] = {
        "pod_count": 0,
        "collective_confidence": 0.0,
        "mode": "idle",
        "status": "idle",
    }

    def __init__(self, db_session=None):
        self.db = db_session
        self._overlays: dict[str, Any] = {}
        self._governance = AIGovernanceEngine(db_session)

    def _get_circuit_breaker(self, provider_id: str) -> CircuitBreaker:
        with self._breaker_registry_lock:
            if provider_id not in self._circuit_breakers:
                redis_client = getattr(self, "_redis_client", None)
                if redis_client is None:
                    try:
                        from flask import current_app, has_app_context

                        if has_app_context():
                            redis_client = current_app.extensions.get(
                                "dle_redis_client"
                            )
                    except (ImportError, RuntimeError):
                        redis_client = None
                self._circuit_breakers[provider_id] = CircuitBreaker(
                    provider_id, redis_client=redis_client
                )
            return self._circuit_breakers[provider_id]

    @classmethod
    def get_quad_analysis_status(cls) -> dict[str, Any]:
        """Return the latest compact quad-analysis status for desktop IPC."""
        return dict(cls._last_quad_analysis_status)

    @staticmethod
    def _normalize_allowlist(values: Any) -> set[str]:
        """Normalize policy allowlists to lower-case sets."""
        if isinstance(values, str):
            values = [values]
        if not isinstance(values, (list, tuple, set)):
            return set()

        normalized: set[str] = set()
        for value in values:
            if value is None:
                continue
            text = str(value).strip().lower()
            if text:
                normalized.add(text)
        return normalized

    def _provider_matches_policy(
        self, provider: Any, allowed_provider_types: set[str]
    ) -> bool:
        """Return True when provider matches the allowed provider policy."""
        provider_type = (
            str(getattr(provider, "provider_type", "") or "").strip().lower()
        )
        provider_name = str(getattr(provider, "name", "") or "").strip().lower()
        provider_family = provider_name.split("-", 1)[0] if provider_name else ""

        return (
            provider_type in allowed_provider_types
            or provider_name in allowed_provider_types
            or provider_family in allowed_provider_types
        )

    @staticmethod
    def _desktop_local_first_enabled() -> bool:
        """Return True when the gateway should prefer local desktop fallback behavior."""
        return os.environ.get("IS_DESKTOP_APP", "false").lower() in {
            "1",
            "true",
            "yes",
            "on",
        }

    @staticmethod
    def _has_active_cloud_providers() -> bool:
        """Return True when at least one T4/T5 cloud provider is active in the DB.

        The user's explicit act of saving a Google or OpenAI API key via Settings
        is the gate for cloud escalation — no separate feature-flag is needed.
        Both ``is_active=True`` AND a stored ``api_key_encrypted`` are required so
        that empty stub provider records never accidentally unlock cloud routing.
        """
        _CLOUD_TYPES: frozenset[str] = frozenset(PROVIDER_ALIASES)

        def _query() -> bool:
            rows = LLMProvider.query.filter_by(is_active=True).all()
            for row in rows:
                pt = str(getattr(row, "provider_type", "") or "").strip().lower()
                if pt in _CLOUD_TYPES and getattr(row, "api_key_encrypted", None):
                    return True
            return False

        try:
            from backend.utils.flask_app import current_flask_app

            try:
                app = current_flask_app()
            except RuntimeError:
                app = None
            if app is not None:
                with app.app_context():
                    return _query()
            return _query()
        except Exception as exc:
            logger.debug("Cloud provider check failed (non-fatal): %s", exc)
            return False

    @staticmethod
    def _resolve_model(
        request: GatewayRequest, provider_record: Optional[LLMProvider]
    ) -> str:
        provider_type = normalize_provider_type(
            str(getattr(provider_record, "provider_type", "") or request.provider or "")
        )
        selected_model = request.model
        if (
            not selected_model
            and provider_record
            and getattr(provider_record, "model_id", None)
        ):
            selected_model = str(provider_record.model_id)
        return validate_provider_model(provider_type, selected_model)

    @staticmethod
    def _positive_int(
        value: Any, default: int, minimum: int = 1, maximum: int = 60
    ) -> int:
        """Parse bounded positive integer with sane defaults."""
        if isinstance(value, bool):
            return default
        if not isinstance(value, (int, str)):
            return default
        try:
            parsed = int(str(value).strip())
        except (TypeError, ValueError):
            return default
        if parsed < minimum:
            return default
        return min(parsed, maximum)

    @staticmethod
    def _preferred_env_provider() -> str | None:
        """Return a supported provider preference for env-only fallback routing."""
        preferred = (
            (
                os.environ.get("LLM_DEFAULT_PROVIDER")
                or os.environ.get("AI_PROVIDER")
                or ""
            )
            .strip()
            .lower()
        )
        return PROVIDER_ALIASES.get(preferred)

    @staticmethod
    def _env_provider_sort_key(provider_record: Any) -> tuple[int, int, int]:
        preferred = LLMGateway._preferred_env_provider()
        provider_type = (
            str(getattr(provider_record, "provider_type", "") or "").strip().lower()
        )
        provider_type = PROVIDER_ALIASES.get(provider_type, provider_type)
        priority = getattr(provider_record, "priority", 10)
        # On equal priority Gemini wins: it is the everyday default provider.
        return (
            0 if preferred and provider_type == preferred else 1,
            priority,
            0 if provider_type == "google" else 1,
        )

    @staticmethod
    def _runtime_data_root() -> Path:
        """Return a writable runtime data root for desktop/packaged execution."""
        settings_path = os.environ.get("DATALOGIC_STORAGE_SETTINGS_PATH")
        if settings_path:
            return Path(settings_path).expanduser().resolve().parent
        return Path.cwd()

    def _provider_timeout_seconds(self, provider_record: Any) -> int:
        env_default = self._positive_int(
            os.environ.get("LLM_PROVIDER_TIMEOUT_SECONDS"),
            DEFAULT_PROVIDER_TIMEOUT_SECONDS,
            minimum=1,
            maximum=300,
        )
        return self._positive_int(
            getattr(provider_record, "timeout_seconds", None),
            env_default,
            minimum=1,
            maximum=300,
        )

    def _provider_client_timeout_seconds(self, provider_record: Any) -> float:
        """Return HTTP/socket timeout strictly above the application timeout."""
        return (
            float(self._provider_timeout_seconds(provider_record))
            + PROVIDER_SOCKET_TIMEOUT_HEADROOM_SECONDS
        )

    @staticmethod
    def _clamp_retry_budget(value: int, cap: int, *, label: str) -> int:
        if value > cap:
            logger.warning(
                "LLM_PROVIDER_MAX_RETRIES=%d exceeds %s cap=%d; clamping",
                value,
                label,
                cap,
            )
            return cap
        return max(0, value)

    def _provider_max_retries(self, provider_record: Any) -> int:
        raw_env = os.environ.get("LLM_PROVIDER_MAX_RETRIES")
        raw = getattr(provider_record, "max_retries", None)
        if raw is None and raw_env is not None:
            parsed_env = self._positive_int(raw_env, 2, minimum=1, maximum=100)
            return self._clamp_retry_budget(
                parsed_env, MODE_RETRY_CAPS["enhanced"], label="enhanced"
            )
        env_default = self._positive_int(raw_env, 2, minimum=1, maximum=10)
        return self._positive_int(raw, env_default, minimum=1, maximum=10)

    def effective_retry_budget(
        self, provider_record: Any, mode: Any = "standard"
    ) -> int:
        """Return locked retry budget clamped to mode cap (standard=1, enhanced=2)."""
        mode_value = str(getattr(mode, "value", mode) or "standard").strip().lower()
        cap = MODE_RETRY_CAPS.get(mode_value, MODE_RETRY_CAPS["standard"])
        configured = self._provider_max_retries(provider_record)
        return self._clamp_retry_budget(configured, cap, label=f"mode={mode_value}")

    @staticmethod
    def _is_rate_limit_error(error: Optional[str]) -> bool:
        """Return True when the provider error is a rate-limit / quota signal (HTTP 429).

        Rate limiting is NOT a provider failure — the provider is healthy, just
        throttling.  Callers use this to skip circuit-breaker accounting and to
        surface the error directly to the client instead of queuing offline.
        """
        if not error:
            return False
        lowered = str(error).lower()
        return any(
            m in lowered
            for m in (
                "429",
                "rate limit",
                "rate_limit",
                "quota exceeded",
                "insufficient_quota",
                "billing",
            )
        )

    @staticmethod
    def _is_retryable_error(error: Optional[str]) -> bool:
        """Classify retryable failures for provider failover attempts.

        Rate-limit errors (429) are intentionally excluded: they are handled
        separately by _is_rate_limit_error and should never be retried with a
        short backoff (the rate-limit window resets on the provider's side, not
        after a few milliseconds of sleep).
        """
        if not error or LLMGateway._is_rate_limit_error(error):
            return False

        lowered = str(error).lower()
        non_retryable_markers = (
            "401",
            "403",
            "invalid api key",
            "authentication",
            "unauthorized",
            "forbidden",
            "not allowed",
            "unsupported model",
            "invalid request",
        )
        if any(marker in lowered for marker in non_retryable_markers):
            return False

        retryable_markers = (
            "timeout",
            "timed out",
            "500",
            "502",
            "503",
            "504",
            "temporar",
            "connection reset",
            "connection aborted",
            "network",
            "service unavailable",
        )
        if any(marker in lowered for marker in retryable_markers):
            return True

        # Unknown errors fail closed. Retrying them can duplicate non-idempotent
        # work and masks contract/provider bugs as transient network incidents.
        return False

    @staticmethod
    async def _retry_backoff_sleep(attempt: int) -> None:
        import random

        sleep_time = (2**attempt) + random.uniform(0, 1)
        await asyncio.sleep(sleep_time)

    @staticmethod
    def _public_error_message(error: Optional[str]) -> str:
        """Return a safe, normalized API error message."""
        return normalize_public_error_message(
            raw_error=error,
            fallback="LLM provider request failed",
            safe_fragments=(
                "requested model",
                "not allowed",
                "no active providers found",
                "no provider configured",
                # Rate-limit messages are safe to surface — they help the user
                # understand why the request was not processed.
                "rate limit",
                "rate limited",
                "rate_limit",
                "quota exceeded",
                "insufficient_quota",
                # Intentional policy blocks from the governed security path — the user
                # should see a policy message, not a fake provider failure.
                "blocked by security policy",
            ),
        )

    async def execute(self, request):
        """Execute the canonical versioned governed contract."""

        from backend.governed_execution.contracts import GovernedRequest

        if _default_orchestrator_factory is None:
            raise RuntimeError("governed_orchestrator_factory_not_registered")

        governed_request = (
            request
            if isinstance(request, GovernedRequest)
            else GovernedRequest.from_gateway(request)
        )
        return await _default_orchestrator_factory(self).execute(governed_request)

    async def process(
        self, request: "GatewayRequest | GovernedRequest"
    ) -> GatewayResponse:
        """Compatibility adapter into the canonical governed contract."""

        governed = await self.execute(request)
        return self._gateway_response_from_governed(governed, request)

    @staticmethod
    def _gateway_response_from_governed(
        governed, request: "GatewayRequest | GovernedRequest"
    ) -> GatewayResponse:
        usage = dict(governed.usage or {})
        for alias, key in (
            ("tokens_in", "prompt_tokens"),
            ("tokens_out", "completion_tokens"),
        ):
            if key in usage:
                usage.setdefault(alias, usage[key])
        return GatewayResponse(
            content=governed.answer,
            run_id=governed.trace_id,
            provider_used=governed.provider_used or "none",
            model_used=governed.model_used or request.model or "unknown",
            usage=usage,
            completion=governed.completion.to_dict() if governed.completion else None,
            mode=governed.mode.value,
            confidence_display=(
                governed.metadata.get("confidence_display")
                if isinstance(governed.metadata, dict)
                else None
            ),
            provider_call_budget=(
                governed.metadata.get("provider_call_budget")
                if isinstance(governed.metadata, dict)
                else None
            ),
            ok=governed.ok,
            coordinate=governed.coordinate,
            tier=governed.tier,
            layers=[stage.name for stage in governed.stages],
            trace=[stage.to_dict() for stage in governed.stages],
            explainability={
                "output_classification": (
                    governed.metadata.get("validation") or {}
                ).get("classification")
            }
            if isinstance(governed.metadata, dict)
            and governed.metadata.get("validation")
            else None,
            confidence=governed.confidence,
            confidence_measurement=governed.confidence_measurement.to_dict()
            if governed.confidence_measurement
            else None,
            convergence=governed.convergence.to_dict()
            if governed.convergence
            else None,
            claims=[claim.to_dict() for claim in governed.claims],
            citations=[citation.to_dict() for citation in governed.citations],
            validators=[validator.to_dict() for validator in governed.validators],
            evidence_count=len(governed.evidence),
            sources=cited_sources(governed.answer, governed.evidence),
            warnings=list(governed.warnings),
            error=governed.failure.message if governed.failure else None,
            meta=dict(governed.metadata),
            contract_version=governed.contract_version,
            status=governed.status,
            failure=governed.failure.to_dict() if governed.failure else None,
        )

    async def process_stream(
        self, request: GatewayRequest
    ) -> AsyncIterator[dict[str, Any]]:
        """Emit live governed stage events and validated answer deltas."""
        from backend.governed_execution.contracts import GovernedRequest

        if _default_orchestrator_factory is None:
            raise RuntimeError("governed_orchestrator_factory_not_registered")

        governed_request = (
            request
            if isinstance(request, GovernedRequest)
            else GovernedRequest.from_gateway(request)
        )
        events: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        sequence = 0

        def event_sink(trace_id: str, stage: dict[str, Any]) -> None:
            nonlocal sequence
            sequence += 1
            payload = {
                "type": "stage",
                "event": "stage.progress",
                "event_id": sequence,
                "delivery_mode": "live_governed_stage",
                "run_id": trace_id,
                "stage": stage,
            }
            try:
                events.put_nowait(payload)
            except asyncio.QueueFull:
                # Never block governed execution on a slow client. The final
                # trace remains authoritative and the stream reports the gap.
                try:
                    events.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                events.put_nowait(
                    {
                        "type": "warning",
                        "event": "stream.backpressure",
                        "event_id": sequence,
                        "delivery_mode": "live_governed_stage",
                        "run_id": trace_id,
                        "code": "STREAM_EVENT_DROPPED",
                    }
                )

        execution = asyncio.create_task(
            _default_orchestrator_factory(self, event_sink=event_sink).execute(
                governed_request
            )
        )
        try:
            while not execution.done() or not events.empty():
                try:
                    event = events.get_nowait()
                except asyncio.QueueEmpty:
                    event_wait = asyncio.create_task(events.get())
                    done, _ = await asyncio.wait(
                        {execution, event_wait},
                        timeout=15.0,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if event_wait in done:
                        event = event_wait.result()
                    else:
                        event_wait.cancel()
                        if execution in done:
                            continue
                        sequence += 1
                        yield {
                            "type": "heartbeat",
                            "event": "stream.heartbeat",
                            "event_id": sequence,
                            "delivery_mode": "live_governed_stage",
                            "request_id": governed_request.request_id,
                        }
                        continue
                yield event
            governed = await execution
        finally:
            if not execution.done():
                execution.cancel()
                try:
                    await execution
                except asyncio.CancelledError:
                    pass

        response = self._gateway_response_from_governed(governed, governed_request)
        if not response.ok:
            yield {
                "type": "error",
                "event": "stream.error",
                "failure_code": gateway_failure_http_status(response, stream=True)[1],
                "delivery_mode": "live_governed_stage",
                "governance_score": measured_score(
                    response.confidence_measurement, response.confidence
                ),
                "governance_score_measurement": response.confidence_measurement,
                "error": response.error or "Gateway failed",
                "run_id": response.run_id,
                "provider_used": response.provider_used,
                "model_used": response.model_used,
            }
            return

        if response.evidence_count:
            sequence += 1
            yield {
                "type": "evidence",
                "event": "evidence.ready",
                "event_id": sequence,
                "delivery_mode": "validated_output",
                "run_id": response.run_id,
                "evidence_count": response.evidence_count,
                "citations": response.citations or [],
                "sources": response.sources or [],
            }

        sequence += 1
        yield {
            "type": "validation",
            "event": "validation.completed",
            "event_id": sequence,
            "delivery_mode": "validated_output",
            "run_id": response.run_id,
            "governance_score": measured_score(
                response.confidence_measurement, response.confidence
            ),
            "governance_score_measurement": response.confidence_measurement,
            "confidence_measurement": response.confidence_measurement,
            "convergence": response.convergence,
        }

        content = response.content or ""
        chunk_size = 256
        for index in range(0, len(content), chunk_size):
            await asyncio.sleep(0)
            sequence += 1
            yield {
                "type": "chunk",
                "event": "content.delta",
                "event_id": sequence,
                "delivery_mode": "validated_output",
                "index": index // chunk_size,
                "content": content[index : index + chunk_size],
                "run_id": response.run_id,
                "provider_used": response.provider_used,
                "model_used": response.model_used,
            }

        sequence += 1
        yield {
            "type": "done",
            "event": "stream.completed",
            "event_id": sequence,
            "delivery_mode": "validated_output",
            "run_id": response.run_id,
            "provider_used": response.provider_used,
            "model_used": response.model_used,
            "usage": response.usage,
            "completion": response.completion,
        }

    def _create_sdk_provider(self, provider_record: Optional[LLMProvider]) -> Any:
        """Create a backend-owned async adapter for a supported provider."""
        if not provider_record:
            raise ValueError("No provider configured")

        provider_type = normalize_provider_type(
            str(getattr(provider_record, "provider_type", "") or "")
        )
        definition = provider_definition(provider_type)
        api_key = None
        try:
            api_key = provider_record.get_api_key()
        except Exception as exc:
            logger.warning(
                "Failed to decrypt API key for %s: %s", provider_record.name, exc
            )

        if not api_key:
            api_key = next(
                (
                    os.environ.get(name)
                    for name in definition.api_key_environment
                    if os.environ.get(name)
                ),
                None,
            )
        if not api_key:
            raise ValueError(f"No API key available for {provider_type}")

        client_timeout_seconds = self._provider_client_timeout_seconds(provider_record)
        if provider_type == "openai":
            return OpenAIProvider(
                api_key=api_key,
                base_url=getattr(provider_record, "endpoint", None),
                timeout_seconds=client_timeout_seconds,
            )
        if provider_type == "google":
            return GoogleProvider(
                api_key=api_key,
                base_url=getattr(provider_record, "endpoint", None),
                timeout_seconds=client_timeout_seconds,
            )
        if provider_type == "anthropic":
            return AnthropicProvider(
                api_key=api_key,
                base_url=getattr(provider_record, "endpoint", None),
                timeout_seconds=client_timeout_seconds,
            )
        raise ValueError(f"Unsupported provider: {provider_type}")

    async def _get_eligible_providers(
        self,
        preferred_name: Optional[str] = None,
        meta: Optional[dict] = None,
        allowed_provider_types: Optional[set[str]] = None,
        allowed_models: Optional[set[str]] = None,
    ) -> list[LLMProvider]:
        """Return exactly one explicitly selected supported provider.

        The provider manifest is authoritative. This method never synthesizes a
        cross-provider fallback chain and never maps an unknown value to OpenAI.
        """

        class EnvProvider:
            def __init__(self, provider_type: str, priority: int) -> None:
                definition = provider_definition(provider_type)
                self.id = f"env:{provider_type}"
                self.name = provider_type
                self.provider_type = provider_type
                self.endpoint = None
                self.deployment_name = None
                self.api_version = None
                self.model_id = definition.default_model
                self.priority = priority
                self.is_default = False
                self.timeout_seconds = LLMGateway._positive_int(
                    os.environ.get("LLM_PROVIDER_TIMEOUT_SECONDS"),
                    DEFAULT_PROVIDER_TIMEOUT_SECONDS,
                    minimum=1,
                    maximum=300,
                )
                self.max_retries = LLMGateway._positive_int(
                    os.environ.get("LLM_PROVIDER_MAX_RETRIES"),
                    2,
                    minimum=1,
                    maximum=2,
                )

            @staticmethod
            def get_api_key() -> None:
                return None

        try:
            from backend.utils.flask_app import current_flask_app

            try:
                app = current_flask_app()
            except RuntimeError:
                app = None

            def _query_db() -> list[Any]:
                return (
                    LLMProvider.query.filter_by(is_active=True)
                    .order_by(LLMProvider.priority)
                    .all()
                )

            if app is not None:
                with app.app_context():
                    providers: list[Any] = _query_db()
            else:
                providers = _query_db()
        except Exception as exc:
            logger.warning("Failed to query providers from DB: %s", exc)
            providers = []

        supported_rows: list[Any] = []
        for provider in providers:
            try:
                provider.provider_type = normalize_provider_type(provider.provider_type)
            except (AttributeError, ValueError):
                continue
            supported_rows.append(provider)

        present_types = {provider.provider_type for provider in supported_rows}
        candidates = list(supported_rows)
        for priority, definition in enumerate(PROVIDERS, start=1000):
            if definition.id in present_types:
                continue
            if any(os.environ.get(name) for name in definition.api_key_environment):
                candidates.append(EnvProvider(definition.id, priority))

        normalized_allowed_types: set[str] = set()
        for value in allowed_provider_types or set():
            try:
                normalized_allowed_types.add(normalize_provider_type(value))
            except ValueError:
                continue
        if normalized_allowed_types:
            candidates = [
                provider
                for provider in candidates
                if provider.provider_type in normalized_allowed_types
            ]

        requested_type: str | None = None
        if preferred_name:
            try:
                requested_type = normalize_provider_type(preferred_name)
            except ValueError:
                named = next(
                    (
                        provider
                        for provider in candidates
                        if str(getattr(provider, "name", "")).strip().lower()
                        == str(preferred_name).strip().lower()
                    ),
                    None,
                )
                if named is None:
                    return []
                requested_type = named.provider_type
        if requested_type:
            candidates = [
                provider
                for provider in candidates
                if provider.provider_type == requested_type
            ]

        if allowed_models:
            normalized_models = {str(model).strip().lower() for model in allowed_models}
            candidates = [
                provider
                for provider in candidates
                if str(
                    getattr(provider, "model_id", "")
                    or default_model_for_provider(provider.provider_type)
                )
                .strip()
                .lower()
                in normalized_models
            ]

        if not candidates:
            return []

        if requested_type:
            selected = candidates[0]
        else:
            operator_default = self._preferred_env_provider()
            selected = next(
                (
                    provider
                    for provider in candidates
                    if operator_default and provider.provider_type == operator_default
                ),
                None,
            )
            selected = selected or next(
                (
                    provider
                    for provider in candidates
                    if bool(getattr(provider, "is_default", False))
                ),
                None,
            )
            selected = (
                selected or sorted(candidates, key=self._env_provider_sort_key)[0]
            )
        return [selected]

    @staticmethod
    def _parse_uuid_or_none(value: Any) -> Optional[uuid.UUID]:
        if value is None:
            return None
        if isinstance(value, uuid.UUID):
            return value
        text = str(value).strip()
        if not text or text.lower() in {"anonymous", "none", "null"}:
            return None
        try:
            return uuid.UUID(text)
        except (TypeError, ValueError, AttributeError):
            return None

    @staticmethod
    def _parse_int_or_none(value: Any) -> Optional[int]:
        if value is None:
            return None
        text = str(value).strip()
        if not text or text.lower() in {"anonymous", "none", "null"}:
            return None
        try:
            return int(text)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _normalize_trace_status(value: Any) -> str:
        status = str(value or "completed").strip().lower()
        return {
            "ok": "completed",
            "pass": "completed",
            "success": "completed",
            "fail": "failed",
            "error": "failed",
        }.get(status, status)

    @staticmethod
    def _parse_trace_datetime(value: Any) -> Optional[datetime]:
        if isinstance(value, datetime):
            return value
        if not value:
            return None
        try:
            return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _dsqp_profiles_from_output(output: Any) -> Optional[dict[str, Any]]:
        if not isinstance(output, dict):
            return None
        profiles = output.get("profiles")
        if isinstance(profiles, dict):
            return profiles
        profiles = output.get("constructed_persona_profiles")
        if isinstance(profiles, dict):
            return profiles
        chain = output.get("dsqp_chain")
        if isinstance(chain, dict) and isinstance(chain.get("profiles"), dict):
            return chain["profiles"]
        return None

    async def _create_trace_run(
        self,
        sdk_result: dict[str, Any],
        query: str,
        run_id: str,
        user_id: str,
        session_id: Optional[str],
        model: str,
    ) -> bool:
        """Persist the canonical governed trace through one transaction."""

        from backend.governed_execution.trace_persistence import persist_governed_trace

        return persist_governed_trace(
            self,
            sdk_result,
            query=query,
            run_id=run_id,
            user_id=user_id,
            session_id=session_id,
            model=model,
        )

    async def _direct_llm_call(
        self,
        sdk_provider: Any,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        web_search: bool = False,
    ) -> dict[str, Any]:
        """Execute one orchestrator-authorized provider call."""
        if sdk_provider is None:
            return {"ok": False, "error": "No provider configured"}

        try:
            options: dict[str, Any] = {"web_search": True} if web_search else {}
            response = await sdk_provider.complete(
                messages=messages,
                model=model,
                temperature=temperature,
                max_tokens=max_tokens,
                **options,
            )
            # Some providers signal errors via response.raw["ok"] == False rather
            # than raising; check the sentinel so those failures propagate correctly.
            raw = response.raw if isinstance(response.raw, dict) else {}
            if raw.get("ok") is False:
                return {
                    "ok": False,
                    "error": raw.get("error", "Local model returned empty response"),
                    "retryable": raw.get("retryable", False),
                    "usage": getattr(response, "usage", None) or {},
                }
            completion = (
                response.completion
                if isinstance(response.completion, ProviderCompletion)
                else ProviderCompletion(
                    disposition=CompletionDisposition.PROVIDER_INCOMPLETE,
                    native_reason="metadata_unavailable",
                    response_id=raw.get("response_id"),
                )
            )
            if completion.disposition in {
                CompletionDisposition.SAFETY_BLOCKED,
                CompletionDisposition.FAILED,
            }:
                return {
                    "ok": False,
                    "error": "Provider did not return releasable output",
                    "retryable": False,
                    "usage": response.usage or {},
                    "completion": completion.to_dict(),
                    "failure": {
                        "class": "provider_response",
                        "code": (
                            "PROVIDER_SAFETY_BLOCK"
                            if completion.disposition
                            is CompletionDisposition.SAFETY_BLOCKED
                            else "PROVIDER_COMPLETION_FAILED"
                        ),
                        "replayable": False,
                    },
                }
            # A successful transport or a STOP reason alone is not an answer.
            text = getattr(response, "text", None)
            if not isinstance(text, str) or not text.strip():
                return _missing_output_failure(response.usage or {})
            return {
                "ok": True,
                "answer": text,
                "usage": response.usage or {},
                "completion": completion.to_dict(),
                "web_grounding": raw.get("web_grounding"),
            }
        except (
            AnthropicMissingOutputError,
            GoogleMissingOutputError,
            OpenAIMissingOutputError,
        ) as exc:
            return _missing_output_failure(exc.usage)
        except Exception as e:
            return {"ok": False, "error": str(e), "exception": e}

    @property
    def usage_ledger(self) -> Any:
        """Real dispatch requires a durable ledger, even on the default gateway."""
        if self.db is not None:
            return self.db
        from extensions import db

        return db.session

    async def _record_usage(
        self,
        provider_id: Optional[uuid.UUID],
        provider_type: str,
        user_id: Optional[int],
        api_key_id: Optional[str],
        run_id: str,
        session_id: Optional[str],
        model: Optional[str],
        tokens_in: int | None,
        tokens_out: int | None,
        latency_ms: int,
        success: bool,
        estimated_cost_usd: Optional[float] = None,
        purpose: str = "answer",
        request_stage: str = "provider_execution",
        attempt_number: int = 1,
        retry_index: int = 0,
        status: str = "completed",
        error_class: Optional[str] = None,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
        disclosed_categories: Optional[list[str]] = None,
        idempotency_key: Optional[str] = None,
        started_at: Optional[datetime] = None,
        ended_at: Optional[datetime] = None,
        reservation_id: uuid.UUID | None = None,
    ) -> bool:
        """Reconcile one reserved dispatch against a matching terminal receipt.

        A process may end after admission. A subsequent receipt can close that
        same hold once. Missing or conflicting attribution must leave it intact.
        """
        if (
            reservation_id is None
            or not idempotency_key
            or type(success) is not bool
            or status != ("completed" if success else "failed")
            or type(attempt_number) is not int
            or attempt_number < 1
            or type(retry_index) is not int
            or retry_index < 0
            or any(
                count is not None and (type(count) is not int or count < 0)
                for count in (tokens_in, tokens_out)
            )
            or (
                estimated_cost_usd is not None
                and (
                    not isinstance(estimated_cost_usd, (float, int))
                    or isinstance(estimated_cost_usd, bool)
                    or estimated_cost_usd < 0
                    or not math.isfinite(estimated_cost_usd)
                )
            )
        ):
            logger.error("Invalid provider usage receipt")
            return False

        try:
            # Environment-backed providers have no configuration row.
            try:
                provider_uuid = uuid.UUID(str(provider_id)) if provider_id else None
            except ValueError:
                provider_uuid = None
            trace_uuid = uuid.UUID(str(run_id))
            api_uuid = uuid.UUID(str(api_key_id)) if api_key_id is not None else None
            ledger = ProviderBudgetPolicy.for_gateway(self).db
            usage_payload: dict[str, Any] = {
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "latency_ms": latency_ms,
                "estimated_cost_usd": estimated_cost_usd,
                "pricing_status": "available"
                if estimated_cost_usd is not None
                else "unknown",
                "status": status,
                "success": success,
                "error_class": error_class,
                "disclosed_categories": sorted(set(disclosed_categories or [])),
                "ended_at": ended_at or datetime.now(UTC),
            }
            if started_at is not None:
                usage_payload["started_at"] = started_at
            if error_code:
                usage_payload["error_code"] = error_code
            if error_message:
                usage_payload["error_message"] = normalize_public_error_message(
                    raw_error=error_message,
                    fallback="Provider request failed",
                )[:500]

            if not success and (tokens_in is None or tokens_out is None):
                # Failure does not prove zero usage. Keep the unresolved part
                # of the original hold until the provider can be reconciled.
                if tokens_in is None:
                    del usage_payload["tokens_in"]
                if tokens_out is None:
                    del usage_payload["tokens_out"]
                del usage_payload["estimated_cost_usd"]
                del usage_payload["pricing_status"]

            # The immutable attributes belong in the predicate, never the
            # replacement values. A concurrent receipt or cancellation wins
            # only if the same row is still reserved at update time.
            with ledger.get_bind().begin() as conn:
                result = conn.execute(
                    update(LLMProviderUsage)
                    .where(
                        LLMProviderUsage.id == reservation_id,
                        LLMProviderUsage.status == "reserved",
                        LLMProviderUsage.idempotency_key == idempotency_key,
                        LLMProviderUsage.user_id == user_id,
                        LLMProviderUsage.api_key_id == api_uuid,
                        LLMProviderUsage.run_id == trace_uuid,
                        LLMProviderUsage.session_id
                        == (str(session_id) if session_id else None),
                        LLMProviderUsage.provider_id == provider_uuid,
                        LLMProviderUsage.provider_type == provider_type,
                        LLMProviderUsage.model == model,
                        LLMProviderUsage.purpose == purpose,
                        LLMProviderUsage.request_stage == request_stage,
                        LLMProviderUsage.attempt_number == attempt_number,
                        LLMProviderUsage.retry_index == retry_index,
                    )
                    .values(**usage_payload)
                )
                if result.rowcount != 1:
                    logger.error(
                        "No matching live provider reservation: %s", reservation_id
                    )
                    return False
                if provider_uuid:
                    conn.execute(
                        update(LLMProvider)
                        .where(LLMProvider.id == provider_uuid)
                        .values(last_used_at=datetime.now(UTC))
                    )
            return True
        except Exception as exc:
            logger.error("Provider receipt write failed (%s)", type(exc).__name__)
            return False

    async def close(self) -> None:
        """Clean up."""
        self._overlays.clear()

    async def _save_chat_message(
        self,
        session_id: str,
        user_id: Optional[int],
        role: str,
        content: str,
        run_id: Optional[str] = None,
        governed_mode: Optional[str] = None,
    ) -> ChatMessagePersistenceResult:
        """Persist one principal-owned transcript row and return a receipt."""
        from extensions import db

        try:
            parsed_session_id = uuid.UUID(str(session_id))
            parsed_run_id = uuid.UUID(str(run_id)) if run_id else None
        except (TypeError, ValueError, AttributeError):
            return ChatMessagePersistenceResult(
                ok=False,
                code="INVALID_CHAT_MESSAGE_CORRELATION",
                session_id=str(session_id) if session_id else None,
                run_id=str(run_id) if run_id else None,
            )

        if user_id is None or role not in {"user", "assistant", "system"}:
            return ChatMessagePersistenceResult(
                ok=False,
                code="INVALID_CHAT_MESSAGE",
                session_id=str(parsed_session_id),
                run_id=str(parsed_run_id) if parsed_run_id else None,
            )

        session = db.session.get(ChatSession, parsed_session_id)
        if session is None or int(session.user_id) != int(user_id):
            return ChatMessagePersistenceResult(
                ok=False,
                code="CHAT_SESSION_NOT_FOUND",
                session_id=str(parsed_session_id),
                run_id=str(parsed_run_id) if parsed_run_id else None,
            )

        message_id = uuid.uuid4()
        try:
            msg = ChatMessage(
                id=message_id,
                session_id=session.id,
                role=role,
                content=content,
                run_id=parsed_run_id,
                is_enhanced=(
                    role == "assistant"
                    and str(governed_mode or "standard") == "enhanced"
                ),
            )
            db.session.add(msg)

            session.updated_at = datetime.now(UTC)
            if not session.title and role == "user":
                bounded_title = content.strip()[:50]
                session.title = (
                    f"{bounded_title}..."
                    if len(content.strip()) > 50
                    else bounded_title
                )

            if role in {"user", "assistant"}:
                from backend.storage.chat_index_recovery import enqueue_chat_index

                enqueue_chat_index(db.session, msg, session)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            logger.error(
                "Chat transcript persistence failed for session %s",
                parsed_session_id,
            )
            return ChatMessagePersistenceResult(
                ok=False,
                code="CHAT_MESSAGE_PERSISTENCE_FAILED",
                session_id=str(parsed_session_id),
                run_id=str(parsed_run_id) if parsed_run_id else None,
            )

        rag_status = "not_applicable"
        if role in {"user", "assistant"}:
            rag_status = "synced"
            try:
                from flask import current_app
                from backend.storage.chat_index_coordination import chat_index_guard
                from backend.services.rag_service import get_rag_service

                runtime = current_app.extensions["dle_runtime"]
                with chat_index_guard(runtime.runtime_root):
                    persisted = (
                        db.session.query(ChatMessage.id)
                        .join(ChatSession, ChatMessage.session_id == ChatSession.id)
                        .filter(
                            ChatMessage.id == message_id,
                            ChatSession.id == parsed_session_id,
                            ChatSession.user_id == user_id,
                        )
                        .first()
                    )
                    if persisted is None:
                        rag_status = "failed"
                        logger.warning("Chat message no longer exists for indexing")
                    else:
                        indexed = get_rag_service().store_chat_message(
                            str(parsed_session_id),
                            str(message_id),
                            role,
                            content,
                            user_id=str(user_id),
                        )
                        if not indexed:
                            rag_status = "failed"
                            logger.warning(
                                "Chat message RAG synchronization was not acknowledged"
                            )
                        else:
                            from backend.storage.chat_index_recovery import (
                                complete_immediate_index,
                            )

                            complete_immediate_index(db.session, str(message_id))
            except Exception:
                db.session.rollback()
                rag_status = "failed"
                logger.warning("Chat message RAG synchronization failed")

        return ChatMessagePersistenceResult(
            ok=True,
            code="CHAT_MESSAGE_PERSISTED",
            session_id=str(parsed_session_id),
            message_id=str(message_id),
            run_id=str(parsed_run_id) if parsed_run_id else None,
            rag_status=rag_status,
        )


# Singleton instance
_gateway_instance = None

from backend.truth_engine.truth_core.engine import register_gateway_factory

register_gateway_factory(LLMGateway)


def get_gateway() -> LLMGateway:
    """Return the gateway owned by the active application instance."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            gateway = current_app.extensions.get("dle_llm_gateway")
            if gateway is None:
                try:
                    from extensions import db

                    gateway = LLMGateway(db_session=db.session)
                except (ImportError, RuntimeError):
                    gateway = LLMGateway()
                current_app.extensions["dle_llm_gateway"] = gateway
            return gateway
    except ImportError:
        pass

    global _gateway_instance
    if _gateway_instance is None:
        try:
            from extensions import db

            _gateway_instance = LLMGateway(db_session=db.session)
        except (ImportError, RuntimeError):
            # Fallback for tests/environments without db
            _gateway_instance = LLMGateway()
    return _gateway_instance
