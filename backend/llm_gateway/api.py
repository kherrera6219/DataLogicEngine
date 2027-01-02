# ruff: noqa: E402
"""
LLM Gateway API Endpoints

Provides the public API for external clients to access UKG-enhanced LLM.
Also includes admin endpoints for provider and API key management.
"""

import asyncio
from collections import OrderedDict
from collections.abc import Callable
from contextlib import nullcontext
from threading import Lock
import time
from datetime import datetime, timedelta, UTC
from functools import wraps
from flask import (
    Blueprint,
    request,
    jsonify,
    Response,
    stream_with_context,
    g,
    current_app,
)
from backend.utils.flask_app import current_flask_app
from flask_login import current_user
import hashlib
import json
import math
from http import HTTPStatus
from werkzeug.exceptions import BadRequest, UnsupportedMediaType
import logging
import os
import uuid
from typing import Any, Optional, cast

from models import (
    LLMProvider,
    LLMProviderUsage,
    ExternalAPIKey,
    ChatSession,
    ChatMessage,
    PromptTemplate,
    ModelRoutingPolicy,
    AIAuditEvent,
    AuditLog,
    GatewayIdempotencyRecord,
    GatewayAsyncRun,
    TraceRun,
    TraceStage,
    TraceEvidence,
    UserAIPreferences,
    User,
)
from backend.llm_gateway.gateway import LLMGateway, NetworkState
from backend.llm_gateway.score_fields import measured_score
from backend.governed_execution import GovernedRequest
from backend.governed_execution.orchestrator import register_default_orchestrator
from backend.governed_execution.contracts import GovernedMode
from backend.llm_gateway.model_defaults import (
    SUPPORTED_PROVIDER_TYPES,
    default_model_for_provider,
)
from backend.llm_gateway.provider_manifest import (
    normalize_provider_type,
    provider_model_definition,
    validate_provider_model,
)
from backend.llm_gateway.provider_errors import (
    ProviderFailureClass,
    classify_provider_failure,
    gateway_failure_http_status,
)
from backend.llm_gateway.provider_budget import ProviderBudgetPolicy
from backend.llm_gateway.admission_limiter import (
    AtomicGatewayLimiter,
    GatewayLimiterUnavailable,
)
from backend.llm_gateway.external_contract import (
    GATEWAY_CONTRACT_VERSION,
    apply_virtual_model,
    normalize_client_scopes,
    resolve_gateway_profile,
    scope_allows,
    validate_client_scopes,
    virtual_model_catalog,
)
from backend.llm_gateway.idempotency import (
    begin_idempotent_request,
    complete_idempotent_request,
    request_fingerprint,
)
from backend.llm_gateway.jobs import (
    get_gateway_job_runner,
    register_gateway_job_executor,
)
from backend.llm_gateway.payload_cipher import decrypt_payload, encrypt_payload
from backend.llm_gateway.schemas import (
    APIKeyCreate,
    APIKeyExpire,
    APIKeyRotate,
    GatewayAsyncRunCreate,
    GatewayChatRequest,
    DesktopGatewayChatRequest,
    GatewaySessionCreateRequest,
    OpenAIChatCompletionRequest,
)
from backend.llm_gateway.chat_sessions import (
    ChatSessionInvalid,
    ChatSessionNotFound,
    ChatSessionPersistenceError,
    ensure_chat_session,
)
from backend.auth.api_decorators import (
    api_session_login_required,
    current_user_is_owner,
    get_authenticated_principal,
)
from backend.desktop.offline_queue import (
    REPLAYABLE_FAILURE_CLASSES,
    claim_item,
    delete_item,
    enqueue_chat_request,
    list_queue,
    mark_item,
)
from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.storage.runtime_settings import get_offline_queue_enabled
from backend.utils.request_validation import validate_pydantic_payload
from backend.utils.error_normalization import normalize_public_error_message

try:
    from extensions import db, cache, limiter
except ImportError:
    # Final fallback for unusual packaging contexts
    import sys

    sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
    from extensions import db, cache, limiter

logger = logging.getLogger(__name__)

gateway_bp = Blueprint("gateway", __name__, url_prefix="/api/v1/gateway")
# P2-02: gateway admin is namespaced under /api/v1/admin/gateway/* so it never
# shares a flat prefix with ops admin (`/api/v1/admin/cache/*`, `/health`).
admin_bp = Blueprint("gateway_admin", __name__, url_prefix="/api/v1/admin/gateway")
openai_compat_bp = Blueprint("openai_compat", __name__, url_prefix="/v1")


def _parse_uuid_or_404(value: str, field_name: str):
    """Parse UUID path params and provide consistent 404-style errors."""
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return jsonify({"error": f"Invalid {field_name}"}), 404


def _normalize_allowlist(values) -> set[str]:
    """Normalize provider/model allowlists from API key records."""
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


def _cache_counter_value(raw_value) -> int:
    """Coerce cache counter values to int safely."""
    if raw_value is None:
        return 0
    if isinstance(raw_value, bytes):
        raw_value = raw_value.decode("utf-8", errors="ignore")
    try:
        return int(raw_value)
    except (TypeError, ValueError):
        return 0


def _positive_int(value):
    """Parse positive integer values from model fields/config."""
    if isinstance(value, bool) or not isinstance(value, (int, str, bytes)):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


DEFAULT_MAX_HISTORY_MESSAGES = 40
DEFAULT_MAX_HISTORY_TOKENS = 16_000


