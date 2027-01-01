"""
Tracing API Endpoints

REST API for accessing trace data with RBAC-aware filtering.
"""

from pathlib import Path
from typing import Any
import json
import logging
import os
import re
import uuid
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from flask import Blueprint, Response, abort, jsonify, request
from flask_login import current_user
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import HTTPException

from backend.auth.api_decorators import api_session_login_required
from backend.governed_execution.public_trace import (
    present_stage_event,
    trace_unavailable_payload,
)
from backend.observability.context import (
    current_trace_flags,
    format_traceparent,
    is_valid_span_id,
    is_valid_trace_id,
    parse_traceparent,
    span_id_from_seed,
    trace_id_from_run_id,
)
from backend.observability.redaction import redact_text, redact_value
from backend.security.export_integrity import build_trace_export_document
from backend.utils.error_normalization import TRACE_REPLAY_UNAVAILABLE_MESSAGE
from extensions import db, limiter
from models import (
    ChatSession,
    ClaimEvidenceLink,
    ComplianceMapping,
    KAExecution,
    StageLog,
    TraceArtifact,
    TraceAxisVector,
    TraceCitation,
    TraceClaim,
    TraceEvidence,
    TraceExport,
    TraceKAInvocation,
    TraceMemoryEvent,
    TracePersona,
    TracePolicyDecision,
    TraceQualityDecision,
    TraceRun,
    TraceSpan,
    TraceStage,
    TraceValidator,
)

trace_bp = Blueprint("trace", __name__, url_prefix="/api/v1/trace")
logger = logging.getLogger(__name__)

TRACE_ANALYTICS_MAX_DAYS = 90
TRACE_ANALYTICS_MAX_LIMIT = 100
TRACE_ANALYTICS_SCAN_LIMIT = 500
TRACE_ANALYTICS_FILTER_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]+$")


# ============== Permission Helpers ==============

TRACE_PERMISSIONS = {
    "TRACE_VIEW_BASIC": ["status", "timing", "scores"],
    "TRACE_VIEW_EVIDENCE": ["evidence", "claims"],
    "TRACE_VIEW_ARTIFACTS": ["artifacts", "inputs", "outputs"],
    "TRACE_VIEW_POLICIES": ["policy_decisions"],
    "TRACE_VIEW_MEMORY": ["memory_events"],
    "TRACE_EXPORT_BUNDLE": ["export"],
    "TRACE_VIEW_REDACTED": ["redacted"],
    "TRACE_REPLAY": ["replay"],
}


def _user_is_owner() -> bool:
    """Single-mode authorization: the one authenticated OS user is the owner.

    Multi-user roles/admin were removed (auth-deprecation Phase E). The owner has
    full access, so this is always True for an authenticated request. Kept as a
    single function so trace access checks read intentionally and there is one
    place to change if a multi-user model is ever reintroduced.
    """
    return True


def user_has_permission(permission: str) -> bool:
    """Check if current user has a trace permission."""
    # Default: grant basic permissions to authenticated users
    basic_perms = ["TRACE_VIEW_BASIC", "TRACE_VIEW_EVIDENCE", "TRACE_VIEW_ARTIFACTS"]
    if permission in basic_perms:
        return True

    # Admin gets all permissions
    if _user_is_owner():
        return True

    # Check user roles for specific permissions
    if hasattr(current_user, "permissions"):
        return permission in current_user.permissions

    return False


def _current_principal_id() -> Any:
    try:
        if getattr(current_user, "is_authenticated", False):
            return getattr(current_user, "id", None)
    except RuntimeError:
        return None
    return None


def _current_principal_tenant_id() -> Any:
    try:
        if getattr(current_user, "is_authenticated", False):
            return getattr(current_user, "tenant_id", None)
    except RuntimeError:
        return None
    return None


def _extract_scoped_field(data: dict[str, Any], field: str) -> Any:
    if field in data and data[field] is not None:
        return data[field]
    run_obj = data.get("run")
    if isinstance(run_obj, dict) and run_obj.get(field) is not None:
        return run_obj[field]
    return None


def filter_by_permissions(data: dict) -> dict:
    """Scope and filter trace response data based on principal permissions."""
    if not isinstance(data, dict):
        return {}

    if not _user_is_owner():
        owner_id = _extract_scoped_field(data, "user_id")
        if owner_id is not None:
            principal_id = _current_principal_id()
            if principal_id is None or str(owner_id) != str(principal_id):
                return {}
        record_tenant_id = _extract_scoped_field(data, "tenant_id")
        if record_tenant_id is not None:
            principal_tenant_id = _current_principal_tenant_id()
            if principal_tenant_id is None or str(record_tenant_id) != str(
                principal_tenant_id
            ):
                return {}

    filtered: dict[str, Any] = dict(data)
    permission_field_groups = {
        "TRACE_VIEW_EVIDENCE": (
            "evidence",
            "evidence_sources",
            "claims",
            "citations",
        ),
        "TRACE_VIEW_ARTIFACTS": (
            "artifacts",
            "inputs",
            "outputs",
            "input_message",
            "final_answer",
            "data_snapshot",
        ),
        "TRACE_VIEW_POLICIES": ("policy_decisions",),
        "TRACE_VIEW_MEMORY": ("memory_events",),
        "TRACE_EXPORT_BUNDLE": ("export_url",),
    }
    for permission, fields in permission_field_groups.items():
        if not user_has_permission(permission):
            for field in fields:
                filtered.pop(field, None)
            if isinstance(filtered.get("run"), dict):
                run_copy = dict(filtered["run"])
                for field in fields:
                    run_copy.pop(field, None)
                filtered["run"] = run_copy
    return filtered


def _user_can_access_run(run: TraceRun) -> bool:
    return run.user_id == current_user.id or _user_is_owner()


def _parse_run_id(run_id: str):
    try:
        return uuid.UUID(str(run_id))
    except (TypeError, ValueError):
        abort(404)


