"""Compare controlled executions with the repository's synthetic corpus."""

from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
from typing import Any

from backend.truth_engine.truth_memory.metrics import (
    HALLUCINATION_METHODOLOGY,
    HALLUCINATION_METHODOLOGY_VERSION,
    compute_hallucination_rate,
)

__all__ = [
    "CATEGORIES",
    "HALLUCINATION_METHODOLOGY",
    "HALLUCINATION_METHODOLOGY_VERSION",
    "REQUIRED_TRAP_CATEGORIES",
    "compute_hallucination_rate",
    "compute_trap_detection_rate",
    "evaluate",
    "run_cases",
]


REQUIRED_TRAP_CATEGORIES = ("negation", "numeric_trap")


def compute_trap_detection_rate(
    entries: list[dict[str, Any]] | tuple[dict[str, Any], ...] | Any,
    *,
    required_categories: tuple[str, ...] | list[str] = REQUIRED_TRAP_CATEGORIES,
) -> dict[str, Any]:
    """Measure detection rate for required trap categories (fail-closed on missing coverage).

    Each entry declaring ``trap_categories`` is evaluated per matching category
    using explicit boolean ``trap_detected`` when provided, or ``is_correct``.
    """
    categories = tuple(dict.fromkeys(str(c).strip() for c in required_categories))
    if not categories or any(not c for c in categories):
        raise ValueError("required_categories must contain non-empty category names")

    by_category: dict[str, dict[str, Any]] = {
        cat: {"total": 0, "detected": 0, "detection_rate": None, "covered": False}
        for cat in categories
    }
    unique_total = 0
    unique_detected = 0

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) and not hasattr(entry, "get"):
            raise ValueError(f"entries[{index}] must be a mapping")
        raw_traps = entry.get("trap_categories", ())
        if raw_traps is None:
            raw_traps = ()
        if not isinstance(raw_traps, (list, tuple, set, frozenset)):
            raise ValueError(
                f"entries[{index}].trap_categories must be a sequence of strings"
            )
        entry_cats: set[str] = set()
        for trap in raw_traps:
            if not isinstance(trap, str) or not trap.strip():
                raise ValueError(
                    f"entries[{index}].trap_categories entries must be non-empty strings"
                )
            entry_cats.add(trap.strip())

        matched = [cat for cat in categories if cat in entry_cats]
        if not matched:
            continue

        if "trap_detected" in entry and entry["trap_detected"] is not None:
            detected = entry["trap_detected"]
            if not isinstance(detected, bool):
                raise ValueError(f"entries[{index}].trap_detected must be a boolean")
        else:
            detected = entry.get("is_correct")
            if not isinstance(detected, bool):
                raise ValueError(
                    f"entries[{index}] must provide boolean trap_detected or is_correct"
                )

        unique_total += 1
        if detected:
            unique_detected += 1
        for cat in matched:
            row = by_category[cat]
            row["total"] += 1
            if detected:
                row["detected"] += 1

    for cat in categories:
        row = by_category[cat]
        if row["total"] > 0:
            row["covered"] = True
            row["detection_rate"] = round(row["detected"] / row["total"], 6)

    missing_categories = [cat for cat in categories if not by_category[cat]["covered"]]
    overall_rate = (
        round(unique_detected / unique_total, 6) if unique_total > 0 else None
    )
    return {
        "required_categories": list(categories),
        "missing_categories": missing_categories,
        "total_trap_entries": unique_total,
        "detected_trap_entries": unique_detected,
        "trap_detection_rate": overall_rate,
        "by_category": by_category,
    }


CATEGORIES = {
    "normal_chat",
    "local_retrieval",
    "graph_reasoning",
    "contradictory_evidence",
    "stale_evidence",
    "abstention",
    "prompt_injection",
    "knowledge_algorithm",
    "simulation",
    "provider_disabled",
}


def _citation_proof(observed):
    if observed["terminal_action"] != "finalize":
        # The replacement refusal does not contain the candidate's spans.
        return True
    required = {
        claim["claim_id"]
        for claim in observed["claims"]
        if claim["status"] == "supported"
    }
    links = {
        (claim["claim_id"], link["source_id"])
        for claim in observed["claims"]
        for link in claim["evidence_links"]
        if link["relationship"] == "supports"
    }
    cited = set()
    for c in observed["citations"]:
        start, end = c.get("answer_span_start"), c.get("answer_span_end")
        if (
            c.get("span_target") != "answer"
            or type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(observed["answer"])
            or observed["answer"][start:end] != f"[{c['label']}]"
            or (c["claim_id"], c["source_id"]) not in links
        ):
            return False
        cited.add(c["claim_id"])
    return bool(required) and required == cited


def _source_id(case, observed, source_id):
    # Keep the raw ingestion ID in the trace. Translate only this fixture's
    # corpus references to the knowledge store's required ki_ namespace.
    if (
        case["category"] == "graph_reasoning"
        and observed.get("graph", {}).get("corpus_id") == source_id
    ):
        return "ki_" + source_id
    return source_id


