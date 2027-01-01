"""CP19-D/E regressions for the answer actually proposed for release."""

from types import SimpleNamespace

import pytest

from backend.governed_execution.contracts import EvidenceRecord
from backend.governed_execution.validation import validate_output


def _evidence(text, label="S1", **metadata):
    item = EvidenceRecord(
        source_id=f"record-{label}",
        citation_label=label,
        text=text,
        metadata=metadata,
    )
    item.bind_to_trace("release-test")
    return item


def _validate(answer, *sources):
    return validate_output(
        answer,
        list(sources),
        mode="enhanced",
        governance_engine=SimpleNamespace(
            apply_output_controls=lambda value: (value, "public", [])
        ),
    )


@pytest.mark.parametrize(
    "source, statement, expected",
    [
        (
            "The control requires encryption at rest.",
            "Encryption at rest is required",
            "supported",
        ),
        (
            "The control requires encryption at rest.",
            "The control prohibits encryption at rest",
            "contradicted",
        ),
        (
            "The control requires encryption at rest.",
            "Encryption at rest is not required",
            "contradicted",
        ),
        (
            "The control requires encryption at rest.",
            "The control does not require encryption at rest",
            "contradicted",
        ),
        (
            "The control requires encryption at rest.",
            "Encryption at rest is optional",
            "contradicted",
        ),
        (
            "The control prohibits encryption at rest.",
            "Encryption at rest is required",
            "contradicted",
        ),
        ("The control is disabled.", "The control is enabled", "contradicted"),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for 90 days",
            "contradicted",
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for 30 hours",
            "contradicted",
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs must not be retained for 30 days",
            "contradicted",
        ),
        (
            "Logs must be retained for 30 days.",
            "Logs may be retained for 30 days",
            "contradicted",
        ),
        (
            "Backups run at 02:00 UTC daily.",
            "Backups run at 02:00 PST daily",
            "contradicted",
        ),
        (
            "Rollout starts on 2026-12-01.",
            "Rollout starts on 2026-12-02",
            "contradicted",
        ),
        ("The limit is 3.5 GB.", "The limit is 3.5 GB", "supported"),
        ("The limit is 3.5 GB.", "The limit is 3.0 GB", "contradicted"),
        ("Support staff must keep logs.", "Clients must keep logs", "insufficient"),
        ("Encrypt logs except public data.", "Encrypt logs", "insufficient"),
        ("Encrypt archives.", "Encrypt archives and delete records", "insufficient"),
        (
            "Logs must be retained for 30 days.",
            "Logs must be retained for at least 30 days",
            "insufficient",
        ),
        ("Review logs for 30 days.", "Delete logs for 30 days", "insufficient"),
        (
            "The control requires encryption in transit.",
            "Encryption at rest is required",
            "insufficient",
        ),
        (
            "The control requires encryption at rest.",
            "This does not establish that encryption at rest is required",
            "insufficient",
        ),
    ],
)
def test_complete_proposition_is_required(source, statement, expected):
    result = _validate(f"{statement} [S1].", _evidence(source))
    [claim] = result["claims"]
    assert claim.status == expected
    assert (
        claim.evidence_links[0].relationship
        == {
            "supported": "supports",
            "contradicted": "contradicts",
            "insufficient": "insufficient",
        }[expected]
    )


def test_unrelated_second_link_cannot_borrow_support():
    primary = _evidence("Backups run daily.")
    unrelated = _evidence("Backups are encrypted.", "S2")
    result = _validate("Backups run daily [S1][S2].", primary, unrelated)
    [claim] = result["claims"]
    assert claim.status == "insufficient"
    assert [link.relationship for link in claim.evidence_links] == [
        "supports",
        "insufficient",
    ]
    assert claim.evidence_ids == [primary.evidence_id]


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("include_both", [False, True])
def test_unresolved_conflict_preserves_both_sides_without_inventing_citations(
    reverse, include_both
):
    sources = [
        _evidence("The control is enabled."),
        _evidence("The control is disabled.", "S2"),
    ]
    if reverse:
        sources.reverse()
    labels = "[S1][S2]" if include_both else "[S1]"
    result = _validate(f"The control is enabled {labels}.", *sources)
    [claim] = result["claims"]
    assert claim.status == "contradicted"
    assert set(claim.evidence_ids) == {source.evidence_id for source in sources}
    assert {link.relationship for link in claim.evidence_links} == {
        "supports",
        "contradicts",
    }
    assert len(result["citations"]) == (2 if include_both else 1)


def test_counterclaim_in_same_passage_survives_sentence_extraction():
    source = _evidence("The control is enabled. The control is disabled.")
    [claim] = _validate("The control is enabled [S1].", source)["claims"]
    assert claim.status == "contradicted"


@pytest.mark.parametrize(
    "metadata",
    [
        {"source_text_available": False},
        {"provider_reported": True, "independently_verified": False},
        {"disputed": True},
        {"superseded": True},
        {"quarantined": True},
    ],
)
def test_ineligible_sources_never_supply_support(metadata):
    [claim] = _validate(
        "Backups run daily [S1].", _evidence("Backups run daily.", **metadata)
    )["claims"]
    assert claim.status == "insufficient"


def test_inconsistent_hash_and_duplicate_labels_cannot_establish_support():
    item = _evidence("Backups run daily.")
    item.content_hash = "0" * 64
    assert (
        _validate("Backups run daily [S1].", item)["claims"][0].status == "insufficient"
    )
    duplicate = _validate(
        "Backups run daily [S1].", _evidence("No."), _evidence("Backups run daily.")
    )
    assert not duplicate["ok"]
    assert duplicate["claims"][0].status != "supported"