class BoundedPrincipalTTLCache:
    """Thread-safe, bounded, TTL-expiring cache strictly partitioned by principal."""

    def __init__(
        self,
        *,
        max_entries: int = 256,
        ttl_seconds: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(max_entries, bool) or int(max_entries) < 1:
            raise ValueError("max_entries must be a positive integer")
        if (
            isinstance(ttl_seconds, bool)
            or not math.isfinite(float(ttl_seconds))
            or float(ttl_seconds) <= 0.0
        ):
            raise ValueError("ttl_seconds must be a positive finite number")
        self.max_entries = int(max_entries)
        self.ttl_seconds = float(ttl_seconds)
        self._clock = clock
        self._lock = Lock()
        self._entries: OrderedDict[tuple[str, str], tuple[Any, float]] = OrderedDict()

    @staticmethod
    def _scoped_key(principal_id: str, key: str) -> tuple[str, str]:
        principal = str(principal_id).strip()
        if not principal:
            raise ValueError("principal_id is required for cache isolation")
        return (principal, str(key))

    def _evict_expired(self, now: float) -> int:
        expired = [
            k for k, (_v, expires_at) in self._entries.items() if expires_at <= now
        ]
        for k in expired:
            self._entries.pop(k, None)
        return len(expired)

    def get(self, principal_id: str, key: str, default: Any = None) -> Any:
        scoped = self._scoped_key(principal_id, key)
        now = self._clock()
        with self._lock:
            entry = self._entries.get(scoped)
            if entry is None:
                return default
            value, expires_at = entry
            if expires_at <= now:
                self._entries.pop(scoped, None)
                return default
            self._entries.move_to_end(scoped)
            return value

    def set(
        self,
        principal_id: str,
        key: str,
        value: Any,
        *,
        ttl_seconds: float | None = None,
    ) -> None:
        scoped = self._scoped_key(principal_id, key)
        effective_ttl = self.ttl_seconds if ttl_seconds is None else float(ttl_seconds)
        if not math.isfinite(effective_ttl) or effective_ttl <= 0.0:
            raise ValueError("ttl_seconds must be a positive finite number")
        now = self._clock()
        expires_at = now + effective_ttl
        with self._lock:
            if scoped in self._entries:
                self._entries.move_to_end(scoped)
                self._entries[scoped] = (value, expires_at)
                return
            if len(self._entries) >= self.max_entries:
                self._evict_expired(now)
            while len(self._entries) >= self.max_entries:
                self._entries.popitem(last=False)
            self._entries[scoped] = (value, expires_at)

    def invalidate_principal(self, principal_id: str) -> int:
        principal = str(principal_id).strip()
        if not principal:
            raise ValueError("principal_id is required for cache isolation")
        with self._lock:
            keys = [k for k in self._entries if k[0] == principal]
            for k in keys:
                self._entries.pop(k, None)
            return len(keys)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def size(self) -> int:
        now = self._clock()
        with self._lock:
            self._evict_expired(now)
            return len(self._entries)


def _estimate_message_tokens(role: str, content: str) -> int:
    """Calibrated local token estimate without downloading a tokenizer."""
    chars = len(role or "") + len(content or "")
    return math.ceil(chars / 3.5) + 4


def _history_window_limits(
    max_messages: int | None = None,
    max_tokens: int | None = None,
) -> tuple[int, int]:
    if max_messages is None:
        raw_messages = os.environ.get(
            "DLE_MAX_HISTORY_MESSAGES", str(DEFAULT_MAX_HISTORY_MESSAGES)
        )
        try:
            resolved_messages = int(raw_messages)
        except (TypeError, ValueError):
            resolved_messages = DEFAULT_MAX_HISTORY_MESSAGES
    else:
        resolved_messages = int(max_messages)
    if max_tokens is None:
        raw_tokens = os.environ.get(
            "DLE_MAX_HISTORY_TOKENS", str(DEFAULT_MAX_HISTORY_TOKENS)
        )
        try:
            resolved_tokens = int(raw_tokens)
        except (TypeError, ValueError):
            resolved_tokens = DEFAULT_MAX_HISTORY_TOKENS
    else:
        resolved_tokens = int(max_tokens)
    return max(1, min(200, resolved_messages)), max(256, min(128_000, resolved_tokens))


def _desktop_session_messages(
    messages: list[dict],
    *,
    session_id: str | None,
    user_id: int,
    max_messages: int | None = None,
    max_tokens: int | None = None,
) -> list[dict]:
    """Use a bounded authenticated session transcript as continuation authority."""
    if not session_id or not messages or messages[-1].get("role") != "user":
        return messages
    try:
        parsed_session_id = uuid.UUID(str(session_id))
    except (TypeError, ValueError, AttributeError):
        return messages
    session = ChatSession.query.filter_by(id=parsed_session_id, user_id=user_id).first()
    if session is None:
        return messages
    preferences = UserAIPreferences.query.filter_by(user_id=user_id).first()
    if preferences is not None and not preferences.store_chat_history:
        return messages
    message_limit, token_limit = _history_window_limits(max_messages, max_tokens)
    transcript = (
        ChatMessage.query.filter_by(session_id=session.id)
        .filter(ChatMessage.role.in_(("user", "assistant")))
        .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        .limit(message_limit)
        .all()
    )
    current_message = messages[-1]
    used_tokens = _estimate_message_tokens(
        str(current_message.get("role") or "user"),
        str(current_message.get("content") or ""),
    )
    selected: list[dict] = []
    for row in transcript:
        content = row.content or ""
        if not content.strip():
            continue
        message_tokens = _estimate_message_tokens(row.role, content)
        if used_tokens + message_tokens > token_limit:
            break
        selected.append({"role": row.role, "content": content})
        used_tokens += message_tokens
        if len(selected) >= message_limit:
            break
    selected.reverse()
    return selected + [current_message]


async def _chat_output_tokens(
    data: dict, *, user_id: int, gateway: LLMGateway, external: bool
) -> int:
    """Use the selected model's full output capacity for desktop chat."""
    if data.get("max_tokens") is not None:
        return int(data["max_tokens"])
    if external:
        return 1024

    preferences = UserAIPreferences.query.filter_by(user_id=user_id).first()
    preferred_provider = data.get("provider") or (
        preferences.preferred_provider if preferences else None
    )
    preferred_model = data.get("model") or (
        preferences.preferred_model if preferences else None
    )
    providers = await gateway._get_eligible_providers(
        preferred_provider, data.get("meta")
    )
    if providers:
        selected = providers[0]
        model = (
            preferred_model
            or getattr(selected, "model_id", None)
            or default_model_for_provider(selected.provider_type)
        )
        return provider_model_definition(
            selected.provider_type, model
        ).max_output_tokens
    return 1024


def _public_gateway_error(
    raw_error: Optional[str], fallback: str = "Gateway request failed"
) -> str:
    """Sanitize provider/internal failures before returning API responses."""
    return normalize_public_error_message(raw_error=raw_error, fallback=fallback)


def _provider_failure_class(response) -> Optional[str]:
    failure = getattr(response, "failure", None)
    if not isinstance(failure, dict):
        return None
    details = (
        _raw_value if isinstance(_raw_value := failure.get("details"), dict) else {}
    )
    provider_failure = (
        _raw_value
        if isinstance(_raw_value := details.get("provider_failure"), dict)
        else {}
    )
    classified = str(provider_failure.get("class") or "").strip().lower()
    if classified:
        return classified
    kind = str(failure.get("kind") or "").strip().lower()
    return "timeout" if kind == "timeout" else None


def _audit_trail_for_run(run_id: Optional[str]) -> Optional[dict]:
    """Build the frontend trace contract for a gateway run."""
    if not run_id:
        return None
    return {
        "decision_path": f"/api/v1/trace/runs/{run_id}",
        "complete_trace_url": f"/api/v1/trace/runs/{run_id}/bundle",
        "download_url": f"/api/v1/trace/runs/{run_id}/export",
    }


def _trace_summary_for_response(response) -> Optional[dict]:
    """Translate gateway trace records into the renderer's progress contract."""
    trace = getattr(response, "trace", None)
    if not isinstance(trace, list) or not trace:
        return None

    steps: list[Any] = []
    for index, item in enumerate(trace):
        if not isinstance(item, dict):
            continue
        raw_status = str(item.get("status") or "completed").lower()
        status = {
            "ok": "completed",
            "pass": "completed",
            "completed": "completed",
            "running": "processing",
            "fail": "error",
            "failed": "error",
        }.get(raw_status, "pending")
        steps.append(
            {
                "id": str(item.get("ka_id") or f"stage-{index + 1}"),
                "name": str(
                    item.get("stage_name") or item.get("ka_id") or f"Stage {index + 1}"
                ),
                "status": status,
                "durationMs": item.get("duration_ms"),
                "percentage": 100 if status == "completed" else 0,
                "details": _raw_value
                if isinstance(_raw_value := item.get("output"), dict)
                else {},
                "timestamp": item.get("end_time")
                or item.get("start_time")
                or datetime.now(UTC).isoformat(),
            }
        )

    if not steps:
        return None
    latency_ms = getattr(response, "usage", {}).get("latency_ms", 0)
    return {
        "currentStepId": steps[-1]["id"],
        "steps": steps,
        "totalDurationMs": latency_ms,
        "estimatedTotalMs": latency_ms,
        "overallProgress": 100
        if all(step["status"] == "completed" for step in steps)
        else 0,
    }


def _api_key_scope_error(required_scope: str):
    return jsonify(
        {
            "error": "API key scope denied",
            "code": "INSUFFICIENT_SCOPE",
            "required_scope": required_scope,
        }
    ), 403


def _external_control_plane_error():
    return jsonify(
        {
            "error": "This route is restricted to the desktop owner control plane",
            "code": "OWNER_CONTROL_PLANE_ONLY",
        }
    ), 403


def _gateway_request_size_error():
    if not getattr(g, "api_key", None):
        # The global request middleware retains its 16 MiB desktop safety guard.
        return None
    try:
        configured = int(
            current_app.config.get("DLE_GATEWAY_MAX_REQUEST_BYTES", 1_048_576)
        )
    except (TypeError, ValueError):
        configured = 1_048_576
    maximum = max(16_384, min(16_777_216, configured))
    content_length = request.content_length
    if content_length is not None and content_length > maximum:
        return jsonify(
            {
                "error": "Gateway request body exceeds the configured limit",
                "code": "REQUEST_BODY_TOO_LARGE",
                "max_request_bytes": maximum,
            }
        ), 413
    return None


def _openai_finish_reason(completion) -> Optional[str]:
    """Map governed completion truth to the existing compatibility field."""

    if isinstance(completion, dict):
        payload = completion
    else:
        serialize = getattr(completion, "to_dict", None)
        payload = serialize() if callable(serialize) else {}
    disposition = str(payload.get("disposition") or "provider_incomplete")
    return {
        "complete": "stop",
        "length_limited": "length",
        "safety_blocked": "content_filter",
    }.get(disposition)


def _begin_gateway_idempotency(data: dict):
    api_key = getattr(g, "api_key", None)
    idempotency_key = str(data.get("idempotency_key") or "").strip()
    if not api_key or not idempotency_key:
        return None, None
    decision = begin_idempotent_request(
        db.session,
        GatewayIdempotencyRecord,
        api_key_id=api_key.id,
        idempotency_key=idempotency_key,
        request_id=data["request_id"],
        payload=data,
        retention_hours=int(
            current_app.config.get("DLE_IDEMPOTENCY_RETENTION_HOURS", 24)
        ),
    )
    if decision.disposition == "created":
        return decision.record, None
    if decision.disposition == "conflict":
        return None, (
            jsonify(
                {
                    "error": "Idempotency key was already used with a different request",
                    "code": "IDEMPOTENCY_CONFLICT",
                    "request_id": decision.record.request_id,
                }
            ),
            409,
        )
    if decision.disposition == "in_progress":
        response = jsonify(
            {
                "error": "The idempotent request is still in progress",
                "code": "IDEMPOTENCY_IN_PROGRESS",
                "request_id": decision.record.request_id,
            }
        )
        response.headers["Retry-After"] = "1"
        return None, (response, 409)
    payload = decision.record.response_payload
    if not isinstance(payload, dict):
        payload = {
            "error": "Stored idempotent response is unavailable",
            "code": "IDEMPOTENCY_RESULT_UNAVAILABLE",
            "request_id": decision.record.request_id,
        }
    response = jsonify(payload)
    response.headers["Idempotent-Replay"] = "true"
    return None, (response, int(decision.record.response_status or 200))


def _complete_gateway_idempotency(record, result, *, run_id=None, failed=False):
    if record is None:
        return result
    response_obj = result[0] if isinstance(result, tuple) else result
    status = (
        int(result[1])
        if isinstance(result, tuple) and len(result) > 1
        else int(getattr(response_obj, "status_code", 200))
    )
    payload = (
        response_obj.get_json(silent=True)
        if isinstance(response_obj, Response)
        else None
    )
    if not isinstance(payload, dict):
        raise RuntimeError("Idempotent gateway response must be a JSON object")
    complete_idempotent_request(
        db.session,
        record,
        response_payload=payload,
        response_status=status,
        run_id=run_id,
        failed=failed,
    )
    return result


def _key_policy_denial(message: str, code: str, status: int, **details):
    """The compatibility facade historically maps these denials to a null code."""
    body = {"error": message, **details}
    if request.blueprint == gateway_bp.name:
        body["code"] = code
    return jsonify(body), status


def _apply_api_key_request_policy(payload: dict, *, required_scope: str = "chat"):
    """
    Enforce API key policy controls on gateway requests.

    Returns a Flask response tuple on policy violation, otherwise None.
    """
    api_key = getattr(g, "api_key", None)
    if not api_key:
        return None

    permissions = api_key.permissions if isinstance(api_key.permissions, dict) else {}
    scopes = normalize_client_scopes(permissions)
    if not scope_allows(scopes, required_scope):
        return _api_key_scope_error(required_scope)
    if payload.get("run_ukg_pipeline") is False:
        return jsonify(
            {
                "error": "External clients cannot disable governed execution",
                "code": "GOVERNANCE_BYPASS_NOT_ALLOWED",
            }
        ), 400

    requested_provider = str(payload.get("provider") or "").strip().lower()
    requested_model = str(payload.get("model") or "").strip().lower()

    if (requested_provider or requested_model) and not scope_allows(
        scopes, "routing:override"
    ):
        return _api_key_scope_error("routing:override")

    allowed_providers = _normalize_allowlist(api_key.allowed_providers)
    if requested_provider and requested_provider not in allowed_providers:
        return _key_policy_denial(
            "Requested provider is not allowed for this API key",
            "PROVIDER_NOT_ALLOWED",
            403,
        )

    allowed_models = _normalize_allowlist(api_key.allowed_models)
    if requested_model and requested_model not in allowed_models:
        return _key_policy_denial(
            "Requested model is not allowed for this API key", "MODEL_NOT_ALLOWED", 403
        )

    max_tokens_allowed = _positive_int(api_key.max_tokens_per_request)
    max_tokens_requested = payload.get("max_tokens")
    if max_tokens_allowed and max_tokens_requested is not None:
        try:
            parsed_max_tokens = int(max_tokens_requested)
        except (TypeError, ValueError):
            return _key_policy_denial(
                "max_tokens must be an integer", "INVALID_MAX_TOKENS", 400
            )
        if parsed_max_tokens > max_tokens_allowed:
            return _key_policy_denial(
                "Requested max_tokens exceeds API key policy",
                "MAX_TOKENS_EXCEEDED",
                400,
                max_tokens_per_request=max_tokens_allowed,
            )

    meta = payload.get("meta")
    if not isinstance(meta, dict):
        meta = {}
        payload["meta"] = meta

    meta["client_principal"] = {
        "kind": "external_client",
        "id": str(api_key.id),
        "scopes": sorted(scopes),
    }
    meta["client_scopes"] = sorted(scopes)
    if allowed_providers:
        meta["allowed_provider_types"] = sorted(allowed_providers)
    if allowed_models:
        meta["allowed_models"] = sorted(allowed_models)

    return None


def _governed_request_from_payload(
    data: dict,
    *,
    user_id: int,
    api_key_id: str | None,
    source: str,
) -> GovernedRequest:
    return GovernedRequest(
        messages=data.get("messages", []),
        request_id=data["request_id"],
        provider=data.get("provider"),
        model=data.get("model"),
        mode=GovernedMode.normalize(data.get("mode") or "standard"),
        constraints=data.get("constraints", {}),
        temperature=data.get("temperature", 0.7),
        max_tokens=data.get("max_tokens") or 1024,
        user_id=user_id,
        session_id=data.get("session_id"),
        api_key_id=api_key_id,
        metadata={
            **data.get("meta", {}),
            "legacy_run_ukg_pipeline": data.get("run_ukg_pipeline", True),
            "idempotency_key": data.get("idempotency_key"),
        },
        source=source,
        principal_kind="external_client" if api_key_id else "desktop",
        principal_id=api_key_id or str(user_id),
    )


def _gateway_result_payload(response, data: dict) -> tuple[dict, int]:
    """Serialize one governed result without introducing a second execution path."""
    if response is None:
        return {
            "error": "No response generated from any provider",
            "code": "GATEWAY_INTERNAL_ERROR",
            "request_id": data["request_id"],
            "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        }, 503

    confidence_measurement = getattr(response, "confidence_measurement", None)
    if not isinstance(confidence_measurement, dict):
        confidence_measurement = None
    convergence = getattr(response, "convergence", None)
    if not isinstance(convergence, dict):
        convergence = None
    common = {
        "request_id": data["request_id"],
        "run_id": response.run_id,
        "audit_trail": _audit_trail_for_run(response.run_id),
        "provider_used": response.provider_used,
        "model_used": response.model_used,
        "contract_version": response.contract_version,
        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        "virtual_model": data.get("virtual_model"),
        "status": response.status,
        "failure": response.failure,
    }
    if not getattr(response, "ok", True):
        status, code = gateway_failure_http_status(response)
        return {
            **common,
            "error": _public_gateway_error(
                response.error,
                fallback="Gateway failed to generate a response",
            ),
            "code": code,
            "governance_score": measured_score(
                confidence_measurement, getattr(response, "confidence", None)
            ),
            "governance_score_measurement": confidence_measurement,
            "confidence_measurement": confidence_measurement,
            "convergence": convergence,
        }, status

    confidence_score = measured_score(
        confidence_measurement, getattr(response, "confidence", None)
    )
    explainability = (
        response.explainability if isinstance(response.explainability, dict) else {}
    )
    return {
        **common,
        "response": response.content,
        "usage": response.usage,
        "trace_summary": _trace_summary_for_response(response),
        "coordinates": response.coordinate,
        "governance_score": confidence_score,
        "confidence_score": confidence_score,
        "governance_score_measurement": confidence_measurement,
        "confidence_measurement": confidence_measurement,
        "convergence": convergence,
        "claims": response.claims if isinstance(response.claims, list) else [],
        "citations": response.citations if isinstance(response.citations, list) else [],
        "sources": response.sources if isinstance(response.sources, list) else [],
        "validators": response.validators
        if isinstance(response.validators, list)
        else [],
        "evidence_count": response.evidence_count
        if isinstance(response.evidence_count, int)
        else 0,
        "output_classification": explainability.get("output_classification"),
        "warnings": response.warnings,
        "source_ids": response.meta.get("source_ids", [])
        if isinstance(response.meta, dict)
        else [],
    }, 200


def _background_key_policy(data: dict, key_record) -> tuple[dict, int] | None:
    """Reapply current client policy when a durable job actually starts."""
    now = datetime.now(UTC)
    expires_at = getattr(key_record, "expires_at", None)
    if expires_at and expires_at.tzinfo is None:
        now = now.replace(tzinfo=None)
    if (
        not key_record
        or not key_record.is_active
        or key_record.deleted_at is not None
        or key_record.revoked_at is not None
        or (expires_at is not None and expires_at <= now)
    ):
        return {
            "error": "Client key is no longer active",
            "code": "INVALID_API_KEY",
        }, 401

    scopes = normalize_client_scopes(key_record.permissions or {})
    if not scope_allows(scopes, "run:create"):
        return {
            "error": "API key scope denied",
            "code": "INSUFFICIENT_SCOPE",
            "required_scope": "run:create",
        }, 403
    requested_provider = str(data.get("provider") or "").strip().lower()
    requested_model = str(data.get("model") or "").strip().lower()
    if (requested_provider or requested_model) and not scope_allows(
        scopes, "routing:override"
    ):
        return {
            "error": "API key scope denied",
            "code": "INSUFFICIENT_SCOPE",
            "required_scope": "routing:override",
        }, 403
    allowed_providers = _normalize_allowlist(key_record.allowed_providers)
    allowed_models = _normalize_allowlist(key_record.allowed_models)
    if requested_provider and requested_provider not in allowed_providers:
        return {
            "error": "Requested provider is not allowed for this API key",
            "code": "PROVIDER_NOT_ALLOWED",
        }, 403
    if requested_model and requested_model not in allowed_models:
        return {
            "error": "Requested model is not allowed for this API key",
            "code": "MODEL_NOT_ALLOWED",
        }, 403
    maximum = _positive_int(key_record.max_tokens_per_request)
    if maximum and int(data.get("max_tokens") or 1024) > maximum:
        return {
            "error": "Requested max_tokens exceeds API key policy",
            "code": "MAX_TOKENS_EXCEEDED",
        }, 400

    meta = data.setdefault("meta", {})
    meta["client_principal"] = {
        "kind": "external_client",
        "id": str(key_record.id),
        "scopes": sorted(scopes),
    }
    meta["client_scopes"] = sorted(scopes)
    if allowed_providers:
        meta["allowed_provider_types"] = sorted(allowed_providers)
    else:
        meta.pop("allowed_provider_types", None)
    if allowed_models:
        meta["allowed_models"] = sorted(allowed_models)
    else:
        meta.pop("allowed_models", None)
    return None


async def execute_gateway_job_payload(
    data: dict,
    *,
    user_id: int,
    api_key_id: str | None,
) -> tuple[dict, int]:
    """Execute a durable job through the same governed orchestrator as sync chat."""
    concurrency_lease = None
    if api_key_id:
        try:
            key_record = db.session.get(ExternalAPIKey, uuid.UUID(str(api_key_id)))
        except (TypeError, ValueError):
            key_record = None
        policy_error = _background_key_policy(data, key_record)
        if policy_error:
            payload, status = policy_error
            return {
                **payload,
                "request_id": data.get("request_id"),
                "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
            }, status
        concurrency_error, concurrency_lease = _acquire_client_concurrency(key_record)
        if concurrency_error:
            response_obj = (
                concurrency_error[0]
                if isinstance(concurrency_error, tuple)
                else concurrency_error
            )
            status = (
                int(concurrency_error[1])
                if isinstance(concurrency_error, tuple)
                else int(getattr(response_obj, "status_code", 429))
            )
            payload = response_obj.get_json(silent=True) or {
                "error": "Client concurrency limit exceeded",
                "code": "CLIENT_RATE_LIMITED",
            }
            return {
                **payload,
                "request_id": data.get("request_id"),
                "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
            }, status
    governed_request = _governed_request_from_payload(
        data,
        user_id=user_id,
        api_key_id=api_key_id,
        source="external_gateway_job" if api_key_id else "desktop_gateway_job",
    )
    try:
        gateway = LLMGateway(db_session=db.session)
        try:
            response = await gateway.process(governed_request)
        except Exception:
            logger.error(
                "Governed gateway job raised an unhandled failure", exc_info=True
            )
            return {
                "error": "Gateway execution failed",
                "code": "GATEWAY_INTERNAL_ERROR",
                "request_id": data["request_id"],
                "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
            }, 500
        return _gateway_result_payload(response, data)
    finally:
        _release_client_concurrency(concurrency_lease)


async def _dispatch_gateway_job_payload(
    data: dict,
    *,
    user_id: int,
    api_key_id: str | None,
) -> tuple[dict, int]:
    """Forward through module globals so tests can patch execute_gateway_job_payload."""
    return await execute_gateway_job_payload(
        data, user_id=user_id, api_key_id=api_key_id
    )


register_default_orchestrator()
register_gateway_job_executor(_dispatch_gateway_job_payload)


def _rate_limit_response(*, message: str, limit: int, remaining: int, retry_after: int):
    response = jsonify(
        {
            "error": message,
            "code": "CLIENT_RATE_LIMITED",
            "limit": int(limit),
            "remaining": max(0, int(remaining)),
            "retry_after_seconds": max(1, int(retry_after)),
        }
    )
    response.headers["Retry-After"] = str(max(1, int(retry_after)))
    return response, 429


def _enforce_client_admission_limits(key_record):
    """Use atomic Redis limits in production; keep test/dev fallback bounded."""
    rpm_limit = _positive_int(getattr(key_record, "rate_limit_rpm", None))
    daily_limit = _positive_int(getattr(key_record, "rate_limit_daily", None))
    limits = []
    now = datetime.now(UTC)
    if rpm_limit:
        limits.append(
            (
                f"gateway:admission:{key_record.id}:minute:{int(now.timestamp() // 60)}",
                rpm_limit,
                60,
                "Client minute rate limit exceeded",
            )
        )
    if daily_limit:
        limits.append(
            (
                f"gateway:admission:{key_record.id}:day:{now.strftime('%Y%m%d')}",
                daily_limit,
                24 * 60 * 60,
                "Daily rate limit exceeded for this client",
            )
        )
    if not limits:
        return None

    redis_required = bool(
        current_app.config.get("DLE_USE_REDIS")
        or current_app.config.get("DLE_PRODUCTION_MODE")
    )
    if redis_required:
        redis_url = current_app.config.get("DLE_REDIS_URL") or os.environ.get(
            "REDIS_URL", "redis://127.0.0.1:6379/0"
        )
        try:
            admission = AtomicGatewayLimiter.for_app(current_app, redis_url)
            for bucket, limit, window, message in limits:
                decision = admission.admit(bucket, limit=limit, window_seconds=window)
                if not decision.allowed:
                    return _rate_limit_response(
                        message=message,
                        limit=decision.limit,
                        remaining=decision.remaining,
                        retry_after=decision.retry_after_seconds,
                    )
            return None
        except GatewayLimiterUnavailable:
            logger.error("Required Redis gateway admission limiter is unavailable")
            return jsonify(
                {
                    "error": "Gateway admission limiter unavailable",
                    "code": "GATEWAY_LIMITER_UNAVAILABLE",
                }
            ), 503

    # Nonproduction/test compatibility. Production never enters this branch.
    for bucket, limit, window, message in limits:
        current_usage = _cache_counter_value(cache.get(bucket)) if cache else 0
        if current_usage >= limit:
            return _rate_limit_response(
                message=message,
                limit=limit,
                remaining=0,
                retry_after=window,
            )
        if cache:
            cache.set(bucket, current_usage + 1, timeout=window)
    return None


def _production_admission_state_required() -> bool:
    return bool(
        current_app.config.get("DLE_USE_REDIS")
        or current_app.config.get("DLE_PRODUCTION_MODE")
    )


def _gateway_atomic_limiter() -> AtomicGatewayLimiter:
    existing = getattr(g, "_gateway_atomic_limiter", None)
    if existing is not None:
        return existing
    redis_url = current_app.config.get("DLE_REDIS_URL") or os.environ.get(
        "REDIS_URL", "redis://127.0.0.1:6379/0"
    )
    limiter_instance = AtomicGatewayLimiter.for_app(current_app, redis_url)
    g._gateway_atomic_limiter = limiter_instance
    return limiter_instance


def _acquire_client_concurrency(key_record):
    """Acquire an expiring per-client lease before entering governed work."""
    limit = _positive_int(getattr(key_record, "max_concurrent_requests", None))
    if not limit:
        return None, None
    lease_seconds = max(
        5,
        min(
            3600,
            int(current_app.config.get("DLE_GATEWAY_CONCURRENCY_LEASE_SECONDS", 300)),
        ),
    )
    bucket = f"gateway:admission:{key_record.id}:concurrency"
    lease_id = str(uuid.uuid4())

    if _production_admission_state_required():
        try:
            limiter_instance = _gateway_atomic_limiter()
            decision = limiter_instance.acquire_concurrency(
                bucket,
                lease_id=lease_id,
                limit=limit,
                lease_seconds=lease_seconds,
            )
        except GatewayLimiterUnavailable:
            logger.error("Required Redis gateway concurrency limiter is unavailable")
            return (
                jsonify(
                    {
                        "error": "Gateway admission limiter unavailable",
                        "code": "GATEWAY_LIMITER_UNAVAILABLE",
                    }
                ),
                503,
            ), None
        if not decision.allowed:
            return _rate_limit_response(
                message="Concurrent request limit exceeded for this client",
                limit=decision.limit,
                remaining=decision.remaining,
                retry_after=decision.retry_after_seconds,
            ), None
        return None, ("redis", limiter_instance, bucket, lease_id, lease_seconds)

    current_usage = _cache_counter_value(cache.get(bucket)) if cache else 0
    if current_usage >= limit:
        return _rate_limit_response(
            message="Concurrent request limit exceeded for this client",
            limit=limit,
            remaining=0,
            retry_after=lease_seconds,
        ), None
    if cache:
        cache.set(bucket, current_usage + 1, timeout=lease_seconds)
    return None, ("cache", None, bucket, lease_id, lease_seconds)


def _release_client_concurrency(lease) -> None:
    if not lease:
        return
    kind, limiter_instance, bucket, lease_id, lease_seconds = lease
    try:
        if kind == "redis":
            limiter_instance.release_concurrency(bucket, lease_id=lease_id)
        elif cache:
            current_usage = _cache_counter_value(cache.get(bucket))
            cache.set(bucket, max(0, current_usage - 1), timeout=lease_seconds)
    except GatewayLimiterUnavailable:
        logger.error("Gateway concurrency lease release failed; expiry will recover it")


# ============== API Key Authentication ==============

CLIENT_GATEWAY_PATH_PREFIXES = ("/v1/", "/api/v1/gateway/")


def _presented_client_key() -> Optional[str]:
    """Return the client key from X-API-Key or a bearer header, if any."""
    auth_header = request.headers.get("Authorization", "")
    api_key = request.headers.get("X-API-Key")
    if not api_key and auth_header.lower().startswith("bearer "):
        api_key = auth_header.split(" ", 1)[1].strip()
    return api_key or None


@limiter.request_filter
def _client_key_requests_use_per_key_limits() -> bool:
    """Keep client-key gateway calls out of the global per-IP limit.

    Every client app reaches the loopback listener from 127.0.0.1, so the
    global "200 per hour" per-IP default would make all apps and the desktop
    window share one small bucket and override each key's own limits. Client
    keys are already admitted by per-key minute, daily and concurrency limits
    in ``api_key_required``. Unknown, revoked or expired keys stay under the
    global limit.
    """
    if not request.path.startswith(CLIENT_GATEWAY_PATH_PREFIXES):
        return False
    return _verified_client_key() is not None


def _verified_client_key():
    """Verify the presented ``ukg_`` key once per request.

    The cache is keyed by the presented key and lives on ``request`` (not
    ``g``), because ``g`` can outlive one request when an outer app context
    is already pushed.
    """
    api_key = _presented_client_key()
    cached = getattr(request, "_dle_client_key_check", None)
    if cached is not None and cached[0] == api_key:
        return cached[1]
    record = (
        ExternalAPIKey.verify_key(api_key)
        if api_key and api_key.startswith("ukg_")
        else None
    )
    cast(Any, request)._dle_client_key_check = (api_key, record)
    return record


def api_key_required(f):
    """Decorator for endpoints that accept API key or session auth."""
    import inspect

    @wraps(f)
    async def decorated(*args, **kwargs):
        api_key = _presented_client_key()

        if api_key and api_key.startswith("ukg_"):
            # Validate API key (the rate-limit filter may have done it already)
            key_record = _verified_client_key()
            if not key_record:
                return jsonify(
                    {"error": "Invalid API key", "code": "INVALID_CLIENT_KEY"}
                ), 401

            admission_error = _enforce_client_admission_limits(key_record)
            if admission_error:
                return admission_error
            concurrency_error, concurrency_lease = _acquire_client_concurrency(
                key_record
            )
            if concurrency_error:
                return concurrency_error

            try:
                # Update content-free usage stats while the admission lease is held.
                key_record.total_requests = (key_record.total_requests or 0) + 1
                key_record.last_used_at = db.func.now()
                db.session.commit()

                g.api_key = key_record
                g.user_id = key_record.user_id

                if inspect.iscoroutinefunction(f):
                    result = await f(*args, **kwargs)
                else:
                    result = f(*args, **kwargs)
                response_obj = result[0] if isinstance(result, tuple) else result
                if (
                    concurrency_lease
                    and isinstance(response_obj, Response)
                    and response_obj.is_streamed
                ):
                    held_lease = concurrency_lease
                    response_obj.call_on_close(
                        lambda: _release_client_concurrency(held_lease)
                    )
                    concurrency_lease = None
                return result
            finally:
                if concurrency_lease:
                    _release_client_concurrency(concurrency_lease)

        # Fall back to session auth
        if current_user.is_authenticated:
            g.api_key = None
            g.user_id = current_user.id
            if inspect.iscoroutinefunction(f):
                return await f(*args, **kwargs)
            return f(*args, **kwargs)

        return jsonify(
            {"error": "Authentication required", "code": "AUTHENTICATION_REQUIRED"}
        ), 401

    decorated.__dle_auth_guard__ = "gateway-api-key-or-session"
    return decorated


# ============== Gateway Endpoints ==============


from backend.utils.responses import api_response


@gateway_bp.route("/capabilities", methods=["GET"])
@api_key_required
def gateway_capabilities():
    """Return only the virtual models and scopes visible to this principal."""
    api_key = getattr(g, "api_key", None)
    if api_key:
        scopes = normalize_client_scopes(
            api_key.permissions if isinstance(api_key.permissions, dict) else {}
        )
        if not scope_allows(scopes, "models:read"):
            return _api_key_scope_error("models:read")
    else:
        scopes = frozenset()
    profile = resolve_gateway_profile()
    # G-GEN=B0 (2026-08-12): generative answers use cloud BYOK only on mainline.
    # Local-model acceleration is not a product path; data plane remains local.
    return jsonify(
        {
            "contract_version": GATEWAY_CONTRACT_VERSION,
            "profile": profile.value,
            "virtual_models": virtual_model_catalog(),
            "scopes": sorted(scopes),
            "provider_credentials_exposed": False,
            "generative_locality": "cloud_byok",
            "local_model_acceleration": False,
        }
    )


def _openai_usage(raw_usage: Any) -> dict[str, int] | None:
    if not isinstance(raw_usage, dict):
        return None
    prompt = raw_usage.get("prompt_tokens", raw_usage.get("tokens_in"))
    completion = raw_usage.get("completion_tokens", raw_usage.get("tokens_out"))
    if (
        type(prompt) is not int
        or type(completion) is not int
        or prompt < 0
        or completion < 0
    ):
        return None
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": prompt + completion,
    }


def _score_fields(payload: dict) -> dict:
    measurement = payload.get(
        "governance_score_measurement", payload.get("confidence_measurement")
    )
    return {
        "governance_score": measured_score(
            measurement, payload.get("governance_score")
        ),
        "governance_score_measurement": measurement,
    }


def _ignored_parameters_header(ignored_parameters: list[str]) -> dict[str, str]:
    if not ignored_parameters:
        return {}
    return {"X-DLE-Ignored-Parameters": ",".join(ignored_parameters)}


def _openai_error(
    message: str,
    code: str,
    *,
    request_id: str,
    status: int,
    evidence: dict | None = None,
):
    return jsonify(
        {
            **({"dle": _score_fields(evidence)} if evidence is not None else {}),
            "error": {
                "message": message,
                "type": _OPENAI_ERROR_TYPES.get(
                    status,
                    "server_error" if status >= 500 else "invalid_request_error",
                ),
                "param": None,
                "code": code,
            },
            "request_id": request_id,
            "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        }
    ), status


_OPENAI_ERROR_TYPES = {
    400: "invalid_request_error",
    401: "authentication_error",
    403: "permission_error",
    404: "not_found_error",
    409: "conflict_error",
    413: "invalid_request_error",
    422: "invalid_request_error",
    429: "rate_limit_error",
}


def _openai_error_body(body, status: int) -> dict:
    """Map any gateway or app error body to OpenAI's error envelope."""
    body = body if isinstance(body, dict) else {}
    raw_error = body.get("error")
    nested = raw_error if isinstance(raw_error, dict) else {}
    message = (
        nested.get("message")
        or (raw_error if isinstance(raw_error, str) else None)
        or body.get("message")
        or HTTPStatus(status).phrase
    )
    code = body.get("code") or nested.get("code")
    # The compatibility endpoint has historically returned null on authentication
    # failures. Native clients receive the credential-specific code unchanged.
    if status == 401 and code in ("INVALID_CLIENT_KEY", "AUTHENTICATION_REQUIRED"):
        code = None
    details = nested.get("details")
    field_map = details.get("validation_errors") if isinstance(details, dict) else None
    param = None
    if isinstance(field_map, dict) and field_map:
        param = next(iter(field_map))
        field_errors = field_map.get(param)
        if isinstance(field_errors, list) and field_errors:
            message = f"{message}: {param}: {field_errors[0]}"
    envelope = {
        "error": {
            "message": str(message),
            "type": _OPENAI_ERROR_TYPES.get(
                status, "server_error" if status >= 500 else "invalid_request_error"
            ),
            "param": param,
            "code": str(code) if code else None,
        }
    }
    if details:
        envelope["error"]["details"] = details
    for key in ("request_id", "gateway_contract_version", "retry_after"):
        if key in body:
            envelope[key] = body[key]
    return envelope


@openai_compat_bp.after_request
def _openai_shaped_errors(response: Response) -> Response:
    """Every /v1 error uses OpenAI's envelope so client SDKs can read it.

    Covers errors raised before the view as well (auth, CSRF, rate limits).
    """
    if response.status_code < 400 or response.is_streamed:
        return response
    body = response.get_json(silent=True)
    error = body.get("error") if isinstance(body, dict) else None
    if (
        isinstance(error, dict)
        and error.get("type")
        and "message" in error
        and "param" in error
    ):
        return response
    response.set_data(json.dumps(_openai_error_body(body, response.status_code)))
    response.mimetype = "application/json"
    return response


@openai_compat_bp.route("/models", methods=["GET"])
@api_key_required
def openai_compatible_models():
    api_key = getattr(g, "api_key", None)
    if api_key:
        scopes = normalize_client_scopes(api_key.permissions or {})
        if not scope_allows(scopes, "models:read"):
            return _api_key_scope_error("models:read")
    created = int(datetime.now(UTC).timestamp())
    return jsonify(
        {
            "object": "list",
            "data": [
                {
                    "id": model_id,
                    "object": "model",
                    "created": created,
                    "owned_by": "datalogicengine",
                }
                for model_id in virtual_model_catalog()
            ],
            "dle": {
                "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                "provider_credentials_exposed": False,
            },
        }
    )


@openai_compat_bp.route("/chat/completions", methods=["POST"])
@api_key_required
async def openai_compatible_chat_completions():
    size_error = _gateway_request_size_error()
    if size_error:
        return size_error
    validated, validation_error = validate_pydantic_payload(
        OpenAIChatCompletionRequest,
        request.get_json(silent=True) or {},
    )
    if validation_error:
        return validation_error
    compatibility = validated.model_dump()
    ignored_parameters = validated.ignored_parameters()
    include_usage = bool(
        compatibility.get("stream_options")
        and compatibility["stream_options"].get("include_usage")
    )
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    native = {
        "messages": [
            {
                # OpenAI's ``developer`` role is its newer name for ``system``.
                "role": "system" if message["role"] == "developer" else message["role"],
                "content": message["content"],
            }
            for message in compatibility["messages"]
        ],
        "virtual_model": compatibility["model"],
        "request_id": request_id,
        "idempotency_key": request.headers.get("Idempotency-Key"),
        "temperature": compatibility["temperature"],
        "max_tokens": (
            compatibility.get("max_completion_tokens")
            or compatibility.get("max_tokens")
            or 1024
        ),
        "session_id": compatibility.get("user"),
        "constraints": {},
        "run_ukg_pipeline": True,
        "meta": {
            "compatibility_facade": "openai-chat-completions.v1",
        },
    }
    apply_virtual_model(native)
    required_scope = "stream" if compatibility["stream"] else "chat"
    policy_error = _apply_api_key_request_policy(native, required_scope=required_scope)
    if policy_error:
        return policy_error
    api_key_id = str(g.api_key.id) if getattr(g, "api_key", None) else None
    governed_request = _governed_request_from_payload(
        native,
        user_id=g.user_id,
        api_key_id=api_key_id,
        source="openai_compatibility",
    )

    if compatibility["stream"]:
        if native.get("idempotency_key"):
            return _openai_error(
                "Streaming resume is not available in the compatibility facade",
                "STREAM_IDEMPOTENCY_UNAVAILABLE",
                request_id=request_id,
                status=422,
            )

        def generate():
            gateway = LLMGateway(db_session=db.session)
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def events():
                scores = _score_fields({})
                yield {
                    "id": f"chatcmpl-{request_id}",
                    "object": "chat.completion.chunk",
                    "created": int(datetime.now(UTC).timestamp()),
                    "model": compatibility["model"],
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant"},
                            "finish_reason": None,
                        }
                    ],
                }
                async for item in gateway.process_stream(governed_request):
                    item_type = item.get("type") if isinstance(item, dict) else None
                    if item_type == "validation":
                        scores = _score_fields(item)
                    elif item_type == "chunk":
                        yield {
                            "id": f"chatcmpl-{request_id}",
                            "object": "chat.completion.chunk",
                            "created": int(datetime.now(UTC).timestamp()),
                            "model": compatibility["model"],
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {
                                        "content": str(item.get("content") or "")
                                    },
                                    "finish_reason": None,
                                }
                            ],
                            "dle": {
                                "delivery_mode": item.get("delivery_mode"),
                                "run_id": item.get("run_id"),
                            },
                        }
                    elif item_type == "done":
                        yield {
                            "id": f"chatcmpl-{request_id}",
                            "object": "chat.completion.chunk",
                            "created": int(datetime.now(UTC).timestamp()),
                            "model": compatibility["model"],
                            "choices": [
                                {
                                    "index": 0,
                                    "delta": {},
                                    "finish_reason": _openai_finish_reason(
                                        item.get("completion")
                                    ),
                                }
                            ],
                            "dle": {
                                "run_id": item.get("run_id"),
                                **scores,
                                "usage": item.get("usage") or None,
                                "ignored_parameters": ignored_parameters,
                            },
                        }
                        if include_usage:
                            yield {
                                "id": f"chatcmpl-{request_id}",
                                "object": "chat.completion.chunk",
                                "created": int(datetime.now(UTC).timestamp()),
                                "model": compatibility["model"],
                                "choices": [],
                                "usage": _openai_usage(item.get("usage")),
                            }
                    elif item_type == "error":
                        yield {
                            "dle": _score_fields(item),
                            "error": {
                                "message": _public_gateway_error(item.get("error")),
                                "type": "server_error",
                                "param": None,
                                "code": "GATEWAY_STREAM_FAILED",
                            },
                            "request_id": request_id,
                        }

            generator = events()
            try:
                while True:
                    try:
                        item = loop.run_until_complete(generator.__anext__())
                    except StopAsyncIteration:
                        break
                    yield f"data: {json.dumps(item)}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                try:
                    loop.run_until_complete(loop.shutdown_asyncgens())
                finally:
                    loop.close()
                    asyncio.set_event_loop(None)

        return Response(
            stream_with_context(generate()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                **_ignored_parameters_header(ignored_parameters),
            },
        )

    idempotency_record, idempotency_response = _begin_gateway_idempotency(native)
    if idempotency_response:
        return idempotency_response
    gateway = LLMGateway(db_session=db.session)
    try:
        governed_response = await gateway.process(governed_request)
    except Exception:
        logger.error("OpenAI compatibility execution failed", exc_info=True)
        result = _openai_error(
            "Gateway execution failed",
            "GATEWAY_INTERNAL_ERROR",
            request_id=request_id,
            status=500,
        )
        return _complete_gateway_idempotency(idempotency_record, result, failed=True)
    native_payload, native_status = _gateway_result_payload(governed_response, native)
    if native_status != 200:
        result = _openai_error(
            str(native_payload.get("error") or "Gateway request failed"),
            str(native_payload.get("code") or "GATEWAY_ERROR"),
            request_id=request_id,
            status=native_status,
            evidence=native_payload,
        )
        return _complete_gateway_idempotency(
            idempotency_record,
            result,
            run_id=native_payload.get("run_id"),
            failed=native_status >= 500,
        )
    result = jsonify(
        {
            "id": f"chatcmpl-{request_id}",
            "object": "chat.completion",
            "created": int(datetime.now(UTC).timestamp()),
            "model": compatibility["model"],
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": native_payload.get("response") or "",
                    },
                    "finish_reason": _openai_finish_reason(
                        getattr(governed_response, "completion", None)
                    ),
                }
            ],
            "usage": _openai_usage(native_payload.get("usage")),
            "dle": {
                "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                "ignored_parameters": ignored_parameters,
                "request_id": request_id,
                "run_id": native_payload.get("run_id"),
                "trace": native_payload.get("audit_trail"),
                **_score_fields(native_payload),
                "confidence_measurement": native_payload.get("confidence_measurement"),
                "provider_used": native_payload.get("provider_used"),
                "model_used": native_payload.get("model_used"),
                "sources": native_payload.get("sources") or [],
            },
        }
    )
    result.headers.update(_ignored_parameters_header(ignored_parameters))
    return _complete_gateway_idempotency(
        idempotency_record,
        result,
        run_id=native_payload.get("run_id"),
    )


