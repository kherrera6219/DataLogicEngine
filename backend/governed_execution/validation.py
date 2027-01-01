"""Measured output validation and persisted claim/citation extraction."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256
from typing import Any

from backend.governed_execution.contracts import (
    CitationRecord,
    ClaimRecord,
    EvidenceLinkRecord,
    EvidenceRecord,
    GovernedMode,
    ValidatorRecord,
)
from backend.governed_execution.quality import stable_validator_id


_CITATION_PATTERN = re.compile(r"\[(S\d+)\]")
_BOUNDARY = re.compile(r"[\r\n]+|(?<=[;.!?])(?=\s|$)")
_LIST_PREFIX = re.compile(r"^(?:[-*\u2022]|\d+[.)])\s+")
_QUANTITY = re.compile(
    r"(?<![\w.])[+-]?\d+(?:(?:[.:/-])\d+)*"
    r"(?:\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|"
    r"UTC|GMT|[ECMP][DS]T)|\s*[KMGT]?i?[Bb](?:it|yte)?s?(?:ps|/s)?)?(?!\w)",
    re.IGNORECASE,
)
_QUALIFIER = re.compile(
    r"^(?:unless|except|excluding|only|if|when|provided|subject to|but|however|"
    r"where|during|until|while|for|before|after)\b",
    re.IGNORECASE,
)
_TENS = dict(
    zip(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        range(20, 100, 10),
        strict=True,
    )
)
_WRITTEN_DURATION = re.compile(
    r"(?<![\w-])("
    + "|".join(_TENS)
    + r")(?= (?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b)",
    re.IGNORECASE,
)
_MODAL = re.compile(r"(.+?) (must not|shall not|must|shall|may|need not) (.+)")
_RULE = re.compile(
    r"(?:the )?(?:control|policy) (requires|prohibits|does not require|allows) (.+)"
)
_STATE = re.compile(
    r"(.+) (?:is|are) (not required|not mandatory|not permitted|not enabled|not disabled|"
    r"required|mandatory|optional|prohibited|forbidden|permitted|enabled|disabled)"
    r"(?: ((?:for|to|when|if|during|in|on|at|with|without|by|from|under|after|before) .+))?"
)
_NEGATED_COPULA = re.compile(r"(.+) (is|are) not (.+)")
_POSITIVE_COPULA = re.compile(r"(.+) (is|are) (.+)")
_MEANING = {
    "requires": "required",
    "mandatory": "required",
    "must": "required",
    "shall": "required",
    "does not require": "optional",
    "not required": "optional",
    "not mandatory": "optional",
    "need not": "optional",
    "may": "permitted",
    "allows": "permitted",
    "prohibits": "prohibited",
    "forbidden": "prohibited",
    "not permitted": "prohibited",
    "must not": "prohibited",
    "shall not": "prohibited",
    "not enabled": "disabled",
    "not disabled": "enabled",
}


def _spans(text: str) -> Iterator[tuple[int, int]]:
    """Preserve original positions across line breaks, short lines and decimals."""
    start = 0
    for boundary in _BOUNDARY.finditer(text):
        end = boundary.start()
        if text[start:end].strip() and not (
            not boundary.group() and re.fullmatch(r"\s*\d+\.", text[start:end])
        ):
            yield start, end
            start = boundary.end()
        elif boundary.group():
            start = boundary.end()
    if text[start:].strip():
        yield start, len(text)


@dataclass(frozen=True)
class _Proposition:
    body: str
    modality: str
    quantities: tuple[str, ...]
    actor: str | None


def _proposition(text: str) -> _Proposition | None:
    """Recognize bounded policy forms. Unrecognized wording requires literal agreement."""
    value = _LIST_PREFIX.sub("", text.strip()).rstrip(" .;")
    if re.search(r"\w\[S\d+\]\w", value):
        return None
    value = " ".join(_CITATION_PATTERN.sub(" ", value).split())
    value = re.sub(r"^answer from ", "", value, flags=re.IGNORECASE)
    if not value or not any(char.isalnum() for char in value) or value.endswith("?"):
        return None
    value = _WRITTEN_DURATION.sub(lambda m: str(_TENS[m[1].lower()]), value)
    quantities = tuple(match.group() for match in _QUANTITY.finditer(value))
    body = _QUANTITY.sub("<number>", value).casefold()
    mode = "literal"
    actor = None
    if rule := _RULE.fullmatch(body):
        mode, body = rule.groups()
    elif state := _STATE.fullmatch(body):
        subject, mode, tail = state.groups()
        body = f"{subject} {tail}" if tail else subject
    elif modal := _MODAL.fullmatch(body):
        subject, mode, action = modal.groups()
        # Only an explicitly named operational role can corroborate the
        # corresponding passive retention statement, with its full duration.
        if subject in {
            "operations staff",
            "security staff",
            "compliance staff",
            "it staff",
        }:
            active = re.fullmatch(r"([a-z]+) (.+) for (<number>)", action)
            if active:
                actor = subject
                verb, subject, duration = active.groups()
                action = f"be {verb}ed for {duration}"
        body = f"{subject} {action}"
    elif negated := _NEGATED_COPULA.fullmatch(body):
        subject, copula, rest = negated.groups()
        mode = "negated"
        body = f"{subject} {copula} {rest}"
    elif positive := _POSITIVE_COPULA.fullmatch(body):
        subject, copula, rest = positive.groups()
        mode = "literal"
        body = f"{subject} {copula} {rest}"
    return _Proposition(body, _MEANING.get(mode, mode), quantities, actor)


def _passages(evidence: EvidenceRecord) -> tuple[_Proposition, ...]:
    meta = evidence.metadata
    source = evidence.source
    if (
        not source
        or source.source_id != evidence.source_id
        or not source.permissions.get("read", True)
    ):
        return ()
    revision = evidence.locator.get("revision")
    if revision is not None and meta.get("source_revision", revision) != revision:
        return ()
    for left, right in (("start", "end"), ("source_span_start", "source_span_end")):
        if left in evidence.locator or right in evidence.locator:
            start, end = evidence.locator.get(left), evidence.locator.get(right)
            if (
                type(start) is not int
                or type(end) is not int
                or start < 0
                or end - start != len(evidence.text)
            ):
                return ()
    if (
        not evidence.evidence_id
        or not evidence.text.strip()
        or evidence.text.strip() == (evidence.title or "").strip()
        or meta.get("source_text_available", True) is not True
        or any(
            meta.get(key)
            for key in ("disputed", "superseded", "quarantined", "expired")
        )
        or (
            meta.get("provider_reported")
            and meta.get("independently_verified") is not True
        )
        or evidence.freshness_score == 0
        or evidence.content_hash != sha256(evidence.text.encode("utf-8")).hexdigest()
        or source.content_hash != evidence.content_hash
    ):
        return ()
    # A wrapped exception qualifies the preceding rule. Never expose its
    # first line as independently sufficient evidence for a broader claim.
    segments: list[str] = []
    for start, end in _spans(evidence.text):
        part = _LIST_PREFIX.sub("", evidence.text[start:end].strip())
        if segments and _QUALIFIER.match(part):
            segments[-1] = segments[-1].rstrip(" .;") + " " + part
        else:
            segments.append(part)
    return tuple(
        proposition
        for part in segments
        if (proposition := _proposition(part)) is not None
    )


def _relationship(
    claim: _Proposition | None,
    evidence: EvidenceRecord,
    passages: tuple[_Proposition, ...],
    *,
    cited: bool,
) -> tuple[str, float | None, str]:
    explicit = str(evidence.metadata.get("claim_relationship") or "").strip().lower()
    if not passages or not claim or explicit in {"insufficient", "unrelated"}:
        return "insufficient", None, "No verifiable passage or complete proposition."
    if cited and explicit in {"contradicts", "contradicting", "conflicts"}:
        return "contradicts", None, "Source metadata explicitly marks a conflict."
    matched = False
    for passage in passages:
        if passage.body != claim.body or (claim.actor and claim.actor != passage.actor):
            continue
        if (
            passage.modality == claim.modality
            and passage.quantities == claim.quantities
        ):
            matched = True
        elif (
            passage.modality == claim.modality
            or {passage.modality, claim.modality} <= {"enabled", "disabled"}
            or (
                {passage.modality, claim.modality} == {"literal", "negated"}
                and passage.quantities == claim.quantities
            )
            or {passage.modality, claim.modality}
            <= {"required", "optional", "permitted", "prohibited"}
        ):
            return (
                "contradicts",
                None,
                "The same subject has a conflicting value, state or obligation.",
            )
    if matched:
        return (
            "supports",
            1.0,
            "A complete passage matches the proposition and its qualifiers.",
        )
    return "insufficient", None, "No complete passage matches this proposition."


def validate_output(
    answer: str,
    evidence: list[EvidenceRecord],
    *,
    mode: GovernedMode | str,
    governance_engine: Any,
    review_labels: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Validate returned text using observed structure and evidence links."""

    mode = GovernedMode.normalize(mode)
    moderated, classification, governance_warnings = (
        governance_engine.apply_output_controls(answer)
    )
    counts = Counter(item.citation_label for item in evidence)
    known = {
        item.citation_label: item
        for item in evidence
        if counts[item.citation_label] == 1
    }
    cited_labels = _CITATION_PATTERN.findall(moderated)
    unknown = sorted(set(cited_labels) - set(known))
    cited = sorted(set(cited_labels) & set(known))
    checks = {
        "non_empty": bool(moderated.strip()),
        "output_policy_allowed": moderated != "Response withheld by safety policy.",
        "citations_known": not unknown,
        "evidence_cited": not evidence or bool(cited),
    }
    required = ["non_empty", "output_policy_allowed", "citations_known"]
    passed_required = all(checks[name] for name in required)
    warnings = list(governance_warnings)
    if evidence and not cited:
        warnings.append("retrieved_evidence_not_cited")
    if unknown:
        warnings.append("unknown_citation_labels:" + ",".join(unknown))
    if mode is GovernedMode.ENHANCED and evidence and not cited:
        passed_required = False

    claims, citations, claim_validators = _claims(moderated, known, review_labels)
    structural_validators = [
        _validator(
            "non_empty",
            "output_structure",
            checks["non_empty"],
            outputs={"non_empty": checks["non_empty"]},
        ),
        _validator(
            "output_policy",
            "policy",
            checks["output_policy_allowed"],
            outputs={"classification": classification},
        ),
        _validator(
            "citation_resolution",
            "citation_resolution",
            checks["citations_known"],
            outputs={"known": cited, "unknown": unknown},
        ),
    ]
    validators = structural_validators + claim_validators
    score = sum(1 for value in checks.values() if value) / len(checks)
    return {
        "ok": passed_required,
        "answer": moderated,
        "classification": classification,
        "checks": checks,
        # Structural check coverage, not answer confidence.
        "validation_score": round(score, 4),
        "cited_labels": cited,
        "unknown_citation_labels": unknown,
        "claims": claims,
        "citations": citations,
        "validators": validators,
        "warnings": warnings,
    }


