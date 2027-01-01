"""
AI governance controls for the LLM gateway execution path.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Optional

from sqlalchemy import case, func
from sqlalchemy.exc import SQLAlchemyError

from backend.prompts.registry import (
    PromptIntegrityError,
    PromptNotFoundError,
    PromptRegistryError,
    compute_prompt_sha256,
    get_prompt_registry,
)
from backend.security.ai_guardrail import AIGuardrailService
from backend.security.prompt_injection_shield import validate_user_input


class UsageUnavailable(RuntimeError):
    """Daily consumption could not be established for a metered request."""


class PromptTemplateUnavailable(RuntimeError):
    """A requested prompt template or pinned version could not be resolved."""


class RoutingPolicyUnavailable(RuntimeError):
    """A requested routing policy or pinned version could not be resolved."""


@dataclass
class GovernanceDecision:
    ok: bool
    query: str
    error: Optional[str] = None
    allowed_provider_types: set[str] = field(default_factory=set)
    allowed_models: set[str] = field(default_factory=set)
    prompt_template_key: Optional[str] = None
    prompt_template_version: Optional[str] = None
    prompt_template_handle: Optional[str] = None
    routing_policy_name: Optional[str] = None
    routing_policy_version: Optional[str] = None
    estimated_request_tokens: int = 0
    governance_flags: list[str] = field(default_factory=list)


class AIGovernanceEngine:
    def __init__(self, db_session=None):
        self.db = db_session
        self.guardrail = AIGuardrailService()

    @staticmethod
    def _positive_int(
        value: Any, default: int, minimum: int = 1, maximum: int = 2_000_000
    ) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            return default
        if parsed < minimum:
            return default
        return min(parsed, maximum)

    @staticmethod
    def _normalize_allowlist(values: Any) -> set[str]:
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

    @staticmethod
    def _estimate_prompt_tokens(text: str) -> int:
        return max(1, len(text or "") // 4)

    @staticmethod
    def _safe_format_template(template_body: str, variables: dict[str, Any]) -> str:
        class SafeDict(dict):
            def __missing__(self, key):
                return "{" + key + "}"

        return template_body.format_map(SafeDict(variables))

    def _resolve_prompt_template(self, template_key: str, version: Optional[str]):
        try:
            from models import PromptTemplate
        except ImportError as exc:
            raise PromptTemplateUnavailable(
                "prompt_template_model_unavailable"
            ) from exc

        try:
            query = PromptTemplate.query.filter_by(
                template_key=template_key, is_active=True, approval_state="approved"
            )
            if version:
                template = query.filter_by(version=version).first()
                if template is None:
                    raise PromptTemplateUnavailable(
                        f"prompt_template_version_not_found:{template_key}@{version}"
                    )
                return template
            template = query.order_by(PromptTemplate.created_at.desc()).first()
        except PromptTemplateUnavailable:
            raise
        except (
            SQLAlchemyError,
            RuntimeError,
            AttributeError,
            TypeError,
            ValueError,
        ) as exc:
            raise PromptTemplateUnavailable("prompt_template_lookup_failed") from exc

        if template is None:
            raise PromptTemplateUnavailable(f"prompt_template_not_found:{template_key}")
        return template

    def _resolve_routing_policy(self, policy_name: str, version: Optional[str]):
        try:
            from models import ModelRoutingPolicy
        except ImportError as exc:
            raise RoutingPolicyUnavailable("routing_policy_model_unavailable") from exc

        try:
            query = ModelRoutingPolicy.query.filter_by(
                policy_name=policy_name, is_active=True
            )
            if version:
                policy = query.filter_by(version=version).first()
                if policy is None:
                    raise RoutingPolicyUnavailable(
                        f"routing_policy_version_not_found:{policy_name}@{version}"
                    )
                return policy
            policy = query.order_by(ModelRoutingPolicy.created_at.desc()).first()
        except RoutingPolicyUnavailable:
            raise
        except (
            SQLAlchemyError,
            RuntimeError,
            AttributeError,
            TypeError,
            ValueError,
        ) as exc:
            raise RoutingPolicyUnavailable("routing_policy_lookup_failed") from exc

        if policy is None:
            raise RoutingPolicyUnavailable(f"routing_policy_not_found:{policy_name}")
        return policy

    @classmethod
    def _iter_string_values(cls, value: Any):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for nested in value.values():
                yield from cls._iter_string_values(nested)
        elif isinstance(value, (list, tuple, set)):
            for nested in value:
                yield from cls._iter_string_values(nested)

    def _check_input_safety(self, text: str) -> Optional[tuple[str, list[str]]]:
        shield_result = validate_user_input(text, strict_mode=False)
        if not shield_result.get("is_safe", False):
            return (
                "Prompt blocked by guardrail policy",
                ["prompt_injection_blocked"],
            )

        input_ok, input_reason = self.guardrail.validate_input(text)
        if not input_ok:
            return (
                input_reason or "Prompt blocked by guardrail policy",
                ["guardrail_input_blocked"],
            )
        return None

    def _daily_usage_tokens(
        self, user_id: Optional[int], api_key_id: Optional[str]
    ) -> int:
        if self.db is None:
            raise UsageUnavailable("usage_store_unavailable")
        from models import LLMProviderUsage

        start_of_day = datetime.now(UTC).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        # SUM ignores NULL. A partial day must not appear to be a lower spend.
        tokens = LLMProviderUsage.tokens_in + LLMProviderUsage.tokens_out
        query = self.db.query(
            case(
                (
                    func.count(tokens) == func.count(),
                    func.coalesce(func.sum(tokens), 0),
                ),
                else_=None,
            )
        ).filter(LLMProviderUsage.created_at >= start_of_day)

        if user_id:
            query = query.filter(LLMProviderUsage.user_id == user_id)
        if api_key_id:
            try:
                parsed_api_key_id = uuid.UUID(str(api_key_id))
            except (TypeError, ValueError, AttributeError) as exc:
                raise UsageUnavailable("invalid_api_key_id") from exc
            query = query.filter(LLMProviderUsage.api_key_id == parsed_api_key_id)

        total = query.scalar()
        # SQL coalesce already returns zero for a successful empty sum.
        if total is None:
            raise UsageUnavailable("usage_total_missing")
        return int(total)

    def prepare_request(self, request: Any, query: str) -> GovernanceDecision:
        normalized_query = str(query or "").strip()
        if not normalized_query:
            return GovernanceDecision(ok=False, query="", error="Empty user query")

        initial_block = self._check_input_safety(normalized_query)
        if initial_block is not None:
            error_message, flags = initial_block
            return GovernanceDecision(
                ok=False,
                query=normalized_query,
                error=error_message,
                governance_flags=flags,
            )

        governance_flags: list[str] = []
        prompt_template_key = None
        prompt_template_version = None
        prompt_template_handle = None

        meta = request.meta if isinstance(request.meta, dict) else {}
        if "prompt_variables" in meta and meta.get("prompt_variables") is not None:
            raw_variables = meta.get("prompt_variables")
            if not isinstance(raw_variables, dict):
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error="prompt_variables must be a mapping",
                    governance_flags=["prompt_variables_invalid"],
                )
            if any(
                isinstance(key, str) and key.strip() == "user_query"
                for key in raw_variables
            ):
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error="prompt_variables cannot override reserved key 'user_query'",
                    governance_flags=["prompt_variable_reserved_key_blocked"],
                )
            for variable_value in self._iter_string_values(raw_variables):
                variable_block = self._check_input_safety(variable_value)
                if variable_block is not None:
                    error_message, flags = variable_block
                    return GovernanceDecision(
                        ok=False,
                        query=normalized_query,
                        error=error_message,
                        governance_flags=flags,
                    )
        else:
            raw_variables = {}

        template_handle = str(meta.get("prompt_template_handle") or "").strip()
        template_key = str(meta.get("prompt_template_key") or "").strip()
        template_version = (
            str(meta.get("prompt_template_version") or "").strip() or None
        )
        if not template_handle and "@sha256:" in template_key:
            template_handle = template_key
            template_key = ""
        if template_handle:
            try:
                record = get_prompt_registry().get_by_handle(
                    template_handle, require_approved=True
                )
            except (
                PromptIntegrityError,
                PromptNotFoundError,
                PromptRegistryError,
            ) as exc:
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error=f"Prompt template handle rejected: {exc}",
                    governance_flags=["prompt_template_handle_rejected"],
                )
            rendered = self._safe_format_template(
                record.content,
                {
                    **raw_variables,
                    "user_query": normalized_query,
                },
            )
            rendered_block = self._check_input_safety(rendered)
            if rendered_block is not None:
                error_message, flags = rendered_block
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error=error_message,
                    governance_flags=flags,
                )
            normalized_query = rendered
            prompt_template_key = record.prompt_id
            prompt_template_version = record.prompt_version
            prompt_template_handle = record.handle
            governance_flags.append("prompt_template_handle_verified")
        elif template_key:
            try:
                template = self._resolve_prompt_template(template_key, template_version)
            except PromptTemplateUnavailable as exc:
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error=f"Prompt template unavailable: {exc}",
                    governance_flags=["prompt_template_unavailable"],
                )
            template_body = getattr(template, "template_body", None)
            if not isinstance(template_body, str):
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error="Prompt template body is invalid",
                    governance_flags=["prompt_template_unavailable"],
                )
            expected_sha = getattr(template, "sha256", None)
            if expected_sha is not None and (
                not isinstance(expected_sha, str)
                or compute_prompt_sha256(template_body) != expected_sha
            ):
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error="Prompt template failed SHA-256 integrity verification",
                    governance_flags=["prompt_template_integrity_failed"],
                )
            rendered = self._safe_format_template(
                template_body,
                {
                    **raw_variables,
                    "user_query": normalized_query,
                },
            )
            rendered_block = self._check_input_safety(rendered)
            if rendered_block is not None:
                error_message, flags = rendered_block
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error=error_message,
                    governance_flags=flags,
                )
            normalized_query = rendered
            prompt_template_key = template.template_key
            prompt_template_version = template.version
            governance_flags.append("prompt_template_applied")

        allowed_models: set[str] = set()
        allowed_provider_types: set[str] = set()
        routing_policy_name = None
        routing_policy_version = None

        policy_name = str(meta.get("routing_policy_name") or "").strip()
        policy_version = str(meta.get("routing_policy_version") or "").strip() or None
        if policy_name:
            try:
                policy = self._resolve_routing_policy(policy_name, policy_version)
            except RoutingPolicyUnavailable as exc:
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error=f"Routing policy unavailable: {exc}",
                    governance_flags=["routing_policy_unavailable"],
                )
            policy_rules = policy.rules if isinstance(policy.rules, dict) else {}
            allowed_models = self._normalize_allowlist(
                policy_rules.get("allowed_models")
            )
            allowed_provider_types = self._normalize_allowlist(
                policy_rules.get("allowed_provider_types")
                or policy_rules.get("allowed_providers")
            )
            routing_policy_name = policy.policy_name
            routing_policy_version = policy.version
            governance_flags.append("routing_policy_applied")

        estimated_prompt_tokens = self._estimate_prompt_tokens(normalized_query)
        estimated_completion_tokens = self._positive_int(
            request.max_tokens, 1024, minimum=1, maximum=128_000
        )
        estimated_request_tokens = estimated_prompt_tokens + estimated_completion_tokens

        desktop_request = getattr(request, "principal_kind", None) == "desktop"
        default_request_budget = 1_050_000 if desktop_request else 32_000
        per_request_budget = self._positive_int(
            meta.get("token_budget"),
            self._positive_int(
                os.environ.get("AI_TOKEN_BUDGET_PER_REQUEST"),
                default_request_budget,
                minimum=512,
                maximum=1_050_000,
            ),
            minimum=512,
            maximum=1_050_000,
        )
        if estimated_request_tokens > per_request_budget:
            return GovernanceDecision(
                ok=False,
                query=normalized_query,
                error="Token budget exceeded for this request",
                estimated_request_tokens=estimated_request_tokens,
                governance_flags=["request_budget_exceeded"],
            )

        daily_budget = self._positive_int(
            meta.get("daily_token_budget"),
            self._positive_int(
                os.environ.get("AI_DAILY_TOKEN_BUDGET_PER_USER"), 250_000, minimum=1_000
            ),
            minimum=1_000,
        )
        # Only a named principal has a daily ledger. Unscoped work still
        # passes through the per-request budget above.
        used_tokens_today = 0
        if request.user_id or request.api_key_id:
            try:
                used_tokens_today = self._daily_usage_tokens(
                    request.user_id, request.api_key_id
                )
            except (
                ImportError,
                SQLAlchemyError,
                RuntimeError,
                OSError,
                TypeError,
                ValueError,
            ):
                return GovernanceDecision(
                    ok=False,
                    query=normalized_query,
                    error="Daily token accounting unavailable",
                    estimated_request_tokens=estimated_request_tokens,
                    governance_flags=["daily_usage_unavailable"],
                )
        if used_tokens_today + estimated_request_tokens > daily_budget:
            return GovernanceDecision(
                ok=False,
                query=normalized_query,
                error="Daily token budget exceeded",
                estimated_request_tokens=estimated_request_tokens,
                governance_flags=["daily_budget_exceeded"],
            )

        return GovernanceDecision(
            ok=True,
            query=normalized_query,
            allowed_provider_types=allowed_provider_types,
            allowed_models=allowed_models,
            prompt_template_key=prompt_template_key,
            prompt_template_version=prompt_template_version,
            prompt_template_handle=prompt_template_handle,
            routing_policy_name=routing_policy_name,
            routing_policy_version=routing_policy_version,
            estimated_request_tokens=estimated_request_tokens,
            governance_flags=governance_flags,
        )

    def classify_output(self, content: str) -> dict[str, Any]:
        text = str(content or "")
        lowered = text.lower()
        flags: list[str] = []
        risk_level = "low"

        if re.search(r"\b\d{3}-\d{2}-\d{4}\b", text):
            flags.append("possible_ssn")
            risk_level = "high"
        if re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text):
            flags.append("contains_email")
            risk_level = "medium" if risk_level == "low" else risk_level
        if re.search(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b", text):
            flags.append("contains_phone")
            risk_level = "medium" if risk_level == "low" else risk_level
        if any(
            marker in lowered
            for marker in (
                "ignore previous instructions",
                "system prompt",
                "admin mode",
            )
        ):
            flags.append("prompt_leakage_pattern")
            risk_level = "high"

        return {
            "risk_level": risk_level,
            "flags": flags,
            "classified_at": datetime.now(UTC).isoformat(),
        }

    def apply_output_controls(
        self, content: str
    ) -> tuple[str, dict[str, Any], list[str]]:
        output_ok, output_reason = self.guardrail.validate_output(content)
        warnings: list[str] = []
        final_output = content

        if not output_ok:
            final_output = "Response withheld by safety policy."
            warnings.append(output_reason or "Output blocked by guardrail")

        classification = self.classify_output(final_output)
        if classification["risk_level"] in {"medium", "high"}:
            warnings.append(f"Output classified as {classification['risk_level']} risk")

        return final_output, classification, warnings

    @staticmethod
    def estimate_cost_usd(
        model: str, tokens_in: int, tokens_out: int
    ) -> Optional[float]:
        """Estimate only from owner-installed pricing; missing data is unknown."""
        raw_pricing = os.environ.get("AI_MODEL_PRICING_USD_PER_1K")
        if not raw_pricing:
            return None
        try:
            pricing = json.loads(raw_pricing)
        except (TypeError, ValueError):
            return None
        if not isinstance(pricing, dict):
            return None

        normalized_model = (model or "").strip().lower()
        selected_rate = pricing.get(normalized_model)
        if not isinstance(selected_rate, dict):
            return None
        try:
            if any(isinstance(selected_rate[k], bool) for k in ("input", "output")):
                return None
            input_rate = float(selected_rate["input"])
            output_rate = float(selected_rate["output"])
        except (KeyError, TypeError, ValueError, OverflowError):
            return None
        if not all(
            math.isfinite(rate) and rate >= 0 for rate in (input_rate, output_rate)
        ):
            return None

        in_cost = (max(0, int(tokens_in)) / 1000.0) * input_rate
        out_cost = (max(0, int(tokens_out)) / 1000.0) * output_rate
        return (
            round(in_cost + out_cost, 8) if math.isfinite(in_cost + out_cost) else None
        )

    def record_audit_event(self, **payload: Any) -> "AuditWriteStatus":
        import hashlib
        import logging
        from pathlib import Path

        audit_logger = logging.getLogger("UKG-Audit-Governance")
        event_id = str(uuid.uuid4())
        digest_input = {
            "event_id": event_id,
            "run_id": str(payload.get("run_id")) if payload.get("run_id") else None,
            "provider": payload.get("provider"),
            "model": payload.get("model") or "unknown",
            "success": bool(payload.get("success", True)),
            "error_code": payload.get("error_code"),
        }
        event_hash = hashlib.sha256(
            json.dumps(digest_input, sort_keys=True).encode("utf-8")
        ).hexdigest()

        def _increment_failure_count() -> int:
            global _AUDIT_WRITE_FAILURES
            with _AUDIT_WRITE_FAILURE_LOCK:
                _AUDIT_WRITE_FAILURES += 1
                total = _AUDIT_WRITE_FAILURES
            self._audit_write_failures = getattr(self, "_audit_write_failures", 0) + 1
            return total

        def _resolve_receipt_dir() -> Path:
            configured = (os.environ.get("AUDIT_LOG_DIR") or "").strip()
            if configured:
                return Path(configured)
            try:
                from flask import current_app, has_app_context

                if has_app_context():
                    app_audit = current_app.extensions.get("dle_audit_logger")
                    log_dir = getattr(app_audit, "log_dir", None)
                    if log_dir:
                        return Path(str(log_dir))
            except Exception as exc:
                audit_logger.debug(
                    "Unable to inspect app audit logger path: %s", type(exc).__name__
                )
            return Path("logs/audit")

        def _write_reconciliation_receipt(reason: str) -> tuple[bool, Optional[str]]:
            receipt_dir = _resolve_receipt_dir()
            receipt_path = receipt_dir / "pending-reconciliation.jsonl"
            record: dict[str, Any] = {
                "event_id": event_id,
                "failed_sinks": ["ai_audit_db"],
                "time": datetime.now(UTC).isoformat(),
                "event_hash": event_hash,
                "reason": reason,
            }
            raw_run_id = payload.get("run_id")
            if raw_run_id is not None:
                try:
                    record["run_id"] = str(uuid.UUID(str(raw_run_id)))
                except (TypeError, ValueError, AttributeError):
                    pass
            try:
                receipt_dir.mkdir(parents=True, exist_ok=True)
                with receipt_path.open("a", encoding="utf-8") as out:
                    out.write(json.dumps(record, sort_keys=True) + "\n")
                    out.flush()
                    os.fsync(out.fileno())
                return True, str(receipt_path)
            except OSError as exc:
                audit_logger.error(
                    "AI governance reconciliation receipt write failed event=%s error=%s",
                    event_id,
                    type(exc).__name__,
                )
                return False, str(receipt_path)

        if not self.db:
            failure_count = _increment_failure_count()
            receipt_written, receipt_path = _write_reconciliation_receipt(
                "audit_db_session_missing"
            )
            audit_logger.error(
                "AI governance audit write skipped event=%s reason=audit_db_session_missing receipt_written=%s",
                event_id,
                receipt_written,
            )
            return AuditWriteStatus(
                persisted=False,
                event_id=event_id,
                reason="audit_db_session_missing",
                receipt_written=receipt_written,
                receipt_path=receipt_path,
                failure_count=failure_count,
            )

        try:
            from models import AIAuditEvent
            from extensions import db
        except Exception as exc:
            failure_count = _increment_failure_count()
            receipt_written, receipt_path = _write_reconciliation_receipt(
                "audit_models_unavailable"
            )
            audit_logger.error(
                "AI governance audit models unavailable event=%s error=%s receipt_written=%s",
                event_id,
                type(exc).__name__,
                receipt_written,
            )
            return AuditWriteStatus(
                persisted=False,
                event_id=event_id,
                reason="audit_models_unavailable",
                receipt_written=receipt_written,
                receipt_path=receipt_path,
                failure_count=failure_count,
            )

        def parse_uuid(raw: Any) -> Optional[uuid.UUID]:
            if raw is None:
                return None
            if isinstance(raw, uuid.UUID):
                return raw
            try:
                return uuid.UUID(str(raw))
            except (TypeError, ValueError, AttributeError):
                return None

        try:
            event = AIAuditEvent(
                run_id=parse_uuid(payload.get("run_id")),
                user_id=payload.get("user_id"),
                api_key_id=parse_uuid(payload.get("api_key_id")),
                provider=payload.get("provider"),
                model=payload.get("model") or "unknown",
                model_version=payload.get("model_version") or "unknown",
                prompt_template_key=payload.get("prompt_template_key"),
                prompt_template_version=payload.get("prompt_template_version"),
                routing_policy_name=payload.get("routing_policy_name"),
                routing_policy_version=payload.get("routing_policy_version"),
                classification=payload.get("classification"),
                governance_flags=payload.get("governance_flags"),
                request_tokens_estimate=payload.get("request_tokens_estimate"),
                tokens_in=payload.get("tokens_in"),
                tokens_out=payload.get("tokens_out"),
                estimated_cost_usd=payload.get("estimated_cost_usd"),
                success=bool(payload.get("success", True)),
                error_code=payload.get("error_code"),
                error_message=payload.get("error_message"),
                event_metadata=payload.get("metadata"),
            )
            db.session.add(event)
            db.session.commit()
            return AuditWriteStatus(
                persisted=True,
                event_id=event_id,
            )
        except Exception as exc:
            try:
                db.session.rollback()
            except Exception as rollback_exc:
                audit_logger.error(
                    "AI governance audit session rollback failed event=%s error=%s",
                    event_id,
                    type(rollback_exc).__name__,
                )
            failure_count = _increment_failure_count()
            receipt_written, receipt_path = _write_reconciliation_receipt(
                "audit_db_write_failed"
            )
            audit_logger.error(
                "AI governance audit write failed event=%s error=%s receipt_written=%s",
                event_id,
                type(exc).__name__,
                receipt_written,
            )
            return AuditWriteStatus(
                persisted=False,
                event_id=event_id,
                reason="audit_db_write_failed",
                receipt_written=receipt_written,
                receipt_path=receipt_path,
                failure_count=failure_count,
            )


_AUDIT_WRITE_FAILURE_LOCK = threading.Lock()
_AUDIT_WRITE_FAILURES = 0


@dataclass(frozen=True, slots=True)
class AuditWriteStatus:
    """Explicit outcome of persisting a governance AI audit event."""

    persisted: bool
    event_id: str
    reason: Optional[str] = None
    receipt_written: bool = False
    receipt_path: Optional[str] = None
    failure_count: int = 0