def _validate_native_submission(*, job: bool = False):
    """Preserve validation details and expose the required GatewayError code."""
    schema: type[GatewayChatRequest] | type[DesktopGatewayChatRequest]
    if job:
        raw = request.get_json(silent=True)
        schema = GatewayAsyncRunCreate
    else:
        # Silent parsing collapses valid JSON null and a malformed body.
        # Keep the original chat 400 for missing or unparseable input.
        try:
            raw = request.get_json()
        except (BadRequest, UnsupportedMediaType):
            return None, _missing_chat_messages()
        if isinstance(raw, dict) and not raw.get("messages"):
            return None, _missing_chat_messages()
        schema = (
            GatewayChatRequest
            if getattr(g, "api_key", None)
            else DesktopGatewayChatRequest
        )
    validated, failure = validate_pydantic_payload(schema, raw)
    if not failure:
        return validated, None
    response, status = failure
    body = response.get_json()
    body["code"] = body["error"]["code"]
    return None, (jsonify(body), status)


def _missing_chat_messages():
    return jsonify({"error": "messages required", "code": "MESSAGES_REQUIRED"}), 400


@gateway_bp.route("/chat", methods=["POST"])
@api_key_required
async def gateway_chat():
    """
    Main gateway endpoint for chat completions.
    """
    size_error = _gateway_request_size_error()
    if size_error:
        return size_error
    validated_payload, validation_error_response = _validate_native_submission()
    if validation_error_response:
        return validation_error_response

    data = validated_payload.model_dump() if validated_payload else {}
    messages = data.get("messages", [])
    if not getattr(g, "api_key", None):
        messages = _desktop_session_messages(
            messages, session_id=data.get("session_id"), user_id=g.user_id
        )

    try:
        apply_virtual_model(data)
    except ValueError:
        return jsonify(
            {
                "error": "Invalid governed virtual-model selection",
                "code": "INVALID_VIRTUAL_MODEL",
            }
        ), 422

    policy_error = _apply_api_key_request_policy(data)
    if policy_error:
        return policy_error

    data["request_id"] = data.get("request_id") or str(uuid.uuid4())
    idempotency_record, idempotency_response = _begin_gateway_idempotency(data)
    if idempotency_response:
        return idempotency_response

    gateway = LLMGateway(db_session=db.session)
    output_tokens = await _chat_output_tokens(
        data, user_id=g.user_id, gateway=gateway, external=bool(g.api_key)
    )
    data["max_tokens"] = output_tokens

    gateway_request = GovernedRequest(
        messages=messages,
        request_id=data["request_id"],
        provider=data.get("provider"),
        model=data.get("model"),
        mode=data.get("mode") or "standard",
        constraints=data.get("constraints", {}),
        temperature=data.get("temperature", 0.7),
        max_tokens=output_tokens,
        user_id=g.user_id,
        session_id=data.get("session_id"),
        api_key_id=str(g.api_key.id) if g.api_key else None,
        metadata={
            **data.get("meta", {}),
            "legacy_run_ukg_pipeline": data.get("run_ukg_pipeline", True),
            "idempotency_key": data.get("idempotency_key"),
        },
        source="external_gateway" if g.api_key else "desktop_gateway",
        principal_kind="external_client" if g.api_key else "desktop",
        principal_id=str(g.api_key.id) if g.api_key else str(g.user_id),
    )

    # Process request. Pass the request-scoped DB session so governance can
    # persist AIAuditEvent rows and enforce the daily token budget (A3-5):
    # a bare LLMGateway() leaves AIGovernanceEngine.db None, silently no-opping
    # both. Mirrors the known-good chat.py live path.
    try:
        response = await gateway.process(gateway_request)
    except Exception:
        logger.error(
            "Governed gateway execution raised an unhandled failure", exc_info=True
        )
        return _complete_gateway_idempotency(
            idempotency_record,
            (
                jsonify(
                    {
                        "error": "Gateway execution failed",
                        "code": "GATEWAY_INTERNAL_ERROR",
                        "request_id": data["request_id"],
                        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                    }
                ),
                500,
            ),
            failed=True,
        )

    if not response:
        return _complete_gateway_idempotency(
            idempotency_record,
            (
                jsonify(
                    {
                        "error": "No response generated from any provider",
                        "code": "GATEWAY_INTERNAL_ERROR",
                        "request_id": data["request_id"],
                    }
                ),
                503,
            ),
            failed=True,
        )

    confidence_measurement = getattr(response, "confidence_measurement", None)
    if not isinstance(confidence_measurement, dict):
        confidence_measurement = None
    convergence = getattr(response, "convergence", None)
    if not isinstance(convergence, dict):
        convergence = None

    if not getattr(response, "ok", True):
        failure_class = _provider_failure_class(response)
        if get_offline_queue_enabled() and failure_class in REPLAYABLE_FAILURE_CLASSES:
            queued = enqueue_chat_request(
                data,
                owner_id=int(g.user_id),
                reason=failure_class,
                failure_class=failure_class,
            )
            result = (
                jsonify(
                    {
                        "error": _public_gateway_error(
                            response.error,
                            fallback="Gateway failed to generate a response",
                        ),
                        "code": "GATEWAY_QUEUED_OFFLINE",
                        "request_id": data["request_id"],
                        "run_id": response.run_id,
                        "audit_trail": _audit_trail_for_run(response.run_id),
                        "provider_used": response.provider_used,
                        "model_used": response.model_used,
                        "contract_version": response.contract_version,
                        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                        "virtual_model": data.get("virtual_model"),
                        "status": response.status,
                        "failure": response.failure,
                        "queued": True,
                        "queue_item": queued,
                    }
                ),
                202,
            )
            return _complete_gateway_idempotency(
                idempotency_record,
                result,
                run_id=response.run_id,
            )
        http_status, public_code = gateway_failure_http_status(response)
        result = (
            jsonify(
                {
                    "error": _public_gateway_error(
                        response.error,
                        fallback="Gateway failed to generate a response",
                    ),
                    "code": public_code,
                    "request_id": data["request_id"],
                    "run_id": response.run_id,
                    "audit_trail": _audit_trail_for_run(response.run_id),
                    "provider_used": response.provider_used,
                    "model_used": response.model_used,
                    "contract_version": response.contract_version,
                    "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                    "virtual_model": data.get("virtual_model"),
                    "status": response.status,
                    "failure": response.failure,
                    "governance_score": measured_score(
                        confidence_measurement, getattr(response, "confidence", None)
                    ),
                    "governance_score_measurement": confidence_measurement,
                    "confidence_measurement": confidence_measurement,
                    "convergence": convergence,
                }
            ),
            http_status,
        )
        return _complete_gateway_idempotency(
            idempotency_record,
            result,
            run_id=response.run_id,
            failed=http_status >= 500,
        )

    output_classification = None
    if isinstance(response.explainability, dict):
        output_classification = response.explainability.get("output_classification")
    confidence_score = measured_score(
        confidence_measurement, getattr(response, "confidence", None)
    )
    claims = getattr(response, "claims", None)
    if not isinstance(claims, list):
        claims = []
    evidence_count = getattr(response, "evidence_count", 0)
    if not isinstance(evidence_count, int):
        evidence_count = 0
    citations = getattr(response, "citations", None)
    if not isinstance(citations, list):
        citations = []
    validators = getattr(response, "validators", None)
    if not isinstance(validators, list):
        validators = []
    sources = getattr(response, "sources", None)
    if not isinstance(sources, list):
        sources = []

    response_payload = {
        "response": response.content,
        "request_id": data["request_id"],
        "run_id": response.run_id,
        "audit_trail": _audit_trail_for_run(response.run_id),
        "provider_used": response.provider_used,
        "model_used": response.model_used,
        "usage": response.usage,
        "trace_summary": _trace_summary_for_response(response),
        "coordinates": response.coordinate,
        "governance_score": confidence_score,
        "confidence_score": confidence_score,
        "governance_score_measurement": confidence_measurement,
        "confidence_measurement": confidence_measurement,
        "convergence": convergence,
        "claims": claims,
        "citations": citations,
        "sources": sources,
        "validators": validators,
        "evidence_count": evidence_count,
        "output_classification": output_classification,
        "warnings": response.warnings,
        "contract_version": response.contract_version,
        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        "virtual_model": data.get("virtual_model"),
        "status": response.status,
        "failure": response.failure,
        "source_ids": response.meta.get("source_ids", []),
    }
    if not getattr(g, "api_key", None):
        response_payload["completion"] = response.completion
        response_payload["mode"] = response.mode
        response_payload["confidence_display"] = response.confidence_display
        response_payload["provider_call_budget"] = response.provider_call_budget
    result = api_response(response_payload)
    return _complete_gateway_idempotency(
        idempotency_record,
        result,
        run_id=response.run_id,
    )


