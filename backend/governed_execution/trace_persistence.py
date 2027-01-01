"""Transactional persistence for the canonical governed execution trace."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

from backend.dataset_exporter.privacy_redactor import (
    _SECRET_KEY_PATTERNS as _EXPORT_SECRET_PATTERNS,
)
from backend.observability.redaction import (
    PII_PATTERNS,
    SECRET_PATTERNS,
    is_sensitive_key,
)
from extensions import db
from models import (
    ClaimEvidenceLink,
    TraceAxisVector,
    TraceCitation,
    TraceClaim,
    TraceEvidence,
    TraceKAInvocation,
    TracePersona,
    TracePolicyDecision,
    TraceQualityDecision,
    TraceRun,
    TraceSpan,
    TraceStage,
    TraceValidator,
)

logger = logging.getLogger(__name__)

_LAYER_STAGE_NAME = re.compile(r"^layer_(\d+)_")


def _redact_trace_text(value: str) -> str:
    """Scrub PII and secrets from persisted trace text without wiping multiline content."""
    if not isinstance(value, str) or not value:
        return value
    scrubbed = value
    for pii_type, pattern in PII_PATTERNS.items():
        scrubbed = pattern.sub(f"[REDACTED_{pii_type.upper()}]", scrubbed)
    for pattern, replacement in SECRET_PATTERNS:
        scrubbed = pattern.sub(replacement, scrubbed)
    for pattern in _EXPORT_SECRET_PATTERNS:
        scrubbed = pattern.sub("[REDACTED_SECRET]", scrubbed)
    return scrubbed


def _redact_trace_value(value: Any, *, _depth: int = 0) -> Any:
    """Recursively scrub string secrets/PII inside trace JSON payloads."""
    if _depth > 24:
        return "[REDACTED_SECRET]"
    if isinstance(value, str):
        return _redact_trace_text(value)
    if isinstance(value, dict):
        return {
            str(key): (
                "[REDACTED_SECRET]"
                if is_sensitive_key(key) and isinstance(item, str)
                else _redact_trace_value(item, _depth=_depth + 1)
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact_trace_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        return [_redact_trace_value(item, _depth=_depth + 1) for item in value]
    return value


def _design_layer_index(name: str, item: dict[str, Any]) -> int | None:
    """Return the stage's L1-L10 design layer, or None for non-layer stages.

    The public trace picks each stage's narrative by this value, so it must be
    the design layer, never the stage's position in the run.
    """
    inputs = item.get("input")
    layer_id = inputs.get("layer_id") if isinstance(inputs, dict) else None
    if isinstance(layer_id, str) and layer_id[1:].isdigit() and layer_id[0] == "L":
        return int(layer_id[1:])
    match = _LAYER_STAGE_NAME.match(name)
    return int(match.group(1)) if match else None


def _stable(run_id: uuid.UUID, kind: str, key: Any) -> uuid.UUID:
    return uuid.uuid5(uuid.NAMESPACE_URL, f"datalogicengine:{run_id}:{kind}:{key}")


def _objects(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _float_or_none(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _prune(
    model: Any, run_id: uuid.UUID, primary_key: str, active: set[uuid.UUID] | set[str]
) -> None:
    for record in model.query.filter_by(run_id=run_id).all():
        if getattr(record, primary_key) not in active:
            db.session.delete(record)


def _ka_output(results: dict[str, Any], ka_id: str) -> dict[str, Any]:
    payload = _mapping(results.get(ka_id))
    return _mapping(payload.get("output") or payload)


def extract_release_governance(sdk_result: dict[str, Any]) -> dict[str, Any]:
    """Collect quarantine/containment markers already present on the result."""

    metadata = _mapping(sdk_result.get("metadata"))
    lifecycle = _mapping(metadata.get("knowledge_lifecycle"))
    release = _mapping(lifecycle.get("release"))
    results = _mapping(release.get("results"))
    ka_1109 = _ka_output(results, "KA-1109")
    ka_1094 = _ka_output(results, "KA-1094")
    containment_values = [
        str(item.get("containment_class"))
        for item in _objects(ka_1109.get("decisions"))
        if item.get("containment_class")
    ]
    containment_class = None
    if "never_persist" in containment_values:
        containment_class = "never_persist"
    elif "restricted" in containment_values:
        containment_class = "restricted"
    elif containment_values:
        containment_class = containment_values[0]
    if sdk_result.get("containment_class"):
        containment_class = str(sdk_result.get("containment_class"))
    elif metadata.get("containment_class"):
        containment_class = str(metadata.get("containment_class"))

    quarantine = any(
        item.get("decision") == "quarantine"
        for item in _objects(ka_1094.get("decisions"))
    )
    memory = _mapping(metadata.get("memory"))
    if str(memory.get("state") or "").lower() in {"quarantined", "never_persist"}:
        quarantine = True
    if sdk_result.get("quarantine") or sdk_result.get("quarantined"):
        quarantine = True
    if metadata.get("quarantine") or metadata.get("quarantined"):
        quarantine = True

    regulatory_pass = sdk_result.get("regulatory_pass")
    if regulatory_pass is None:
        regulatory_pass = metadata.get("regulatory_pass")
    security_pass = sdk_result.get("security_pass")
    if security_pass is None:
        security_pass = metadata.get("security_pass")
    if security_pass is None and (quarantine or containment_class == "never_persist"):
        security_pass = False

    return {
        "containment_class": containment_class,
        "quarantine": bool(quarantine),
        "regulatory_pass": regulatory_pass,
        "security_pass": security_pass,
    }


def persist_governed_trace(
    gateway: Any,
    sdk_result: dict[str, Any],
    *,
    query: str,
    run_id: str,
    user_id: str,
    session_id: str | None,
    model: str,
) -> bool:
    """Upsert one complete trace and remove rows not present in the executed result."""

    try:
        trace_run_id = gateway._parse_uuid_or_none(run_id)
        if trace_run_id is None:
            logger.warning("Cannot persist non-UUID governed trace ID: %s", run_id)
            return False

        from backend.observability.context import (
            current_correlation_id,
            current_parent_span_id,
            current_span_id,
            current_trace_flags,
            current_trace_id,
            format_traceparent,
            is_valid_span_id,
            is_valid_trace_id,
            span_id_from_seed,
            trace_id_from_run_id,
        )

        observed_correlation_id = current_correlation_id()
        correlation_id = (
            observed_correlation_id
            if observed_correlation_id not in {"", "startup", "unknown"}
            else None
        )
        observed_trace_id = current_trace_id()
        w3c_trace_id = (
            observed_trace_id
            if is_valid_trace_id(observed_trace_id)
            else trace_id_from_run_id(str(trace_run_id))
        )
        observed_span_id = current_span_id()
        observed_parent_span_id = current_parent_span_id()
        incoming_parent_span_id = (
            observed_span_id
            if is_valid_span_id(observed_span_id)
            else (
                observed_parent_span_id
                if is_valid_span_id(observed_parent_span_id)
                else None
            )
        )
        w3c_trace_flags = current_trace_flags()

        metadata = _mapping(sdk_result.get("metadata"))
        dmrf = _mapping(metadata.get("dmrf"))
        axis_vector = _mapping(dmrf.get("axis_vector"))
        gate_result = _mapping(dmrf.get("gate_result"))
        trace = _objects(sdk_result.get("trace"))
        evidence = _objects(sdk_result.get("evidence"))
        claims = _objects(sdk_result.get("claims"))
        citations = _objects(sdk_result.get("citations"))
        validators = _objects(sdk_result.get("validators"))
        usage = _mapping(sdk_result.get("usage"))

        confidence = sdk_result.get("confidence")
        if confidence is None:
            confidence = sdk_result.get("confidence_score")
        total_tokens = usage.get("total_tokens")
        if total_tokens is None:
            total_tokens = _int(usage.get("prompt_tokens")) + _int(
                usage.get("completion_tokens")
            )

        run = db.session.get(TraceRun, trace_run_id)
        if run is None:
            run = TraceRun(run_id=trace_run_id)
            db.session.add(run)
        governed_status = str(
            sdk_result.get("status")
            or ("completed" if sdk_result.get("ok", True) else "internal_failure")
        )
        run.session_id = gateway._parse_uuid_or_none(session_id) or run.session_id
        run.user_id = gateway._parse_int_or_none(user_id) or run.user_id
        run.status = governed_status
        run.completed_at = datetime.now(UTC)
        run.model_name = str(sdk_result.get("model_used") or model or "unknown")
        run.model_version = str(
            sdk_result.get("model_version")
            or metadata.get("model_version")
            or "unknown"
        )
        raw_answer = str(sdk_result.get("answer") or "")
        redacted_query = _redact_trace_text(query)
        redacted_answer = _redact_trace_text(raw_answer)
        run.input_message = redacted_query
        run.final_answer = redacted_answer
        run.correlation_id = correlation_id or run.correlation_id
        run.confidence = _float_or_none(confidence)
        run.tier = str(sdk_result.get("tier") or dmrf.get("tier") or "") or run.tier
        run.layers_executed = [
            str(item.get("stage_name") or item.get("ka_id") or f"stage_{index}")
            for index, item in enumerate(trace)
        ]
        run.truthgate_decision = (
            sdk_result.get("truthgate_decision")
            or gate_result.get("decision")
            or gate_result.get("status")
            or run.truthgate_decision
        )
        run.token_cost = _int(total_tokens)
        run.refinement_cycles = _int(metadata.get("refinement_cycles"))
        if axis_vector.get("frost_layer_depth") is not None:
            run.frost_depth = _int(axis_vector.get("frost_layer_depth"))
        if axis_vector.get("truth_engine_mode"):
            run.truth_engine_mode = str(axis_vector.get("truth_engine_mode"))
        if sdk_result.get("latency_ms") is not None:
            run.latency_ms = _int(sdk_result.get("latency_ms"))
        governance = extract_release_governance(sdk_result)
        if governance.get("regulatory_pass") is not None:
            run.regulatory_pass = bool(governance["regulatory_pass"])
        if governance.get("security_pass") is not None:
            run.security_pass = bool(governance["security_pass"])
        snapshot = dict(run.data_snapshot or {})
        snapshot.update(
            {
                "contract_version": sdk_result.get("contract_version", "governed.v1"),
                "governed_status": governed_status,
                "provider_used": sdk_result.get("provider_used")
                or metadata.get("provider_used"),
                "warnings": sdk_result.get("warnings", []),
                "failure": sdk_result.get("failure"),
                "provider_call_count": metadata.get("provider_call_count", 0),
                "source_ids": metadata.get("source_ids", []),
                "confidence_measurement": sdk_result.get("confidence_measurement"),
                "confidence_display": metadata.get("confidence_display"),
                "convergence": sdk_result.get("convergence"),
                "completion": sdk_result.get("completion"),
                "governed_mode": sdk_result.get("mode"),
                "provider_call_budget": metadata.get("provider_call_budget"),
                "refinement_disposition": metadata.get("refinement_disposition"),
                "convergence_decisions": metadata.get("convergence_decisions", []),
                "containment_class": governance["containment_class"],
                "quarantine": governance["quarantine"],
                "quarantined": governance["quarantine"],
                "input_sha256": (
                    hashlib.sha256(query.encode("utf-8")).hexdigest() if query else None
                ),
                "answer_sha256": (
                    hashlib.sha256(raw_answer.encode("utf-8")).hexdigest()
                    if raw_answer
                    else None
                ),
                "dmrf": {
                    "run_id": dmrf.get("run_id"),
                    "query_digest": dmrf.get("query_digest"),
                    "tier": dmrf.get("tier"),
                },
                "w3c_trace_id": w3c_trace_id,
                "w3c_parent_span_id": incoming_parent_span_id,
                "traceparent": (
                    format_traceparent(
                        w3c_trace_id, incoming_parent_span_id, w3c_trace_flags
                    )
                    if incoming_parent_span_id is not None
                    else None
                ),
            }
        )
        run.data_snapshot = snapshot
        db.session.flush()

        if axis_vector:
            trace_axis = TraceAxisVector.query.filter_by(run_id=run.run_id).first()
            if trace_axis is None:
                trace_axis = TraceAxisVector(
                    vector_id=_stable(run.run_id, "axis", "vector"),
                    run_id=run.run_id,
                    axes={},
                )
                db.session.add(trace_axis)
            trace_axis.axes = axis_vector.get("axes") or axis_vector
            trace_axis.coordinate_hash = hashlib.sha256(
                json.dumps(trace_axis.axes, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            db.session.flush()
            run.coordinate17_id = trace_axis.vector_id

        active_stages: set[uuid.UUID] = set()
        active_spans: set[uuid.UUID] = set()
        stage_by_name: dict[str, uuid.UUID] = {}
        previous_layer_span_id: uuid.UUID | None = None
        previous_layer_index: int | None = None
        previous_w3c_span_id: str | None = incoming_parent_span_id
        for index, item in enumerate(trace):
            name = str(item.get("stage_name") or item.get("ka_id") or f"stage_{index}")
            stage_id = gateway._parse_uuid_or_none(item.get("stage_id")) or _stable(
                run.run_id, "stage", f"{index}:{name}"
            )
            active_stages.add(stage_id)
            stage_by_name[name] = stage_id
            stage_record = db.session.get(TraceStage, stage_id)
            if stage_record is None:
                stage_record = TraceStage(
                    stage_id=stage_id, run_id=run.run_id, name=name
                )
                db.session.add(stage_record)
            started = gateway._parse_trace_datetime(item.get("start_time"))
            completed = gateway._parse_trace_datetime(item.get("end_time"))
            duration = item.get("duration_ms")
            if duration is None and started and completed:
                duration = max(0, int((completed - started).total_seconds() * 1000))
            layer_index = _design_layer_index(name, item)
            stage_record.run_id = run.run_id
            stage_record.name = name
            stage_record.stage_type = str(item.get("stage_type") or "stage")
            stage_record.layer_index = layer_index
            stage_record.step_index = index + 1
            stage_record.status = gateway._normalize_trace_status(item.get("status"))
            stage_record.start_time = started
            stage_record.end_time = completed
            stage_record.duration_ms = _int(duration) if duration is not None else None
            stage_record.inputs = _redact_trace_value(_mapping(item.get("input")))
            stage_record.outputs = _redact_trace_value(_mapping(item.get("output")))
            stage_record.decisions = (
                [{"error_code": item.get("error_code")}]
                if item.get("error_code")
                else []
            )
            stage_record.metrics = _mapping(item.get("metrics"))

            # Emit local TraceSpan rows (non-OTLP, zero outbound egress) for L1-L10 transitions.
            if layer_index is not None and 1 <= layer_index <= 10:
                span_id = _stable(run.run_id, "span", str(stage_id))
                active_spans.add(span_id)
                span_record = db.session.get(TraceSpan, span_id)
                if span_record is None:
                    span_record = TraceSpan(
                        span_id=span_id,
                        run_id=run.run_id,
                        name=f"L{layer_index}:{name}"[:200],
                        start_time=started or run.completed_at or datetime.now(UTC),
                    )
                    db.session.add(span_record)
                span_record.run_id = run.run_id
                span_record.parent_id = previous_layer_span_id
                span_record.name = f"L{layer_index}:{name}"[:200]
                span_record.service = "datalogicengine.local"
                span_record.start_time = (
                    started or run.completed_at or datetime.now(UTC)
                )
                span_record.end_time = completed
                w3c_span_id = span_id_from_seed(f"{w3c_trace_id}:{span_id}")
                span_record.tags = {
                    "layer": f"L{layer_index}",
                    "layer_index": layer_index,
                    "step_index": index + 1,
                    "stage_id": str(stage_id),
                    "stage_name": name[:100],
                    "status": stage_record.status,
                    "duration_ms": stage_record.duration_ms,
                    "previous_layer": (
                        f"L{previous_layer_index}"
                        if previous_layer_index is not None
                        else None
                    ),
                    "trace_id": w3c_trace_id,
                    "w3c_span_id": w3c_span_id,
                    "parent_span_id": previous_w3c_span_id,
                    "traceparent": format_traceparent(
                        w3c_trace_id, w3c_span_id, w3c_trace_flags
                    ),
                    "span_kind": "local_trace_span",
                    "otlp_exported": False,
                }
                previous_layer_span_id = span_id
                previous_layer_index = layer_index
                previous_w3c_span_id = w3c_span_id

        retrieval_stage = stage_by_name.get(
            "layer_2_retrieve_context",
            stage_by_name.get("retrieval"),
        )
        validation_stage = stage_by_name.get(
            "layer_6_evidence_validation",
            stage_by_name.get("output_validation"),
        )
        claim_refs: dict[str, list[str]] = {}
        for claim in claims:
            for evidence_id in claim.get("evidence_ids") or []:
                claim_refs.setdefault(str(evidence_id), []).append(
                    str(claim.get("claim_id") or "")
                )

        active_evidence: set[uuid.UUID] = set()
        evidence_id_map: dict[str, uuid.UUID] = {}
        evidence_hashes: list[str] = []
        for index, item in enumerate(evidence):
            source_id = str(item.get("source_id") or f"source_{index}")
            external_evidence_id = str(item.get("evidence_id") or "")
            evidence_id = gateway._parse_uuid_or_none(external_evidence_id) or _stable(
                run.run_id,
                "evidence",
                f"{source_id}:{item.get('content_hash') or index}",
            )
            active_evidence.add(evidence_id)
            evidence_id_map[external_evidence_id or source_id] = evidence_id
            evidence_record = db.session.get(TraceEvidence, evidence_id)
            if evidence_record is None:
                evidence_record = TraceEvidence(
                    evidence_id=evidence_id, run_id=run.run_id
                )
                db.session.add(evidence_record)
            item_metadata = _mapping(item.get("metadata"))
            source = _mapping(item.get("source"))
            evidence_record.run_id = run.run_id
            evidence_record.source_type = str(item.get("source_type") or "unknown")
            evidence_record.source_id = source_id
            evidence_record.source_title = item.get("title")
            evidence_record.authority = str(item_metadata.get("authority", "medium"))
            evidence_record.origin = source.get("origin")
            evidence_record.author_publisher = source.get("author_publisher")
            evidence_record.captured_at = gateway._parse_trace_datetime(
                source.get("captured_at")
            )
            evidence_record.effective_at = gateway._parse_trace_datetime(
                source.get("effective_at")
            )
            evidence_record.retrieved_at = gateway._parse_trace_datetime(
                item.get("retrieved_at")
            )
            evidence_record.permissions = _mapping(source.get("permissions"))
            evidence_record.transformation_chain = _objects(
                source.get("transformation_chain")
            )
            evidence_record.embedding_revision = source.get("embedding_revision")
            evidence_record.locator = _mapping(item.get("locator"))
            evidence_record.snippet = _redact_trace_text(str(item.get("text") or ""))
            evidence_record.content_hash = str(item.get("content_hash") or "")
            evidence_record.retrieval_method = str(
                item_metadata.get("retrieval_method")
                or item.get("source_type")
                or "unknown"
            )
            evidence_record.relevance_score = _float_or_none(item.get("score"))
            evidence_record.quality_score = _float_or_none(item.get("quality_score"))
            evidence_record.freshness_score = _float_or_none(
                item.get("freshness_score")
            )
            evidence_record.provenance_completeness = _float_or_none(
                item.get("provenance_completeness")
            )
            evidence_record.used_by_claims = claim_refs.get(
                external_evidence_id or source_id, []
            )
            evidence_record.used_by_personas = []
            evidence_record.used_by_stages = (
                [str(retrieval_stage)] if retrieval_stage else []
            )
            evidence_hashes.append(evidence_record.content_hash or "")
        run.evidence_pack_hash = (
            hashlib.sha256(
                "|".join(sorted(evidence_hashes)).encode("utf-8")
            ).hexdigest()
            if evidence_hashes
            else None
        )

        active_claims: set[uuid.UUID] = set()
        claim_id_map: dict[str, uuid.UUID] = {}
        answer = redacted_answer
        for index, item in enumerate(claims):
            external_id = str(item.get("claim_id") or f"claim_{index}")
            claim_id = gateway._parse_uuid_or_none(external_id) or _stable(
                run.run_id, "claim", external_id
            )
            active_claims.add(claim_id)
            claim_id_map[external_id] = claim_id
            claim_record = db.session.get(TraceClaim, claim_id)
            if claim_record is None:
                claim_record = TraceClaim(claim_id=claim_id, run_id=run.run_id, text="")
                db.session.add(claim_record)
            text = _redact_trace_text(str(item.get("text") or ""))
            explicit_start = item.get("answer_span_start")
            explicit_end = item.get("answer_span_end")
            start = answer.find(text) if text else -1
            claim_record.run_id = run.run_id
            claim_record.text = text
            claim_record.answer_span_start = (
                _int(explicit_start)
                if explicit_start is not None
                else (start if start >= 0 else None)
            )
            claim_record.answer_span_end = (
                _int(explicit_end)
                if explicit_end is not None
                else (start + len(text) if start >= 0 else None)
            )
            claim_record.status = str(item.get("status") or "unsupported")
            claim_record.confidence = _float_or_none(item.get("confidence"))
            claim_record.claim_type = str(item.get("claim_type") or "factual")
            claim_record.evidence_ids = [
                str(evidence_id_map[str(value)])
                for value in item.get("evidence_ids") or []
                if str(value) in evidence_id_map
            ]
            claim_record.stage_ids = [str(validation_stage)] if validation_stage else []
            claim_record.citation_ids = [
                str(value) for value in item.get("citation_ids") or []
            ]
        existing_claim_ids = {
            item.claim_id
            for item in TraceClaim.query.filter_by(run_id=run.run_id).all()
        }
        for claim_record in TraceCitation.query.filter_by(run_id=run.run_id).all():
            db.session.delete(claim_record)
        for claim_record in TraceValidator.query.filter_by(run_id=run.run_id).all():
            db.session.delete(claim_record)
        for link in ClaimEvidenceLink.query.filter(
            ClaimEvidenceLink.claim_id.in_(existing_claim_ids or {uuid.UUID(int=0)})
        ).all():
            db.session.delete(link)
        db.session.flush()
        _prune(TraceClaim, run.run_id, "claim_id", active_claims)
        for item in claims:
            claim_id = claim_id_map.get(str(item.get("claim_id") or ""))
            if claim_id is None:
                continue
            for link in _objects(item.get("evidence_links")):
                evidence_id = evidence_id_map.get(str(link.get("evidence_id") or ""))
                if evidence_id is None:
                    continue
                db.session.add(
                    ClaimEvidenceLink(
                        claim_id=claim_id,
                        evidence_id=evidence_id,
                        confidence=_float_or_none(link.get("score")),
                        relationship=str(link.get("relationship") or "insufficient"),
                        rationale=link.get("rationale"),
                        validator_id=link.get("validator_id"),
                    )
                )

        active_citations: set[str] = set()
        for index, item in enumerate(citations):
            external_id = str(item.get("citation_id") or f"citation_{index}")
            evidence_id = evidence_id_map.get(str(item.get("evidence_id") or ""))
            if evidence_id is None:
                continue
            citation_id = f"{run.run_id}:{external_id}"
            active_citations.add(citation_id)
            citation_record = db.session.get(TraceCitation, citation_id)
            if citation_record is None:
                citation_record = TraceCitation(
                    citation_id=citation_id, run_id=run.run_id
                )
                db.session.add(citation_record)
            citation_record.run_id = run.run_id
            citation_record.claim_id = claim_id_map.get(str(item.get("claim_id") or ""))
            citation_record.evidence_id = evidence_id
            citation_record.source_id = str(item.get("source_id") or "")
            citation_record.label = str(item.get("label") or "")
            citation_record.answer_span_start = item.get("answer_span_start")
            citation_record.answer_span_end = item.get("answer_span_end")
        _prune(TraceCitation, run.run_id, "citation_id", active_citations)

        active_validators: set[str] = set()
        for index, item in enumerate(validators):
            external_id = str(item.get("validator_id") or f"validator_{index}")
            validator_id = f"{run.run_id}:{external_id}"
            active_validators.add(validator_id)
            validator_record = db.session.get(TraceValidator, validator_id)
            if validator_record is None:
                validator_record = TraceValidator(
                    validator_id=validator_id, run_id=run.run_id
                )
                db.session.add(validator_record)
            validator_record.run_id = run.run_id
            validator_record.claim_id = claim_id_map.get(
                str(item.get("claim_id") or "")
            )
            validator_record.validator_type = str(
                item.get("validator_type") or "unknown"
            )
            validator_record.version = str(item.get("version") or "unknown")
            validator_record.status = str(item.get("status") or "not_measured")
            validator_record.inputs = _mapping(item.get("inputs"))
            validator_record.outputs = _mapping(item.get("outputs"))
            validator_record.missing_inputs = [
                str(value) for value in item.get("missing_inputs") or []
            ]
            validator_record.duration_ms = item.get("duration_ms")
        _prune(TraceValidator, run.run_id, "validator_id", active_validators)

        quality_rows: list[tuple[str, dict[str, Any]]] = []
        confidence_measurement = _mapping(sdk_result.get("confidence_measurement"))
        if confidence_measurement:
            quality_rows.append(("confidence", confidence_measurement))
        for item in _objects(metadata.get("convergence_decisions")):
            quality_rows.append(("convergence", item))
        active_quality: set[uuid.UUID] = set()
        for index, (decision_type, item) in enumerate(quality_rows):
            decision_id = _stable(run.run_id, "quality", f"{decision_type}:{index}")
            active_quality.add(decision_id)
            quality_record = db.session.get(TraceQualityDecision, decision_id)
            if quality_record is None:
                quality_record = TraceQualityDecision(
                    decision_id=decision_id, run_id=run.run_id
                )
                db.session.add(quality_record)
            quality_record.run_id = run.run_id
            quality_record.decision_type = decision_type
            quality_record.version = str(
                item.get("formula_version") or item.get("decision_version") or "unknown"
            )
            quality_record.status = str(
                item.get("status") or item.get("action") or "not_measured"
            )
            quality_record.value = _float_or_none(item.get("value"))
            quality_record.components = _mapping(item.get("components")) or item
            quality_record.missing_inputs = item.get("missing_components") or []
            quality_record.rationale = item.get("explanation") or item.get("reason")
            quality_record.iteration = item.get("iteration")
            quality_record.terminal = item.get("terminal")
        _prune(TraceQualityDecision, run.run_id, "decision_id", active_quality)
        _prune(TraceEvidence, run.run_id, "evidence_id", active_evidence)

        dsqp = _mapping(metadata.get("dsqp"))
        profiles = _mapping(dsqp.get("profiles"))
        contributions = {
            str(item.get("persona_type")): item
            for item in _objects(dsqp.get("persona_contributions"))
            if item.get("persona_type")
        }
        if not profiles:
            for stage in trace:
                profiles = gateway._dsqp_profiles_from_output(stage.get("output")) or {}
                if profiles:
                    break
        active_personas: set[uuid.UUID] = set()
        for axis_number, item in profiles.items():
            if not isinstance(item, dict):
                continue
            persona_id = _stable(run.run_id, "dsqp", axis_number)
            active_personas.add(persona_id)
            persona_record = db.session.get(TracePersona, persona_id)
            if persona_record is None:
                persona_record = TracePersona(
                    persona_id=persona_id,
                    run_id=run.run_id,
                    persona_type=str(item.get("persona_type") or f"axis_{axis_number}"),
                )
                db.session.add(persona_record)
            validation = _mapping(item.get("validation"))
            profile_metadata = _mapping(item.get("metadata"))
            persona_type = str(item.get("persona_type") or f"axis_{axis_number}")
            contribution = _mapping(contributions.get(persona_type))
            persona_record.run_id = run.run_id
            persona_record.persona_type = persona_type
            persona_record.persona_name = str(
                contribution.get("persona_name")
                or item.get("name")
                or f"Axis {axis_number} Persona"
            )
            persona_record.status = (
                "completed" if validation.get("valid", True) else "failed"
            )
            persona_record.evidence_ids = list(
                contribution.get("evidence_ids") or []
            ) or [str(value.get("source_id")) for value in evidence]
            persona_record.context_scope = str(
                profile_metadata.get("coordinate_path") or ""
            )
            persona_record.draft_text = _redact_trace_text(
                str(contribution.get("finding") or item.get("description") or "")
            )
            persona_record.confidence = None
            persona_record.objections = (
                contribution.get("objections") or validation.get("errors") or []
            )
            persona_record.consensus_impact = {
                "construction_mode": profile_metadata.get("construction_mode"),
                "axis_number": item.get("axis_number", axis_number),
                "components": list(_mapping(item.get("components")).keys()),
                "measurement_status": contribution.get("measurement_status")
                or "not_measured",
                "profile_coverage": contribution.get("profile_coverage")
                if contribution
                else item.get("coverage_score"),
                "provider_generated": contribution.get("provider_generated") is True,
                "synthesis_influence": _mapping(
                    contribution.get("synthesis_influence")
                ),
                "focus": contribution.get("focus"),
                "constraints": contribution.get("constraints") or [],
            }
        _prune(TracePersona, run.run_id, "persona_id", active_personas)

        truthcore = _mapping(metadata.get("truthcore"))
        ka_steps = _objects(truthcore.get("steps_executed"))
        truthcore_stage = stage_by_name.get(
            "layer_1_normalize_route",
            stage_by_name.get("truthcore_preflight"),
        )
        active_kas: set[uuid.UUID] = set()
        for index, item in enumerate(ka_steps):
            ka_id = str(item.get("ka_id") or f"ka_{index}")
            invocation_id = _stable(run.run_id, "ka", f"{index}:{ka_id}")
            active_kas.add(invocation_id)
            invocation_record = db.session.get(TraceKAInvocation, invocation_id)
            if invocation_record is None:
                invocation_record = TraceKAInvocation(
                    invocation_id=invocation_id,
                    run_id=run.run_id,
                    ka_id=ka_id,
                )
                db.session.add(invocation_record)
            invocation_record.run_id = run.run_id
            invocation_record.stage_id = truthcore_stage
            invocation_record.ka_id = ka_id
            invocation_record.ka_name = str(item.get("step") or ka_id)
            invocation_record.ka_version = str(item.get("version") or "runtime")
            invocation_record.status = gateway._normalize_trace_status(
                item.get("status")
            )
            invocation_record.duration_ms = _int(item.get("duration_ms"))
            invocation_record.inputs = _redact_trace_value(_mapping(item.get("input")))
            invocation_record.outputs = _redact_trace_value(
                _mapping(item.get("output"))
            )
            invocation_record.routing = {
                "workflow_step": item.get("step"),
                "mode": truthcore.get("mode"),
            }
            invocation_record.side_effects = []
        _prune(TraceKAInvocation, run.run_id, "invocation_id", active_kas)

        decisions = _objects(metadata.get("policy_decisions"))
        active_decisions: set[uuid.UUID] = set()
        for index, item in enumerate(decisions):
            policy_id = str(item.get("policy_id") or f"policy_{index}")
            decision_id = _stable(run.run_id, "policy", f"{index}:{policy_id}")
            active_decisions.add(decision_id)
            policy_record = db.session.get(TracePolicyDecision, decision_id)
            if policy_record is None:
                policy_record = TracePolicyDecision(
                    decision_id=decision_id,
                    run_id=run.run_id,
                    policy_id=policy_id,
                    decision="flag",
                )
                db.session.add(policy_record)
            policy_record.run_id = run.run_id
            policy_record.stage_id = stage_by_name.get(str(item.get("stage") or ""))
            policy_record.policy_id = policy_id
            policy_record.policy_name = str(item.get("policy_name") or policy_id)
            policy_record.rule_id = item.get("rule_id")
            policy_record.decision = str(item.get("decision") or "flag")
            policy_record.rationale = item.get("rationale")
            policy_record.sensitivity_score = _float_or_none(
                item.get("sensitivity_score")
            )
            policy_record.modifications = (
                item.get("modifications")
                if isinstance(item.get("modifications"), list)
                else []
            )
        _prune(TracePolicyDecision, run.run_id, "decision_id", active_decisions)

        _prune(TraceSpan, run.run_id, "span_id", active_spans)
        _prune(TraceStage, run.run_id, "stage_id", active_stages)
        db.session.commit()
        logger.info(
            "Persisted governed trace %s: %s stages, %s evidence, %s claims, %s personas, %s KAs, %s policies",
            run.run_id,
            len(active_stages),
            len(active_evidence),
            len(active_claims),
            len(active_personas),
            len(active_kas),
            len(active_decisions),
        )
        try:
            from backend.dataset_exporter.runtime_capture import (
                maybe_stage_training_capture,
            )

            maybe_stage_training_capture(str(run.run_id))
        except Exception:  # noqa: BLE001 - CU-2 post-commit boundary; see tests/governed_execution/test_trace_persistence.py
            logger.warning(
                "Runtime training-data capture failed closed for %s",
                run.run_id,
                exc_info=True,
            )
        return True
    except Exception as exc:
        db.session.rollback()
        logger.warning("Failed to persist governed trace %s: %s", run_id, exc)
        return False