def _claims(
    answer: str,
    evidence_by_label: dict[str, EvidenceRecord],
    review_labels: frozenset[str] = frozenset(),
) -> tuple[list[ClaimRecord], list[CitationRecord], list[ValidatorRecord]]:
    claims: list[ClaimRecord] = []
    citations: list[CitationRecord] = []
    validators: list[ValidatorRecord] = []
    passages = {label: _passages(item) for label, item in evidence_by_label.items()}
    for position, stop in _spans(answer):
        raw = answer[position:stop]
        leading = len(raw) - len(raw.lstrip())
        trailing_text = raw.strip()
        start = position + leading
        end = start + len(trailing_text)
        claim_id = (
            "claim_"
            + sha256(f"{start}:{end}:{trailing_text}".encode("utf-8")).hexdigest()[:16]
        )
        links: list[EvidenceLinkRecord] = []
        claim_citation_ids: list[str] = []

        # L5 can supply a local review label. Only the first token can be
        # attribution. Keep the unmodified answer and all original offsets.
        label_prefix, separator, remainder = trailing_text.partition(" ")
        attributed = bool(separator and label_prefix in review_labels)
        assertion = _proposition(remainder if attributed else trailing_text)
        markers = list(_CITATION_PATTERN.finditer(trailing_text))
        labels = {marker[1] for marker in markers}
        validator_id = stable_validator_id("claim_support", claim_id)
        for citation_match in markers:
            label = citation_match.group(1)
            evidence = evidence_by_label.get(label)
            if evidence is None or evidence.evidence_id is None:
                continue
            relationship, support_score, rationale = _relationship(
                assertion, evidence, passages[label], cited=True
            )
            links.append(
                EvidenceLinkRecord(
                    evidence_id=evidence.evidence_id,
                    source_id=evidence.source_id,
                    relationship=relationship,
                    rationale=rationale,
                    validator_id=validator_id,
                    score=support_score,
                )
            )
            citation_start = start + citation_match.start()
            citation_end = start + citation_match.end()
            citation_id = (
                "citation_"
                + sha256(
                    f"{claim_id}:{evidence.evidence_id}:{citation_start}".encode(
                        "utf-8"
                    )
                ).hexdigest()[:16]
            )
            citations.append(
                CitationRecord(
                    citation_id=citation_id,
                    label=label,
                    evidence_id=evidence.evidence_id,
                    source_id=evidence.source_id,
                    claim_id=claim_id,
                    answer_span_start=citation_start,
                    answer_span_end=citation_end,
                )
            )
            claim_citation_ids.append(citation_id)

        # A provider cannot resolve a disagreement by citing just the side
        # it prefers. Record counterevidence without fabricating a citation.
        for label, item in evidence_by_label.items():
            if label in labels or not item.evidence_id:
                continue
            relation, score, rationale = _relationship(
                assertion, item, passages[label], cited=False
            )
            if relation == "contradicts":
                links.append(
                    EvidenceLinkRecord(
                        evidence_id=item.evidence_id,
                        source_id=item.source_id,
                        relationship=relation,
                        rationale=rationale,
                        validator_id=validator_id,
                        score=score,
                    )
                )
        relationships = {link.relationship for link in links}
        if "contradicts" in relationships:
            status = "contradicted"
        elif relationships == {"supports"} and len(markers) == len(claim_citation_ids):
            status = "supported"
        else:
            status = "insufficient"
        evidence_ids = [
            link.evidence_id
            for link in links
            if link.relationship in {"supports", "contradicts"}
        ]
        claim = ClaimRecord(
            claim_id=claim_id,
            text=trailing_text,
            evidence_ids=evidence_ids,
            status=status,
            confidence=None,
            answer_span_start=start,
            answer_span_end=end,
            claim_type=_claim_type(trailing_text),
            evidence_links=links,
            citation_ids=claim_citation_ids,
        )
        claims.append(claim)
        validator_status = {
            "supported": "passed",
            "contradicted": "failed",
            "insufficient": "not_measured",
        }[status]
        validators.append(
            ValidatorRecord(
                validator_id=stable_validator_id("claim_support", claim_id),
                validator_type="claim_support",
                version="claim-support.v2",
                status=validator_status,
                claim_id=claim_id,
                inputs={
                    "citation_ids": claim_citation_ids,
                    **({"review_label": label_prefix} if attributed else {}),
                    "evidence_ids": [link.evidence_id for link in links],
                },
                outputs={
                    "claim_status": status,
                    "relationships": [link.to_dict() for link in links],
                },
                missing_inputs=["supporting_evidence"]
                if status == "insufficient"
                else [],
            )
        )
    return claims, citations, validators


def _claim_type(text: str) -> str:
    lowered = text.lower()
    if lowered.startswith(
        ("i cannot", "i can't", "no provider answer", "local review completed")
    ):
        return "process"
    return "factual"


def _validator(
    key: str,
    validator_type: str,
    passed: bool,
    *,
    outputs: dict[str, Any],
) -> ValidatorRecord:
    return ValidatorRecord(
        validator_id=stable_validator_id(key),
        validator_type=validator_type,
        version="governed-output.v1",
        status="passed" if passed else "failed",
        outputs=outputs,
    )