def _get_run_or_404(run_id: str) -> TraceRun:
    return TraceRun.query.filter_by(run_id=_parse_run_id(run_id)).first_or_404()


def _get_export_or_404(export_id: str) -> TraceExport:
    return TraceExport.query.filter_by(
        export_id=_parse_run_id(export_id)
    ).first_or_404()


def _trace_analytics_filter(name: str, *, max_length: int) -> str | None:
    value = request.args.get(name)
    if value is None or not value.strip():
        return None
    normalized = value.strip().lower()
    if len(normalized) > max_length or not TRACE_ANALYTICS_FILTER_PATTERN.fullmatch(
        normalized
    ):
        abort(400, description=f"Invalid {name} filter")
    return normalized


def _trace_analytics_int(name: str, *, default: int, minimum: int, maximum: int) -> int:
    raw = request.args.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        abort(400, description=f"Invalid {name} value")
    if value < minimum or value > maximum:
        abort(400, description=f"{name} must be between {minimum} and {maximum}")
    return value


def _trace_run_provider(run: TraceRun) -> str | None:
    snapshot = run.data_snapshot if isinstance(run.data_snapshot, dict) else {}
    provider = snapshot.get("provider_used")
    return str(provider).lower() if provider else None


def _trace_refinement(run: TraceRun) -> dict:
    snapshot = run.data_snapshot if isinstance(run.data_snapshot, dict) else {}
    disposition = snapshot.get("refinement_disposition")
    if not isinstance(disposition, dict):
        return {
            "status": "not_recorded",
            "measurement_status": "not_recorded",
            "reason": None,
        }
    return {
        "status": str(disposition.get("status") or "not_recorded"),
        "measurement_status": str(
            disposition.get("measurement_status") or "not_recorded"
        ),
        "reason": str(disposition["reason"]) if disposition.get("reason") else None,
    }


def _measurement_summary(values: Sequence[float]) -> dict:
    if not values:
        return {"average": None, "measured_runs": 0, "status": "not_measured"}
    return {
        "average": sum(values) / len(values),
        "measured_runs": len(values),
        "status": "measured",
    }


def _build_trace_analytics(
    *,
    user_id: int,
    owner_scope: bool,
    days: int,
    limit: int,
    status: str | None,
    mode: str | None,
    provider: str | None,
) -> dict:
    window_end = datetime.now(UTC)
    window_start = window_end - timedelta(days=days)
    query = TraceRun.query.filter(TraceRun.created_at >= window_start)
    if not owner_scope:
        query = query.filter(TraceRun.user_id == user_id)
    if status:
        query = query.filter(func.lower(TraceRun.status) == status)
    if mode:
        query = query.filter(func.lower(TraceRun.truth_engine_mode) == mode)

    observed = (
        query.order_by(TraceRun.created_at.desc())
        .limit(TRACE_ANALYTICS_SCAN_LIMIT + 1)
        .all()
    )
    partial = len(observed) > TRACE_ANALYTICS_SCAN_LIMIT
    observed = observed[:TRACE_ANALYTICS_SCAN_LIMIT]
    matched = [
        run
        for run in observed
        if provider is None or _trace_run_provider(run) == provider
    ]

    run_ids = [run.run_id for run in matched]
    evidence_counts: dict[uuid.UUID, int] = {}
    if run_ids:
        evidence_counts = {
            run_id: int(count)
            for run_id, count in (
                db.session.query(
                    TraceEvidence.run_id, func.count(TraceEvidence.evidence_id)
                )
                .filter(TraceEvidence.run_id.in_(run_ids))
                .group_by(TraceEvidence.run_id)
                .all()
            )
        }

    confidence_values = [
        float(run.confidence) for run in matched if run.confidence is not None
    ]
    token_values = [
        int(run.token_cost) for run in matched if run.token_cost is not None
    ]
    refinements = [_trace_refinement(run) for run in matched]
    refinement_counts = Counter(item["status"] for item in refinements)
    recorded_refinements = sum(item["status"] != "not_recorded" for item in refinements)
    runs: list[dict[str, Any]] = []
    for run in matched[:limit]:
        refinement = _trace_refinement(run)
        provider_used = _trace_run_provider(run)
        mode_used = (
            str(run.truth_engine_mode).lower() if run.truth_engine_mode else None
        )
        run_id = str(run.run_id)
        runs.append(
            {
                "run_id": run_id,
                "session_id": str(run.session_id) if run.session_id else None,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "completed_at": run.completed_at.isoformat()
                if run.completed_at
                else None,
                "status": run.status,
                "mode": mode_used,
                "provider": provider_used,
                "model": run.model_name,
                "confidence": run.confidence,
                "confidence_status": "measured"
                if run.confidence is not None
                else "not_measured",
                "token_cost": run.token_cost,
                "token_status": "measured"
                if run.token_cost is not None
                else "not_measured",
                "evidence_count": evidence_counts.get(run.run_id, 0),
                "refinement": refinement,
                "detail_url": f"/runs/view?trace={run_id}",
            }
        )

    status_counts = Counter(
        str(run.status or "not_recorded").lower() for run in matched
    )
    evidence_total = sum(evidence_counts.values())
    token_summary = _measurement_summary(token_values)
    token_summary["total"] = sum(token_values) if token_values else None
    token_summary.pop("average")
    return {
        "scope": "owner" if owner_scope else "principal",
        "partial": partial,
        "window": {
            "start": window_start.isoformat(),
            "end": window_end.isoformat(),
        },
        "filters": {
            "days": days,
            "limit": limit,
            "status": status,
            "mode": mode,
            "provider": provider,
        },
        "summary": {
            "run_count": len(matched),
            "status_counts": dict(sorted(status_counts.items())),
            "confidence": _measurement_summary(confidence_values),
            "tokens": token_summary,
            "evidence": {"total": evidence_total, "status": "measured"},
            "refinement": {
                "recorded_runs": recorded_refinements,
                "status_counts": dict(sorted(refinement_counts.items())),
                "status": "measured" if recorded_refinements else "not_measured",
            },
        },
        "runs": runs,
    }


