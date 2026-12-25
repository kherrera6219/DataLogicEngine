"""Stage 2.4 regression cases for measured evidence and claim-level scoring."""

from datetime import UTC, datetime, timedelta
import json

import pytest

from backend.governed_execution.contracts import (
    ClaimRecord,
    EvidenceLinkRecord,
    EvidenceRecord,
    GovernanceScoreMeasurement,
    SourceRecord,
    ValidatorRecord,
)
from backend.governed_execution.l8_security_controls import (
    policy_gate_score,
    risk_domain_threshold,
)
from backend.governed_execution.quality import (
    build_governance_score_display,
    calculate_governance_score,
    measure_evidence,
)


_NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)
_INVALID_NUMBERS = [
    True,
    False,
    float("nan"),
    float("inf"),
    -float("inf"),
    "NaN",
    "invalid",
    None,
    10**400,
]


def _record(key="policy", *, quality=1.0, window=30, age=0):
    record = EvidenceRecord(
        evidence_id=f"evidence-{key}",
        source_id=key,
        citation_label=key,
        text=f"Policy for {key}.",
        locator={"page": 1},
        metadata={"source_quality_score": quality, "freshness_max_age_days": window},
        source=SourceRecord(
            source_id=key,
            source_type="document",
            origin=f"document-{key}",
            author_publisher="Records",
            captured_at=(_NOW - timedelta(days=age)).isoformat(),
            permissions={"read": True},
            embedding_revision="test",
        ),
    )
    measure_evidence(record, now=_NOW)
    return record


def _score(*records, claim=None):
    if claim is None:
        claim = ClaimRecord(
            claim_id="c1",
            text="Policy for policy.",
            status="supported",
            evidence_ids=["evidence-policy"],
        )
    validator = ValidatorRecord(
        validator_id="v1",
        validator_type="claim_support",
        version="1",
        status="passed" if claim.status == "supported" else "failed",
    )
    return calculate_governance_score([claim], records, [validator])


@pytest.mark.parametrize(
    "window, expected",
    [(1, 0), (2, 0), (7, 0.7143), (30, 0.9333), (365, 0.9945), ("30", 0.9333)],
)
def test_freshness_preserves_window_in_days(window, expected):
    record = _record(window=window, age=2)
    assert record.freshness_score == expected
    assert _score(record).components["freshness"] == expected


def test_age_uses_fractional_days_timezone_offsets_and_effective_date():
    record = _record(window=0.5)
    record.source.effective_at = "2026-12-23T22:00:00-08:00"
    measure_evidence(record, now=_NOW)
    assert record.freshness_score == 0.5


@pytest.mark.parametrize("stamp", [None, "invalid", "2026-12-24T12:00:01Z"])
def test_unknown_or_future_observation_cannot_supply_freshness(stamp):
    record = _record()
    record.source.captured_at = stamp
    measure_evidence(record, now=_NOW)
    assert record.freshness_score is None
    assert _score(record).missing_components == ["freshness"]


@pytest.mark.parametrize("window", [*_INVALID_NUMBERS, 0, -1])
def test_invalid_window_is_not_measured_even_at_age_zero(window):
    measurement = _score(_record(window=window))
    assert measurement.value is None
    assert measurement.missing_components == ["freshness"]


@pytest.mark.parametrize("quality", [*_INVALID_NUMBERS, -0.1, 1.1])
def test_invalid_quality_is_not_measured_or_accepted_as_high_stakes(quality):
    record = _record(quality=quality)
    assert record.quality_score is None
    measurement = _score(record)
    assert measurement.status == "not_measured"
    assert measurement.value is None
    assert measurement.missing_components == ["source_quality"]
    assert policy_gate_score(
        governance_score=measurement.value,
        policy_signal=1.0,
        minimum_score=risk_domain_threshold("high"),
    ) == (0.0, True)


