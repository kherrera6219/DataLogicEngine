"""Server-enforced provider call and token ceilings."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json
import logging
import math
import os
from collections.abc import Iterable, Mapping
from uuid import UUID, uuid4
from typing import Any

from sqlalchemy import case, func, insert, select, text, update

logger = logging.getLogger(__name__)

MESSAGE_FRAMING_TOKENS = 4
REQUEST_FRAMING_TOKENS = 3


def estimate_text_tokens(value: Any) -> int:
    """Calibrated offline token estimate: ceil(chars / 3.5) with zero downloads."""
    content = str(value or "")
    if not content:
        return 0
    return max(1, math.ceil(len(content) / 3.5))


def estimate_message_tokens(message: Any) -> int:
    """Estimate tokens for one chat message including framing overhead."""
    if isinstance(message, Mapping):
        role_tokens = estimate_text_tokens(message.get("role", ""))
        content = message.get("content", "")
        content_text = (
            content
            if isinstance(content, str)
            else json.dumps(content, ensure_ascii=False, default=str)
        )
        return MESSAGE_FRAMING_TOKENS + role_tokens + estimate_text_tokens(content_text)
    return MESSAGE_FRAMING_TOKENS + estimate_text_tokens(message)


def estimate_messages_tokens(messages: Iterable[Any] | None) -> int:
    """Estimate total input tokens for a message list including framing overhead."""
    items = list(messages or ())
    if not items:
        return 0
    return REQUEST_FRAMING_TOKENS + sum(estimate_message_tokens(msg) for msg in items)


def _uuid(value: Any) -> UUID | None:
    if value is None or isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class PricingMetadataStatus:
    """Validation result for optional time-bounded provider pricing metadata."""

    usable: bool
    status: str
    reason: str
    effective_from: datetime | None = None
    effective_until: datetime | None = None
    web_search_cost_usd: float | None = None


def _parse_iso_datetime_utc(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        raw = value.strip()
        normalized = f"{raw[:-1]}+00:00" if raw.endswith("Z") else raw
        try:
            parsed = datetime.fromisoformat(normalized)
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def evaluate_pricing_metadata(
    pricing: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
    web_search: bool = False,
) -> PricingMetadataStatus:
    """Validate optional time-bounded pricing metadata fields fail-closed.

    Missing, malformed, not-yet-effective, expired, or unpriced web-search
    metadata always reports ``usable=False`` and ``status="unknown"``.
    """
    if not isinstance(pricing, Mapping):
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="No pricing metadata record provided.",
        )
    status = str(pricing.get("status") or "unknown").strip().lower()
    if status != "available":
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason=str(
                pricing.get("reason")
                or "No owner-approved, time-bounded pricing record is installed."
            ),
        )

    raw_from = pricing.get("effective_from")
    raw_until = pricing.get("effective_until")
    effective_from = _parse_iso_datetime_utc(raw_from)
    effective_until = _parse_iso_datetime_utc(raw_until)
    if raw_from is not None and effective_from is None:
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="Pricing metadata effective_from is invalid ISO-8601.",
        )
    if raw_until is not None and effective_until is None:
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="Pricing metadata effective_until is invalid ISO-8601.",
        )
    if (
        effective_from is not None
        and effective_until is not None
        and effective_until < effective_from
    ):
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="Pricing metadata effective_until precedes effective_from.",
        )

    reference_now = (
        now.astimezone(UTC)
        if now and now.tzinfo
        else (now.replace(tzinfo=UTC) if now else datetime.now(UTC))
    )
    if effective_from is not None and reference_now < effective_from:
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="Pricing metadata is not yet effective.",
            effective_from=effective_from,
            effective_until=effective_until,
        )
    if effective_until is not None and reference_now > effective_until:
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason="Pricing metadata has expired.",
            effective_from=effective_from,
            effective_until=effective_until,
        )

    raw_search_cost = pricing.get("web_search_cost_usd")
    web_search_cost_usd: float | None = None
    if raw_search_cost is not None:
        if isinstance(raw_search_cost, bool):
            return PricingMetadataStatus(
                usable=False,
                status="unknown",
                reason="Pricing metadata web_search_cost_usd must be numeric.",
                effective_from=effective_from,
                effective_until=effective_until,
            )
        try:
            parsed_cost = float(raw_search_cost)
        except (TypeError, ValueError, OverflowError):
            return PricingMetadataStatus(
                usable=False,
                status="unknown",
                reason="Pricing metadata web_search_cost_usd must be numeric.",
                effective_from=effective_from,
                effective_until=effective_until,
            )
        if not math.isfinite(parsed_cost) or parsed_cost < 0:
            return PricingMetadataStatus(
                usable=False,
                status="unknown",
                reason="Pricing metadata web_search_cost_usd must be finite and >= 0.",
                effective_from=effective_from,
                effective_until=effective_until,
            )
        web_search_cost_usd = parsed_cost

    if web_search and web_search_cost_usd is None:
        return PricingMetadataStatus(
            usable=False,
            status="unknown",
            reason=(
                "Web search cost is not configured (set pricing.web_search_cost_usd "
                "or disable web search)."
            ),
            effective_from=effective_from,
            effective_until=effective_until,
        )

    return PricingMetadataStatus(
        usable=True,
        status="available",
        reason="Owner-approved pricing record is active.",
        effective_from=effective_from,
        effective_until=effective_until,
        web_search_cost_usd=web_search_cost_usd,
    )


DEFAULT_PRICING_STALE_DAYS = 90


@dataclass(frozen=True, slots=True)
class PricingStalenessStatus:
    """Staleness check result for ``pricing_updated_at`` metadata under G09."""

    stale: bool
    code: str
    reason: str
    pricing_updated_at: datetime | None = None
    age_days: int | None = None
    max_age_days: int = DEFAULT_PRICING_STALE_DAYS
    policy_ref: str = "G09"


def evaluate_pricing_staleness(
    pricing: Mapping[str, Any] | None,
    *,
    now: datetime | None = None,
    max_age_days: int = DEFAULT_PRICING_STALE_DAYS,
) -> PricingStalenessStatus:
    """Warn when ``pricing_updated_at`` is missing, malformed, future, or stale (G09)."""
    if type(max_age_days) is not int or max_age_days < 0:
        raise ValueError("max_age_days must be a non-negative integer")

    if not isinstance(pricing, Mapping) or pricing.get("pricing_updated_at") is None:
        return PricingStalenessStatus(
            stale=True,
            code="PRICING_UPDATED_AT_MISSING",
            reason=(
                "G09 pricing staleness warning: pricing_updated_at is missing; "
                "install an owner-approved pricing record before enabling spend caps."
            ),
            max_age_days=max_age_days,
        )

    raw_updated = pricing.get("pricing_updated_at")
    updated_at = _parse_iso_datetime_utc(raw_updated)
    if updated_at is None:
        return PricingStalenessStatus(
            stale=True,
            code="PRICING_UPDATED_AT_INVALID",
            reason=(
                "G09 pricing staleness warning: pricing_updated_at is invalid ISO-8601."
            ),
            max_age_days=max_age_days,
        )

    reference_now = (
        now.astimezone(UTC)
        if now and now.tzinfo
        else (now.replace(tzinfo=UTC) if now else datetime.now(UTC))
    )
    age_seconds = (reference_now - updated_at).total_seconds()
    if age_seconds < 0:
        return PricingStalenessStatus(
            stale=True,
            code="PRICING_UPDATED_AT_FUTURE",
            reason=(
                "G09 pricing staleness warning: pricing_updated_at is in the future."
            ),
            pricing_updated_at=updated_at,
            age_days=None,
            max_age_days=max_age_days,
        )

    age_days = int(age_seconds // 86400)
    if age_seconds > max_age_days * 86400:
        return PricingStalenessStatus(
            stale=True,
            code="PRICING_STALE",
            reason=(
                f"G09 pricing staleness warning: pricing_updated_at is {age_days} "
                f"day(s) old (max {max_age_days} day(s))."
            ),
            pricing_updated_at=updated_at,
            age_days=age_days,
            max_age_days=max_age_days,
        )

    return PricingStalenessStatus(
        stale=False,
        code="PRICING_CURRENT",
        reason=(
            f"G09 pricing metadata is current ({age_days} day(s) old; "
            f"max {max_age_days} day(s))."
        ),
        pricing_updated_at=updated_at,
        age_days=age_days,
        max_age_days=max_age_days,
    )


UNKNOWN_PRICING_GUIDANCE = (
    "A monthly spend cap requires known provider prices and usage (fail-closed per G09). "
    "To proceed: (1) configure owner-approved time-bounded pricing metadata "
    "(AI_MODEL_PRICING_USD_PER_1K and optional manifest pricing fields effective_from, "
    "effective_until, web_search_cost_usd), (2) disable web search if its per-call "
    "cost is unpriced, or (3) unset AI_PROVIDER_SPEND_USD_PER_MONTH to enforce "
    "call/token limits only."
)


@dataclass(frozen=True, slots=True)
class AttemptEstimate:
    """One proposed dispatch, before the provider has reported actual usage."""

    provider_id: Any
    provider_type: str
    model: str
    purpose: str
    request_stage: str
    attempt_number: int
    idempotency_key: str
    tokens_in: int
    tokens_out: int
    cost_usd: float | None
    retry_index: int = 0


@dataclass(frozen=True, slots=True)
class BudgetDecision:
    allowed: bool
    code: str
    message: str
    usage: dict[str, int | float | None]
    limits: dict[str, int | float | None]
    warning_threshold_crossed: bool = False


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.environ.get(name, default)))
    except (TypeError, ValueError):
        return default


def _env_optional_float(name: str) -> float | None:
    raw = str(os.environ.get(name, "") or "").strip()
    if not raw:
        return None
    try:
        parsed = float(raw)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


class ProviderBudgetPolicy:
    """Evaluate durable call/token ceilings before every provider attempt."""

    def __init__(self, db_session: Any = None) -> None:
        self.db = db_session

    @classmethod
    def for_gateway(cls, gateway: Any) -> ProviderBudgetPolicy:
        return cls(getattr(gateway, "usage_ledger", getattr(gateway, "db", None)))

    def reserve(
        self,
        *,
        context: Any,
        attempts: list[AttemptEstimate],
        answer_headroom: bool = False,
        desktop_fallback: bool = False,
    ) -> tuple[BudgetDecision, list[UUID | None]]:
        """Admit a whole batch and commit its holds before opening an SDK client.

        The optional personas need room for one subsequent answer call. That
        answer must still seek its own admission once its prompt is known.
        No lock or caller-owned transaction spans provider I/O.
        """
        if not attempts:
            raise ValueError("At least one attempt is required")
        costs = [a.cost_usd for a in attempts]
        known = [c for c in costs if c is not None and math.isfinite(c) and c >= 0]

        def check(ledger: Any) -> BudgetDecision:
            return ProviderBudgetPolicy(ledger).evaluate(
                context=context,
                projected_durable_calls=len(attempts) + int(answer_headroom),
                projected_input_tokens=sum(a.tokens_in for a in attempts),
                projected_output_tokens=sum(a.tokens_out for a in attempts),
                projected_cost_usd=sum(known) if len(known) == len(costs) else None,
                desktop_fallback=desktop_fallback,
            )

        if self.db is None:
            # Stateless simulations only. LLMGateway always supplies usage_ledger.
            decision = check(None)
            return decision, [None for _ in attempts] if decision.allowed else []
        from models import LLMProvider, LLMProviderUsage

        request = context.request
        ids = [uuid4() for _ in attempts]
        try:
            with self.db.get_bind().begin() as conn:
                if conn.dialect.name == "sqlite":
                    conn.exec_driver_sql("BEGIN IMMEDIATE")
                elif conn.dialect.name == "postgresql":
                    # Scope the transaction-level advisory lock to the billing
                    # principal so unrelated users do not serialize globally.
                    scope_key = (
                        f"llm_provider_usage:"
                        f"{request.user_id if request.user_id is not None else 'global'}"
                    )
                    conn.execute(
                        text(
                            "SELECT pg_advisory_xact_lock("
                            "hashtextextended(:scope_key, 0))"
                        ),
                        {"scope_key": scope_key},
                    )
                else:
                    raise RuntimeError(
                        "Unsupported database dialect for provider budget "
                        f"reservation: {conn.dialect.name}"
                    )
                decision = check(conn)
                if not decision.allowed:
                    return decision, []
                # Dynamic providers need not have a configuration row. Retain
                # an existing relationship and always record the type and model.
                proposed_ids = {uid for a in attempts if (uid := _uuid(a.provider_id))}
                configured_ids = (
                    set(
                        conn.execute(
                            select(LLMProvider.id).where(
                                LLMProvider.id.in_(proposed_ids)
                            )
                        ).scalars()
                    )
                    if proposed_ids
                    else set()
                )
                now = datetime.now(UTC)
                conn.execute(
                    insert(LLMProviderUsage),
                    [
                        dict(
                            id=key,
                            provider_id=uid
                            if (uid := _uuid(a.provider_id)) in configured_ids
                            else None,
                            provider_type=a.provider_type,
                            user_id=request.user_id,
                            api_key_id=_uuid(request.api_key_id),
                            run_id=_uuid(context.trace_id),
                            session_id=str(request.session_id)
                            if request.session_id
                            else None,
                            model=a.model,
                            purpose=a.purpose,
                            request_stage=a.request_stage,
                            attempt_number=a.attempt_number,
                            retry_index=a.retry_index,
                            tokens_in=a.tokens_in,
                            tokens_out=a.tokens_out,
                            estimated_cost_usd=a.cost_usd,
                            pricing_status="reserved"
                            if a.cost_usd is not None
                            else "unknown",
                            status="reserved",
                            success=False,
                            idempotency_key=a.idempotency_key,
                            created_at=now,
                            started_at=now,
                        )
                        for key, a in zip(ids, attempts, strict=True)
                    ],
                )
            return decision, [*ids]
        except Exception as exc:
            logger.error("Provider budget reservation failed (%s)", type(exc).__name__)
            return BudgetDecision(
                False,
                "BUDGET_LEDGER_UNAVAILABLE",
                "Provider usage ledger unavailable",
                {},
                self.configured_limits(
                    request.mode, request.constraints, desktop_fallback=desktop_fallback
                ),
            ), []

    def reconcile_stale_holds(
        self,
        *,
        max_age_seconds: int = 900,
        now: datetime | None = None,
    ) -> int:
        """Transition abandoned 'reserved' holds older than max_age_seconds to 'stale'."""
        if self.db is None:
            return 0
        from models import LLMProviderUsage

        reference_now = now or datetime.now(UTC)
        cutoff = reference_now - timedelta(seconds=max(1, int(max_age_seconds)))
        with self.db.get_bind().begin() as conn:
            result = conn.execute(
                update(LLMProviderUsage)
                .where(
                    LLMProviderUsage.status == "reserved",
                    LLMProviderUsage.started_at < cutoff,
                )
                .values(
                    status="stale",
                    success=False,
                    ended_at=reference_now,
                    error_code="STALE_RESERVATION_RECONCILED",
                )
            )
            return int(result.rowcount or 0)

    def cancel(self, reservation_id: UUID | None) -> None:
        """Cancellation cannot prove lack of spend. Retain the original hold."""
        if reservation_id is None:
            return
        from models import LLMProviderUsage

        try:
            with self.db.get_bind().begin() as conn:
                conn.execute(
                    update(LLMProviderUsage)
                    .where(
                        LLMProviderUsage.id == reservation_id,
                        LLMProviderUsage.status == "reserved",
                    )
                    .values(
                        status="cancelled", success=False, ended_at=datetime.now(UTC)
                    )
                )
        except Exception:
            # Preserve caller cancellation. The committed hold remains charged.
            logger.error(
                "Cancelled provider attempt still reserved: %s", reservation_id
            )

    @staticmethod
    def request_call_limit(
        mode: Any, constraints: dict[str, Any], *, desktop_fallback: bool = False
    ) -> int:
        server_limit = (
            2
            if desktop_fallback or str(getattr(mode, "value", mode)) == "enhanced"
            else 1
        )
        requested: Any = constraints.get("max_provider_calls")
        try:
            requested_limit = int(requested)
        except (TypeError, ValueError):
            requested_limit = server_limit
        return max(1, min(server_limit, requested_limit))

    @classmethod
    def configured_limits(
        cls,
        mode: Any = "standard",
        constraints: dict[str, Any] | None = None,
        *,
        desktop_fallback: bool = False,
    ) -> dict[str, int | float | None]:
        """Return the server-owned limits that the UI may display but not raise."""
        return {
            "request_calls": cls.request_call_limit(
                mode, constraints or {}, desktop_fallback=desktop_fallback
            ),
            "session_calls": _env_int("AI_PROVIDER_CALLS_PER_SESSION", 100),
            "daily_calls": _env_int("AI_PROVIDER_CALLS_PER_DAY", 500),
            "monthly_calls": _env_int("AI_PROVIDER_CALLS_PER_MONTH", 5000),
            "daily_tokens": _env_int("AI_PROVIDER_TOKENS_PER_DAY", 2_000_000),
            "monthly_tokens": _env_int("AI_PROVIDER_TOKENS_PER_MONTH", 20_000_000),
            "monthly_spend_usd": _env_optional_float("AI_PROVIDER_SPEND_USD_PER_MONTH"),
        }

    def evaluate(
        self,
        *,
        context: Any,
        projected_input_tokens: int,
        projected_output_tokens: int,
        projected_cost_usd: float | None = None,
        projected_durable_calls: int = 1,
        desktop_fallback: bool = False,
    ) -> BudgetDecision:
        # Request calls cover answers and retries. Durable limits include
        # every planned attempt, including optional persona generation.
        if type(projected_durable_calls) is not int or projected_durable_calls < 1:
            raise ValueError("projected_durable_calls must be a positive integer")
        request = context.request
        limits = self.configured_limits(
            request.mode, request.constraints, desktop_fallback=desktop_fallback
        )
        usage: dict[str, int | float | None] = {
            "request_calls": int(context.provider_call_count),
            "session_calls": 0,
            "daily_calls": 0,
            "monthly_calls": 0,
            "daily_tokens": 0,
            "monthly_tokens": 0,
            "monthly_spend_usd": None,
            "monthly_unknown_price_calls": 0,
        }

        if self.db is not None:
            try:
                from models import LLMProviderUsage

                now = datetime.now(UTC)
                day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
                month_start = day_start.replace(day=1)

                def aggregate(
                    start: datetime | None,
                    session_id: str | None = None,
                ) -> tuple[int, int, float, int]:
                    query = select(
                        func.count(LLMProviderUsage.id),
                        func.coalesce(
                            func.sum(
                                func.coalesce(LLMProviderUsage.tokens_in, 0)
                                + func.coalesce(LLMProviderUsage.tokens_out, 0)
                            ),
                            0,
                        ),
                        func.coalesce(
                            func.sum(LLMProviderUsage.estimated_cost_usd), 0.0
                        ),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        LLMProviderUsage.estimated_cost_usd.is_(None)
                                        | (LLMProviderUsage.estimated_cost_usd < 0),
                                        1,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ),
                    )
                    if start is not None:
                        query = query.filter(LLMProviderUsage.created_at >= start)
                    if request.user_id is not None:
                        query = query.filter(
                            LLMProviderUsage.user_id == request.user_id
                        )
                    if session_id:
                        query = query.filter(
                            LLMProviderUsage.session_id == str(session_id)
                        )
                    row = self.db.execute(query).one()
                    return (
                        int(row[0] or 0),
                        int(row[1] or 0),
                        float(row[2] or 0.0),
                        int(row[3] or 0),
                    )

                daily_calls, daily_tokens, _, _ = aggregate(day_start)
                monthly_calls, monthly_tokens, monthly_spend, unknown_price_calls = (
                    aggregate(month_start)
                )
                usage["daily_calls"], usage["daily_tokens"] = daily_calls, daily_tokens
                usage["monthly_calls"], usage["monthly_tokens"] = (
                    monthly_calls,
                    monthly_tokens,
                )
                usage["monthly_spend_usd"] = monthly_spend
                usage["monthly_unknown_price_calls"] = unknown_price_calls
                if request.session_id:
                    usage["session_calls"], _, _, _ = aggregate(
                        None, str(request.session_id)
                    )
            except Exception:
                # A ledger query failure cannot be represented as unused budget.
                return BudgetDecision(
                    False,
                    "BUDGET_LEDGER_UNAVAILABLE",
                    "Provider usage ledger unavailable",
                    usage,
                    limits,
                )

        projected_tokens = max(0, projected_input_tokens) + max(
            0, projected_output_tokens
        )
        checks = (
            ("request_calls", 1),
            ("session_calls", projected_durable_calls),
            ("daily_calls", projected_durable_calls),
            ("monthly_calls", projected_durable_calls),
            ("daily_tokens", projected_tokens),
            ("monthly_tokens", projected_tokens),
        )
        for key, increment in checks:
            if int(usage[key] or 0) + increment > int(limits[key] or 0):
                return BudgetDecision(
                    False,
                    f"{key.upper()}_HARD_LIMIT",
                    f"Provider {key.replace('_', ' ')} limit exceeded",
                    usage,
                    limits,
                )

        spend_limit = limits.get("monthly_spend_usd")
        if spend_limit is not None and (
            projected_cost_usd is None
            or not math.isfinite(projected_cost_usd)
            or projected_cost_usd < 0
            or usage["monthly_unknown_price_calls"]
            or not math.isfinite(float(usage["monthly_spend_usd"] or 0))
        ):
            return BudgetDecision(
                False,
                "MONTHLY_SPEND_USD_PRICE_UNKNOWN",
                UNKNOWN_PRICING_GUIDANCE,
                usage,
                limits,
            )
        if spend_limit is not None and projected_cost_usd is not None:
            monthly_spend = float(usage.get("monthly_spend_usd") or 0.0)
            if monthly_spend + max(0.0, projected_cost_usd) > float(spend_limit):
                return BudgetDecision(
                    False,
                    "MONTHLY_SPEND_USD_HARD_LIMIT",
                    "Provider monthly estimated spend limit exceeded",
                    usage,
                    limits,
                )

        # Selecting enhanced mode explicitly authorizes its bounded second call;
        # warnings apply to durable session/day/month ceilings.
        warning_checks = tuple(item for item in checks if item[0] != "request_calls")
        ratios = [
            (int(usage[key] or 0) + increment) / max(1, int(limits[key] or 1))
            for key, increment in warning_checks
        ]
        if spend_limit is not None and projected_cost_usd is not None:
            ratios.append(
                (
                    float(usage.get("monthly_spend_usd") or 0.0)
                    + max(0.0, projected_cost_usd)
                )
                / max(0.01, float(spend_limit))
            )
        warning = max(ratios, default=0.0) >= 0.8
        confirmed = bool(request.metadata.get("budget_warning_confirmed"))
        if warning and not confirmed:
            return BudgetDecision(
                False,
                "BUDGET_WARNING_CONFIRMATION_REQUIRED",
                "Provider usage warning threshold requires confirmation",
                usage,
                limits,
                True,
            )
        return BudgetDecision(
            True, "BUDGET_OK", "Provider budget available", usage, limits, warning
        )