def _gateway_job_for_principal(job_id: str):
    parsed = _parse_uuid_or_404(job_id, "job_id")
    if isinstance(parsed, tuple):
        return None, parsed
    job = db.session.get(GatewayAsyncRun, parsed)
    if job is None:
        return None, (jsonify({"error": "Gateway job not found"}), 404)
    api_key = getattr(g, "api_key", None)
    if api_key and job.api_key_id != api_key.id:
        return None, (jsonify({"error": "Gateway job not found"}), 404)
    if not api_key and job.user_id != g.user_id and not current_user_is_owner():
        return None, (jsonify({"error": "Gateway job not found"}), 404)
    return job, None


def _gateway_job_envelope(job: GatewayAsyncRun) -> dict:
    return {
        **job.to_dict(),
        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        "status_url": f"/api/v1/gateway/runs/{job.id}",
        "result_url": f"/api/v1/gateway/runs/{job.id}/result",
        "cancel_url": f"/api/v1/gateway/runs/{job.id}/cancel",
    }


@gateway_bp.route("/runs", methods=["POST"])
@api_key_required
def create_gateway_run():
    """Create a durable, encrypted, bounded governed job."""
    size_error = _gateway_request_size_error()
    if size_error:
        return size_error
    validated, validation_error = _validate_native_submission(job=True)
    if validation_error:
        return validation_error
    data = validated.model_dump()
    try:
        apply_virtual_model(data)
    except ValueError:
        return jsonify(
            {
                "error": "Invalid governed virtual-model selection",
                "code": "INVALID_VIRTUAL_MODEL",
            }
        ), 422
    policy_error = _apply_api_key_request_policy(data, required_scope="run:create")
    if policy_error:
        return policy_error
    data["request_id"] = data.get("request_id") or str(uuid.uuid4())
    # Serialize admission before checking either idempotency or capacity.
    # SQLite has no row-level FOR UPDATE. It is the single-process test backend.
    guard = (
        _SQLITE_ADMISSION[int(g.user_id) % len(_SQLITE_ADMISSION)]
        if db.engine.dialect.name == "sqlite"
        else nullcontext()
    )
    with guard:
        reservation = _reserve_gateway_run(data)
    if not isinstance(reservation, GatewayAsyncRun):
        return reservation
    job = reservation
    get_gateway_job_runner(current_flask_app()).submit(str(job.id))
    response = jsonify(_gateway_job_envelope(job))
    response.headers["Location"] = f"/api/v1/gateway/runs/{job.id}"
    response.headers["Retry-After"] = "1"
    return response, 202


_SQLITE_ADMISSION = tuple(Lock() for _ in range(64))


def _reserve_gateway_run(data):
    # Lock a non-null principal even when the caller has no client key. This
    # transaction ends before dispatch, regardless of worker execution time.
    db.session.query(User.id).filter(User.id == g.user_id).with_for_update().one()
    api_key = getattr(g, "api_key", None)
    fingerprint = request_fingerprint(data)
    existing = GatewayAsyncRun.query.filter_by(
        api_key_id=api_key.id if api_key else None,
        user_id=g.user_id,
        idempotency_key=data["idempotency_key"],
    ).first()
    if existing is not None:
        if existing.request_sha256 != fingerprint:
            return jsonify(
                {
                    "error": "Idempotency key was already used with a different request",
                    "code": "IDEMPOTENCY_CONFLICT",
                    "request_id": existing.request_id,
                    "job_id": str(existing.id),
                }
            ), 409
        response = jsonify(_gateway_job_envelope(existing))
        response.headers["Idempotent-Replay"] = "true"
        response.headers["Location"] = f"/api/v1/gateway/runs/{existing.id}"
        return response, 202

    active_query = GatewayAsyncRun.query.filter(
        GatewayAsyncRun.status.in_(("queued", "running")),
        GatewayAsyncRun.user_id == g.user_id,
    )
    if api_key:
        active_query = active_query.filter(GatewayAsyncRun.api_key_id == api_key.id)
    queue_limit = int(current_app.config.get("DLE_GATEWAY_JOB_QUEUE_LIMIT", 100))
    if active_query.count() >= max(1, min(10_000, queue_limit)):
        response = jsonify(
            {
                "error": "Gateway job queue is full for this client",
                "code": "CLIENT_JOB_QUEUE_FULL",
            }
        )
        response.headers["Retry-After"] = "5"
        return response, 429

    encryption, ciphertext = encrypt_payload(data)
    now = datetime.now(UTC)
    retention_hours = max(
        1,
        min(
            24 * 30,
            int(current_app.config.get("DLE_GATEWAY_JOB_RETENTION_HOURS", 24)),
        ),
    )
    job = GatewayAsyncRun(
        request_id=data["request_id"],
        idempotency_key=data["idempotency_key"],
        request_sha256=fingerprint,
        api_key_id=api_key.id if api_key else None,
        user_id=g.user_id,
        status="queued",
        virtual_model=data["virtual_model"],
        request_encryption=encryption,
        request_ciphertext=ciphertext,
        expires_at=now + timedelta(hours=retention_hours),
    )
    db.session.add(job)
    db.session.commit()
    return job


@gateway_bp.route("/runs", methods=["GET"])
@api_key_required
def list_gateway_runs():
    api_key = getattr(g, "api_key", None)
    if api_key:
        scopes = normalize_client_scopes(api_key.permissions or {})
        if not scope_allows(scopes, "run:read"):
            return _api_key_scope_error("run:read")
    limit = max(1, min(request.args.get("limit", 50, type=int), 200))
    include_cursor = request.args.get("include_cursor", "false")
    if include_cursor not in {"true", "false"}:
        return jsonify(
            {"error": "Invalid include_cursor", "code": "INVALID_INCLUDE_CURSOR"}
        ), 400
    query = GatewayAsyncRun.query.filter_by(user_id=g.user_id)
    if api_key:
        query = query.filter_by(api_key_id=api_key.id)
    status = request.args.get("status")
    if status is not None:
        if status not in {
            "queued",
            "running",
            "completed",
            "failed",
            "cancelled",
            "expired",
        }:
            return jsonify({"error": "Invalid status", "code": "INVALID_STATUS"}), 400
        query = query.filter_by(status=status)
    cursor = request.args.get("cursor")
    if cursor is not None:
        try:
            timestamp, raw_id = cursor.rsplit("|", 1)
            boundary = datetime.fromisoformat(timestamp)
            boundary_id = uuid.UUID(raw_id)
            if boundary.tzinfo is not None:
                boundary = boundary.astimezone(UTC).replace(tzinfo=None)
        except (ValueError, OverflowError):
            return jsonify({"error": "Invalid cursor", "code": "INVALID_CURSOR"}), 400
        query = query.filter(
            (GatewayAsyncRun.created_at < boundary)
            | (
                (GatewayAsyncRun.created_at == boundary)
                & (GatewayAsyncRun.id < boundary_id)
            )
        )
    # v1 has a closed jobs-only response. Pagination and filtering opt into
    # the second envelope, even when there are no more rows.
    paged = include_cursor == "true" or status is not None or cursor is not None
    jobs = (
        query.order_by(GatewayAsyncRun.created_at.desc(), GatewayAsyncRun.id.desc())
        .limit(limit + 1 if paged else limit)
        .all()
    )
    items = [_gateway_job_envelope(job) for job in jobs[:limit]]
    if not paged:
        return jsonify({"jobs": items})
    next_cursor = None
    if len(jobs) > limit:
        last = jobs[limit - 1]
        next_cursor = f"{last.created_at.isoformat()}|{last.id}"
    return jsonify({"jobs": items, "next_cursor": next_cursor})


@gateway_bp.route("/runs/<job_id>", methods=["GET"])
@api_key_required
def get_gateway_run(job_id: str):
    api_key = getattr(g, "api_key", None)
    if api_key and not scope_allows(
        normalize_client_scopes(api_key.permissions or {}), "run:read"
    ):
        return _api_key_scope_error("run:read")
    job, lookup_error = _gateway_job_for_principal(job_id)
    if lookup_error:
        return lookup_error
    return jsonify(_gateway_job_envelope(job))