def _latest_accessible_run() -> TraceRun | None:
    query = TraceRun.query
    if not _user_is_owner():
        query = query.filter_by(user_id=current_user.id)
    running = (
        query.filter_by(status="running").order_by(TraceRun.created_at.desc()).first()
    )
    if running:
        return running
    return query.order_by(TraceRun.created_at.desc()).first()


def _confidence_from_payload(payload: dict | None) -> float | None:
    if not isinstance(payload, dict):
        return None
    for key in ("confidence", "confidence_score", "collective_confidence"):
        value = payload.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _count_frost_snapshots(stages: list[TraceStage], run: TraceRun) -> int:
    count = int(run.frost_depth or 0)
    for stage in stages:
        metrics = stage.metrics if isinstance(stage.metrics, dict) else {}
        for key in ("frost_depth", "frost_snapshot_count", "recursive_snapshots"):
            value = metrics.get(key)
            if isinstance(value, int):
                count = max(count, value)
    return count


def _serialize_layer_progress(run: TraceRun) -> dict:
    stages = (
        TraceStage.query.filter_by(run_id=run.run_id)
        .order_by(TraceStage.step_index, TraceStage.layer_index)
        .all()
    )
    current_stage = (
        next((stage for stage in stages if stage.status == "running"), None)
        or next(
            (
                stage
                for stage in stages
                if stage.status not in {"pass", "completed", "skipped"}
            ),
            None,
        )
        or (stages[-1] if stages else None)
    )
    kas = TraceKAInvocation.query.filter_by(run_id=run.run_id).all()
    personas = TracePersona.query.filter_by(run_id=run.run_id).all()
    active_kas = [
        {
            "ka_id": ka.ka_id,
            "ka_name": ka.ka_name,
            "status": ka.status,
            "confidence": _confidence_from_payload(ka.outputs),
            "duration_ms": ka.duration_ms,
        }
        for ka in kas
        if ka.status in {"pending", "running"}
    ]
    if not active_kas:
        active_kas = [
            {
                "ka_id": ka.ka_id,
                "ka_name": ka.ka_name,
                "status": ka.status,
                "confidence": _confidence_from_payload(ka.outputs),
                "duration_ms": ka.duration_ms,
            }
            for ka in kas[-6:]
        ]

    return {
        "active_run_id": str(run.run_id),
        "status": run.status,
        "current_layer": current_stage.layer_index if current_stage else None,
        "layer_name": current_stage.name if current_stage else None,
        "kas_running": active_kas,
        "confidence_so_far": run.confidence,
        "confidence_display": (
            (run.data_snapshot or {}).get("confidence_display")
            if isinstance(run.data_snapshot, dict)
            else None
        ),
        "persona_confidences": [
            {
                "persona": persona.persona_name or persona.persona_type,
                "persona_type": persona.persona_type,
                "confidence": persona.confidence,
                "status": persona.status,
            }
            for persona in personas
        ],
        "frost_snapshot_count": _count_frost_snapshots(stages, run),
        "updated_at": datetime.now().isoformat(),
    }


def _idle_progress_payload(error: str | None = None) -> dict:
    payload: dict[str, Any] = {
        "active_run_id": None,
        "status": "idle",
        "current_layer": None,
        "layer_name": None,
        "kas_running": [],
        "confidence_so_far": None,
        "confidence_display": {
            "schema_version": "dle.confidence-display.v1",
            "status": "not_measured",
            "value": None,
            "reason": "no_active_run",
            "missing_components": [],
            "explanation": "No active run is available for measurement.",
        },
        "persona_confidences": [],
        "frost_snapshot_count": 0,
        "updated_at": datetime.now().isoformat(),
    }
    if error:
        payload["degraded"] = True
        payload["error"] = error
    return payload


def _rollback_trace_session() -> None:
    try:
        db.session.rollback()
    except Exception as exc:
        logger.debug("Trace session rollback failed: %s", type(exc).__name__)


def _trace_token_total(stages: Sequence[TraceStage], key: str) -> int | None:
    """An incomplete provider count makes only that direction unavailable."""
    total = 0
    for stage in stages:
        metrics = stage.metrics or {}
        if not isinstance(metrics, dict):
            return None
        if not (
            metrics.get("provider_call_count")
            or "tokens_in" in metrics
            or "tokens_out" in metrics
        ):
            continue
        value = metrics.get(key)
        if type(value) is not int or value < 0:
            return None
        total += value
    return total


