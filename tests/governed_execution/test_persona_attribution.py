"""CP19-F. Only applied local review labels can introduce a cited claim."""

from types import SimpleNamespace

import pytest

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedContext,
    GovernedRequest,
)
from backend.governed_execution.ten_layers import GovernedTenLayerStages


@pytest.mark.parametrize(
    "label,claim,expected",
    [
        ("focused-regulatory", "Logs must be retained for 30 days", "supported"),
        ("focused-regulatory", "Logs must be retained for 90 days", "contradicted"),
        ("focused-regulatory", "Logs must not be retained for 30 days", "contradicted"),
        ("other-regulatory", "Logs must be retained for 30 days", "insufficient"),
        (
            "focused-regulatory",
            "Only some logs must be retained for 30 days",
            "insufficient",
        ),
        (
            "focused-regulatory",
            "focused-regulatory Logs must be retained for 30 days",
            "insufficient",
        ),
    ],
)
def test_applied_label_preserves_proposition_and_citation_offsets(
    label, claim, expected
):
    answer = f"{label} {claim} [S1]."
    ctx = _validate(answer)
    [statement] = ctx.claims
    assert statement.status == expected
    assert statement.text == answer
    [citation] = ctx.citations
    assert answer[citation.answer_span_start : citation.answer_span_end] == "[S1]"
    assert ctx.reasoning.candidate == answer


@pytest.mark.parametrize(
    "mismatch",
    [
        "no_receipt",
        "wrong_target",
        "generated",
        "wrong_role",
        "absent_from_prompt",
        "unvalidated",
        "unbound",
        "free_text",
    ],
)
def test_untrusted_qualifier_is_never_discarded(mismatch):
    label = "It is false that" if mismatch == "free_text" else "focused-regulatory"
    ctx = _validate(f"{label} Logs must be retained for 30 days [S1].", mismatch, label)
    assert ctx.claims[0].status == "insufficient"


def _validate(answer, mismatch="", label="focused-regulatory"):
    ev = EvidenceRecord(
        source_id="retention",
        citation_label="S1",
        text="Logs must be retained for 30 days.",
    )
    ctx = GovernedContext(
        request=GovernedRequest(messages=[{"role": "user", "content": "Retention?"}]),
        evidence=[ev],
    )
    ev.bind_to_trace(ctx.trace_id)
    ctx.provider_messages = [
        {
            "role": "system",
            "content": "Review "
            + (label if mismatch != "absent_from_prompt" else "the policy"),
        }
    ]
    ctx.dsqp = {
        "profiles": {
            "10": {
                "persona_type": "regulatory",
                "metadata": {"construction_mode": "deterministic"},
                "validation": {"valid": mismatch != "unvalidated"},
                "components": {"job_role": {"focus_area": label}},
            }
        },
        "persona_context_receipt": {}
        if mismatch == "no_receipt"
        else {
            "service": "PersonaContextService",
            "status": "applied",
            "context_target": "elsewhere"
            if mismatch == "wrong_target"
            else "provider_system_message",
        },
        "persona_contributions": [
            {
                "persona_type": "sector" if mismatch == "wrong_role" else "regulatory",
                "focus": label,
                "provider_generated": mismatch == "generated",
                "evidence_ids": [] if mismatch == "unbound" else [ev.evidence_id],
            }
        ],
    }
    GovernedTenLayerStages(None).l6(
        ctx,
        answer=answer,
        governance_engine=SimpleNamespace(
            apply_output_controls=lambda value: (value, "public", [])
        ),
    )
    return ctx
