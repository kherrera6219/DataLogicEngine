"""Provider request construction for the governed execution path."""

from __future__ import annotations

import json
import re
from typing import Any

from backend.governed_execution.contracts import ConvergenceDecision, GovernedContext
from backend.llm_gateway.web_grounding import web_search_enabled


def build_provider_messages(context: GovernedContext) -> list[dict[str, Any]]:
    """Build the one request whose inputs match the governed trace."""

    request = context.request
    response_depth = select_response_depth(context)
    request.metadata["response_depth"] = response_depth
    evidence_lines = []
    for item in context.evidence:
        graph_context = item.metadata.get("graph_context")
        relationship_context = (
            "\nRecorded graph relationships: " + _json(graph_context)
            if isinstance(graph_context, list) and graph_context
            else ""
        )
        evidence_lines.append(
            f"[{item.citation_label}] source_id={item.source_id} title={item.title or 'untitled'}\n{item.text}{relationship_context}"
        )
    persona_summary = _persona_summary(context.dsqp)
    persona_ka_summary = _persona_ka_summary(context.dsqp)
    workflow_summary = _workflow_summary(context.truthcore)
    routing_summary = {
        "tier": context.routing.get("tier"),
        "axis_vector": context.routing.get("axis_vector"),
        "gate_result": context.routing.get("gate_result"),
    }
    client_system = [
        str(message.get("content") or "")
        for message in request.messages
        if isinstance(message, dict) and message.get("role") == "system"
    ]

    system = "\n\n".join(
        part
        for part in (
            "You are executing one DataLogicEngine governed request. Follow the admitted user intent and policy constraints. Do not invent source IDs. When retrieved evidence supports a factual statement, cite it using the supplied label such as [S1].",
            (
                "Web search: you may search the web for current or external facts "
                "the retrieved evidence does not cover. Web sources are labelled "
                "and cited automatically after you answer, so use [S#] labels only "
                "for the retrieved evidence listed below and never invent one."
                if web_search_enabled()
                else ""
            ),
            f"Contract: {request.contract_version}\nMode: {request.mode.value}\nSource: {request.source}",
            (
                "Response-depth requirements:\n"
                + _json(response_depth)
                + "\nWrite the answer itself. Lead with the result and its justification "
                "unless the user specifies a different format. For a proof or derivation, "
                "work from the stated assumptions, show the argument, and identify any "
                "missing premise or counterexample. Keep background brief. "
                "Complete every requested section. Do not end mid-sentence. "
                "If the output budget is insufficient, finish the current sentence "
                "and clearly state which requested sections remain."
            ),
            "Policy constraints:\n" + _json(request.constraints),
            "Measured routing:\n" + _json(routing_summary),
            "Expert persona context (axes 8-11):\n" + _json(persona_summary),
            "Governed persona analysis and synthesis:\n" + _json(persona_ka_summary),
            "Executed TruthCore/KA context:\n" + _json(workflow_summary),
            "Retrieved evidence:\n"
            + (
                "\n\n".join(evidence_lines)
                if evidence_lines
                else "No local evidence was retrieved."
            ),
            "Client-supplied system context (subordinate to the governed policy above):\n"
            + _json(client_system)
            if client_system
            else "",
        )
        if part
    )

    output: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for message in request.messages:
        if not isinstance(message, dict) or message.get("role") == "system":
            continue
        output.append(dict(message))

    for index in range(len(output) - 1, 0, -1):
        if output[index].get("role") == "user":
            content = output[index].get("content")
            if isinstance(content, str):
                output[index]["content"] = context.query
            elif isinstance(content, list):
                replaced = False
                parts: list[dict[str, Any]] = []
                for part in content:
                    if (
                        isinstance(part, dict)
                        and part.get("type") == "text"
                        and not replaced
                    ):
                        parts.append({**part, "text": context.query})
                        replaced = True
                    else:
                        parts.append(part)
                if not replaced:
                    parts.insert(0, {"type": "text", "text": context.query})
                output[index]["content"] = parts
            break
    return output