def test_invented_label_cannot_hide_beside_resolved_citation():
    result = _validate("Backups run daily [S1][S42].", _evidence("Backups run daily."))
    assert not result["ok"]
    assert result["claims"][0].status == "insufficient"


def test_coverage_includes_short_lines_rows_bullets_and_late_claims():
    lines = ["Yes", "- Backups run daily [S1]", "| Auth | Off |", "No!"]
    answer = "\n".join(lines + ["Backups run daily [S1]."] * 50 + ["Delete"])
    result = _validate(answer, _evidence("Backups run daily."))
    claims = result["claims"]
    assert [claim.text for claim in claims] == answer.splitlines()
    assert claims[1].status == "supported"
    assert claims[-1].status == "insufficient"
    assert len({claim.claim_id for claim in claims}) == len(claims)
    assert len({c.citation_id for c in result["citations"]}) == 51
    for record in [*claims, *result["citations"]]:
        value = answer[record.answer_span_start : record.answer_span_end]
        assert value == getattr(record, "text", "[S1]")


def test_unverified_clause_cannot_inherit_an_adjacent_citation():
    result = _validate(
        "Backups run daily [S1]; erase logs now.", _evidence("Backups run daily.")
    )
    assert [claim.status for claim in result["claims"]] == ["supported", "insufficient"]


def test_empty_claim_marker_and_embedded_citation_are_insufficient():
    for answer in ["[S1]", "3[S1]0 days."]:
        [claim] = _validate(answer, _evidence("30 days."))["claims"]
        assert claim.status == "insufficient"


@pytest.mark.parametrize("subject", ["Security staff", "IT staff", "Compliance staff"])
def test_explicit_actor_cannot_be_changed_by_voice_normalization(subject):
    source = _evidence("Operations staff must retain logs for 30 days.")
    [claim] = _validate(f"{subject} must retain logs for 30 days [S1].", source)[
        "claims"
    ]
    assert claim.status == "insufficient"


def test_distinct_rulings_about_different_policy_objects_are_not_conflicts():
    a = _evidence("The control is enabled.")
    b = _evidence("The firewall is disabled.", "S2")
    [claim] = _validate("The control is enabled [S1].", b, a)["claims"]
    assert claim.status == "supported"
    assert claim.evidence_ids == [a.evidence_id]


@pytest.mark.parametrize("invalid", ["origin", "read", "bounds", "source"])
def test_inconsistent_source_binding_cannot_support_a_claim(invalid):
    item = _evidence("Backups run daily.")
    if invalid == "read":
        item.source.permissions = {"read": False}
    elif invalid == "bounds":
        item.locator = {"start": 2, "end": 3}
    elif invalid == "source":
        item.source.source_id = "other"
    else:
        item.metadata["source_revision"] = "different"
        item.locator["revision"] = "original"
    [claim] = _validate("Backups run daily [S1].", item)["claims"]
    assert claim.status == "insufficient"


@pytest.mark.parametrize(
    "suffix",
    [
        "\nunless encrypted.",
        "; except for public data.",
        "\nonly for contractors.",
        "\nif required by law.",
    ],
)
def test_source_qualifiers_cannot_be_detached(suffix):
    result = _validate(
        "Logs must be retained for 30 days [S1].",
        _evidence("Logs must be retained for 30 days" + suffix),
    )
    assert result["claims"][0].status == "insufficient"


@pytest.mark.parametrize("quantity", ["30 Mbps", "30Mbps", "30 Mbit/s"])
def test_case_sensitive_rate_units_are_preserved(quantity):
    result = _validate(
        f"The minimum rate is {quantity.replace('b', 'B')} [S1].",
        _evidence(f"The minimum rate is {quantity}."),
    )
    assert result["claims"][0].status != "supported"


@pytest.mark.parametrize(
    "rule,conflict",
    [
        ("Encryption at rest is required", "Encryption at rest is not mandatory."),
        ("Logs must be retained for 30 days", "Logs must be retained for ninety days."),
    ],
)
def test_uncited_negation_or_written_duration_prevents_one_sided_support(
    rule, conflict
):
    result = _validate(
        f"{rule} [S1].", _evidence(rule + "."), _evidence(conflict, "S2")
    )
    [claim] = result["claims"]
    assert claim.status == "contradicted"
    assert [link.relationship for link in claim.evidence_links] == [
        "supports",
        "contradicts",
    ]


def test_rag6_unicode_bullet_prefix_has_no_mojibake():
    source = _evidence("\u2022 Backups run daily.")
    result = _validate("\u2022 Backups run daily [S1].", source)
    assert result["claims"][0].status == "supported"


@pytest.mark.parametrize(
    "source, statement, expected",
    [
        (
            "Access is required for admins.",
            "Access is not required for admins",
            "contradicted",
        ),
        (
            "MFA is required to log in.",
            "MFA is not required to log in",
            "contradicted",
        ),
        (
            "The retention period is 30 days.",
            "The retention period is 90 days",
            "contradicted",
        ),
        (
            "The retention period is 30 days.",
            "The retention period is not 30 days",
            "contradicted",
        ),
        (
            "The retention period is 30 days.",
            "The retention period is not 90 days",
            "insufficient",
        ),
    ],
)
def test_nn_r2_25_negation_and_numeric_contradictions(source, statement, expected):
    result = _validate(f"{statement} [S1].", _evidence(source))
    assert result["claims"][0].status == expected