@gateway_bp.route("/runs/<job_id>/result", methods=["GET"])
@api_key_required
def get_gateway_run_result(job_id: str):
    api_key = getattr(g, "api_key", None)
    if api_key and not scope_allows(
        normalize_client_scopes(api_key.permissions or {}), "run:read"
    ):
        return _api_key_scope_error("run:read")
    job, lookup_error = _gateway_job_for_principal(job_id)
    if lookup_error:
        return lookup_error
    if job.status in {"queued", "running"}:
        response = jsonify(_gateway_job_envelope(job))
        response.headers["Retry-After"] = "1"
        return response, 202
    ciphertext = job.response_ciphertext
    if (
        not ciphertext
        and job.response_storage == "minio_ciphertext"
        and job.response_object_bucket
        and job.response_object_key
    ):
        try:
            from backend.storage import get_object_store

            object_store = get_object_store()
            if not object_store.exists(
                job.response_object_bucket, job.response_object_key
            ):
                response = jsonify(
                    {
                        **_gateway_job_envelope(job),
                        "code": "GATEWAY_JOB_RESULT_MATERIALIZING",
                    }
                )
                response.headers["Retry-After"] = "1"
                return response, 202
            encrypted_body = object_store.get(
                job.response_object_bucket,
                job.response_object_key,
            )
            if hashlib.sha256(encrypted_body).hexdigest() != job.response_sha256:
                raise RuntimeError("gateway job result hash mismatch")
            ciphertext = encrypted_body.decode("utf-8")
        except Exception:
            logger.error(
                "Gateway job result object could not be verified", exc_info=True
            )
            return jsonify(
                {
                    **_gateway_job_envelope(job),
                    "error": "Gateway job result is temporarily unavailable",
                    "code": "GATEWAY_JOB_RESULT_STORAGE_UNAVAILABLE",
                }
            ), 503
    if not ciphertext or not job.response_encryption:
        return jsonify(
            {
                **_gateway_job_envelope(job),
                "error": job.error_message or "Gateway job result is unavailable",
                "code": job.error_code or "GATEWAY_JOB_RESULT_UNAVAILABLE",
            }
        ), 409
    payload = decrypt_payload(job.response_encryption, ciphertext)
    return jsonify(
        {
            **payload,
            "job": _gateway_job_envelope(job),
        }
    ), int(job.response_status or 200)


@gateway_bp.route("/runs/<job_id>/cancel", methods=["POST"])
@api_key_required
def cancel_gateway_run(job_id: str):
    api_key = getattr(g, "api_key", None)
    if api_key and not scope_allows(
        normalize_client_scopes(api_key.permissions or {}), "run:cancel"
    ):
        return _api_key_scope_error("run:cancel")
    job, lookup_error = _gateway_job_for_principal(job_id)
    if lookup_error:
        return lookup_error
    if job.status in {"completed", "failed", "cancelled", "expired"}:
        return jsonify(
            {
                "error": "Gateway job is already in a terminal state",
                "code": "GATEWAY_JOB_TERMINAL",
                "job": _gateway_job_envelope(job),
            }
        ), 409
    runner = get_gateway_job_runner(current_flask_app())
    runner.cancel(job)
    if job.status == "queued":
        job.status = "cancelled"
        job.completed_at = datetime.now(UTC)
    db.session.commit()
    return jsonify(_gateway_job_envelope(job)), 202


@gateway_bp.route("/traces/<run_id>", methods=["GET"])
@api_key_required
def get_gateway_trace(run_id: str):
    """Return a redacted trace summary owned by the authenticated principal."""
    parsed = _parse_uuid_or_404(run_id, "run_id")
    if isinstance(parsed, tuple):
        return parsed
    run = db.session.get(TraceRun, parsed)
    if run is None:
        return jsonify({"error": "Gateway trace not found"}), 404

    api_key = getattr(g, "api_key", None)
    scopes: frozenset[str] = frozenset()
    if api_key:
        scopes = normalize_client_scopes(api_key.permissions or {})
        if not scope_allows(scopes, "trace:read"):
            return _api_key_scope_error("trace:read")
        owned = AIAuditEvent.query.filter_by(
            run_id=parsed,
            api_key_id=api_key.id,
        ).first()
        if owned is None:
            return jsonify({"error": "Gateway trace not found"}), 404
    elif run.user_id != g.user_id and not current_user_is_owner():
        return jsonify({"error": "Gateway trace not found"}), 404

    stages = (
        TraceStage.query.filter_by(run_id=parsed)
        .order_by(
            TraceStage.start_time.asc(),
            TraceStage.step_index.asc(),
            TraceStage.layer_index.asc(),
        )
        .all()
    )
    payload = {
        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
        "run_id": str(run.run_id),
        "status": run.status,
        "created_at": run.created_at.isoformat() if run.created_at else None,
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "provider_used": (
            run.data_snapshot.get("provider_used")
            if isinstance(run.data_snapshot, dict)
            else None
        ),
        "model": run.model_name,
        "policy_pack": {
            "id": run.policy_pack_id,
            "version": run.policy_pack_version,
        },
        "confidence": run.confidence,
        "truthgate_decision": run.truthgate_decision,
        "latency_ms": run.latency_ms,
        "stages": [
            {
                "stage_id": str(stage.stage_id),
                "name": stage.name,
                "type": stage.stage_type,
                "status": stage.status,
                "layer_index": stage.layer_index,
                "step_index": stage.step_index,
                "duration_ms": stage.duration_ms,
            }
            for stage in stages
        ],
        "evidence": None,
        "evidence_access": "not_requested_or_not_authorized",
    }
    if not api_key or scope_allows(scopes, "evidence:read"):
        evidence = TraceEvidence.query.filter_by(run_id=parsed).all()
        payload["evidence"] = [
            {
                "evidence_id": str(item.evidence_id),
                "source_type": item.source_type,
                "source_id": item.source_id,
                "title": item.source_title,
                "authority": item.authority,
                "locator": item.locator,
                "content_hash": item.content_hash,
            }
            for item in evidence
        ]
        payload["evidence_access"] = "authorized"
    return jsonify(payload)


@gateway_bp.route("/offline-queue", methods=["GET"])
@api_session_login_required
def get_offline_queue():
    """Return locally persisted desktop chat requests waiting for replay."""
    return api_response(list_queue(owner_id=int(g.auth_user.id)))


@gateway_bp.route("/requests/<request_id>/cancel", methods=["POST"])
@api_key_required
def cancel_gateway_request(request_id: str):
    """Cancel an active request by its client-visible request id or trace id."""
    api_key = getattr(g, "api_key", None)
    if api_key and not scope_allows(
        normalize_client_scopes(
            api_key.permissions if isinstance(api_key.permissions, dict) else {}
        ),
        "run:cancel",
    ):
        return _api_key_scope_error("run:cancel")
    if not CANCELLATION_REGISTRY.cancel(request_id):
        return jsonify(
            {
                "cancelled": False,
                "code": "REQUEST_NOT_ACTIVE",
                "message": "No active request matched that identifier.",
            }
        ), 404
    return api_response(
        {
            "cancelled": True,
            "request_id": request_id,
            "code": "CANCELLATION_REQUESTED",
        },
        status_code=202,
    )


@gateway_bp.route("/offline-queue", methods=["POST"])
@api_session_login_required
def add_offline_queue_item():
    """Explicitly queue a chat payload from the desktop renderer."""
    if not get_offline_queue_enabled():
        return jsonify({"error": "Offline queue is disabled"}), 409

    raw_data = request.get_json(silent=True) or {}
    payload = (
        _raw_value
        if isinstance(_raw_value := raw_data.get("payload"), dict)
        else raw_data
    )
    if not isinstance(payload, dict) or not payload.get("messages"):
        return jsonify({"error": "payload.messages required"}), 400

    failure_class = str(raw_data.get("failure_class") or "").strip().lower()
    compatibility = {
        "renderer_offline": "network",
        "network_unavailable": "network",
    }
    failure_class = compatibility.get(failure_class, failure_class)
    if failure_class not in REPLAYABLE_FAILURE_CLASSES:
        return jsonify(
            {
                "error": "failure_class must be network, provider_outage, or timeout",
                "code": "FAILURE_NOT_REPLAYABLE",
            }
        ), 400
    try:
        queued = enqueue_chat_request(
            payload,
            owner_id=int(g.auth_user.id),
            reason=failure_class,
            failure_class=failure_class,
        )
    except ValueError:
        logger.warning("Offline replay queue rejected an item at a configured limit")
        return jsonify(
            {
                "error": "Offline replay queue limit exceeded",
                "code": "OFFLINE_QUEUE_LIMIT",
            }
        ), 409
    return api_response({"queued": True, "queue_item": queued}, status_code=202)


@gateway_bp.route("/offline-queue/<item_id>", methods=["DELETE"])
@api_session_login_required
def delete_offline_queue_item(item_id: str):
    if not delete_item(item_id, owner_id=int(g.auth_user.id)):
        return jsonify({"error": "Queue item not found"}), 404
    return api_response({"deleted": True, "id": item_id})


def _prepare_offline_retry(retry: GovernedRequest) -> bool:
    """Bind a retry to its owner's conversation without repeating a saved turn."""
    session_id = LLMGateway._parse_uuid_or_none(retry.session_id)
    if retry.session_id and (
        session_id is None
        or not ChatSession.query.filter_by(id=session_id, user_id=retry.user_id).first()
    ):
        return False
    original = db.session.get(TraceRun, retry.original_trace_id)
    if original is None:
        # A renderer can queue a request before it ever reaches the gateway.
        return True
    if (
        original.user_id != retry.user_id
        or original.session_id != session_id
        or original.status
        in {
            "running",
            "completed",
            "abstained",
            "length_limited",
            "provider_incomplete",
        }
    ):
        return False
    if session_id is not None:
        saved = ChatMessage.query.filter_by(
            session_id=session_id, run_id=original.run_id, role="user"
        ).first()
        if saved and saved.content == original.input_message:
            # The orchestrator compares the governed query after normalization.
            retry.saved_retry_message = saved.content
    return True


def _offline_receipt_matches(response: Any, retry: GovernedRequest) -> bool:
    """A successful retry needs its own readable, finalized trace."""
    from sqlalchemy.exc import SQLAlchemyError

    run_id = LLMGateway._parse_uuid_or_none(getattr(response, "run_id", None))
    answer = getattr(response, "content", None)
    if (
        run_id is None
        or run_id == retry.original_trace_id
        or str(run_id) != retry.metadata.get("_trace_id", str(run_id))
        or retry.user_id is None
        or not isinstance(answer, str)
        or not answer.strip()
    ):
        return False
    try:
        run = db.session.get(TraceRun, run_id, populate_existing=True)
    except SQLAlchemyError:
        db.session.rollback()
        logger.exception("Could not verify the offline retry trace")
        return False
    if run is None or run.user_id != retry.user_id or run.created_at is None:
        return False
    # TraceRun stores UTC without an offset on SQLite and PostgreSQL.
    created = run.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    snapshot = run.data_snapshot if isinstance(run.data_snapshot, dict) else {}
    completion = snapshot.get("completion")
    disposition = (
        completion.get("disposition") if isinstance(completion, dict) else None
    )
    if snapshot.get("failure") or disposition in ("safety_blocked", "failed"):
        return False
    # A partial response is readable only with its matching completion metadata.
    partial = run.status in {"length_limited", "provider_incomplete"}
    return (
        created >= retry.created_at
        and run.session_id == LLMGateway._parse_uuid_or_none(retry.session_id)
        and run.completed_at is not None
        and (
            run.status in {"completed", "abstained"}
            or (partial and disposition == run.status)
        )
        and run.final_answer == answer
    )


@gateway_bp.route("/offline-queue/replay", methods=["POST"])
@api_session_login_required
def replay_offline_queue():
    """Run the existing async queue operation inside the session guard."""
    return current_app.ensure_sync(_replay_pending_requests)()


async def _replay_pending_requests():
    """Replay pending desktop chat requests through the normal gateway path."""
    owner_id = int(g.auth_user.id)
    queue = list_queue(owner_id=owner_id)
    pending = [item for item in queue["items"] if item.get("status") == "pending"]
    results: list[dict[str, Any]] = []
    # DB-bound so replayed requests are governance-audited (A3-5).
    gateway = LLMGateway(db_session=db.session)

    for snapshot in pending:
        item = claim_item(snapshot["id"], snapshot["attempts"], owner_id=owner_id)
        if item is None:
            continue
        payload = item["payload"]
        gateway_request = GovernedRequest(
            messages=payload.get("messages", []),
            request_id=str(payload.get("request_id") or uuid.uuid4()),
            provider=payload.get("provider"),
            model=payload.get("model"),
            mode=payload.get("mode", "standard"),
            constraints=payload.get("constraints", {}),
            temperature=payload.get("temperature", 0.7),
            max_tokens=payload.get("max_tokens") or 1024,
            user_id=getattr(g.auth_user, "id", None),
            session_id=payload.get("session_id"),
            api_key_id=None,
            metadata={**payload.get("meta", {}), "offline_replay": True},
            source="offline_replay",
            principal_kind="desktop",
            principal_id=str(getattr(g.auth_user, "id", "desktop")),
        )
        if not _prepare_offline_retry(gateway_request):
            error = (
                "Offline retry was not sent. Review the original request and session."
            )
            mark_item(
                item["id"],
                "review_required",
                error=error,
                expected_attempt=item["attempts"],
                owner_id=owner_id,
            )
            results.append(
                {"id": item["id"], "status": "review_required", "error": error}
            )
            continue
        response = await gateway.process(gateway_request)
        if response and response.ok:
            if not _offline_receipt_matches(response, gateway_request):
                # Dispatch already happened. Do not repeat a possibly billed effect.
                error = "Offline retry could not be verified. Review the saved trace before trying again."
                mark_item(
                    item["id"],
                    "failed",
                    error=error,
                    expected_attempt=item["attempts"],
                    owner_id=owner_id,
                )
                results.append({"id": item["id"], "status": "failed", "error": error})
                continue
            replay_response = {
                "run_id": response.run_id,
                "audit_trail": _audit_trail_for_run(response.run_id),
                "provider_used": response.provider_used,
                "model_used": response.model_used,
            }
            mark_item(
                item["id"],
                "completed",
                response=replay_response,
                expected_attempt=item["attempts"],
                owner_id=owner_id,
            )
            results.append(
                {"id": item.get("id"), "status": "completed", **replay_response}
            )
        else:
            error = (
                getattr(response, "error", None)
                if response
                else "No response generated"
            )
            replay_response = {}
            if response:
                replay_response = {
                    "run_id": response.run_id,
                    "audit_trail": _audit_trail_for_run(response.run_id),
                    "provider_used": response.provider_used,
                    "model_used": response.model_used,
                }
            public_error = _public_gateway_error(error, fallback="Replay failed")
            failure_class = _provider_failure_class(response) if response else None
            next_status = (
                "review_required"
                if not response or failure_class in REPLAYABLE_FAILURE_CLASSES
                else "failed"
            )
            mark_item(
                str(item.get("id")),
                next_status,
                error=public_error,
                response=replay_response or None,
                expected_attempt=item["attempts"],
                owner_id=owner_id,
            )
            results.append(
                {
                    "id": item.get("id"),
                    "status": next_status,
                    "error": public_error,
                    **replay_response,
                }
            )

    return api_response(
        {
            "replayed": len(results),
            "results": results,
            "queue": list_queue(owner_id=owner_id),
        }
    )


@gateway_bp.route("/chat/stream", methods=["POST"])
@api_key_required
async def gateway_chat_stream():
    """
    Streaming gateway endpoint.

    Returns Server-Sent Events (SSE) stream.
    """
    size_error = _gateway_request_size_error()
    if size_error:
        return size_error
    validated_payload, validation_error_response = _validate_native_submission()
    if validation_error_response:
        return validation_error_response

    data = validated_payload.model_dump() if validated_payload else {}
    messages = data.get("messages", [])
    if not getattr(g, "api_key", None):
        messages = _desktop_session_messages(
            messages, session_id=data.get("session_id"), user_id=g.user_id
        )

    if data.get("idempotency_key"):
        return jsonify(
            {
                "error": "Streaming idempotency and resume are not yet available",
                "code": "STREAM_IDEMPOTENCY_UNAVAILABLE",
            }
        ), 422

    try:
        apply_virtual_model(data)
    except ValueError:
        return jsonify(
            {
                "error": "Invalid governed virtual-model selection",
                "code": "INVALID_VIRTUAL_MODEL",
            }
        ), 422

    policy_error = _apply_api_key_request_policy(data, required_scope="stream")
    if policy_error:
        return policy_error

    output_tokens = await _chat_output_tokens(
        data,
        user_id=g.user_id,
        gateway=LLMGateway(db_session=db.session),
        external=bool(g.api_key),
    )

    gateway_request = GovernedRequest(
        messages=messages,
        request_id=data.get("request_id") or str(uuid.uuid4()),
        provider=data.get("provider"),
        model=data.get("model"),
        mode=data.get("mode") or "standard",
        constraints=data.get("constraints", {}),
        temperature=data.get("temperature", 0.7),
        max_tokens=output_tokens,
        user_id=g.user_id,
        session_id=data.get("session_id"),
        api_key_id=str(g.api_key.id) if g.api_key else None,
        metadata=data.get("meta", {}),
        source="gateway_stream",
        principal_kind="external_client" if g.api_key else "desktop",
        principal_id=str(g.api_key.id) if g.api_key else str(g.user_id),
    )

    def generate():
        # DB-bound so streamed chats are governance-audited (A3-5).
        gateway = LLMGateway(db_session=db.session)
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        try:

            async def stream():
                async for chunk in gateway.process_stream(gateway_request):
                    if isinstance(chunk, dict):
                        chunk = {
                            **chunk,
                            "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
                            "virtual_model": data.get("virtual_model"),
                        }
                    if (
                        isinstance(chunk, dict)
                        and chunk.get("run_id")
                        and chunk.get("type") in {"done", "error"}
                    ):
                        chunk = {
                            **chunk,
                            "audit_trail": _audit_trail_for_run(chunk.get("run_id")),
                        }
                    if isinstance(chunk, dict) and chunk.get("type") == "error":
                        chunk = {
                            **chunk,
                            "error": _public_gateway_error(
                                chunk.get("error"),
                                fallback="Gateway stream failed",
                            ),
                            "code": "GATEWAY_STREAM_FAILED",
                            "failure_code": chunk.get("failure_code")
                            or "GATEWAY_INTERNAL_ERROR",
                        }
                    yield f"data: {json.dumps(chunk)}\n\n"

            # Run async generator
            gen = stream()
            while True:
                try:
                    chunk = loop.run_until_complete(gen.__anext__())
                    yield chunk
                except StopAsyncIteration:
                    break

        except Exception:
            logger.error("Streaming gateway execution failed", exc_info=True)
            terminal = {
                "type": "error",
                "error": "Gateway stream failed",
                "code": "GATEWAY_STREAM_FAILED",
                "failure_code": "GATEWAY_INTERNAL_ERROR",
            }
            yield f"data: {json.dumps(terminal)}\n\n"
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()
                asyncio.set_event_loop(None)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@gateway_bp.route("/providers", methods=["GET"])