def select_response_depth(context: GovernedContext) -> dict[str, Any]:
    """Choose a deterministic breadth profile without adding provider calls."""

    explicit = str(context.request.constraints.get("response_depth") or "").lower()
    if explicit in {"concise", "standard", "comprehensive"}:
        profile = explicit
        reason = "explicit_request_constraint"
    else:
        query = context.query.lower()
        comprehensive_markers = (
            "comprehensive",
            "detailed",
            "in depth",
            "analyze",
            "analysis",
            "review",
            "compare",
            "explain how",
            "all ",
        )
        concise_markers = ("what is", "who is", "when did", "where is")
        mechanism_question = (
            re.search(r"\bhow\s+(?:does|do)\b.+\bwork\b", query) is not None
        )
        if (
            mechanism_question
            or any(marker in query for marker in comprehensive_markers)
            or len(query) > 240
        ):
            profile = "comprehensive"
            reason = "breadth_or_analysis_intent"
        elif len(query) <= 100 and query.startswith(concise_markers):
            profile = "concise"
            reason = "bounded_direct_question"
        else:
            profile = "standard"
            reason = "default_request_breadth"

    coverage = {
        "concise": "Give the direct answer, essential context, and necessary qualification.",
        "standard": "Give a complete explanation with key facts, rationale, and limitations.",
        "comprehensive": (
            "Use clear sections covering the conclusion, relevant background, "
            "major factors, tradeoffs or uncertainty, and practical implications."
        ),
    }
    return {
        "schema_version": "dle.response-depth.v1",
        "profile": profile,
        "selection_reason": reason,
        "coverage": coverage[profile],
        "additional_provider_calls_authorized": False,
    }


def build_refinement_messages(
    context: GovernedContext,
    prior_answer: str,
    decision: ConvergenceDecision,
    refinement: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build the sole rewrite from the committed 12-step findings."""

    messages = build_provider_messages(context)
    constraints = [
        str(item)
        for item in refinement.get("rewrite_constraints") or []
        if str(item).strip()
    ]
    step_rows = [
        item for item in refinement.get("steps") or [] if isinstance(item, dict)
    ]
    step_summary = ", ".join(
        f"{item.get('step')}:{item.get('status')}" for item in step_rows
    )
    messages.extend(
        [
            {"role": "assistant", "content": prior_answer},
            {
                "role": "user",
                "content": (
                    "Revise the answer exactly once using the committed canonical "
                    "12-step refinement findings. Remove or qualify claims that "
                    "cannot be supported by the supplied evidence, resolve "
                    "contradictions, and use only known citation labels. "
                    "Unsupported claim IDs: "
                    + ", ".join(decision.unsupported_claim_ids or ["none"])
                    + ". Contradicted claim IDs: "
                    + ", ".join(decision.contradicted_claim_ids or ["none"])
                    + ". Step accounting: "
                    + (step_summary or "unavailable")
                    + ". Mandatory rewrite constraints: "
                    + (
                        " | ".join(constraints)
                        if constraints
                        else "No additional constraint."
                    )
                    + "."
                ),
            },
        ]
    )
    return messages


def _persona_summary(dsqp: dict[str, Any]) -> dict[str, Any]:
    profiles = (
        _raw_value if isinstance(_raw_value := dsqp.get("profiles"), dict) else {}
    )
    summary: dict[str, Any] = {}
    for axis, profile in profiles.items():
        if not isinstance(profile, dict):
            continue
        components = (
            _raw_value
            if isinstance(_raw_value := profile.get("components"), dict)
            else {}
        )
        summary[str(axis)] = {
            "persona_id": profile.get("persona_id"),
            "persona_type": profile.get("persona_type"),
            "name": profile.get("name"),
            "description": profile.get("description"),
            "components": components,
            "construction_mode": (profile.get("metadata") or {}).get(
                "construction_mode"
            )
            if isinstance(profile.get("metadata"), dict)
            else None,
        }
    return summary


def _workflow_summary(truthcore: dict[str, Any]) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for item in truthcore.get("steps_executed") or []:
        if not isinstance(item, dict) or item.get("status") != "completed":
            continue
        output.append(
            {
                "step": item.get("step"),
                "ka_id": item.get("ka_id"),
                "output": item.get("output"),
            }
        )
    return output


def _persona_ka_summary(dsqp: dict[str, Any]) -> dict[str, Any]:
    analysis = (
        _raw_value
        if isinstance(_raw_value := dsqp.get("persona_analysis"), dict)
        else {}
    )
    synthesis = (
        _raw_value
        if isinstance(_raw_value := dsqp.get("persona_synthesis"), dict)
        else {}
    )
    weighting = (
        _raw_value if isinstance(_raw_value := synthesis.get("weighting"), dict) else {}
    )
    conflict_resolution = (
        _raw_value
        if isinstance(_raw_value := synthesis.get("conflict_resolution"), dict)
        else {}
    )
    return {
        "persona_findings": analysis.get("persona_findings") or [],
        "constraints": analysis.get("constraints") or [],
        "authority_priority": weighting.get("priority_map") or [],
        "sufficiency": weighting.get("sufficiency") or {},
        "retained_dissent": weighting.get("dissent") or [],
        "mandatory_prompt_constraints": (
            conflict_resolution.get("prompt_constraints") or []
        ),
        "silent_dissent_count": conflict_resolution.get("silent_dissent_count"),
        "confidence_status": weighting.get("confidence_status"),
    }


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)[:20_000]
