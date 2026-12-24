"""Versioned Phase 6 evidence, governance score, and convergence policy."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from math import isfinite
from typing import Any, Iterable

from backend.governed_execution.contracts import (
    ClaimRecord,
    GovernanceScoreMeasurement,
    ConvergenceDecision,
    EvidenceRecord,
    GovernedMode,
    ValidatorRecord,
)


GOVERNANCE_SCORE_FORMULA_VERSION = "dle-confidence.v1"
CONVERGENCE_VERSION = "dle-convergence.v1"

GOVERNANCE_SCORE_WEIGHTS = {
    "claim_support": 0.35,
    "claim_consistency": 0.10,
    "source_quality": 0.20,
    "provenance_completeness": 0.15,
    "freshness": 0.10,
    "validator_pass_rate": 0.10,
}


def calculate_governance_score(
    claims: Iterable[ClaimRecord],
    evidence: Iterable[EvidenceRecord],
    validators: Iterable[ValidatorRecord],
) -> GovernanceScoreMeasurement:
    """Calculate the governance score: weighted evidence-support coverage.

    The governance score (formerly "confidence") is a weighted ratio of claim
    support, consistency, source quality, provenance, freshness and validator
    pass rate. It is never a probability that the answer is correct. A numeric
    value is emitted only when every named component is measured. Missing data
    keeps the result explicitly ``not_measured``. The formula identifier stays
    ``dle-confidence.v1`` because persisted traces reference it.
    """

    claim_rows = [item for item in claims if item.claim_type == "factual"]
    evidence_rows = _claim_evidence(claim_rows, list(evidence))
    validator_rows = list(validators)
    measured_validators = [
        item for item in validator_rows if item.status in {"passed", "failed"}
    ]
    components: dict[str, float | None] = {
        "claim_support": _ratio(
            sum(item.status == "supported" for item in claim_rows),
            len(claim_rows),
        ),
        "claim_consistency": _ratio(
            sum(item.status != "contradicted" for item in claim_rows),
            len(claim_rows),
        ),
        "source_quality": _average(item.quality_score for item in evidence_rows),
        "provenance_completeness": _average(
            item.provenance_completeness for item in evidence_rows
        ),
        "freshness": _average(item.freshness_score for item in evidence_rows),
        "validator_pass_rate": (
            None
            if not validator_rows or len(measured_validators) != len(validator_rows)
            else _ratio(
                sum(item.status == "passed" for item in measured_validators),
                len(measured_validators),
            )
        ),
    }
    missing = [name for name, value in components.items() if value is None]
    if missing:
        return GovernanceScoreMeasurement(
            formula_version=GOVERNANCE_SCORE_FORMULA_VERSION,
            value=None,
            status="not_measured",
            components=components,
            weights=dict(GOVERNANCE_SCORE_WEIGHTS),
            missing_components=missing,
            explanation=(
                "Evidence-support coverage was not measured because required "
                f"components are unavailable: {', '.join(missing)}."
            ),
        )

    measured = {name: value for name, value in components.items() if value is not None}
    value = round(
        sum(
            float(measured[name]) * weight
            for name, weight in GOVERNANCE_SCORE_WEIGHTS.items()
        ),
        4,
    )
    return GovernanceScoreMeasurement(
        formula_version=GOVERNANCE_SCORE_FORMULA_VERSION,
        value=value,
        status="measured",
        components=components,
        weights=dict(GOVERNANCE_SCORE_WEIGHTS),
        missing_components=[],
        explanation=(
            "Versioned evidence-support coverage from claim support and consistency, explicit "
            "source quality, provenance completeness, freshness, and validator results. "
            "It is not a probability that the answer is correct."
        ),
    )


def build_governance_score_display(
    measurement: GovernanceScoreMeasurement | None,
    *,
    validators: Iterable[ValidatorRecord],
    evidence_count: int,
) -> dict[str, object]:
    """Build the shared display state without repurposing other scores."""

    validator_rows = list(validators)
    failed_validators = [
        item.validator_id for item in validator_rows if item.status == "failed"
    ]
    formula_version = measurement.formula_version if measurement else None
    missing = list(measurement.missing_components) if measurement else []

    score = _bounded_float(measurement.value) if measurement else None
    measurement_status = measurement.status if measurement else "not_available"
    if measurement_status == "measured" and score is None:
        measurement_status = "not_measured"

    if failed_validators:
        status = "validation_failed"
        reason = "one_or_more_governed_validators_failed"
        value = None
        explanation = (
            "Evidence support is not displayed as a score because one or more "
            "governed validators failed."
        )
    elif evidence_count <= 0:
        status = "insufficient_evidence"
        reason = "no_governed_evidence_available"
        value = None
        explanation = "Evidence support was not measured because no governed evidence was available."
    elif measurement is None:
        status = "not_measured"
        reason = "confidence_measurement_unavailable"
        value = None
        explanation = "The governed confidence formula did not produce a measurement."
    elif measurement_status == "measured":
        status = "measured"
        reason = "all_required_components_measured"
        value = score
        explanation = measurement.explanation
    else:
        status = "not_measured"
        reason = "required_measurement_components_unavailable"
        value = None
        explanation = measurement.explanation

    return {
        "schema_version": "dle.confidence-display.v1",
        "status": status,
        "measurement_status": measurement_status,
        "value": value,
        "formula_version": formula_version,
        "reason": reason,
        "missing_components": missing,
        "failed_validator_ids": failed_validators,
        "explanation": explanation,
    }


def decide_convergence(
    claims: Iterable[ClaimRecord],
    validators: Iterable[ValidatorRecord],
    confidence: GovernanceScoreMeasurement,
    *,
    mode: GovernedMode,
    tier: str | None,
    iteration: int,
    max_iterations: int,
    requires_evidence: bool,
) -> ConvergenceDecision:
    """Choose a bounded finalize/refine/abstain/block terminal policy."""

    mode = GovernedMode.normalize(mode)
    claim_rows = list(claims)
    validator_rows = list(validators)
    failed = [item.validator_id for item in validator_rows if item.status == "failed"]
    policy_failed = any(
        item.status == "failed" and item.validator_type == "policy"
        for item in validator_rows
    )
    contradicted = [
        item.claim_id
        for item in claim_rows
        if item.status in {"contradicted", "contested"}
    ]
    unsupported = [
        item.claim_id
        for item in claim_rows
        if item.status in {"unsupported", "insufficient"}
    ]
    can_refine = (
        mode is GovernedMode.ENHANCED
        and iteration < max_iterations
        and not policy_failed
    )

    if policy_failed:
        return _decision(
            "block",
            "policy_validator_failed",
            iteration,
            max_iterations,
            unsupported,
            contradicted,
            failed,
        )
    if contradicted or (requires_evidence and unsupported):
        if can_refine:
            return _decision(
                "refine",
                "claim_support_requires_refinement",
                iteration,
                max_iterations,
                unsupported,
                contradicted,
                failed,
            )
        return _decision(
            "abstain",
            "evidence_insufficient_or_contradicted",
            iteration,
            max_iterations,
            unsupported,
            contradicted,
            failed,
        )
    if failed:
        if can_refine:
            return _decision(
                "refine",
                "validator_failed",
                iteration,
                max_iterations,
                unsupported,
                contradicted,
                failed,
            )
        return _decision(
            "abstain",
            "validator_failed_at_limit",
            iteration,
            max_iterations,
            unsupported,
            contradicted,
            failed,
        )

    reason = "claims_supported"
    if unsupported:
        reason = "low_risk_finalize_with_explicit_unsupported_claims"
    elif confidence.value is None:
        reason = "finalize_with_not_measured_confidence"
    return _decision(
        "finalize",
        reason,
        iteration,
        max_iterations,
        unsupported,
        contradicted,
        failed,
    )


def measure_evidence(evidence: EvidenceRecord, *, now: datetime | None = None) -> None:
    """Populate only provenance/freshness values that can be observed."""

    source = evidence.source
    if source is None:
        evidence.provenance_completeness = 0.0
        evidence.freshness_score = None
        evidence.quality_score = None
        return

    provenance_fields = (
        source.origin,
        source.author_publisher,
        source.captured_at or source.effective_at,
        source.permissions or None,
        source.content_hash,
        evidence.locator or None,
        source.embedding_revision,
    )
    evidence.provenance_completeness = round(
        sum(value is not None for value in provenance_fields) / len(provenance_fields),
        4,
    )

    explicit_quality = evidence.metadata.get("source_quality_score")
    evidence.quality_score = _bounded_float(explicit_quality)

    observed = _parse_time(source.effective_at or source.captured_at)
    max_age = _finite_number(evidence.metadata.get("freshness_max_age_days"))
    if observed is None or max_age is None or max_age <= 0:
        evidence.freshness_score = None
        return
    reference = now or datetime.now(UTC)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=UTC)
    age_days = (reference - observed).total_seconds() / 86400
    if age_days < 0:
        evidence.freshness_score = None
        return
    evidence.freshness_score = (
        0.0 if age_days >= max_age else round(1.0 - age_days / max_age, 4)
    )


def _decision(
    action: str,
    reason: str,
    iteration: int,
    max_iterations: int,
    unsupported: list[str],
    contradicted: list[str],
    failed: list[str],
) -> ConvergenceDecision:
    return ConvergenceDecision(
        action=action,
        reason=reason,
        iteration=iteration,
        max_iterations=max_iterations,
        terminal=action != "refine",
        unsupported_claim_ids=unsupported,
        contradicted_claim_ids=contradicted,
        failed_validator_ids=failed,
        decision_version=CONVERGENCE_VERSION,
    )


def stable_validator_id(kind: str, claim_id: str | None = None) -> str:
    digest = sha256(f"{kind}:{claim_id or 'run'}".encode("utf-8")).hexdigest()[:16]
    return f"validator_{digest}"


def _claim_evidence(
    claims: list[ClaimRecord], evidence: list[EvidenceRecord]
) -> list[EvidenceRecord]:
    """Measure the distinct sources of factual claims, including counterevidence.

    Retrieval rank and unrelated results are not support. An unresolved reference
    makes the source components unavailable instead of borrowing another row.
    """
    ids = {eid for claim in claims for eid in claim.evidence_ids}
    sources: dict[str, str] = {}
    for claim in claims:
        for link in claim.evidence_links:
            if link.relationship not in {"supports", "contradicts"}:
                continue
            if not link.evidence_id or not link.source_id:
                return []
            if sources.setdefault(link.evidence_id, link.source_id) != link.source_id:
                return []
            ids.add(link.evidence_id)

    if not ids:
        # Legacy formula callers can supply preselected, wholly unbound records.
        if any(row.evidence_id is not None for row in evidence) or any(
            claim.evidence_links or claim.citation_ids for claim in claims
        ):
            return []
        return evidence

    selected: dict[str, EvidenceRecord] = {}
    for row in evidence:
        eid = row.evidence_id
        if not eid or eid not in ids:
            continue
        if not row.source_id or sources.get(eid, row.source_id) != row.source_id:
            return []
        previous = selected.setdefault(eid, row)
        if previous is not row and _scoring_identity(previous) != _scoring_identity(
            row
        ):
            return []
    if selected.keys() != ids:
        return []
    return [selected[eid] for eid in sorted(ids)]


def _scoring_identity(row: EvidenceRecord) -> tuple[object, ...]:
    """Ignore rank, citation order and retrieval time when detecting duplicates."""
    return (
        row.source_id,
        row.content_hash,
        row.text,
        _bounded_float(row.quality_score),
        _bounded_float(row.provenance_completeness),
        _bounded_float(row.freshness_score),
    )


def _average(values: Iterable[float | None]) -> float | None:
    measured = []
    for value in values:
        component = _bounded_float(value)
        if component is None:
            return None
        measured.append(component)
    return round(sum(measured) / len(measured), 4) if measured else None


def _ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def _finite_number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    return number if isfinite(number) else None


def _bounded_float(value: Any) -> float | None:
    number = _finite_number(value)
    return number if number is not None and 0.0 <= number <= 1.0 else None


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        return None