def test_measured_zero_and_high_stakes_boundary_remain_distinct():
    measured_zero = _score(_record(quality=0, age=30, window=30))
    assert measured_zero.status == "measured"
    assert measured_zero.components["source_quality"] == 0
    assert measured_zero.components["freshness"] == 0
    assert measured_zero.value == 0.7
    score = _score(_record(age=2, window=30))
    assert score.value == 0.9933
    minimum = risk_domain_threshold("high")
    assert minimum == 0.995
    gate, unmeasured = policy_gate_score(
        governance_score=score.value, policy_signal=1.0, minimum_score=minimum
    )
    assert not unmeasured and gate < minimum


@pytest.mark.parametrize(
    "field, component, value",
    [
        ("quality_score", "source_quality", float("nan")),
        ("quality_score", "source_quality", True),
        ("freshness_score", "freshness", 1.5),
        ("provenance_completeness", "provenance_completeness", -0.1),
        ("provenance_completeness", "provenance_completeness", float("inf")),
    ],
)
def test_one_invalid_linked_component_invalidates_its_average(field, component, value):
    claim = ClaimRecord(
        claim_id="c1",
        text="Policy.",
        status="supported",
        evidence_ids=["evidence-policy", "evidence-second"],
    )
    second = _record("second")
    setattr(second, field, value)
    measurement = _score(_record(), second, claim=claim)
    assert measurement.value is None
    assert measurement.missing_components == [component]
    json.dumps(measurement.to_dict(), allow_nan=False)


@pytest.mark.parametrize("value", [False, float("nan"), float("inf"), 1.1])
def test_invalid_aggregate_does_not_render_as_measured(value):
    display = build_governance_score_display(
        GovernanceScoreMeasurement(
            formula_version="dle-confidence.v1", status="measured", value=value
        ),
        validators=[],
        evidence_count=1,
    )
    assert display["status"] == "not_measured"
    assert display["value"] is None
    json.dumps(display, allow_nan=False)


@pytest.mark.parametrize("unrelated_quality", [0, None])
def test_unrelated_retrieval_does_not_change_claim_scoring(unrelated_quality):
    policy = _record()
    unrelated = _record("unrelated", quality=unrelated_quality)
    expected = _score(policy)
    assert expected.value == 1.0
    assert _score(unrelated, policy) == _score(policy, unrelated) == expected


def test_repeated_evidence_id_has_one_vote_and_conflicts_cannot_disappear():
    policy = _record()
    conflict = _record("counter", quality=0)
    claim = ClaimRecord(
        claim_id="c1",
        text="Policy.",
        status="contradicted",
        evidence_ids=[policy.evidence_id],
        evidence_links=[
            EvidenceLinkRecord(
                evidence_id=conflict.evidence_id,
                source_id=conflict.source_id,
                relationship="contradicts",
                rationale="Conflicting source.",
                validator_id="v1",
            )
        ],
    )
    score = _score(policy, conflict, claim=claim)
    assert score.components["source_quality"] == 0.5
    assert score.components["claim_consistency"] == 0
    assert _score(policy, conflict, policy, claim=claim) == score
    assert _score(policy, claim=claim).status == "not_measured"


def test_missing_ambiguous_or_mismatched_evidence_cannot_borrow_quality():
    policy = _record()
    unrelated = _record("other")
    assert _score(unrelated).status == "not_measured"
    unrelated.evidence_id = policy.evidence_id
    assert _score(policy, unrelated).status == "not_measured"
    bad_link = ClaimRecord(
        claim_id="c1",
        text="Policy.",
        status="supported",
        evidence_links=[
            EvidenceLinkRecord(
                evidence_id=policy.evidence_id,
                source_id="other",
                relationship="supports",
                rationale="Different record.",
                validator_id="v1",
            )
        ],
    )
    assert _score(policy, claim=bad_link).status == "not_measured"


def test_only_unbound_legacy_inputs_use_preselected_records():
    claim = ClaimRecord(claim_id="c1", text="Policy.", status="supported")
    policy = _record()
    assert _score(policy, claim=claim).status == "not_measured"
    policy.evidence_id = None
    assert _score(policy, claim=claim).value == 1.0