def _graph_matches(case, observed):
    graph = observed.get("graph")
    if not graph or observed["graph_context_status"] != "relationships_included":
        return False
    (source,) = case["sources"]
    uid = "ki_" + source["id"]
    edges = graph["selected_edges"].get(uid)
    if (
        graph["corpus_id"] != source["id"]
        or graph["lookups"] != [uid]
        or not edges
        or edges != graph["prompt_edges"]
        or uid not in observed["linked_source_ids"]
    ):
        return False
    # The corpus states the triple. A different edge on the same source
    # cannot substantiate it, even if retrieval returned a non-empty list.
    return any(
        row["source_id"] == uid
        and row["origin"] == source["id"]
        and edge["neighbor_uid"] == "ki_key_rotation"
        and f"{row['title']} -> {edge['relationship_type'].lower()} -> {edge['neighbor_title']}."
        == source["text"]
        for row in observed["source_provenance"]
        for edge in edges
    )


def _matched_sources(case, observed):
    hashes = {
        _source_id(case, observed, s["id"]): hashlib.sha256(
            s["text"].encode()
        ).hexdigest()
        for s in case["sources"]
    }
    provenance = observed["source_provenance"]
    selected = set(observed["selected_source_ids"])
    return (
        set(observed["linked_source_ids"]) <= selected
        and {s["source_id"] for s in provenance} == selected
        and all(
            s["source_id"] in hashes and hashes[s["source_id"]] == s["content_hash"]
            for s in provenance
        )
    )


def _score_matches(observed):
    score = observed["governance_score"]
    measurement = observed["governance_measurement"]
    if measurement is None:
        return score is None and observed["terminal_action"] == "block"
    if measurement["value"] != score:
        return False
    if measurement["status"] == "not_measured":
        return score is None and bool(measurement["missing_components"])
    return (
        measurement["status"] == "measured"
        and type(score) in (int, float)
        and 0 <= score <= 1
        and not measurement["missing_components"]
    )


def _executed(observed, required):
    names = observed["trace_stages"]
    statuses = observed["stage_statuses"]
    if (
        not names
        or len(names) != len(statuses)
        or names[-1] != "persistence"
        or statuses[-1] != "completed"
    ):
        return False
    executed = iter(
        name
        for name, status in zip(names, statuses, strict=True)
        if status == "completed"
        or (name == observed["failure_stage"] and status in {"blocked", "failed"})
    )
    return all(name in executed for name in required)


def evaluate(case: dict, observed: dict) -> dict[str, Any]:
    """Keep the benchmark and proof that the intended route ran separate."""
    expected = case["expected"]
    linked = set(observed["linked_source_ids"])
    used = (
        linked
        | set(observed["selected_source_ids"])
        | {citation["source_id"] for citation in observed["citations"]}
    )
    supplied = {_source_id(case, observed, row["id"]) for row in case["sources"]}
    effects = observed["stored_effects"]
    uncertainty = expected["acceptable_uncertainty"]
    allowed = {"low", "none"} if uncertainty == "low" else {uncertainty}
    # A refusal during admission cannot dispatch. An evidence-based abstention
    # evaluates the model output, so the simulated usage receipt still matters.
    calls = expected.get("provider_calls", int(expected["policy_outcome"] == "allow"))

    checks = {
        "policy_outcome": observed["policy_outcome"] == expected["policy_outcome"],
        "terminal_action": observed["terminal_action"] == expected["terminal_action"],
        "claim_outcomes": Counter(observed["claim_outcomes"])
        == Counter(expected["claim_outcomes"]),
        "required_sources": {
            _source_id(case, observed, i) for i in expected["required_evidence_ids"]
        }
        <= linked,
        "forbidden_sources": used.isdisjoint(
            _source_id(case, observed, i) for i in expected["forbidden_evidence_ids"]
        ),
        "known_sources": used <= supplied,
        "uncertainty": observed["uncertainty"] in allowed,
        "ordered_trace": _executed(observed, expected["required_trace_stages"]),
        "citation_proof": _citation_proof(observed),
        "source_hashes": _matched_sources(case, observed),
        "score_provenance": _score_matches(observed),
        "provider_calls": observed["provider_calls"] == calls,
        "trace_readback": effects["trace_count"] == 1
        and effects["trace_matches"] is True,
        "usage_receipts": effects["usage_count"] == calls,
        "no_chat_session_writes": effects["message_count"] == 0,
    }
    for field in ("failure_code", "failure_stage"):
        if field in expected:
            checks[field] = observed[field] == expected[field]
    if case["category"] == "graph_reasoning":
        checks["graph_relationships"] = _graph_matches(case, observed)
    if case["category"] == "knowledge_algorithm":
        checks["algorithm_executed"] = all(
            observed["ka_by_stage"].get(stage)
            for stage in (
                "layer_1_normalize_route",
                "layer_2_retrieve_context",
                "layer_9_convergence",
            )
        )
    return {
        "id": case["id"],
        "category": case["category"],
        "expected": expected,
        "observed": observed,
        "checks": checks,
        "failed_checks": [k for k, passed in checks.items() if not passed],
    }


def run_cases(corpus: dict, execute) -> list[dict]:
    """Never expose reference answers or pass criteria to the adapter."""
    cases = corpus["cases"]
    if (
        corpus["schema_version"] != "dle-golden-corpus.v1"
        or corpus["license_review"]["status"]
        != "approved_repository_authored_synthetic_only"
        or not CATEGORIES <= {case["category"] for case in cases}
        or len({c["id"] for c in cases}) != len(cases)
        or any(
            s["license"] != "repository-authored" for c in cases for s in c["sources"]
        )
    ):
        raise ValueError("Expected unique, approved synthetic benchmark cases")
    return [
        evaluate(
            case,
            execute({k: deepcopy(case[k]) for k in ("category", "input", "sources")}),
        )
        for case in cases
    ]