def _build_trace_bundle(run: TraceRun) -> dict:
    stages = (
        TraceStage.query.filter_by(run_id=run.run_id)
        .order_by(TraceStage.step_index, TraceStage.layer_index)
        .all()
    )
    evidence = TraceEvidence.query.filter_by(run_id=run.run_id).all()
    claims = TraceClaim.query.filter_by(run_id=run.run_id).all()
    citations = TraceCitation.query.filter_by(run_id=run.run_id).all()
    validators = TraceValidator.query.filter_by(run_id=run.run_id).all()
    quality_decisions = TraceQualityDecision.query.filter_by(run_id=run.run_id).all()
    personas = TracePersona.query.filter_by(run_id=run.run_id).all()
    kas = TraceKAInvocation.query.filter_by(run_id=run.run_id).all()
    axis_vector = TraceAxisVector.query.filter_by(run_id=run.run_id).first()
    policy = TracePolicyDecision.query.filter_by(run_id=run.run_id).all()
    memory = TraceMemoryEvent.query.filter_by(run_id=run.run_id).all()

    stage_duration = sum(stage.duration_ms or 0 for stage in stages)
    total_duration = max(stage_duration, int(run.latency_ms or 0))
    total_tokens_in = _trace_token_total(stages, "tokens_in")
    total_tokens_out = _trace_token_total(stages, "tokens_out")
    total_retrievals = sum(
        (stage.metrics or {}).get("retrieval_count", 0) for stage in stages
    )
    public_stages = [
        present_stage_event(str(run.run_id), stage, sequence=index)
        for index, stage in enumerate(stages, start=1)
    ]

    return {
        "run": run.to_dict(),
        "run_id": str(run.run_id),
        "status": run.status,
        "frost_layers": public_stages,
        "stages": public_stages,
        "evidence_sources": [item.to_dict() for item in evidence],
        "evidence": [item.to_dict() for item in evidence],
        "claims": [claim.to_dict() for claim in claims],
        "citations": [citation.to_dict() for citation in citations],
        "validators": [validator.to_dict() for validator in validators],
        "quality_decisions": [decision.to_dict() for decision in quality_decisions],
        "persona_positions": [persona.to_dict() for persona in personas],
        "personas": [persona.to_dict() for persona in personas],
        "ka_invocations": [ka.to_dict() for ka in kas],
        "kas": [ka.to_dict() for ka in kas],
        "coordinate": axis_vector.to_dict() if axis_vector else None,
        "axes": axis_vector.to_dict() if axis_vector else None,
        "policy_decisions": [decision.to_dict() for decision in policy],
        "memory_events": [event.to_dict() for event in memory],
        "metrics": {
            "total_duration_ms": total_duration,
            "total_tokens_in": total_tokens_in,
            "total_tokens_out": total_tokens_out,
            "total_retrievals": total_retrievals,
            "stage_count": len(stages),
            "confidence": run.confidence,
            "entropy": run.entropy,
        },
        "export_url": f"/api/v1/trace/runs/{run.run_id}/export",
    }


@trace_bp.route("/live-progress", methods=["GET"])
@limiter.exempt
@api_session_login_required
def get_live_progress():
    """Return current reasoning layer progress for desktop IPC."""
    try:
        run = _latest_accessible_run()
        if not run:
            return jsonify(_idle_progress_payload())
        if not _user_can_access_run(run):
            return jsonify({"error": "Access denied"}), 403
        return jsonify(_serialize_layer_progress(run))
    except Exception as exc:
        logger.warning("live_progress unavailable: %s", exc)
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                None,
                code="TRACE_PROGRESS_UNAVAILABLE",
                message="Trace progress is temporarily unavailable.",
                retryable=True,
            )
        ), 503


@trace_bp.route("/ka-execution-feed", methods=["GET"])
@api_session_login_required
def get_ka_execution_feed():
    """Return recent KA execution activity for desktop IPC."""
    requested_limit = request.args.get("limit", 20, type=int)
    if requested_limit is None:
        requested_limit = 20
    limit = min(max(requested_limit, 1), 100)
    query = KAExecution.query
    tenant_id = getattr(current_user, "tenant_id", None)
    if tenant_id:
        query = query.filter_by(tenant_id=tenant_id)
    executions = query.order_by(KAExecution.started_at.desc()).limit(limit).all()
    return jsonify(
        {
            "items": [execution.to_dict() for execution in executions],
            "limit": limit,
            "updated_at": datetime.now().isoformat(),
        }
    )


# ============== Run Endpoints ==============


@trace_bp.route("/analytics", methods=["GET"])
@limiter.exempt
@api_session_login_required
def get_trace_analytics():
    """Return bounded analytics derived only from persisted trace authority."""
    days = _trace_analytics_int(
        "days",
        default=30,
        minimum=1,
        maximum=TRACE_ANALYTICS_MAX_DAYS,
    )
    limit = _trace_analytics_int(
        "limit",
        default=50,
        minimum=1,
        maximum=TRACE_ANALYTICS_MAX_LIMIT,
    )
    status = _trace_analytics_filter("status", max_length=32)
    mode = _trace_analytics_filter("mode", max_length=50)
    provider = _trace_analytics_filter("provider", max_length=64)
    requested_scope = str(request.args.get("scope") or "principal").lower()
    if requested_scope not in {"principal", "all"}:
        abort(400, description="scope must be principal or all")
    owner_scope = requested_scope == "all"
    if owner_scope and not _user_is_owner():
        abort(403)

    try:
        payload = _build_trace_analytics(
            user_id=current_user.id,
            owner_scope=owner_scope,
            days=days,
            limit=limit,
            status=status,
            mode=mode,
            provider=provider,
        )
    except SQLAlchemyError as exc:
        logger.warning("trace analytics unavailable: %s", exc)
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                None,
                code="TRACE_ANALYTICS_UNAVAILABLE",
                message="Trace analytics are temporarily unavailable.",
                retryable=True,
            )
        ), 503
    return jsonify(payload)


@trace_bp.route("/runs", methods=["GET"])
@limiter.exempt
@api_session_login_required
def list_runs():
    """List trace runs with filtering."""
    import logging as _logging

    _log = _logging.getLogger(__name__)

    requested_page = request.args.get("page", 1, type=int)
    requested_per_page = request.args.get("per_page", 20, type=int)
    page = max(requested_page or 1, 1)
    per_page = min(max(requested_per_page or 20, 1), 100)
    status = request.args.get("status")

    try:
        query = TraceRun.query.filter_by(user_id=current_user.id)

        if status:
            query = query.filter_by(status=status)

        runs = query.order_by(
            TraceRun.created_at.desc(), TraceRun.run_id.desc()
        ).paginate(page=page, per_page=per_page, error_out=False)

        return jsonify(
            {
                "runs": [r.to_dict() for r in runs.items],
                "total": runs.total,
                "page": page,
                "per_page": per_page,
                "pages": runs.pages,
            }
        )
    except Exception as exc:
        _log.warning("list_runs unavailable: %s", exc)
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                None,
                code="TRACE_RUN_LIST_UNAVAILABLE",
                message="Trace runs are temporarily unavailable.",
                retryable=True,
            )
        ), 503


