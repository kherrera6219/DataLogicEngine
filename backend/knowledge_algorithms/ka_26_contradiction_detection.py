"""
KA-026: Contradiction Detection
Purpose: Detect logical conflicts, semantic negations, and stance clashes across diverse findings.
"""

import json
import logging
import os
import re
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.knowledge_algorithm.ka_base import KnowledgeAlgorithm

logger = logging.getLogger(__name__)

# Index only bounded, complete assertions. An extra clause containing "no"
# must not negate an unrelated assertion, in either input order.
_NEGATION = re.compile(
    r"(?:\b(?:is|are|was|were|must|shall|can|will) (not|never) |^(no|not|never) )"
)
_DURATION = re.compile(
    r"(.+ must be retained for )(\d+(?:\.\d+)?) (seconds?|minutes?|hours?|days?|weeks?|months?|years?)"
)
_OPPOSITES = {
    "enabled": "disabled",
    "disabled": "enabled",
    "requires": "prohibits",
    "prohibits": "requires",
    "required": "prohibited",
    "prohibited": "required",
}


def _comparison(
    finding: dict[str, Any],
) -> tuple[str, str, tuple[str, str, Decimal] | None]:
    text = " ".join(finding.get("content", "").casefold().split()).removesuffix(".")
    if not text or re.search(r"[;!?]|\.\s", text):
        return text, "", None
    negative = _NEGATION.search(text)
    if negative:
        marker = negative.start(1) if negative[1] else negative.start(2)
        return text, text[:marker] + text[negative.end() :], None
    if duration := _DURATION.fullmatch(text):
        return (
            text,
            "",
            (duration[1], duration[3].removesuffix("s"), Decimal(duration[2])),
        )
    words = text.split()
    if words[-1] in _OPPOSITES and len(words) >= 3 and words[-2] in {"is", "are"}:
        words[-1] = _OPPOSITES[words[-1]]
        return text, " ".join(words), None
    if (
        len(words) >= 4
        and words[:2] in (["the", "control"], ["the", "policy"])
        and words[2] in {"requires", "prohibits"}
    ):
        words[2] = _OPPOSITES[words[2]]
        return text, " ".join(words), None
    return text, "", None


class KA026Input(BaseModel):
    model_config = ConfigDict(extra="forbid")

    findings: list[dict[str, Any]] = Field(default_factory=list, max_length=1_000)
    dependency_results: dict[str, dict[str, Any]] = Field(default_factory=dict)


class KA026ContradictionDetection(KnowledgeAlgorithm):
    """
    KA-026: Conflict and contradiction detection engine for multi-persona reasoning.
    """

    input_schema = KA026Input

    def __init__(self, context: dict[str, Any]):
        super().__init__(context, None, None, None)
        self.ka_id = "KA-026"
        self.config = self._load_config()

    def _load_config(self) -> dict[str, Any]:
        try:
            config_path = os.path.join(
                os.path.dirname(__file__), "config", "ka_26_config.json"
            )
            if os.path.exists(config_path):
                with open(config_path, "r") as f:
                    return json.load(f)
            return {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, TypeError):
            return {}

    def _run_logic(self, input_data: KA026Input) -> dict[str, Any]:
        findings = input_data.findings
        self.log_execution_step(
            "Scanning for Contradictions", {"finding_count": len(findings)}
        )

        comparisons = [_comparison(finding) for finding in findings]
        conflicts = []
        for i in range(len(findings)):
            for j in range(i + 1, len(findings)):
                conflict = self._detect_conflict(
                    findings[i], findings[j], comparisons[i], comparisons[j]
                )
                if conflict:
                    conflicts.append(conflict)

        return {
            "success": True,
            "has_contradictions": len(conflicts) > 0,
            "conflicts": conflicts,
            "severity_score": sum(c.get("severity", 0) for c in conflicts)
            / max(len(conflicts), 1)
            if conflicts
            else 0.0,
            "dependencies_consumed": sorted(input_data.dependency_results),
            "corrections_applied": 0,
            "deterministic": True,
            "limitations": (
                "Detection uses explicit negation, bounded policy opposites, exact retention durations and declared persona/subject "
                "clashes. It does not prove either finding false or resolve it."
            ),
        }

    def _detect_conflict(
        self,
        f1: dict[str, Any],
        f2: dict[str, Any],
        left: tuple[str, str, tuple[str, str, Decimal] | None],
        right: tuple[str, str, tuple[str, str, Decimal] | None],
    ) -> dict[str, Any] | None:
        t1, opposite1, duration1 = left
        t2, opposite2, duration2 = right
        different_duration = (
            duration1 is not None
            and duration2 is not None
            and duration1[:2] == duration2[:2]
            and duration1[2] != duration2[2]
        )
        if t1 and t2 and (opposite1 == t2 or opposite2 == t1 or different_duration):
            return {
                "type": "DIRECT_NEGATION",
                "f1_id": f1.get("id"),
                "f2_id": f2.get("id"),
                "severity": 1.0,
                "description": "The findings disagree on an explicit obligation, state or retention duration.",
            }
        if (
            f1.get("persona")
            and f2.get("persona")
            and f1.get("persona") != f2.get("persona")
            and f1.get("subject")
            and f1.get("subject") == f2.get("subject")
            and t1 != t2
        ):
            return {
                "type": "STANCE_CLASH",
                "f1_id": f1.get("id"),
                "f2_id": f2.get("id"),
                "severity": 0.5,
                "description": "Stakeholder perspective clash detected.",
            }
        return None


def run(context: dict[str, Any]) -> dict[str, Any]:
    return KA026ContradictionDetection(context).run(context)