@api_key_required
def list_active_providers():
    """List active providers available to the user."""
    if getattr(g, "api_key", None):
        return _external_control_plane_error()
    providers = [
        provider
        for provider in LLMProvider.query.filter_by(is_active=True)
        .order_by(LLMProvider.priority)
        .all()
        if str(getattr(provider, "provider_type", "")).lower()
        in SUPPORTED_PROVIDER_TYPES
    ]
    api_key = getattr(g, "api_key", None)
    if api_key:
        allowed_providers = _normalize_allowlist(api_key.allowed_providers)
        if allowed_providers:
            providers = [
                p
                for p in providers
                if str(getattr(p, "provider_type", "")).lower() in allowed_providers
                or str(getattr(p, "name", "")).lower() in allowed_providers
            ]

    return jsonify(
        {
            "providers": [
                {
                    "id": str(p.id),
                    "name": p.name,
                    "type": p.provider_type,
                    "model": p.model_id,
                    "is_default": p.is_default,
                    "has_api_key": bool(getattr(p, "api_key_encrypted", None)),
                    "status": str(
                        (p.config or {}).get("availability_status")
                        or ("stored" if p.api_key_encrypted else "not_configured")
                    ),
                    "status_checked_at": (p.config or {}).get(
                        "availability_checked_at"
                    ),
                }
                for p in providers
            ]
        }
    )


@gateway_bp.route("/keys", methods=["POST"])
@api_session_login_required
def save_provider_key():
    """Create or update an LLM provider API key (basic UI helper).

    The app uses one user-selected cloud model (OpenAI ``gpt-6.3-astra`` or
    Google ``gemini-4-carbon``), so an API key is required.
    """
    data = request.get_json() or {}
    provider_type = str(data.get("provider") or "").strip().lower()
    api_key = str(data.get("key") or "").strip()
    model_id = str(data.get("model") or "").strip()
    auth_user = getattr(g, "auth_user", None) or current_user

    if not provider_type or not api_key:
        return jsonify({"error": "provider and key required"}), 400

    if provider_type not in SUPPORTED_PROVIDER_TYPES:
        return jsonify(
            {
                "error": "Unsupported provider selection",
                "supported_providers": sorted(SUPPORTED_PROVIDER_TYPES),
            }
        ), 400

    provider = (
        LLMProvider.query.filter_by(provider_type=provider_type)
        .order_by(LLMProvider.created_at.desc())
        .first()
    )

    if provider is None:
        provider = LLMProvider(
            name=provider_type.title(),
            provider_type=provider_type,
            is_active=True,
            created_by=auth_user.id,
        )
        db.session.add(provider)

    try:
        provider.model_id = validate_provider_model(
            provider_type,
            model_id or provider.model_id or default_model_for_provider(provider_type),
        )
    except ValueError:
        return jsonify(
            {
                "error": "Unsupported provider or model selection",
                "code": "INVALID_PROVIDER_MODEL",
            }
        ), 400
    provider.is_active = True
    provider.is_default = True
    provider.priority = 1
    provider.set_api_key(api_key)
    provider.config = {
        **(provider.config or {}),
        "availability_status": "stored",
        "availability_checked_at": None,
    }

    # Only one provider holds is_default=True.
    LLMProvider.query.filter(
        LLMProvider.id != provider.id,
        LLMProvider.is_default.is_(True),
    ).update({"is_default": False}, synchronize_session=False)

    db.session.commit()

    return jsonify({"success": True, "provider": provider.to_dict()})


@gateway_bp.route("/health", methods=["GET"])
@api_key_required
def gateway_health():
    """Authenticated capability health without provider invocation."""
    # Check provider availability
    providers = LLMProvider.query.filter_by(is_active=True).count()
    payload = {
        "status": "healthy" if providers > 0 else "degraded",
        "message": "Gateway operational"
        if providers > 0
        else "No providers configured",
        "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
    }
    if not getattr(g, "api_key", None):
        payload["active_providers"] = providers
    return jsonify(payload)


@gateway_bp.route("/network-status", methods=["GET"])
@limiter.exempt
@api_session_login_required
def network_status():
    """Cached local-first provider/network status for desktop IPC."""
    force = str(request.args.get("force") or "").lower() in {"1", "true", "yes", "on"}
    return jsonify(NetworkState.check(force=force))


@gateway_bp.route("/quad-analysis-status", methods=["GET"])
@api_session_login_required
def quad_analysis_status():
    """Latest compact quad analysis status for desktop IPC."""
    return jsonify(LLMGateway.get_quad_analysis_status())


@gateway_bp.route("/dmrf-status", methods=["GET"])
@api_session_login_required
def dmrf_status():
    """Latest compact DMRF status for desktop IPC."""
    try:
        from backend.dmrf import DMRFOrchestrator

        return jsonify(DMRFOrchestrator.status())
    except Exception as exc:
        logger.warning("DMRF status unavailable: %s", exc)
        return jsonify({"status": "unavailable"}), 503


@gateway_bp.route("/dsqp-persona-profiles", methods=["GET"])
@api_session_login_required
def dsqp_persona_profiles():
    """Construct compact DSQP persona profiles for desktop IPC."""
    query = request.args.get("query") or "DataLogicEngine desktop reasoning workflow"
    risk_domain = request.args.get("risk_domain") or "standard"
    try:
        from backend.dsqp import DSQPOrchestrator

        result = DSQPOrchestrator(timeout_seconds=5).construct_all_sync(
            query,
            {"active_axes": [8, 9, 10, 11]},
            active_axes=[8, 9, 10, 11],
            context={"query": query, "risk_domain": risk_domain, "dsqp_mode": True},
        )
        compact_profiles: list[dict[str, Any]] = []
        for axis, profile in sorted(result.get("profiles", {}).items()):
            components = profile.get("components", {})
            compact_profiles.append(
                {
                    "axis": int(axis),
                    "persona_type": profile.get("persona_type"),
                    "name": profile.get("name"),
                    "coverage_score": profile.get("coverage_score", 0),
                    "job_role": components.get("job_role", {}).get("title"),
                    "skills": components.get("skills", {}).get("items", [])[:4],
                    "chain_steps": len(profile.get("dsqp_chain", [])),
                }
            )
        return jsonify(
            {
                "success": True,
                "query": query,
                "profiles": compact_profiles,
                "partial": result.get("partial", False),
                "failures": result.get("failures", {}),
            }
        )
    except Exception as exc:
        logger.warning("DSQP persona profile construction failed: %s", exc)
        return jsonify(
            {
                "success": False,
                "profiles": [],
                "error": "DSQP profile construction failed",
            }
        ), 503


@gateway_bp.route("/sessions/<session_id>/messages", methods=["GET"])
@api_key_required
def get_session_messages(session_id):
    """Return the full transcript, or a chronological page before a message."""
    if getattr(g, "api_key", None):
        return _external_control_plane_error()

    try:
        session_uuid = uuid.UUID(session_id)
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid session_id"}), 400

    paged = "limit" in request.args or "before" in request.args
    raw_limit = request.args.get("limit", "50")
    if (
        len(request.args.getlist("limit")) > 1
        or len(raw_limit) > 3
        or not raw_limit.isascii()
        or not raw_limit.isdecimal()
        or not 1 <= int(raw_limit) <= 200
    ):
        return jsonify({"error": "Invalid limit"}), 400
    limit = int(raw_limit)
    before = request.args.get("before")
    if before is not None:
        try:
            before_id = uuid.UUID(before)
        except ValueError:
            return jsonify({"error": "Invalid before"}), 400
        if len(request.args.getlist("before")) > 1 or str(before_id) != before.lower():
            return jsonify({"error": "Invalid before"}), 400

    session = ChatSession.query.filter_by(id=session_uuid, user_id=g.user_id).first()
    if session is None:
        return jsonify({"error": "Session not found"}), 404

    query = ChatMessage.query.filter_by(session_id=session.id)
    next_cursor = None
    if paged:
        if before is not None:
            anchor = (
                query.with_entities(ChatMessage.created_at)
                .filter(ChatMessage.id == before_id)
                .first()
            )
            if anchor is None:
                return jsonify({"error": "Message not found"}), 404
            # Undated legacy messages precede dated ones on both supported stores.
            undated = ChatMessage.created_at.is_(None)
            if anchor.created_at is None:
                query = query.filter(undated, ChatMessage.id < before_id)
            else:
                query = query.filter(
                    undated
                    | (ChatMessage.created_at < anchor.created_at)
                    | (
                        (ChatMessage.created_at == anchor.created_at)
                        & (ChatMessage.id < before_id)
                    )
                )
        rows = (
            query.order_by(
                ChatMessage.created_at.desc().nulls_last(), ChatMessage.id.desc()
            )
            .limit(limit + 1)
            .all()
        )
        messages = list(reversed(rows[:limit]))
        if len(rows) > limit:
            next_cursor = str(messages[0].id)
    else:
        messages = query.order_by(
            ChatMessage.created_at.asc(), ChatMessage.id.asc()
        ).all()

    run_ids = list({m.run_id for m in messages if m.role == "assistant" and m.run_id})
    trace_metadata_by_run = {}
    for start in range(0, len(run_ids), 400):
        rows = db.session.query(
            TraceRun.run_id, TraceRun.data_snapshot, TraceRun.model_name
        ).filter(
            TraceRun.run_id.in_(run_ids[start : start + 400]),
            (TraceRun.user_id == g.user_id)
            | ((TraceRun.user_id.is_(None)) & (TraceRun.session_id == session.id)),
        )
        for run_id, snapshot, model in rows:
            snapshot = snapshot if isinstance(snapshot, dict) else {}
            info = {
                "model_used": model,
                **{
                    key: snapshot[key]
                    for key in (
                        "provider_used",
                        "warnings",
                        "completion",
                        "governed_mode",
                        "confidence_display",
                        "provider_call_budget",
                    )
                    if key in snapshot
                },
            }
            convergence = snapshot.get("convergence")
            if isinstance(convergence, dict) and isinstance(
                convergence.get("unsupported_claim_ids"), list
            ):
                info["unsupported_claim_count"] = len(
                    convergence["unsupported_claim_ids"]
                )
            trace_metadata_by_run[run_id] = info

    return jsonify(
        {
            **({"next_cursor": next_cursor} if paged else {}),
            "messages": [
                {
                    "id": str(m.id),
                    "role": m.role,
                    "content": m.content,
                    "timestamp": m.created_at.strftime("%H:%M") if m.created_at else "",
                    "created_at": (
                        m.created_at.astimezone(UTC)
                        if m.created_at.tzinfo
                        else m.created_at.replace(tzinfo=UTC)
                    ).isoformat()
                    if m.created_at
                    else None,
                    **(
                        {
                            key: trace_metadata_by_run[m.run_id][key]
                            for key in (
                                "provider_used",
                                "model_used",
                                "warnings",
                                "unsupported_claim_count",
                            )
                            if key in trace_metadata_by_run[m.run_id]
                        }
                        if m.role == "assistant" and m.run_id in trace_metadata_by_run
                        else {}
                    ),
                    "is_enhanced": m.is_enhanced,
                    "run_id": str(m.run_id) if m.run_id else None,
                    "completion": (
                        (trace_metadata_by_run.get(m.run_id) or {}).get("completion")
                        if m.role == "assistant" and m.run_id
                        else None
                    ),
                    "mode": (
                        (trace_metadata_by_run.get(m.run_id) or {}).get("governed_mode")
                        if m.role == "assistant" and m.run_id
                        else None
                    )
                    or ("enhanced" if m.is_enhanced else "standard"),
                    "confidence_display": (
                        (trace_metadata_by_run.get(m.run_id) or {}).get(
                            "confidence_display"
                        )
                        if m.role == "assistant" and m.run_id
                        else None
                    ),
                    "provider_call_budget": (
                        (trace_metadata_by_run.get(m.run_id) or {}).get(
                            "provider_call_budget"
                        )
                        if m.role == "assistant" and m.run_id
                        else None
                    ),
                }
                for m in messages
            ],
        }
    )


@gateway_bp.route("/sessions", methods=["POST"])
@api_key_required
def create_user_session():
    """Create or idempotently resolve a principal-owned desktop chat session."""
    if getattr(g, "api_key", None):
        return _external_control_plane_error()

    validated, validation_error = validate_pydantic_payload(
        GatewaySessionCreateRequest,
        request.get_json(silent=True) or {},
    )
    if validation_error:
        return validation_error
    payload = validated.model_dump() if validated else {}

    try:
        ensured = ensure_chat_session(
            db.session,
            session_id=payload.get("session_id"),
            user_id=g.user_id,
            mode=payload.get("mode") or "chat",
        )
    except ChatSessionInvalid:
        return jsonify(
            {
                "error": "Invalid chat session request",
                "code": "INVALID_CHAT_SESSION",
            }
        ), 422
    except ChatSessionNotFound:
        return jsonify(
            {
                "error": "Chat session not found",
                "code": "CHAT_SESSION_NOT_FOUND",
            }
        ), 404
    except ChatSessionPersistenceError:
        logger.exception("Desktop chat-session persistence failed")
        return jsonify(
            {
                "error": "Chat session could not be persisted",
                "code": "CHAT_SESSION_PERSISTENCE_FAILED",
            }
        ), 500

    return jsonify(
        {
            "session": ensured.session.to_dict(),
            "created": ensured.created,
        }
    ), 201 if ensured.created else 200