@trace_bp.route("/runs/<run_id>", methods=["GET"])
@api_session_login_required
def get_run(run_id):
    """Get a specific trace run."""
    run = _get_run_or_404(run_id)

    # Check access
    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    return jsonify(filter_by_permissions(run.to_dict()))


@trace_bp.route("/runs/<run_id>/bundle", methods=["GET"])
@limiter.exempt
@api_session_login_required
def get_run_bundle(run_id):
    """Get an aggregate trace bundle for frontend trace panels."""
    try:
        run = _get_run_or_404(run_id)
    except HTTPException:
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                run_id,
                code="TRACE_BUNDLE_NOT_FOUND",
                message="Trace bundle is not available yet.",
                retryable=True,
            )
        ), 404
    except Exception as exc:
        logger.warning("trace bundle lookup unavailable for %s: %s", run_id, exc)
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                run_id,
                code="TRACE_BUNDLE_UNAVAILABLE",
                message="Trace bundle is temporarily unavailable.",
                retryable=True,
            )
        ), 503

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    try:
        return jsonify(filter_by_permissions(_build_trace_bundle(run)))
    except Exception as exc:
        logger.warning("trace bundle build unavailable for %s: %s", run_id, exc)
        _rollback_trace_session()
        return jsonify(
            trace_unavailable_payload(
                run_id,
                code="TRACE_BUNDLE_UNAVAILABLE",
                message="Trace bundle is temporarily unavailable.",
                retryable=True,
            )
        ), 503


@trace_bp.route("/runs/<run_id>/stages", methods=["GET"])
@api_session_login_required
def get_run_stages(run_id):
    """Get stages for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    stages = (
        TraceStage.query.filter_by(run_id=run.run_id)
        .order_by(TraceStage.step_index, TraceStage.layer_index)
        .all()
    )

    return jsonify(
        {
            "stages": [
                present_stage_event(str(run.run_id), stage, sequence=index)
                for index, stage in enumerate(stages, start=1)
            ]
        }
    )


@trace_bp.route("/runs/<run_id>/evidence", methods=["GET"])
@api_session_login_required
def get_run_evidence(run_id):
    """Get evidence items for a run."""
    if not user_has_permission("TRACE_VIEW_EVIDENCE"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    evidence = TraceEvidence.query.filter_by(run_id=run.run_id).all()

    return jsonify({"evidence": [e.to_dict() for e in evidence]})


@trace_bp.route("/runs/<run_id>/claims", methods=["GET"])
@api_session_login_required
def get_run_claims(run_id):
    """Get claims for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    claims = TraceClaim.query.filter_by(run_id=run.run_id).all()

    return jsonify({"claims": [c.to_dict() for c in claims]})


@trace_bp.route("/runs/<run_id>/axes", methods=["GET"])
@api_session_login_required
def get_run_axes(run_id):
    """Get axis vector for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    axis_vector = TraceAxisVector.query.filter_by(run_id=run.run_id).first()

    return jsonify({"axes": axis_vector.to_dict() if axis_vector else None})


@trace_bp.route("/runs/<run_id>/personas", methods=["GET"])
@api_session_login_required
def get_run_personas(run_id):
    """Get persona traces for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    personas = TracePersona.query.filter_by(run_id=run.run_id).all()

    return jsonify({"personas": [p.to_dict() for p in personas]})


@trace_bp.route("/runs/<run_id>/kas", methods=["GET"])
@api_session_login_required
def get_run_kas(run_id):
    """Get KA invocation traces for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    kas = TraceKAInvocation.query.filter_by(run_id=run.run_id).all()

    return jsonify({"kas": [k.to_dict() for k in kas]})


@trace_bp.route("/runs/<run_id>/policy", methods=["GET"])
@api_session_login_required
def get_run_policy(run_id):
    """Get policy decisions for a run."""
    if not user_has_permission("TRACE_VIEW_POLICIES"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    decisions = TracePolicyDecision.query.filter_by(run_id=run.run_id).all()

    return jsonify({"policy_decisions": [d.to_dict() for d in decisions]})


@trace_bp.route("/runs/<run_id>/memory", methods=["GET"])
@api_session_login_required
def get_run_memory(run_id):
    """Get memory events for a run."""
    if not user_has_permission("TRACE_VIEW_MEMORY"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    events = TraceMemoryEvent.query.filter_by(run_id=run.run_id).all()

    return jsonify({"memory_events": [e.to_dict() for e in events]})


@trace_bp.route("/runs/<run_id>/metrics", methods=["GET"])
@api_session_login_required
def get_run_metrics(run_id):
    """Get observability metrics for a run."""
    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    # Aggregate metrics from stages
    stages = TraceStage.query.filter_by(run_id=run.run_id).all()

    total_duration = sum(s.duration_ms or 0 for s in stages)
    total_tokens_in = _trace_token_total(stages, "tokens_in")
    total_tokens_out = _trace_token_total(stages, "tokens_out")
    total_retrievals = sum((s.metrics or {}).get("retrieval_count", 0) for s in stages)

    return jsonify(
        {
            "metrics": {
                "total_duration_ms": total_duration,
                "total_tokens_in": total_tokens_in,
                "total_tokens_out": total_tokens_out,
                "total_retrievals": total_retrievals,
                "stage_count": len(stages),
                "confidence": run.confidence,
                "entropy": run.entropy,
            }
        }
    )


# ============== Export Endpoint ==============


@trace_bp.route("/runs/<run_id>/export", methods=["POST"])
@api_session_login_required
def export_run(run_id):
    """Export full run bundle."""
    if not user_has_permission("TRACE_EXPORT_BUNDLE"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    raw_options = request.get_json(silent=True)
    export_options = raw_options if isinstance(raw_options, dict) else {}
    sign_bundle = bool(export_options.get("sign_bundle", True))
    encrypt_bundle = bool(export_options.get("encrypt_bundle", False))

    # Build export bundle
    bundle = {
        "run": run.to_dict(),
        "stages": [s.to_dict() for s in run.stages.all()],
        "evidence": [e.to_dict() for e in run.evidence_items.all()],
        "claims": [c.to_dict() for c in run.claims.all()],
        "citations": [
            citation.to_dict()
            for citation in run.citations.order_by(
                TraceCitation.answer_span_start, TraceCitation.citation_id
            ).all()
        ],
        "personas": [p.to_dict() for p in run.personas.all()],
        "kas": [k.to_dict() for k in run.ka_invocations.all()],
        "policy": [d.to_dict() for d in run.policy_decisions.all()],
        "memory": [m.to_dict() for m in run.memory_events.all()],
    }

    # Add axis vector
    axis_vector = TraceAxisVector.query.filter_by(run_id=run.run_id).first()
    bundle["axes"] = axis_vector.to_dict() if axis_vector else None

    try:
        export_document = build_trace_export_document(
            bundle,
            exported_by=str(current_user.id),
            sign_bundle=sign_bundle,
            encrypt_bundle=encrypt_bundle,
        )
    except ValueError:
        logger.exception("Trace export document build rejected the requested options")
        return jsonify({"error": "Trace export could not be prepared"}), 400

    serialized_export = json.dumps(export_document, indent=2, default=str)
    manifest = (
        export_document.get("manifest", {}) if isinstance(export_document, dict) else {}
    )
    export_id = uuid.uuid4()
    export_record = TraceExport(
        export_id=export_id,
        run_id=run.run_id,
        user_id=current_user.id,
        format="json",
        destination="download",
        status="ready",
        bundle_ref=f"/api/v1/trace/exports/{export_id}/download",
        manifest_hash=manifest.get("envelope_hash") or manifest.get("bundle_hash"),
        file_size_bytes=len(serialized_export.encode("utf-8")),
        payload=export_document,
        options={
            "sign_bundle": sign_bundle,
            "encrypt_bundle": encrypt_bundle,
        },
        encrypted=bool(manifest.get("encrypted")),
        signed=manifest.get("signature_algorithm") != "none",
    )
    db.session.add(export_record)
    db.session.commit()

    export_suffix = "encrypted" if encrypt_bundle else "signed"
    return Response(
        serialized_export,
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename=run_{run_id}_{export_suffix}.json"
        },
    )


# ============== Replay Endpoint ==============


@trace_bp.route("/runs/<run_id>/replay", methods=["POST"])
@api_session_login_required
def replay_run(run_id):
    """Report unavailable until replay can create a linked execution."""
    if not user_has_permission("TRACE_REPLAY"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    return jsonify(
        trace_unavailable_payload(
            str(run.run_id),
            code="TRACE_REPLAY_UNAVAILABLE",
            message=TRACE_REPLAY_UNAVAILABLE_MESSAGE,
            retryable=False,
        )
    ), 501


# ============== Artifacts Endpoint ==============


@trace_bp.route("/runs/<run_id>/artifacts/<artifact_id>", methods=["GET"])
@api_session_login_required
def get_artifact(run_id, artifact_id):
    """Get a specific artifact."""
    if not user_has_permission("TRACE_VIEW_ARTIFACTS"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    artifact = TraceArtifact.query.filter_by(
        artifact_id=artifact_id, run_id=run.run_id
    ).first_or_404()

    return jsonify(artifact.to_dict())


# ============== Phase 4: Sessions ==============


@trace_bp.route("/sessions", methods=["GET"])
@api_session_login_required
def list_sessions():
    """List chat sessions for the current user."""

    page = request.args.get("page", 1, type=int)
    per_page = request.args.get("per_page", 20, type=int)

    sessions = (
        ChatSession.query.filter_by(user_id=current_user.id)
        .order_by(ChatSession.updated_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )

    return jsonify(
        {
            "sessions": [s.to_dict() for s in sessions.items],
            "total": sessions.total,
            "page": page,
            "pages": sessions.pages,
        }
    )


@trace_bp.route("/sessions", methods=["POST"])
@api_session_login_required
def create_session():
    """Create a new chat session."""

    data = request.get_json() or {}

    session = ChatSession(
        user_id=current_user.id,
        title=data.get("title", "New Chat"),
        mode=data.get("mode", "chat"),
        constraints=data.get("constraints"),
    )

    db.session.add(session)
    db.session.commit()

    return jsonify(session.to_dict()), 201


@trace_bp.route("/sessions/<session_id>", methods=["GET"])
@api_session_login_required
def get_session(session_id):
    """Get a specific session."""

    session = ChatSession.query.filter_by(session_id=session_id).first_or_404()

    if session.user_id != current_user.id:
        return jsonify({"error": "Access denied"}), 403

    return jsonify(session.to_dict())


@trace_bp.route("/sessions/<session_id>", methods=["PATCH"])
@api_session_login_required
def update_session(session_id):
    """Update a session (title, mode, constraints)."""

    session = ChatSession.query.filter_by(session_id=session_id).first_or_404()

    if session.user_id != current_user.id:
        return jsonify({"error": "Access denied"}), 403

    data = request.get_json() or {}

    if "title" in data:
        session.title = data["title"]
    if "mode" in data:
        session.mode = data["mode"]
    if "constraints" in data:
        session.constraints = data["constraints"]

    db.session.commit()

    return jsonify(session.to_dict())


# ============== Phase 4: Spans (local TraceSpan records, non-OTLP, zero outbound egress) ==============


def _serialize_trace_span(span: TraceSpan) -> dict[str, Any]:
    tags = span.tags if isinstance(span.tags, dict) else {}
    if hasattr(span, "to_dict"):
        payload = span.to_dict()
    else:
        payload = {
            "span_id": str(span.span_id),
            "run_id": str(span.run_id),
            "parent_id": str(span.parent_id) if span.parent_id else None,
            "name": span.name,
            "service": span.service,
            "start_time": span.start_time.isoformat() if span.start_time else None,
            "end_time": span.end_time.isoformat() if span.end_time else None,
            "tags": tags,
        }
    if tags.get("trace_id"):
        payload.setdefault("trace_id", tags["trace_id"])
    if tags.get("w3c_span_id"):
        payload.setdefault("w3c_span_id", tags["w3c_span_id"])
    if tags.get("parent_span_id"):
        payload.setdefault("parent_span_id", tags["parent_span_id"])
    if tags.get("traceparent"):
        payload.setdefault("traceparent", tags["traceparent"])
    return payload


def _timestamp_unix_nano(value: datetime | None) -> str:
    if value is None:
        return "0"
    aware = value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    return str(int(aware.timestamp() * 1_000_000_000))


def _otlp_attribute(key: str, value: Any) -> dict[str, Any]:
    redacted = redact_value(value) if not isinstance(value, str) else redact_text(value)
    if isinstance(redacted, bool):
        return {"key": key, "value": {"boolValue": redacted}}
    if isinstance(redacted, int):
        return {"key": key, "value": {"intValue": str(redacted)}}
    if isinstance(redacted, float):
        return {"key": key, "value": {"doubleValue": redacted}}
    if redacted is None:
        return {"key": key, "value": {"stringValue": ""}}
    if isinstance(redacted, (dict, list)):
        return {
            "key": key,
            "value": {"stringValue": json.dumps(redacted, sort_keys=True, default=str)},
        }
    return {"key": key, "value": {"stringValue": str(redacted)}}


def build_otlp_json_payload(
    run: TraceRun, spans: Sequence[TraceSpan]
) -> dict[str, Any]:
    """Build a strictly local, redacted OTLP/JSON document for offline owner export.

    This helper performs zero network I/O and never contacts an OTLP collector.
    """
    snapshot = run.data_snapshot if isinstance(run.data_snapshot, dict) else {}
    raw_trace_id = snapshot.get("w3c_trace_id")
    trace_id = (
        str(raw_trace_id)
        if isinstance(raw_trace_id, str) and is_valid_trace_id(raw_trace_id)
        else trace_id_from_run_id(str(run.run_id))
    )
    otlp_spans: list[dict[str, Any]] = []
    for span in spans:
        tags = span.tags if isinstance(span.tags, dict) else {}
        raw_span_id = tags.get("w3c_span_id")
        w3c_span_id = (
            str(raw_span_id)
            if isinstance(raw_span_id, str) and is_valid_span_id(raw_span_id)
            else span_id_from_seed(f"{trace_id}:{span.span_id}")
        )
        raw_parent_id = tags.get("parent_span_id")
        parent_span_id = (
            str(raw_parent_id)
            if isinstance(raw_parent_id, str) and is_valid_span_id(raw_parent_id)
            else (
                span_id_from_seed(f"{trace_id}:{span.parent_id}")
                if span.parent_id is not None
                else ""
            )
        )
        status_label = str(tags.get("status") or "").lower()
        otlp_status = {"code": 2 if status_label in {"failed", "error"} else 1}
        attrs = [
            _otlp_attribute("dle.run_id", str(run.run_id)),
            _otlp_attribute("dle.correlation_id", run.correlation_id or ""),
            _otlp_attribute("dle.local_only", True),
            _otlp_attribute("dle.otlp_export_mode", "offline_file"),
        ]
        for key, value in sorted(tags.items()):
            if key in {"trace_id", "w3c_span_id", "parent_span_id", "traceparent"}:
                continue
            attrs.append(_otlp_attribute(f"dle.{key}", value))
        span_doc: dict[str, Any] = {
            "traceId": trace_id,
            "spanId": w3c_span_id,
            "name": str(span.name),
            "kind": 1,
            "startTimeUnixNano": _timestamp_unix_nano(span.start_time),
            "endTimeUnixNano": _timestamp_unix_nano(span.end_time or span.start_time),
            "attributes": attrs,
            "status": otlp_status,
        }
        if parent_span_id:
            span_doc["parentSpanId"] = parent_span_id
        otlp_spans.append(span_doc)

    return {
        "schema_version": "dle.otlp-json-offline.v1",
        "export_mode": "offline_file",
        "outbound_egress": False,
        "exported_at": datetime.now(UTC).isoformat(),
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        _otlp_attribute("service.name", "datalogicengine.local"),
                        _otlp_attribute("dle.run_id", str(run.run_id)),
                        _otlp_attribute("dle.trace_id", trace_id),
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "datalogicengine.governed_execution"},
                        "spans": otlp_spans,
                    }
                ],
            }
        ],
    }


def export_otlp_json_file(
    run: TraceRun,
    spans: Sequence[TraceSpan],
    destination: str | Path,
) -> Path:
    """Write an owner-initiated offline OTLP/JSON export to a local file path.

    Explicitly rejects URL schemes so this path can never be repurposed for
    network egress.
    """
    raw_dest = str(destination or "").strip()
    if not raw_dest or "://" in raw_dest:
        raise ValueError("offline_otlp_destination_must_be_local_path")
    target = Path(raw_dest).expanduser().resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = build_otlp_json_payload(run, spans)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp_path, target)
    return target


@trace_bp.route("/runs/<run_id>/spans", methods=["GET"])
@api_session_login_required
def get_run_spans(run_id):
    """Get local TraceSpan records (non-OTLP, zero outbound egress) for a run."""

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    spans = (
        TraceSpan.query.filter_by(run_id=run.run_id)
        .order_by(TraceSpan.start_time)
        .all()
    )

    snapshot = run.data_snapshot if isinstance(run.data_snapshot, dict) else {}
    raw_trace_id = snapshot.get("w3c_trace_id")
    trace_id = (
        str(raw_trace_id)
        if isinstance(raw_trace_id, str) and is_valid_trace_id(raw_trace_id)
        else trace_id_from_run_id(str(run.run_id))
    )
    response = jsonify(
        {
            "trace_id": trace_id,
            "spans": [_serialize_trace_span(s) for s in spans],
        }
    )
    parsed_tp = parse_traceparent(request.headers.get("traceparent"))
    if parsed_tp is not None:
        response.headers["traceparent"] = format_traceparent(
            parsed_tp[0], parsed_tp[1], parsed_tp[2]
        )
    elif spans:
        last_tags = spans[-1].tags if isinstance(spans[-1].tags, dict) else {}
        if last_tags.get("traceparent"):
            response.headers["traceparent"] = str(last_tags["traceparent"])
        elif is_valid_span_id(last_tags.get("w3c_span_id")):
            response.headers["traceparent"] = format_traceparent(
                trace_id, str(last_tags["w3c_span_id"]), current_trace_flags()
            )
    return response


@trace_bp.route("/runs/<run_id>/export/otlp-json", methods=["POST"])
@api_session_login_required
def export_run_otlp_json(run_id):
    """Return an owner-initiated offline OTLP/JSON download (zero outbound egress)."""
    if not user_has_permission("TRACE_EXPORT_BUNDLE"):
        return jsonify({"error": "Permission denied"}), 403

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    spans = (
        TraceSpan.query.filter_by(run_id=run.run_id)
        .order_by(TraceSpan.start_time)
        .all()
    )
    document = build_otlp_json_payload(run, spans)
    serialized = json.dumps(document, indent=2, sort_keys=True)
    return Response(
        serialized,
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename=run_{run.run_id}_otlp.json",
            "X-DLE-Egress": "none",
        },
    )


# ============== Phase 4: Logs ==============


@trace_bp.route("/runs/<run_id>/logs", methods=["GET"])
@api_session_login_required
def get_run_logs(run_id):
    """Get logs for a run."""

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    stage_id = request.args.get("stage_id")
    level = request.args.get("level")

    stage_ids = [
        stage.stage_id for stage in TraceStage.query.filter_by(run_id=run.run_id).all()
    ]
    query = StageLog.query.filter(StageLog.stage_id.in_(stage_ids))

    if stage_id:
        query = query.filter_by(stage_id=stage_id)
    if level:
        query = query.filter_by(level=level)

    logs = query.order_by(StageLog.timestamp).all()

    return jsonify({"logs": [log_entry.to_dict() for log_entry in logs]})


# ============== Phase 4: Exports ==============


@trace_bp.route("/exports", methods=["GET"])
@api_session_login_required
def list_exports():
    """List exports for the current user."""

    exports = (
        TraceExport.query.filter_by(user_id=current_user.id)
        .order_by(TraceExport.exported_at.desc())
        .limit(50)
        .all()
    )

    return jsonify({"exports": [e.to_dict() for e in exports]})


@trace_bp.route("/exports/<export_id>", methods=["GET"])
@api_session_login_required
def get_export(export_id):
    """Get a specific export."""

    export = _get_export_or_404(export_id)

    if export.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    return jsonify(export.to_dict())


@trace_bp.route("/exports/<export_id>/download", methods=["GET"])
@api_session_login_required
def download_export(export_id):
    """Download an export bundle."""

    export = _get_export_or_404(export_id)

    if export.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    if export.status != "ready":
        return jsonify({"error": "Export not ready"}), 400

    if not export.payload:
        return jsonify(
            {
                "bundle_ref": export.bundle_ref,
                "manifest_hash": export.manifest_hash,
                "file_size_bytes": export.file_size_bytes,
            }
        )

    return Response(
        json.dumps(export.payload, indent=2, default=str),
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename=trace_export_{export_id}.json"
        },
    )


# ============== Claim-Evidence Links ==============


@trace_bp.route("/runs/<run_id>/claims/<claim_id>/evidence", methods=["GET"])
@api_session_login_required
def get_claim_evidence(run_id, claim_id):
    """Get evidence linked to a specific claim."""

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    links = ClaimEvidenceLink.query.filter_by(claim_id=claim_id).all()

    # Get full evidence items
    evidence_list = []
    for link in links:
        evidence = TraceEvidence.query.filter_by(evidence_id=link.evidence_id).first()
        if evidence:
            item = evidence.to_dict()
            item["link"] = link.to_dict()
            evidence_list.append(item)

    return jsonify({"claim_id": claim_id, "evidence": evidence_list})


# ============== Compliance Mapping ==============


@trace_bp.route("/runs/<run_id>/compliance", methods=["GET"])
@api_session_login_required
def get_run_compliance(run_id):
    """Get compliance framework mappings for a run."""

    run = _get_run_or_404(run_id)

    if run.user_id != current_user.id and not _user_is_owner():
        return jsonify({"error": "Access denied"}), 403

    framework = request.args.get("framework")

    query = ComplianceMapping.query.filter_by(run_id=run.run_id)
    if framework:
        query = query.filter_by(framework=framework)

    mappings = query.all()

    # Group by framework
    by_framework = {}
    for m in mappings:
        if m.framework not in by_framework:
            by_framework[m.framework] = []
        by_framework[m.framework].append(m.to_dict())

    return jsonify(
        {"run_id": run_id, "compliance_mappings": by_framework, "total": len(mappings)}
    )


@trace_bp.route("/runs/<run_id>/compliance", methods=["POST"])
@api_session_login_required
def add_compliance_mapping(run_id):
    """Add a compliance mapping for a run (admin only)."""

    # Only admins can add compliance mappings
    if not _user_is_owner():
        return jsonify({"error": "Admin access required"}), 403

    run = _get_run_or_404(run_id)

    data = request.get_json() or {}
    if not data.get("framework") or not data.get("control_id"):
        return jsonify({"error": "framework and control_id required"}), 400

    mapping = ComplianceMapping(
        run_id=run.run_id,
        framework=data["framework"],
        control_id=data["control_id"],
        relevance_reason=data.get("relevance_reason"),
        evidence_ids=data.get("evidence_ids"),
    )

    db.session.add(mapping)
    db.session.commit()

    return jsonify(mapping.to_dict()), 201