@gateway_bp.route("/sessions", methods=["GET"])
@api_key_required
def list_user_sessions():
    """List chat sessions for the current user."""
    if getattr(g, "api_key", None):
        return _external_control_plane_error()
    sessions = (
        ChatSession.query.filter_by(user_id=g.user_id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )

    return jsonify({"sessions": [s.to_dict() for s in sessions]})


# ============== Admin Endpoints ==============


def admin_required(f):
    """Require admin access."""

    @wraps(f)
    @api_session_login_required
    def decorated(*args, **kwargs):
        if not current_user_is_owner():
            return jsonify({"error": "Admin access required"}), 403
        return f(*args, **kwargs)

    return decorated


@admin_bp.route("/egress-audit/pending", methods=["GET"])
@admin_required
def get_pending_egress_audit_attempts():
    """Show verified unfinished model attempts to the local owner."""
    from backend.security.audit_logger import AuditReplicaError

    audit = current_app.extensions.get("dle_audit_logger")
    if (
        current_app.config.get("DLE_EXPERIMENTAL_EGRESS_AUDIT") is not True
        or audit is None
        or not callable(getattr(audit, "pending_egress_attempts", None))
    ):
        return jsonify({"error": "Egress audit is unavailable"}), 503
    try:
        pending = audit.pending_egress_attempts()
    except AuditReplicaError:
        return jsonify({"error": "Egress audit verification failed"}), 503
    return jsonify(
        {
            "pending_attempts": pending,
            "notice": "Pending attempts may be active or interrupted; sending is not established.",
            "scope": "experimental_model_http",
        }
    )


@admin_bp.route("/egress-configuration", methods=["GET"])
@admin_required
def get_effective_egress_configuration():
    """Show the local owner the effective model egress boundary (CR-B6).

    Read-only. Reports permitted model origins, air-gap state and configured
    model endpoints without API keys or raw endpoint text.
    """
    from sqlalchemy.exc import SQLAlchemyError

    from backend.llm_gateway.egress_configuration import (
        build_effective_egress_configuration,
    )

    audit_enabled = current_app.config.get("DLE_EXPERIMENTAL_EGRESS_AUDIT", False)
    if not isinstance(audit_enabled, bool):
        return jsonify({"error": "Egress configuration is unavailable"}), 503
    try:
        records = (
            LLMProvider.query.filter_by(is_active=True)
            .order_by(LLMProvider.priority)
            .all()
        )
    except SQLAlchemyError:
        logger.exception("Effective egress configuration could not read providers")
        return jsonify({"error": "Egress configuration is unavailable"}), 503
    report = build_effective_egress_configuration(
        records, egress_audit_enabled=audit_enabled
    )
    report["source"] = "running_instance"
    return jsonify(report)


@admin_bp.route("/providers", methods=["GET"])
@api_session_login_required
def list_providers():
    """List all providers (admin view)."""
    providers = LLMProvider.query.order_by(LLMProvider.priority).all()
    return jsonify({"providers": [p.to_dict(include_key=False) for p in providers]})


@admin_bp.route("/providers", methods=["POST"])
@admin_required
def create_provider():
    """Create a new provider."""
    data = request.get_json() or {}
    actor = get_authenticated_principal()

    required = ["name", "provider_type"]
    for field in required:
        if not data.get(field):
            return jsonify({"error": f"{field} required"}), 400

    try:
        provider_type = normalize_provider_type(data["provider_type"])
        model_id = validate_provider_model(provider_type, data.get("model_id"))
    except ValueError:
        return jsonify(
            {
                "error": "Unsupported provider or model selection",
                "code": "INVALID_PROVIDER_MODEL",
            }
        ), 400

    provider = LLMProvider(
        name=data["name"],
        provider_type=provider_type,
        endpoint=data.get("endpoint"),
        model_id=model_id,
        deployment_name=data.get("deployment_name"),
        api_version=data.get("api_version"),
        is_active=data.get("is_active", True),
        is_default=data.get("is_default", False),
        priority=data.get("priority", 100),
        rate_limit_rpm=data.get("rate_limit_rpm"),
        rate_limit_tpm=data.get("rate_limit_tpm"),
        timeout_seconds=data.get("timeout_seconds", 120),
        max_retries=min(2, max(1, int(data.get("max_retries", 2)))),
        config={
            **(
                _raw_value if isinstance(_raw_value := data.get("config"), dict) else {}
            ),
            "availability_status": "stored"
            if data.get("api_key")
            else "not_configured",
        },
        created_by=actor.id,
    )

    # Set API key if provided
    if data.get("api_key"):
        provider.set_api_key(data["api_key"])

    # If setting as default, unset other defaults
    if provider.is_default:
        LLMProvider.query.filter_by(is_default=True).update({"is_default": False})

    db.session.add(provider)
    db.session.commit()

    return jsonify(provider.to_dict()), 201


@admin_bp.route("/providers/<provider_id>", methods=["GET"])
@api_session_login_required
def get_provider(provider_id):
    """Get provider details."""
    parsed = _parse_uuid_or_404(provider_id, "provider_id")
    if isinstance(parsed, tuple):
        return parsed
    provider = LLMProvider.query.get_or_404(parsed)
    return jsonify(provider.to_dict(include_key=False))


@admin_bp.route("/providers/<provider_id>", methods=["PATCH"])
@admin_required
def update_provider(provider_id):
    """Update a provider."""
    parsed = _parse_uuid_or_404(provider_id, "provider_id")
    if isinstance(parsed, tuple):
        return parsed
    provider = LLMProvider.query.get_or_404(parsed)
    data = request.get_json() or {}

    # Update fields
    if "name" in data:
        provider.name = data["name"]
    if "endpoint" in data:
        provider.endpoint = data["endpoint"]
    if "model_id" in data:
        try:
            provider.model_id = validate_provider_model(
                provider.provider_type, data["model_id"]
            )
        except ValueError:
            return jsonify(
                {
                    "error": "Unsupported provider or model selection",
                    "code": "INVALID_PROVIDER_MODEL",
                }
            ), 400
    if "deployment_name" in data:
        provider.deployment_name = data["deployment_name"]
    if "api_version" in data:
        provider.api_version = data["api_version"]
    if "is_active" in data:
        provider.is_active = data["is_active"]
    if "priority" in data:
        provider.priority = data["priority"]
    if "rate_limit_rpm" in data:
        provider.rate_limit_rpm = data["rate_limit_rpm"]
    if "rate_limit_tpm" in data:
        provider.rate_limit_tpm = data["rate_limit_tpm"]
    if "timeout_seconds" in data:
        provider.timeout_seconds = data["timeout_seconds"]
    if "max_retries" in data:
        provider.max_retries = min(2, max(1, int(data["max_retries"])))
    if "config" in data:
        provider.config = data["config"]

    # Update API key if provided
    if "api_key" in data and data["api_key"]:
        provider.set_api_key(data["api_key"])
        provider.config = {
            **(provider.config or {}),
            "availability_status": "stored",
            "availability_checked_at": None,
        }

    # Handle default setting
    if data.get("is_default"):
        LLMProvider.query.filter(LLMProvider.id != provider.id).update(
            {"is_default": False}
        )
        provider.is_default = True

    db.session.commit()
    return jsonify(provider.to_dict())


@admin_bp.route("/providers/<provider_id>", methods=["DELETE"])
@admin_required
def delete_provider(provider_id):
    """Delete a provider."""
    parsed = _parse_uuid_or_404(provider_id, "provider_id")
    if isinstance(parsed, tuple):
        return parsed
    provider = LLMProvider.query.get_or_404(parsed)
    db.session.delete(provider)
    db.session.commit()
    return jsonify({"message": "Provider deleted"}), 200


@gateway_bp.route("/providers/<provider_id>/test", methods=["POST"])
@api_session_login_required
def test_provider(provider_id):
    """Run a bounded live provider/model availability classification."""
    parsed = _parse_uuid_or_404(provider_id, "provider_id")
    if isinstance(parsed, tuple):
        return parsed
    provider = LLMProvider.query.get_or_404(parsed)

    adapter = None
    provider.config = {
        **(provider.config or {}),
        "availability_status": "validating",
        "availability_checked_at": datetime.now(UTC).isoformat(),
    }
    db.session.commit()
    try:
        gateway = LLMGateway()
        adapter = gateway._create_sdk_provider(provider)
        if adapter is None:
            raise ConnectionError("Failed to create provider adapter")
        start_time = datetime.now(UTC)
        response = asyncio.run(
            asyncio.wait_for(
                adapter.complete(
                    messages=[{"role": "user", "content": "Hello, are you online?"}],
                    model=validate_provider_model(
                        provider.provider_type, provider.model_id
                    ),
                    # Modern thinking models need room for internal reasoning plus
                    # a short visible answer; 16 tokens can yield a false failure.
                    max_tokens=256,
                ),
                timeout=min(30, max(1, int(provider.timeout_seconds or 30))),
            )
        )
        duration = (datetime.now(UTC) - start_time).total_seconds() * 1000
        provider.config = {
            **(provider.config or {}),
            "availability_status": "available",
            "availability_checked_at": datetime.now(UTC).isoformat(),
            "availability_failure_class": None,
        }
        db.session.commit()
        return jsonify(
            {
                "success": True,
                "status": "available",
                "model": response.model or provider.model_id,
                "latency_ms": round(duration, 2),
                "message": "Provider and model are available",
            }
        )

    except Exception as exc:
        logger.error(
            "Provider test failed for %s (%s)", provider_id, type(exc).__name__
        )
        classified = classify_provider_failure(exc)
        limited = classified.failure_class in {
            ProviderFailureClass.RATE_LIMITED,
            ProviderFailureClass.QUOTA_EXHAUSTED,
            ProviderFailureClass.BILLING_SUSPENDED,
        }
        invalid = classified.failure_class in {
            ProviderFailureClass.INVALID_KEY,
            ProviderFailureClass.INVALID_MODEL,
            ProviderFailureClass.UNAUTHORIZED_MODEL,
        }
        provider.config = {
            **(provider.config or {}),
            "availability_status": "limited"
            if limited
            else ("invalid" if invalid else "unavailable"),
            "availability_checked_at": datetime.now(UTC).isoformat(),
            "availability_failure_class": classified.failure_class.value,
        }
        db.session.commit()
        if classified.failure_class is ProviderFailureClass.INVALID_KEY:
            return jsonify(
                {
                    "success": False,
                    "status": "invalid",
                    "error": "Invalid API key",
                    "detail": "The saved API key was rejected by the provider. Update the key and try again.",
                    "code": "INVALID_API_KEY",
                }
            ), 401
        if limited:
            return jsonify(
                {
                    "success": False,
                    "status": "limited",
                    "error": "Rate limited or quota exceeded",
                    "detail": "The provider rejected the request due to rate limits or quota. Check your plan/billing.",
                    "code": "RATE_LIMITED",
                }
            ), 429
        if classified.failure_class in {
            ProviderFailureClass.INVALID_MODEL,
            ProviderFailureClass.UNAUTHORIZED_MODEL,
        }:
            return jsonify(
                {
                    "success": False,
                    "status": "invalid",
                    "error": "Model unavailable",
                    "detail": "The configured model is not available for this key/provider.",
                    "code": "INVALID_MODEL",
                }
            ), 422
        if classified.failure_class in {
            ProviderFailureClass.TIMEOUT,
            ProviderFailureClass.NETWORK,
            ProviderFailureClass.PROVIDER_OUTAGE,
        }:
            return jsonify(
                {
                    "success": False,
                    "status": "unavailable",
                    "error": "Provider request timed out"
                    if classified.failure_class is ProviderFailureClass.TIMEOUT
                    else "Network error reaching provider",
                    "detail": "The provider did not respond before the deadline."
                    if classified.failure_class is ProviderFailureClass.TIMEOUT
                    else "Could not reach the provider endpoint. Check your internet connection.",
                    "code": "TIMEOUT"
                    if classified.failure_class is ProviderFailureClass.TIMEOUT
                    else "NETWORK_ERROR",
                }
            ), 504 if classified.failure_class is ProviderFailureClass.TIMEOUT else 503
        return jsonify(
            {
                "success": False,
                "status": "unavailable",
                "error": "Provider connectivity check failed",
                "detail": "The provider test failed for an unexpected reason. See logs for details.",
                "code": "PROVIDER_TEST_FAILED",
            }
        ), 502
    finally:
        if adapter is not None:
            try:
                close_result = adapter.close()
                if asyncio.iscoroutine(close_result):
                    asyncio.run(close_result)
            except Exception:
                logger.debug("Provider test client close failed", exc_info=True)


# ============== AI Governance Registry ==============


@admin_bp.route("/prompt-templates", methods=["GET"])
@api_session_login_required
def list_prompt_templates():
    """List registered prompt templates."""
    query = PromptTemplate.query.order_by(
        PromptTemplate.template_key.asc(), PromptTemplate.created_at.desc()
    )
    if not current_user_is_owner():
        query = query.filter(PromptTemplate.is_active)
    templates = query.all()
    return jsonify({"prompt_templates": [template.to_dict() for template in templates]})


@admin_bp.route("/prompt-templates", methods=["POST"])
@admin_required
def create_prompt_template():
    """Create a versioned prompt template."""
    data = request.get_json() or {}
    actor = get_authenticated_principal()
    template_key = str(data.get("template_key") or "").strip()
    version = str(data.get("version") or "1.0.0").strip()
    template_body = str(data.get("template_body") or "").strip()

    if not template_key or not template_body:
        return jsonify({"error": "template_key and template_body required"}), 400

    existing = PromptTemplate.query.filter_by(
        template_key=template_key, version=version
    ).first()
    if existing:
        return jsonify({"error": "Prompt template version already exists"}), 409

    template = PromptTemplate(
        template_key=template_key,
        version=version,
        template_body=template_body,
        description=data.get("description"),
        template_metadata=_raw_value
        if isinstance(_raw_value := data.get("metadata"), dict)
        else {},
        is_active=bool(data.get("is_active", True)),
        created_by=actor.id,
    )
    db.session.add(template)
    db.session.commit()
    return jsonify(template.to_dict()), 201


@admin_bp.route("/prompt-templates/<string:template_id>", methods=["PATCH"])
@admin_required
def update_prompt_template(template_id: str):
    """Update fields on an existing prompt template."""
    template = PromptTemplate.query.get(template_id)
    if not template:
        return jsonify({"error": "Not found"}), 404

    data = request.get_json() or {}
    editable = ("template_body", "description", "is_active")
    for field in editable:
        if field in data:
            setattr(template, field, data[field])

    # Allow submitting for review via PATCH.
    if data.get("submit_for_review") and template.approval_state == "draft":
        template.approval_state = "pending_review"
        template.submitted_for_review_at = datetime.now(UTC)

    db.session.commit()
    return jsonify(template.to_dict())


@admin_bp.route("/prompt-templates/<string:template_id>/approve", methods=["POST"])
@admin_required
def approve_prompt_template(template_id: str):
    """Approve a prompt template so it can be used by the governance engine."""
    actor = get_authenticated_principal()
    template = PromptTemplate.query.get(template_id)
    if not template:
        return jsonify({"error": "Not found"}), 404

    template.approval_state = "approved"
    template.approved_by = actor.id
    template.approved_at = datetime.now(UTC)
    template.rejected_reason = None
    db.session.commit()
    return jsonify(template.to_dict())


@admin_bp.route("/prompt-templates/<string:template_id>/reject", methods=["POST"])
@admin_required
def reject_prompt_template(template_id: str):
    """Reject a prompt template with an optional reason."""
    template = PromptTemplate.query.get(template_id)
    if not template:
        return jsonify({"error": "Not found"}), 404

    data = request.get_json() or {}
    template.approval_state = "rejected"
    template.rejected_reason = str(data.get("reason", "")).strip() or None
    template.is_active = False
    db.session.commit()
    return jsonify(template.to_dict())


@admin_bp.route("/prompt-templates/<string:template_id>", methods=["DELETE"])
@admin_required
def delete_prompt_template(template_id: str):
    """Permanently delete a prompt template."""
    template = PromptTemplate.query.get(template_id)
    if not template:
        return jsonify({"error": "Not found"}), 404

    db.session.delete(template)
    db.session.commit()
    return jsonify({"success": True, "deleted_id": template_id})


@admin_bp.route("/routing-policies", methods=["GET"])
@api_session_login_required
def list_routing_policies():
    """List registered model routing policies."""
    query = ModelRoutingPolicy.query.order_by(
        ModelRoutingPolicy.policy_name.asc(),
        ModelRoutingPolicy.created_at.desc(),
    )
    if not current_user_is_owner():
        query = query.filter(ModelRoutingPolicy.is_active)
    policies = query.all()
    return jsonify({"routing_policies": [policy.to_dict() for policy in policies]})


@admin_bp.route("/routing-policies", methods=["POST"])
@admin_required
def create_routing_policy():
    """Create a versioned model routing policy."""
    data = request.get_json() or {}
    actor = get_authenticated_principal()
    policy_name = str(data.get("policy_name") or "").strip()
    version = str(data.get("version") or "1.0.0").strip()
    rules = data.get("rules")

    if not policy_name or not isinstance(rules, dict):
        return jsonify({"error": "policy_name and rules object required"}), 400

    existing = ModelRoutingPolicy.query.filter_by(
        policy_name=policy_name, version=version
    ).first()
    if existing:
        return jsonify({"error": "Routing policy version already exists"}), 409

    policy = ModelRoutingPolicy(
        policy_name=policy_name,
        version=version,
        rules=rules,
        is_active=bool(data.get("is_active", True)),
        created_by=actor.id,
    )
    db.session.add(policy)
    db.session.commit()
    return jsonify(policy.to_dict()), 201


@admin_bp.route("/ai-audit", methods=["GET"])
@api_session_login_required
def list_ai_audit_events():
    """List AI audit trail events with model/version/policy metadata."""
    actor = get_authenticated_principal()
    limit = request.args.get("limit", 100, type=int)
    limit = max(1, min(limit, 500))
    query = AIAuditEvent.query.order_by(AIAuditEvent.created_at.desc())
    if not current_user_is_owner():
        query = query.filter_by(user_id=actor.id)
    events = query.limit(limit).all()
    return jsonify({"events": [event.to_dict() for event in events]})


# ============== API Key Management ==============


def _client_key_for_actor(key_id: str, actor):
    parsed = _parse_uuid_or_404(key_id, "key_id")
    if isinstance(parsed, tuple):
        return None, parsed
    api_key = db.session.get(ExternalAPIKey, parsed)
    if api_key is None or api_key.deleted_at is not None:
        return None, (jsonify({"error": "API key not found"}), 404)
    if api_key.user_id != actor.id and not current_user_is_owner():
        return None, (jsonify({"error": "Access denied"}), 403)
    return api_key, None


def _add_client_key_audit(
    *, actor_id, action: str, key_record, details: dict | None = None
):
    safe_details = {
        "client_key_id": str(getattr(key_record, "id", "") or ""),
        "key_prefix": str(getattr(key_record, "key_prefix", "") or ""),
        **(details or {}),
    }
    db.session.add(
        AuditLog(
            user_id=actor_id,
            action=action,
            details=json.dumps(safe_details, sort_keys=True),
            ip_address=request.remote_addr,
        )
    )


def _cancel_active_jobs_for_key(key_record) -> int:
    runner = current_app.extensions.get("dle_gateway_job_runner")
    jobs = GatewayAsyncRun.query.filter(
        GatewayAsyncRun.api_key_id == key_record.id,
        GatewayAsyncRun.status.in_(("queued", "running")),
    ).all()
    for job in jobs:
        if runner is not None:
            runner.cancel(job)
        else:
            job.cancellation_requested = True
            CANCELLATION_REGISTRY.cancel(job.request_id)
        if job.status == "queued":
            job.status = "cancelled"
            job.completed_at = datetime.now(UTC)
    return len(jobs)


@admin_bp.route("/api-keys", methods=["GET"])
@api_session_login_required
def list_api_keys():
    """List API keys (admin sees all, users see their own)."""
    actor = get_authenticated_principal()
    if current_user_is_owner():
        keys = (
            ExternalAPIKey.query.filter_by(deleted_at=None)
            .order_by(ExternalAPIKey.created_at.desc())
            .all()
        )
    else:
        keys = (
            ExternalAPIKey.query.filter_by(user_id=actor.id, deleted_at=None)
            .order_by(ExternalAPIKey.created_at.desc())
            .all()
        )

    return jsonify({"api_keys": [k.to_dict() for k in keys]})


@admin_bp.route("/api-keys/audit", methods=["GET"])
@api_session_login_required
def list_client_key_audit():
    """Return redacted owner-visible client-key lifecycle evidence."""
    limit = max(1, min(request.args.get("limit", 100, type=int), 500))
    events = (
        AuditLog.query.filter(AuditLog.action.like("gateway_client_key_%"))
        .order_by(AuditLog.timestamp.desc())
        .limit(limit)
        .all()
    )
    result: list[dict[str, Any]] = []
    for event in events:
        try:
            details = json.loads(event.details or "{}")
        except (TypeError, ValueError):
            details = {}
        result.append(
            {
                "id": event.id,
                "timestamp": event.timestamp.isoformat() if event.timestamp else None,
                "action": event.action,
                "details": details if isinstance(details, dict) else {},
            }
        )
    return jsonify({"events": result})


@admin_bp.route("/status", methods=["GET"])
@api_session_login_required
def gateway_control_plane_status():
    """Return truthful owner-only listener and dependency state."""
    profile = resolve_gateway_profile()
    runtime = current_app.extensions.get("dle_runtime")
    dependencies = {}
    if runtime is not None:
        snapshot = runtime.supervisor.snapshot()
        for name in ("postgres", "redis", "neo4j", "chroma", "minio"):
            state = snapshot.get(name, {})
            dependencies[name] = {
                "state": state.get("state", "unknown"),
                "required": bool(state.get("required")),
            }
    return jsonify(
        {
            "gateway_contract_version": GATEWAY_CONTRACT_VERSION,
            "profile": profile.value,
            "bind_addresses": ["127.0.0.1", "::1"],
            "private_gateway_enabled": False,
            "private_gateway_qualified": False,
            "tls": {"state": "not_applicable_loopback", "certificate": None},
            "mtls": {"state": "disabled"},
            "firewall": {"state": "no_private_rule"},
            "cors": {"state": "disabled_by_default"},
            "dependencies": dependencies,
        }
    )


@admin_bp.route("/api-keys", methods=["POST"])
@api_session_login_required
def create_api_key():
    """Create a new API key."""
    raw_data = request.get_json(silent=True) or {}
    actor = get_authenticated_principal()

    if "permissions" in raw_data and "scopes" not in raw_data:
        return jsonify(
            {
                "error": "Use explicit client scopes instead of read/write permissions",
                "code": "LEGACY_PERMISSIONS_UNSUPPORTED",
            }
        ), 400
    validated_payload, validation_error_response = validate_pydantic_payload(
        APIKeyCreate,
        raw_data,
    )
    if validation_error_response:
        return validation_error_response
    data = validated_payload.model_dump() if validated_payload else {}
    try:
        scopes = validate_client_scopes(data.get("scopes"))
    except ValueError:
        return jsonify(
            {
                "error": "One or more client scopes are unsupported",
                "code": "INVALID_CLIENT_SCOPE",
            }
        ), 400
    if not scopes:
        return jsonify(
            {
                "error": "At least one client scope is required",
                "code": "CLIENT_SCOPE_REQUIRED",
            }
        ), 400

    # Generate key
    full_key, prefix, key_hash = ExternalAPIKey.generate_key()

    api_key = ExternalAPIKey(
        name=data["name"],
        key_prefix=prefix,
        key_hash=key_hash,
        user_id=actor.id,
        permissions={"scopes": list(scopes)},
        allowed_providers=data.get("allowed_providers"),
        allowed_models=data.get("allowed_models"),
        rate_limit_rpm=data.get("rate_limit_rpm", 60),
        rate_limit_daily=data.get("rate_limit_daily"),
        max_tokens_per_request=data.get("max_tokens_per_request"),
        max_concurrent_requests=data.get("max_concurrent_requests", 2),
    )

    # Handle expiration
    if data.get("expires_in_days"):
        api_key.expires_at = datetime.now(UTC) + timedelta(days=data["expires_in_days"])

    db.session.add(api_key)
    db.session.flush()
    _add_client_key_audit(
        actor_id=actor.id,
        action="gateway_client_key_created",
        key_record=api_key,
        details={"scopes": list(scopes)},
    )
    db.session.commit()

    # Return the full key ONLY on creation
    result = api_key.to_dict()
    result["api_key"] = full_key  # Only time the full key is returned
    result["warning"] = "Save this API key - it will not be shown again"

    return jsonify(result), 201


@admin_bp.route("/api-keys/<key_id>/rotate", methods=["POST"])
@api_session_login_required
def rotate_api_key(key_id):
    """Rotate a client key with an explicit bounded overlap window."""
    actor = get_authenticated_principal()
    api_key, lookup_error = _client_key_for_actor(key_id, actor)
    if lookup_error:
        return lookup_error
    if not api_key.is_active or api_key.revoked_at is not None:
        return jsonify(
            {
                "error": "Only an active client key can be rotated",
                "code": "CLIENT_KEY_NOT_ACTIVE",
            }
        ), 409
    validated_payload, validation_error_response = validate_pydantic_payload(
        APIKeyRotate,
        request.get_json(silent=True) or {},
    )
    if validation_error_response:
        return validation_error_response
    data = validated_payload.model_dump() if validated_payload else {}
    overlap_seconds = int(data.get("overlap_seconds") or 0)
    now = datetime.now(UTC)
    full_key, prefix, key_hash = ExternalAPIKey.generate_key()
    replacement = ExternalAPIKey(
        name=data.get("name") or api_key.name,
        key_prefix=prefix,
        key_hash=key_hash,
        user_id=api_key.user_id,
        permissions=dict(api_key.permissions or {}),
        allowed_providers=list(api_key.allowed_providers)
        if api_key.allowed_providers
        else None,
        allowed_models=list(api_key.allowed_models) if api_key.allowed_models else None,
        rate_limit_rpm=api_key.rate_limit_rpm,
        rate_limit_daily=api_key.rate_limit_daily,
        max_tokens_per_request=api_key.max_tokens_per_request,
        max_concurrent_requests=api_key.max_concurrent_requests,
        expires_at=api_key.expires_at,
        rotated_from_id=api_key.id,
    )
    api_key.expires_at = now + timedelta(seconds=overlap_seconds)
    if overlap_seconds == 0:
        api_key.is_active = False
        api_key.revoked_at = now
        api_key.revoked_reason = "rotated"
    db.session.add(replacement)
    db.session.flush()
    _add_client_key_audit(
        actor_id=actor.id,
        action="gateway_client_key_rotated",
        key_record=replacement,
        details={
            "replaced_key_id": str(api_key.id),
            "overlap_seconds": overlap_seconds,
        },
    )
    db.session.commit()
    result = replacement.to_dict()
    result.update(
        {
            "api_key": full_key,
            "warning": "Save this API key - it will not be shown again",
            "replaced_key_id": str(api_key.id),
            "overlap_expires_at": api_key.expires_at.isoformat(),
        }
    )
    return jsonify(result), 201


@admin_bp.route("/api-keys/<key_id>/revoke", methods=["POST"])
@api_session_login_required
def revoke_api_key(key_id):
    """Immediately revoke a client key while retaining its audit metadata."""
    actor = get_authenticated_principal()
    api_key, lookup_error = _client_key_for_actor(key_id, actor)
    if lookup_error:
        return lookup_error
    validated_payload, validation_error_response = validate_pydantic_payload(
        APIKeyExpire,
        request.get_json(silent=True) or {},
    )
    if validation_error_response:
        return validation_error_response
    data = validated_payload.model_dump() if validated_payload else {}
    now = datetime.now(UTC)
    api_key.is_active = False
    api_key.revoked_at = now
    api_key.revoked_reason = data.get("reason") or "owner_revoked"
    cancelled_jobs = _cancel_active_jobs_for_key(api_key)
    _add_client_key_audit(
        actor_id=actor.id,
        action="gateway_client_key_revoked",
        key_record=api_key,
        details={"reason": api_key.revoked_reason, "cancelled_jobs": cancelled_jobs},
    )
    db.session.commit()
    return jsonify({"message": "API key revoked", "revoked_at": now.isoformat()})


@admin_bp.route("/api-keys/<key_id>/expire", methods=["POST"])
@api_session_login_required
def expire_api_key(key_id):
    """Expire a client key immediately without calling the action revocation."""
    actor = get_authenticated_principal()
    api_key, lookup_error = _client_key_for_actor(key_id, actor)
    if lookup_error:
        return lookup_error
    validated_payload, validation_error_response = validate_pydantic_payload(
        APIKeyExpire,
        request.get_json(silent=True) or {},
    )
    if validation_error_response:
        return validation_error_response
    data = validated_payload.model_dump() if validated_payload else {}
    now = datetime.now(UTC)
    api_key.expires_at = now
    api_key.is_active = False
    cancelled_jobs = _cancel_active_jobs_for_key(api_key)
    _add_client_key_audit(
        actor_id=actor.id,
        action="gateway_client_key_expired",
        key_record=api_key,
        details={
            "reason": data.get("reason") or "owner_expired",
            "cancelled_jobs": cancelled_jobs,
        },
    )
    db.session.commit()
    return jsonify({"message": "API key expired", "expires_at": now.isoformat()})


@admin_bp.route("/api-keys/<key_id>", methods=["DELETE"])
@api_session_login_required
def delete_api_key(key_id):
    """Destroy verification material while retaining referential audit metadata."""
    actor = get_authenticated_principal()
    api_key, lookup_error = _client_key_for_actor(key_id, actor)
    if lookup_error:
        return lookup_error
    if api_key.is_active:
        return jsonify(
            {
                "error": "Revoke or expire the client key before deletion",
                "code": "CLIENT_KEY_STILL_ACTIVE",
            }
        ), 409
    _add_client_key_audit(
        actor_id=actor.id,
        action="gateway_client_key_deleted",
        key_record=api_key,
    )
    api_key.deleted_at = datetime.now(UTC)
    api_key.key_hash = f"deleted:{uuid.uuid4()}"
    api_key.permissions = {}
    api_key.allowed_providers = None
    api_key.allowed_models = None
    db.session.commit()
    return jsonify({"message": "API key deleted"})


# ============== Usage Analytics ==============


def _usage_ledger_entry(record: LLMProviderUsage) -> dict:
    """Serialize only the secret-free/content-free local ledger contract."""
    return {
        "id": str(record.id),
        "run_id": str(record.run_id) if record.run_id else None,
        "session_id": record.session_id,
        "provider": record.provider_type,
        "model": record.model,
        "purpose": record.purpose,
        "request_stage": record.request_stage,
        "attempt_number": record.attempt_number,
        "retry_index": record.retry_index,
        "tokens_in": int(record.tokens_in or 0),
        "tokens_out": int(record.tokens_out or 0),
        "latency_ms": record.latency_ms,
        "estimated_cost_usd": record.estimated_cost_usd,
        "pricing_status": record.pricing_status,
        "status": record.status,
        "error_class": record.error_class,
        "disclosed_categories": list(record.disclosed_categories or []),
        "started_at": record.started_at.isoformat() if record.started_at else None,
        "ended_at": record.ended_at.isoformat() if record.ended_at else None,
        "created_at": record.created_at.isoformat() if record.created_at else None,
    }


def _usage_ledger_summary(days: int = 30, session_id: str | None = None) -> dict:
    """Build an owner-visible snapshot from the durable provider usage ledger."""
    from sqlalchemy import func

    bounded_days = max(1, min(int(days or 30), 366))
    now = datetime.now(UTC)
    since = now - timedelta(days=bounded_days)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    month_start = day_start.replace(day=1)

    def filtered_query(start: datetime):
        query = LLMProviderUsage.query.filter(LLMProviderUsage.created_at >= start)
        if session_id:
            query = query.filter(LLMProviderUsage.session_id == str(session_id))
        return query

    def totals(start: datetime) -> dict:
        query = filtered_query(start)
        total_calls = query.count()
        successful = query.filter(LLMProviderUsage.success.is_(True)).count()
        tokens_in = (
            query.with_entities(
                func.coalesce(func.sum(LLMProviderUsage.tokens_in), 0)
            ).scalar()
            or 0
        )
        tokens_out = (
            query.with_entities(
                func.coalesce(func.sum(LLMProviderUsage.tokens_out), 0)
            ).scalar()
            or 0
        )
        known_cost_calls = query.filter(
            LLMProviderUsage.estimated_cost_usd.is_not(None)
        ).count()
        unknown_cost_calls = query.filter(
            LLMProviderUsage.estimated_cost_usd.is_(None)
        ).count()
        known_cost = (
            query.with_entities(
                func.coalesce(func.sum(LLMProviderUsage.estimated_cost_usd), 0.0)
            ).scalar()
            or 0.0
        )
        return {
            "calls": int(total_calls),
            "successful_calls": int(successful),
            "tokens_in": int(tokens_in),
            "tokens_out": int(tokens_out),
            "tokens_total": int(tokens_in) + int(tokens_out),
            "known_estimated_cost_usd": float(known_cost) if known_cost_calls else None,
            "known_price_calls": int(known_cost_calls),
            "unknown_price_calls": int(unknown_cost_calls),
        }

    period = totals(since)
    daily = totals(day_start)
    monthly = totals(month_start)
    limits = ProviderBudgetPolicy.configured_limits()
    remaining = {
        "daily_calls": max(0, int(limits["daily_calls"] or 0) - daily["calls"]),
        "monthly_calls": max(0, int(limits["monthly_calls"] or 0) - monthly["calls"]),
        "daily_tokens": max(
            0, int(limits["daily_tokens"] or 0) - daily["tokens_total"]
        ),
        "monthly_tokens": max(
            0, int(limits["monthly_tokens"] or 0) - monthly["tokens_total"]
        ),
        "monthly_spend_usd": (
            None
            if limits["monthly_spend_usd"] is None
            or monthly["known_estimated_cost_usd"] is None
            else max(
                0.0,
                float(limits["monthly_spend_usd"])
                - float(monthly["known_estimated_cost_usd"]),
            )
        ),
    }
    recent = (
        filtered_query(since)
        .order_by(LLMProviderUsage.created_at.desc())
        .limit(100)
        .all()
    )
    by_provider_query = db.session.query(
        LLMProviderUsage.provider_type,
        func.count(LLMProviderUsage.id),
        func.coalesce(func.sum(LLMProviderUsage.tokens_in), 0),
        func.coalesce(func.sum(LLMProviderUsage.tokens_out), 0),
        func.sum(LLMProviderUsage.estimated_cost_usd),
    ).filter(LLMProviderUsage.created_at >= since)
    if session_id:
        by_provider_query = by_provider_query.filter(
            LLMProviderUsage.session_id == str(session_id)
        )
    by_provider_rows = by_provider_query.group_by(LLMProviderUsage.provider_type).all()

    return {
        "schema_version": "provider-usage-ledger.v1",
        "generated_at": now.isoformat(),
        "period_days": bounded_days,
        "session_id": session_id,
        "limits": limits,
        "remaining": remaining,
        "period": period,
        "daily": daily,
        "monthly": monthly,
        "pricing_status": (
            "unknown"
            if monthly["unknown_price_calls"] or not monthly["known_price_calls"]
            else "available"
        ),
        "by_provider": [
            {
                "provider": row[0],
                "calls": int(row[1] or 0),
                "tokens_in": int(row[2] or 0),
                "tokens_out": int(row[3] or 0),
                "known_estimated_cost_usd": float(row[4])
                if row[4] is not None
                else None,
            }
            for row in by_provider_rows
        ],
        "entries": [_usage_ledger_entry(record) for record in recent],
    }


@gateway_bp.route("/usage-ledger", methods=["GET"])
@api_session_login_required
def get_usage_ledger():
    """Review current budgets and the content-free provider egress ledger."""
    return jsonify(
        _usage_ledger_summary(
            request.args.get("days", 30, type=int),
            request.args.get("session_id"),
        )
    )


@gateway_bp.route("/usage-ledger/export", methods=["GET"])
@api_session_login_required
def export_usage_ledger():
    """Export a redacted JSON ledger for local owner review."""
    payload = _usage_ledger_summary(request.args.get("days", 366, type=int))
    payload["export_notice"] = (
        "This export excludes provider credentials, prompt/response content, and prohibited data."
    )
    return jsonify(payload)


@gateway_bp.route("/usage-ledger", methods=["DELETE"])
@admin_required
def reset_usage_ledger():
    """Reset the local ledger after an explicit owner confirmation phrase."""
    data = request.get_json(silent=True) or {}
    if data.get("confirmation") != "RESET_PROVIDER_USAGE_LEDGER":
        return jsonify(
            {
                "error": "Exact confirmation phrase required",
                "required_confirmation": "RESET_PROVIDER_USAGE_LEDGER",
            }
        ), 400
    deleted = LLMProviderUsage.query.delete(synchronize_session=False)
    db.session.commit()
    return jsonify({"success": True, "deleted_records": int(deleted or 0)})


@admin_bp.route("/usage", methods=["GET"])
@api_session_login_required
def get_usage():
    """Compatibility view backed by the Phase 7 ledger contract."""
    return jsonify(_usage_ledger_summary(request.args.get("days", 7, type=int)))


def register_gateway_routes(app):
    """Register gateway blueprints with the app."""
    app.register_blueprint(gateway_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(openai_compat_bp)
