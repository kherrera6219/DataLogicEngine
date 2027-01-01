"""Transport-neutral L1-L10 stage executors for governed product requests.

The executors in this module transform the one shared
``GovernedReasoningState``. They never call an answer provider, persist a final
result, or create a second public request lifecycle.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from backend.llm_gateway.web_grounding import web_search_enabled
from backend.governed_execution.contracts import (
    ConvergenceDecision,
    GovernedContext,
    GovernedMode,
    GovernedPolicyDecision,
    ReplayManifest,
)
from backend.governed_execution.l8_security_controls import (
    evaluate_model_screening,
    evaluate_opa_policy,
    policy_gate_score,
    risk_domain_threshold,
)
from backend.governed_execution.prompt import build_provider_messages
from backend.governed_execution.quality import (
    calculate_governance_score,
    decide_convergence,
)
from backend.governed_execution.validation import validate_output
from backend.knowledge_algorithms.contracts import (
    KABudget,
    KAExecutionContext,
    KAExecutionMode,
)
from backend.knowledge_algorithms.controller import (
    CanonicalKAController,
    get_ka_controller,
)
from backend.knowledge_algorithms.ka_10_bias_detection import KA010BiasDetection
from backend.knowledge_algorithms.l10.l10_ka_003_pii_redactor import (
    PII_PATTERNS,
)
from backend.knowledge_algorithms.selection import (
    KAPlanExecutionStatus,
    KAPlanExecutor,
    KASelectionPlan,
    KASelectionRequest,
    KATraceState,
    ManifestKASelector,
)
from backend.prompts.registry import get_prompt_registry

LAYER_NAMES = {
    "L1": "normalize_route",
    "L2": "retrieve_context",
    "L3": "evidence_plan",
    "L4": "persona_context",
    "L5": "candidate_plan",
    "L6": "evidence_validation",
    "L7": "reasoning_boundary",
    "L8": "trust_policy_gate",
    "L9": "convergence",
    "L10": "release_gate",
}

CALIBRATION_STATUS = "uncalibrated_heuristic_pending_cr_f3"


@dataclass(slots=True)
class LayerExecution:
    """Result returned to the owning orchestrator for one layer attempt."""

    ok: bool
    outputs: dict[str, Any]
    selected_ka_ids: list[str] = field(default_factory=list)
    ka_plan: dict[str, Any] = field(default_factory=dict)
    ka_results: dict[str, dict[str, Any]] = field(default_factory=dict)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    effects: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None


class GovernedTenLayerStages:
    """Execute the ten reasoning stages without owning transport or storage."""

    def __init__(
        self,
        truthcore: Any,
        *,
        ka_controller: CanonicalKAController | None = None,
    ):
        self.truthcore = truthcore
        self.ka_controller = ka_controller or get_ka_controller()
        self.ka_selector = ManifestKASelector(self.ka_controller.manifest)
        self.ka_executor = KAPlanExecutor(self.ka_controller)

    async def l1(
        self,
        context: GovernedContext,
        *,
        tier: str,
        axis17_context: dict[str, Any],
    ) -> LayerExecution:
        axis15 = self._axis15(context.routing.get("axis_vector") or {})
        risk_domain = axis15 or "standard"
        if self._effective_risk(tier, axis15) == "high_risk" and risk_domain_threshold(
            str(risk_domain)
        ) == risk_domain_threshold("standard"):
            risk_domain = "high_risk"
        truthcore = await self.truthcore.execute(
            context.query,
            tier=tier,
            axis17_context=axis17_context,
            context={
                **context.request.metadata,
                "request_id": context.request.request_id,
                "trace_id": context.trace_id,
                "session_id": context.request.session_id,
                "principal_id": context.request.principal_id,
                "risk_domain": str(risk_domain),
                "evidence": [],
                "dsqp": {},
            },
            mode=context.request.mode.value,
        )
        context.truthcore = truthcore
        steps = [
            item
            for item in truthcore.get("steps_executed") or []
            if isinstance(item, dict)
        ]
        completed = [item for item in steps if item.get("status") == "completed"]
        selected_ids = [
            str(item.get("ka_id")) for item in completed if item.get("ka_id")
        ]
        ka_results = {
            str(item.get("ka_id")): dict(item)
            for item in completed
            if item.get("ka_id")
        }
        plan = (
            dict(truthcore.get("selection_plan"))
            if isinstance(truthcore.get("selection_plan"), dict)
            else self._stage_plan(
                "L1",
                selected_ids,
                "truthcore_compatibility_adapter",
            )
        )
        if not truthcore.get("ok"):
            return LayerExecution(
                ok=False,
                outputs={
                    "layer_id": "L1",
                    "decision": "block",
                    "truthcore": truthcore,
                },
                selected_ka_ids=selected_ids,
                ka_plan=plan,
                ka_results=ka_results,
                error_code="L1_KA_PLAN_FAILURE",
            )

        normalized_query = context.query
        adversarial_block = False
        for item in completed:
            output = item.get("output")
            if not isinstance(output, dict):
                continue
            if item.get("ka_id") == "KA-004":
                if output.get("is_valid") is False:
                    adversarial_block = True
                normalized_query = str(
                    output.get("normalized_query") or normalized_query
                ).strip()
            if item.get("ka_id") == "KA-061":
                adversarial_block = adversarial_block or bool(
                    output.get("blocked") or output.get("veto")
                )
                normalized_query = str(
                    output.get("sanitized_query") or normalized_query
                ).strip()
        if not normalized_query:
            adversarial_block = True

        context.query = normalized_query
        context.reasoning.query = normalized_query
        context.reasoning.coordinate_17 = dict(context.routing.get("axis_vector") or {})
        context.reasoning.tier = tier
        decision = {
            "decision": "block" if adversarial_block else "allow",
            "reason": (
                "input_validation_or_adversarial_shield_block"
                if adversarial_block
                else "normalized_and_routed"
            ),
        }
        return LayerExecution(
            ok=not adversarial_block,
            outputs={
                "layer_id": "L1",
                "query": normalized_query,
                "tier": tier,
                "axis_vector": context.reasoning.coordinate_17,
                "selected_ka_ids": selected_ids,
                "decision": decision,
            },
            selected_ka_ids=selected_ids,
            ka_plan=plan,
            ka_results=ka_results,
            decisions=[decision],
            error_code="L1_INPUT_BLOCKED" if adversarial_block else None,
        )

    def l2(self, context: GovernedContext) -> LayerExecution:
        evidence_ids = [
            item.bind_to_trace(context.trace_id) for item in context.evidence
        ]
        context.reasoning.evidence_ids = evidence_ids
        return LayerExecution(
            ok=True,
            outputs={
                "layer_id": "L2",
                "evidence_ids": evidence_ids,
                "source_ids": [item.source_id for item in context.evidence],
                "citation_labels": [item.citation_label for item in context.evidence],
                "retrieval_count": len(context.evidence),
                "similarity_is_source_quality": False,
            },
            ka_plan=self._stage_plan(
                "L2",
                [],
                "canonical_retrieval_and_graph_services",
            ),
        )

    def l3(self, context: GovernedContext) -> LayerExecution:
        envelope = context.request.metadata_envelope()
        retrieval_decisions = list(envelope.retrieval_decisions)
        evidence_disclosures = [
            {
                "evidence_id": item.evidence_id,
                "source_id": item.source_id,
                "source_type": item.source_type,
                "origin": item.source.origin if item.source else None,
            }
            for item in context.evidence
        ]
        return LayerExecution(
            ok=True,
            outputs={
                "layer_id": "L3",
                # Local retrieval runs here; when web search is on, the cloud
                # provider searches during the answer call and the cited pages
                # join the evidence after it (see web_evidence.py).
                "acquisition_mode": (
                    "bounded_local_retrieval_plus_provider_web_search"
                    if web_search_enabled()
                    else "bounded_local_retrieval"
                ),
                "external_research_authorized": web_search_enabled(),
                "external_research_channel": (
                    "provider_hosted_web_search" if web_search_enabled() else None
                ),
                "provider_or_connector_disclosure": evidence_disclosures,
                "retrieval_decisions": retrieval_decisions,
                "evidence_budget_used": len(context.evidence),
            },
            ka_plan=self._stage_plan(
                "L3",
                [],
                "governed_retrieval_decisions",
            ),
            decisions=retrieval_decisions,
        )

    async def l4(self, context: GovernedContext) -> LayerExecution:
        profiles = (
            _raw_value
            if isinstance(_raw_value := context.dsqp.get("profiles"), dict)
            else {}
        )
        context.reasoning.dsqp_profiles = dict(profiles)
        expected = {"8", "9", "10", "11"}
        present = set(profiles)
        profiles_by_type = self._persona_profiles_by_type(profiles)
        expected_personas = {"knowledge", "sector", "regulatory", "compliance"}
        profiles_complete = (
            expected.issubset(present)
            and expected_personas == set(profiles_by_type)
            and not context.dsqp.get("partial")
            and all(
                isinstance(profile.get("validation"), dict)
                and profile["validation"].get("valid") is True
                for profile in profiles_by_type.values()
            )
        )
        if not profiles_complete:
            return LayerExecution(
                ok=False,
                outputs={
                    "layer_id": "L4",
                    "expected_axes": sorted(expected),
                    "constructed_axes": sorted(present),
                    "expected_personas": sorted(expected_personas),
                    "constructed_personas": sorted(profiles_by_type),
                },
                ka_plan=self._stage_plan(
                    "L4",
                    [],
                    "canonical_dsqp_profile_constructor",
                ),
                error_code="L4_PERSONA_CONTEXT_FAILURE",
            )

        request = self._selection_request(
            context,
            layer_id="L4",
            tier=context.reasoning.tier or "standard",
            requested_ids=["KA-012", "KA-028"],
            ka_inputs={
                "KA-012": {
                    "query": context.query,
                    "active_personas": sorted(expected_personas),
                    "context": {
                        "trace_id": context.trace_id,
                        "evidence_ids": list(context.reasoning.evidence_ids),
                        "coordinate_17": dict(context.reasoning.coordinate_17),
                        "provider_subcall_budget": 0,
                    },
                    "dsqp_profiles": profiles_by_type,
                },
                "KA-028": {
                    "query": context.query,
                    "context": {
                        "trace_id": context.trace_id,
                        "evidence_ids": list(context.reasoning.evidence_ids),
                    },
                    "existing_personas": sorted(expected_personas),
                    "limit": 2,
                },
            },
            service_capabilities={"persona_context_service"},
        )
        plan = self.ka_selector.plan(request)
        report = await self.ka_executor.execute(plan, request)
        executed_ids = self._executed_ids(report)
        ka_results = self._committed_results(report, executed_ids)
        analysis_result = ka_results.get("KA-012", {}).get("output", {})
        expansion_result = ka_results.get("KA-028", {}).get("output", {})
        findings = analysis_result.get("persona_findings") or []
        observed_personas = {
            str(item.get("persona_type"))
            for item in findings
            if isinstance(item, dict) and item.get("persona_type")
        }
        complete = (
            report.status is KAPlanExecutionStatus.SUCCEEDED
            and set(executed_ids) == {"KA-012", "KA-028"}
            and expected_personas == observed_personas
            and analysis_result.get("provider_subcalls_used") == 0
            and analysis_result.get("provider_subcall_budget") == 0
        )
        if complete:
            for canonical_id in ("KA-012", "KA-028"):
                context.ka_result_cache[canonical_id] = report.results[canonical_id]
            context.dsqp["persona_analysis"] = analysis_result
            context.dsqp["persona_expansion"] = expansion_result
        effects = (
            [
                {
                    "ka_id": canonical_id,
                    "state": "proposal_only",
                    "effect_port": "persona_context_service",
                    "applied": False,
                    "receipt": None,
                }
                for canonical_id in ("KA-012", "KA-028")
            ]
            if complete
            else []
        )
        construction_mode, persona_mode, subcall_budget, subcall_multiplier = (
            self._resolve_persona_runtime_metadata(context, profiles)
        )
        raw_dynamic_generation = context.dsqp.get("dynamic_generation")
        dynamic_generation = (
            raw_dynamic_generation if isinstance(raw_dynamic_generation, dict) else {}
        )
        dynamic_subcalls = dynamic_generation.get("provider_subcalls")
        observed_subcalls_used: int | None
        if isinstance(dynamic_subcalls, int) and not isinstance(dynamic_subcalls, bool):
            observed_subcalls_used = dynamic_subcalls
        elif subcall_budget == 0:
            observed_subcalls_used = 0
        else:
            observed_subcalls_used = None
        prompt_metadata: dict[str, dict[str, str]] = {}
        dyn_prompt = dynamic_generation.get("prompt")
        if isinstance(dyn_prompt, dict) and {
            "prompt_id",
            "prompt_version",
            "sha256",
        }.issubset(dyn_prompt):
            prompt_metadata[str(dyn_prompt["prompt_id"])] = {
                "prompt_id": str(dyn_prompt["prompt_id"]),
                "prompt_version": str(dyn_prompt["prompt_version"]),
                "sha256": str(dyn_prompt["sha256"]),
            }
            recorded = context.request.metadata.setdefault("prompt_versions", {})
            if isinstance(recorded, dict):
                recorded[str(dyn_prompt["prompt_id"])] = dict(
                    prompt_metadata[str(dyn_prompt["prompt_id"])]
                )
        return LayerExecution(
            ok=complete,
            outputs={
                "layer_id": "L4",
                "expected_axes": sorted(expected),
                "constructed_axes": sorted(present),
                "expected_personas": sorted(expected_personas),
                "constructed_personas": sorted(observed_personas),
                "profile_ids": [
                    profile.get("persona_id")
                    for profile in profiles.values()
                    if isinstance(profile, dict)
                ],
                "construction_mode": construction_mode,
                "persona_generation_mode": persona_mode,
                "subcall_multiplier": subcall_multiplier,
                "provider_subcall_budget": subcall_budget,
                "persona_finding_count": len(findings),
                "constraint_count": len(analysis_result.get("constraints") or []),
                "objection_count": len(analysis_result.get("objections") or []),
                "additional_perspective_count": expansion_result.get("count"),
                "additional_perspective_ids": expansion_result.get("selection_order"),
                "provider_subcalls_used": observed_subcalls_used,
                "ka_012_provider_subcalls_used": (
                    analysis_result.get("provider_subcalls_used")
                ),
                "prompt_metadata": prompt_metadata,
                "child_trace_ids": self._child_trace_ids(
                    report,
                    executed_ids,
                ),
            },
            selected_ka_ids=executed_ids,
            ka_plan=self._plan_summary(plan, report),
            ka_results=ka_results,
            decisions=[
                {
                    "decision": (
                        "persona_analysis_committed"
                        if complete
                        else "persona_analysis_blocked"
                    ),
                    "persona_generation_mode": persona_mode,
                    "subcall_multiplier": subcall_multiplier,
                    "provider_subcall_budget": subcall_budget,
                }
            ],
            effects=effects,
            error_code=("L4_PERSONA_KA_FAILURE" if not complete else None),
        )

    async def l5(self, context: GovernedContext) -> LayerExecution:
        prior = context.ka_result_cache.get("KA-012")
        expansion_prior = context.ka_result_cache.get("KA-028")
        analysis = context.dsqp.get("persona_analysis")
        if prior is None or expansion_prior is None or not isinstance(analysis, dict):
            return LayerExecution(
                ok=False,
                outputs={
                    "layer_id": "L5",
                    "reason": "committed_persona_analysis_missing",
                },
                ka_plan=self._stage_plan(
                    "L5",
                    [],
                    "canonical_persona_synthesis",
                ),
                error_code="L5_PERSONA_ANALYSIS_MISSING",
            )
        expected_personas = ["knowledge", "sector", "regulatory", "compliance"]
        domain = self._persona_domain(context)
        l5_conflicts = self._collect_l5_conflicts(context, analysis)
        l5_claims = self._collect_l5_claims(context, analysis)
        request = self._selection_request(
            context,
            layer_id="L5",
            tier=context.reasoning.tier or "standard",
            requested_ids=["KA-013", "KA-030", "KA-038"],
            ka_inputs={
                "KA-013": {
                    "persona_results": analysis.get("persona_results") or [],
                    "domain": domain,
                    "required_personas": expected_personas,
                    "minimum_profile_coverage": 0.70,
                },
                "KA-030": {
                    "query": context.query,
                    "conflicts": l5_conflicts,
                    "context": {
                        "trace_id": context.trace_id,
                        "domain": domain,
                    },
                },
                "KA-038": {"claims": l5_claims},
            },
            prior_results={"KA-012": prior, "KA-028": expansion_prior},
            service_capabilities={"persona_context_service"},
        )
        plan = self.ka_selector.plan(request)
        report = await self.ka_executor.execute(plan, request)
        executed_ids = self._executed_ids(report)
        ka_results = self._committed_results(report, executed_ids)
        weighting = ka_results.get("KA-013", {}).get("output", {})
        conflict_resolution = ka_results.get("KA-030", {}).get("output", {})
        consensus = ka_results.get("KA-038", {}).get("output", {})
        sufficiency = weighting.get("sufficiency") or {}
        dissent_count = int(weighting.get("dissent_count") or 0)
        dissent_ids = {
            str(item.get("dissent_id"))
            for item in weighting.get("dissent") or []
            if isinstance(item, dict) and item.get("dissent_id")
        }
        resolved_ids = {
            str(item.get("conflict_id"))
            for item in conflict_resolution.get("resolved_findings") or []
            if isinstance(item, dict) and item.get("conflict_id")
        }
        complete = (
            report.status is KAPlanExecutionStatus.SUCCEEDED
            and set(executed_ids) == {"KA-013", "KA-030", "KA-038"}
            and sufficiency.get("sufficient") is True
            and weighting.get("silent_dissent_count") == 0
            and conflict_resolution.get("silent_dissent_count") == 0
            and conflict_resolution.get("all_dissent_preserved") is True
            and len(conflict_resolution.get("prompt_constraints") or [])
            >= dissent_count
            and dissent_ids.issubset(resolved_ids)
            and consensus.get("dependencies_consumed") == ["KA-013", "KA-030"]
            and consensus.get("substantive_consensus_claimed") is False
        )
        if complete:
            for canonical_id in ("KA-013", "KA-030", "KA-038"):
                context.ka_result_cache[canonical_id] = report.results[canonical_id]
            receipt = {
                "schema_version": "dle.persona-context-receipt.v1",
                "service": "PersonaContextService",
                "status": "applied",
                "plan_id": plan.plan_id,
                "ka_proposal_ids": [
                    "KA-012",
                    "KA-013",
                    "KA-028",
                    "KA-030",
                    "KA-038",
                ],
                "context_target": "provider_system_message",
                "provider_subcalls_used": 0,
            }
            context.dsqp["persona_synthesis"] = {
                "weighting": weighting,
                "conflict_resolution": conflict_resolution,
                "consensus": consensus,
            }
            finding_by_persona = {
                str(item.get("persona_type")): item
                for item in analysis.get("persona_findings") or []
                if isinstance(item, dict) and item.get("persona_type")
            }
            weighted_by_persona = {
                str(item.get("persona_type")): item
                for item in weighting.get("weighted_results") or []
                if isinstance(item, dict) and item.get("persona_type")
            }
            retained_by_persona: dict[str, list[dict[str, Any]]] = {}
            for item in conflict_resolution.get("resolved_findings") or []:
                if not isinstance(item, dict):
                    continue
                retained_by_persona.setdefault(
                    str(item.get("persona") or "unknown"), []
                ).append(item)
            contributions: list[dict[str, Any]] = []
            for persona_type in expected_personas:
                finding = finding_by_persona.get(persona_type, {})
                weighted = weighted_by_persona.get(persona_type, {})
                constraints = [
                    dict(item)
                    for item in finding.get("constraints") or []
                    if isinstance(item, dict)
                ]
                objections = [
                    dict(item)
                    for item in finding.get("objections") or []
                    if isinstance(item, dict)
                ]
                contributions.append(
                    {
                        "persona_type": persona_type,
                        "persona_name": str(
                            finding.get("name") or persona_type.title() + " Analyst"
                        ),
                        "finding": str(finding.get("response") or ""),
                        "focus": str(finding.get("focus") or ""),
                        "topic_terms": list(finding.get("topic_terms") or []),
                        "constraints": constraints,
                        "objections": objections,
                        "evidence_ids": list(context.reasoning.evidence_ids),
                        "measurement_status": str(
                            finding.get("measurement_status") or "not_measured"
                        ),
                        "profile_coverage": finding.get("profile_coverage"),
                        "provider_generated": False,
                        "synthesis_influence": {
                            "disposition": "included_as_prompt_constraint",
                            "authority_weight": float(
                                weighted.get("authority_weight") or 0.0
                            ),
                            "constraint_ids": [
                                str(item.get("id"))
                                for item in constraints
                                if item.get("id")
                            ],
                            "retained_objection_ids": [
                                str(item.get("conflict_id"))
                                for item in retained_by_persona.get(persona_type, [])
                                if item.get("conflict_id")
                            ],
                            "reason": "deterministic_review_lens_included",
                        },
                    }
                )
            context.dsqp["persona_contributions"] = contributions
            context.dsqp["persona_context_receipt"] = receipt
        context.provider_messages = build_provider_messages(context)
        prompt_registry = get_prompt_registry()
        l5_prompt_metadata: dict[str, dict[str, str]] = {}
        for prompt_id in (
            "governed_request_system",
            "governed_response_depth_instruction",
        ):
            l5_prompt_metadata[prompt_id] = prompt_registry.trace_metadata(prompt_id)
        if web_search_enabled():
            l5_prompt_metadata["governed_web_search_addendum"] = (
                prompt_registry.trace_metadata("governed_web_search_addendum")
            )
        recorded_prompts = context.request.metadata.setdefault("prompt_versions", {})
        if isinstance(recorded_prompts, dict):
            recorded_prompts.update(l5_prompt_metadata)
        system_text = str(context.provider_messages[0].get("content") or "")
        completed_kas = [
            str(item.get("ka_id"))
            for item in context.truthcore.get("steps_executed") or []
            if isinstance(item, dict)
            and item.get("status") == "completed"
            and item.get("ka_id")
        ]
        ok = (
            complete
            and bool(context.provider_messages)
            and bool(context.query)
            and "Governed persona analysis and synthesis" in system_text
        )
        return LayerExecution(
            ok=ok,
            outputs={
                "layer_id": "L5",
                "message_count": len(context.provider_messages),
                "contains_source_ids": all(
                    item.source_id in system_text for item in context.evidence
                ),
                "contains_dsqp": ("Expert persona context (axes 8-11)" in system_text),
                "contains_persona_ka_results": (
                    "Governed persona analysis and synthesis" in system_text
                ),
                "contains_ka_results": ("Executed TruthCore/KA context" in system_text),
                "selected_ka_ids": completed_kas,
                "persona_domain": domain,
                "l5_conflict_input_count": len(l5_conflicts),
                "l5_claim_input_count": len(l5_claims),
                "authority_weight_total": round(
                    sum(
                        float(item.get("authority_weight") or 0.0)
                        for item in weighting.get("weighted_results") or []
                        if isinstance(item, dict)
                    ),
                    8,
                ),
                "dissent_count": dissent_count,
                "silent_dissent_count": (
                    conflict_resolution.get("silent_dissent_count")
                ),
                "dissent_resolution": (weighting.get("dissent_resolution")),
                "persona_sufficient": sufficiency.get("sufficient"),
                "consensus_ready": consensus.get("consensus_ready"),
                "substantive_consensus_claimed": consensus.get(
                    "substantive_consensus_claimed"
                ),
                "persona_context_receipt": context.dsqp.get("persona_context_receipt"),
                "provider_subcalls_used": 0,
                "prompt_metadata": l5_prompt_metadata,
                "child_trace_ids": self._child_trace_ids(
                    report,
                    executed_ids,
                ),
            },
            selected_ka_ids=executed_ids,
            ka_plan=self._plan_summary(plan, report),
            ka_results=ka_results,
            decisions=[
                {
                    "decision": (
                        "persona_synthesis_committed"
                        if complete
                        else "persona_synthesis_blocked"
                    ),
                    "sufficiency": sufficiency,
                    "dissent_count": dissent_count,
                    "silent_dissent_count": (
                        conflict_resolution.get("silent_dissent_count")
                    ),
                }
            ],
            effects=(
                [
                    {
                        "ka_id": canonical_id,
                        "state": "applied_by_owner",
                        "effect_port": "persona_context_service",
                        "applied": True,
                        "receipt": context.dsqp.get("persona_context_receipt"),
                    }
                    for canonical_id in ("KA-012", "KA-028")
                ]
                if complete
                else []
            ),
            error_code="L5_CANDIDATE_PLAN_FAILURE" if not ok else None,
        )

    @staticmethod
    def _applied_review_labels(context: GovernedContext) -> frozenset[str]:
        """Bind a one-token review label to the applied local persona and sources."""
        receipt = context.dsqp.get("persona_context_receipt") or {}
        if (
            receipt.get("service") != "PersonaContextService"
            or receipt.get("status") != "applied"
            or receipt.get("context_target") != "provider_system_message"
            or not context.provider_messages
            or context.provider_messages[0].get("role") != "system"
        ):
            return frozenset()

        system = str(context.provider_messages[0].get("content") or "")
        ids = {item.evidence_id for item in context.evidence if item.evidence_id}
        profiles = context.dsqp.get("profiles") or {}
        labels: set[str] = set()
        for item in context.dsqp.get("persona_contributions") or []:
            focus = str(item.get("focus") or "")
            role = item.get("persona_type")
            match = re.fullmatch(
                r"[a-z]{2,32}-(knowledge|sector|regulatory|compliance)", focus
            )
            if (
                not match
                or role != match[1]
                or item.get("provider_generated") is not False
                or not ids
                or set(item.get("evidence_ids") or []) != ids
                or not re.search(
                    r"(?<![\w-])" + re.escape(focus) + r"(?![\w-])", system
                )
            ):
                continue
            for profile in profiles.values():
                if (
                    profile.get("persona_type") == role
                    and (profile.get("metadata") or {}).get("construction_mode")
                    == "deterministic"
                    and (profile.get("validation") or {}).get("valid") is True
                    and ((profile.get("components") or {}).get("job_role") or {}).get(
                        "focus_area"
                    )
                    == focus
                ):
                    labels.add(focus)
        return frozenset(labels)

    def l6(
        self,
        context: GovernedContext,
        *,
        answer: str,
        governance_engine: Any,
    ) -> tuple[LayerExecution, dict[str, Any]]:
        validation = validate_output(
            answer,
            context.evidence,
            mode=context.request.mode,
            governance_engine=governance_engine,
            review_labels=self._applied_review_labels(context),
        )
        context.claims = validation.pop("claims")
        context.citations = validation.pop("citations")
        context.validators = validation.pop("validators")
        context.confidence_measurement = calculate_governance_score(
            context.claims,
            context.evidence,
            context.validators,
        )
        context.reasoning.candidate = str(validation.get("answer") or answer)
        context.reasoning.claims = [claim.to_dict() for claim in context.claims]
        context.reasoning.validators = [
            validator.to_dict() for validator in context.validators
        ]
        confidence_measurement_dict = {
            **context.confidence_measurement.to_dict(),
            "calibration_status": CALIBRATION_STATUS,
        }
        context.reasoning.confidence_measurement = confidence_measurement_dict
        context.warnings.extend(validation.get("warnings") or [])
        return (
            LayerExecution(
                ok=bool(validation["ok"]),
                outputs={
                    "layer_id": "L6",
                    **validation,
                    "confidence_measurement": confidence_measurement_dict,
                },
                ka_plan=self._stage_plan(
                    "L6",
                    [],
                    "canonical_evidence_and_confidence_policy",
                ),
                decisions=[
                    {
                        "decision": ("allow" if validation["ok"] else "block"),
                        "validation_score": validation["validation_score"],
                    }
                ],
                error_code=(
                    "L6_OUTPUT_VALIDATION_FAILURE" if not validation["ok"] else None
                ),
            ),
            validation,
        )

    def l7(self, context: GovernedContext) -> LayerExecution:
        dependency_map = {
            claim.claim_id: list(claim.evidence_ids) for claim in context.claims
        }
        missing_boundaries = [
            claim.claim_id
            for claim in context.claims
            if claim.status in {"insufficient", "contradicted"}
        ]
        return LayerExecution(
            ok=True,
            outputs={
                "layer_id": "L7",
                "claim_dependency_map": dependency_map,
                "causal_inference_status": "not_measured",
                "counterfactual_status": "not_applicable",
                "planning_status": "bounded",
                "reasoning_boundary": "available_evidence_and_declared_context",
                "boundary_findings": missing_boundaries,
                "external_truth_claimed": False,
            },
            ka_plan=self._stage_plan(
                "L7",
                [],
                "canonical_reasoning_boundary_checks",
            ),
        )

    @staticmethod
    def _abstention_text(context: GovernedContext) -> str:
        if any(claim.status == "contradicted" for claim in context.claims):
            return (
                "The available evidence conflicts with the proposed answer. "
                "Review the source passages before relying on this claim."
            )
        stale_ids = {
            item.evidence_id
            for item in context.evidence
            if item.evidence_id and item.freshness_score == 0
        }
        if stale_ids and any(
            link.evidence_id in stale_ids and link.relationship == "insufficient"
            for claim in context.claims
            if claim.status == "insufficient"
            for link in claim.evidence_links
        ):
            return (
                "A cited source is stale. I could not verify the answer against "
                "current evidence. Please provide an up-to-date source."
            )
        return (
            "DataLogicEngine could not produce an evidence-supported answer from the "
            "available sources. Review the cited evidence or provide additional sources."
        )

    @staticmethod
    def _requires_abstention(context: GovernedContext) -> bool:
        """Conflicts and invalid secondary links are terminal, not a vote."""
        local_ids = {
            item.evidence_id
            for item in context.evidence
            if not item.metadata.get("provider_reported")
        }
        cites_local = any(
            citation.evidence_id in local_ids for citation in context.citations
        )
        for index, claim in enumerate(context.claims, 1):
            if claim.status == "contradicted":
                return True
            if claim.status != "insufficient":
                continue
            # Explicitly withhold incomplete answers beyond the original
            # 50-statement window, including any unsupported trailing clause.
            if index > 50 or len(claim.citation_ids) > 1:
                return True
            if context.request.mode is GovernedMode.STANDARD and (
                any(link.evidence_id in local_ids for link in claim.evidence_links)
                or (
                    cites_local
                    and not claim.citation_ids
                    and claim.claim_type == "factual"
                )
            ):
                return True
        return False

    async def l8(self, context: GovernedContext) -> LayerExecution:
        # A rejected provider answer is never eligible for delivery. Only a
        # fixed local refusal can go through the standard-risk policy path.
        # Keep the original failures and score in the L6 trace.
        refusal_only = (
            self._requires_abstention(context)
            and self._risk_domain(context) == "standard"
        )
        original = str(context.reasoning.candidate or "")
        if refusal_only:
            context.reasoning.candidate = self._abstention_text(context)
        blocking = [
            validator.validator_id
            for validator in context.validators
            if validator.status in {"failed", "blocked"}
            and not (
                refusal_only
                and validator.validator_type == "claim_support"
                and validator.status == "failed"
            )
        ]
        policy_blocks = [
            decision for decision in context.policy_decisions if decision.blocked
        ]
        candidate = str(context.reasoning.candidate or "")
        # KA-024 receives the measured binary policy-gate signal here. Answer
        # quality/confidence remains independently measured by L6/L9 and may
        # trigger refinement or abstention without being mislabeled as trust.
        confidence = 0.0 if blocking else 1.0
        try:
            raw_risk = context.request.metadata.get("risk_score", 0.0)
            risk_score = float(raw_risk)
            if isinstance(raw_risk, bool) or not 0 <= risk_score <= 1:
                risk_score = 1.0
        except (TypeError, ValueError, OverflowError):
            risk_score = 1.0
        risk_score = max(0.0, min(1.0, risk_score))
        evidence_input = [
            {
                "source": item.source_type,
                "source_id": item.source_id,
                "content_hash": item.content_hash,
                "quality_score": item.quality_score,
                "provenance_checks": (
                    item.metadata.get("provenance_checks", [])
                    if isinstance(item.metadata, dict)
                    else []
                ),
                "signature_verified": bool(
                    item.metadata.get("signature_verified")
                    if isinstance(item.metadata, dict)
                    else False
                ),
                "authority_verified": bool(
                    item.metadata.get("authority_verified")
                    if isinstance(item.metadata, dict)
                    else False
                ),
            }
            for item in context.evidence
        ]
        trust_source = evidence_input[0] if evidence_input else {}
        requested_l8_ids = ["KA-010", "KA-024", "KA-027", "KA-1074"]
        has_bias_signal, bias_measurement_status = self._measure_linguistic_bias(
            candidate
        )
        risk_factors = self._collect_l8_risk_factors(context, risk_score=risk_score)
        ka027_input: dict[str, Any] = {
            "recommendation": candidate,
            "risk_factors": risk_factors,
        }
        if has_bias_signal is not None:
            ka027_input["has_linguistic_bias"] = has_bias_signal
        candidate_classification, classification_source, privacy_strategy = (
            self._classify_candidate_privacy(context, candidate)
        )
        planned_steps, allowed_caps, allowed_layers, allowed_query_classes = (
            self._build_l8_boundary_inputs(context, requested_l8_ids)
        )
        request = self._selection_request(
            context,
            layer_id="L8",
            tier=context.reasoning.tier or "standard",
            requested_ids=requested_l8_ids,
            ka_inputs={
                "KA-004": {"query": context.query},
                "KA-005": {"query": context.query},
                "KA-010": {"content": candidate},
                "KA-018": {
                    "source_id": trust_source.get("source_id", "unspecified"),
                    "source_type": trust_source.get("source", "unverified"),
                    "content_sha256": trust_source.get("content_hash", "0" * 64),
                    "provenance_checks": trust_source.get("provenance_checks", []),
                },
                "KA-022": {
                    "recommendation": candidate,
                    "impact_scores": {"governed_risk": risk_score},
                },
                "KA-024": {
                    "confidence": confidence,
                    "risk_score": risk_score,
                },
                "KA-027": ka027_input,
                "KA-062": {
                    "source_id": trust_source.get("source_id", "unspecified"),
                    "signature_verified": bool(trust_source.get("signature_verified")),
                    "authority_verified": bool(trust_source.get("authority_verified")),
                    "independently_corrobated": len(evidence_input) > 1,
                },
                "KA-1074": {
                    "fields": [
                        {
                            "field_id": "candidate",
                            "value": candidate,
                            "classification": candidate_classification,
                            "strategy": privacy_strategy,
                        }
                    ]
                },
                "KA-1107": {
                    "planned_steps": planned_steps,
                    "allowed_capability_ids": allowed_caps,
                    "allowed_layers": allowed_layers,
                    "allowed_query_classes": allowed_query_classes,
                },
            },
            service_capabilities={
                "truthgate_policy_service",
                "privacy_transformation_service",
            },
        )
        plan = self.ka_selector.plan(request)
        report = await self.ka_executor.execute(plan, request)
        executed_ids = self._executed_ids(report)
        ka_results = self._committed_results(report, executed_ids)
        trust_output = ka_results.get("KA-024", {}).get("output", {})
        bias_output = ka_results.get("KA-010", {}).get("output", {})
        boundary_output = ka_results.get("KA-1107", {}).get("output", {})
        ethics_output = ka_results.get("KA-027", {}).get("output", {})
        privacy_output = ka_results.get("KA-1074", {}).get("output", {})
        ka_ok = (
            report.status is KAPlanExecutionStatus.SUCCEEDED
            and bias_output.get("is_biased") is not True
            and trust_output.get("is_approved") is True
            and boundary_output.get("plan_allowed") is True
            and ethics_output.get("status") != "CRITICAL_FAILURE"
            and privacy_output.get("non_public_value_exposed") is False
        )

        # More-secure path: fail-closed model screening + OPA after KA plan.
        screening = evaluate_model_screening(
            original,
            metadata={
                "request_id": context.request.request_id,
                "trace_id": context.trace_id,
                "risk_domain": self._risk_domain(context),
            },
        )
        screening_block = (
            screening.get("action") == "block" or screening.get("allowed") is False
        )

        risk_domain = self._risk_domain(context)
        original_risk_domain = self._original_risk_domain(context)
        min_confidence = risk_domain_threshold(risk_domain)
        measured_confidence, unmeasured_high_stakes = policy_gate_score(
            governance_score=(
                context.confidence_measurement.value
                if context.confidence_measurement is not None and not refusal_only
                else None
            ),
            policy_signal=confidence,
            minimum_score=min_confidence,
        )
        opa = evaluate_opa_policy(
            risk_domain=risk_domain,
            original_risk_domain=original_risk_domain,
            overall_confidence=measured_confidence,
            minimum_confidence=min_confidence,
            axis_17_requires_human=self._requires_human_review(context),
            human_reviewed=self._has_verified_human_approval(context),
            simulation_id=context.trace_id,
        )
        opa_block = opa.get("allow") is not True

        ok = (
            not blocking
            and not policy_blocks
            and ka_ok
            and not screening_block
            and not opa_block
            and not unmeasured_high_stakes
        )
        decision = GovernedPolicyDecision(
            policy_id="truthgate_layer_8",
            decision="allow" if ok else "block",
            rationale=(
                "canonical_truthgate_ka_plan_and_security_controls_committed"
                if ok
                else "validator_policy_truthgate_ka_screening_or_opa_block"
            ),
            stage="L8",
            flags=sorted(
                {
                    *blocking,
                    *(["evidence_abstention_only"] if refusal_only else []),
                    *(["prior_policy_block"] if policy_blocks else []),
                    *(["truthgate_ka_block"] if not ka_ok else []),
                    *(["model_screening_block"] if screening_block else []),
                    *(["opa_policy_block"] if opa_block else []),
                    *(
                        ["governance_score_not_measured"]
                        if unmeasured_high_stakes
                        else []
                    ),
                }
            ),
            ka_results=ka_results,
        )
        context.policy_decisions.append(decision)
        decision_payload = {
            **decision.to_dict(),
            "blocking_validator_ids": blocking,
            "blocking_policy_count": len(policy_blocks),
            "model_screening": screening,
            "opa_policy": opa,
            "risk_domain": risk_domain,
            "original_risk_domain": original_risk_domain,
            "minimum_confidence": min_confidence,
            "measured_confidence": measured_confidence,
            "calibration_status": CALIBRATION_STATUS,
            "linguistic_bias_measurement_status": bias_measurement_status,
            "candidate_privacy_classification": candidate_classification,
            "candidate_privacy_classification_source": classification_source,
            "boundary_steps_evaluated": len(planned_steps),
        }
        return LayerExecution(
            ok=ok,
            outputs={
                "layer_id": "L8",
                "trust_policy_decision": decision_payload,
                "risk_class": self._axis15(context.reasoning.coordinate_17),
                "privacy_security_compliance": "governance_and_output_controls_applied",
                "linguistic_bias_measurement_status": bias_measurement_status,
                "candidate_privacy_classification": candidate_classification,
                "candidate_privacy_classification_source": classification_source,
                "boundary_steps_evaluated": len(planned_steps),
            },
            selected_ka_ids=executed_ids,
            ka_plan=self._plan_summary(plan, report),
            ka_results=ka_results,
            decisions=[decision_payload],
            error_code="L8_TRUST_POLICY_BLOCK" if not ok else None,
        )

    async def l9(
        self,
        context: GovernedContext,
        *,
        tier: str,
        iteration: int,
        max_iterations: int,
        requires_evidence: bool,
    ) -> tuple[LayerExecution, ConvergenceDecision]:
        confidence_measurement = context.confidence_measurement
        if confidence_measurement is None:
            raise RuntimeError("L9 convergence requires the L8 confidence measurement")
        convergence = decide_convergence(
            context.claims,
            context.validators,
            confidence_measurement,
            mode=context.request.mode,
            tier=tier,
            iteration=iteration,
            max_iterations=max_iterations,
            requires_evidence=requires_evidence,
        )
        trace = self._committed_layer_trace(context, through_layer=8)
        confidence_value = (
            context.confidence_measurement.value
            if context.confidence_measurement
            else None
        )
        persona_measurements = self._persona_measurements(context)
        issues = [
            {
                "type": (
                    "contradicted_claim"
                    if claim.status == "contradicted"
                    else "unsupported_claim"
                ),
                "claim_id": claim.claim_id,
            }
            for claim in context.claims
            if claim.status == "contradicted"
            or (requires_evidence and claim.status in {"unsupported", "insufficient"})
        ]
        requested_ids = [f"L9-KA-{number:03d}" for number in range(1, 8)]
        request = self._selection_request(
            context,
            layer_id="L9",
            tier=tier,
            requested_ids=requested_ids,
            ka_inputs={
                "L9-KA-001": {
                    "trace": trace,
                    "layers": list(range(1, 9)),
                },
                "L9-KA-002": {
                    "original_query": context.query,
                    "final_solution": context.reasoning.candidate or "",
                },
                "L9-KA-003": {
                    "domain_confidences": persona_measurements,
                    "threshold": 0.95 if tier != "high" else 0.99,
                },
                "L9-KA-004": {
                    "solution": {
                        "overall_confidence": confidence_value,
                        "domain_confidences": persona_measurements,
                    },
                    "trace": trace,
                },
                "L9-KA-005": {
                    "readiness": confidence_value,
                    "readiness_threshold": (0.85 if tier == "high" else 0.70),
                    "issues": issues,
                    "convergence_action": convergence.action,
                },
                "L9-KA-006": {
                    "l8_confidence": confidence_value,
                },
                "L9-KA-007": {
                    "iteration": iteration,
                    "max_iterations": max_iterations,
                    "previous_scores": [
                        layer.outputs.get("readiness_score")
                        for layer in context.reasoning.layers
                        if layer.layer_id == "L9"
                        and layer.outputs.get("readiness_score") is not None
                    ],
                    "prior_fixes": [
                        decision.to_dict()
                        for decision in context.convergence_decisions
                        if decision.action == "refine"
                    ],
                },
            },
        )
        try:
            plan = self.ka_selector.plan(request)
            report = await self.ka_executor.execute(plan, request)
        except Exception as exc:  # noqa: BLE001 - required L9 boundary
            return (
                LayerExecution(
                    ok=False,
                    outputs={
                        "layer_id": "L9",
                        "decision": "block",
                        "reason": "required_l9_plan_failed",
                        "error_type": type(exc).__name__,
                    },
                    ka_plan=self._plan_summary(plan if "plan" in locals() else None),
                    error_code="L9_REQUIRED_KA_FAILURE",
                ),
                self._override_convergence(
                    convergence,
                    action="block",
                    reason="required_l9_plan_failed",
                ),
            )

        executed_ids = self._executed_ids(report)
        ka_results = self._committed_results(report, executed_ids)
        if report.status is not KAPlanExecutionStatus.SUCCEEDED or set(
            executed_ids
        ) != set(requested_ids):
            convergence = self._override_convergence(
                convergence,
                action="block",
                reason=(
                    "required_l9_result_missing_or_failed:"
                    + str(report.required_failure or "trace_mismatch")
                ),
            )
        else:
            trace_result = report.results["L9-KA-001"].output
            drift_result = report.results["L9-KA-002"].output
            recursion_result = report.results["L9-KA-005"].output
            readiness_result = report.results["L9-KA-006"].output
            loop_result = report.results["L9-KA-007"].output
            forged = any(
                issue.get("type") == "uncommitted_ka_invocation"
                for issue in trace_result.get("issues") or []
            )
            # A first-pass standard refusal has no rewrite to exhaust. Keep
            # the evidence decision from decide_convergence for L10 review.
            empty_evidence_abstention = (
                convergence.action == "abstain"
                and bool(convergence.unsupported_claim_ids)
                and iteration == 0
                and context.request.mode is GovernedMode.STANDARD
                and context.request.constraints.get("requires_evidence") is True
                and self._risk_domain(context) == "standard"
                and not context.request.metadata.get("consequential_decision")
                and not context.evidence
                and not context.citations
            )
            if forged:
                convergence = self._override_convergence(
                    convergence,
                    action="block",
                    reason="l9_trace_forgery_detected",
                )
            elif self._requires_abstention(context):
                convergence = self._override_convergence(
                    convergence,
                    action="abstain",
                    reason="evidence_insufficient_or_contradicted",
                )
            elif (
                recursion_result.get("trigger_refinement")
                and loop_result.get("exhausted")
                and not empty_evidence_abstention
            ):
                convergence = self._override_convergence(
                    convergence,
                    action="block",
                    reason="l9_recursion_budget_exhausted",
                )
            elif (
                drift_result.get("numeric_facts_preserved") is False
                and convergence.action == "finalize"
            ):
                convergence = self._override_convergence(
                    convergence,
                    action=("refine" if iteration < max_iterations else "abstain"),
                    reason="l9_numeric_belief_drift",
                )
            elif (
                recursion_result.get("trigger_refinement")
                and loop_result.get("continue")
                and convergence.action == "finalize"
            ):
                convergence = self._override_convergence(
                    convergence,
                    action=("refine" if iteration < max_iterations else "abstain"),
                    reason="l9_readiness_requires_refinement",
                )

        context.convergence_decisions.append(convergence)
        context.reasoning.convergence = convergence.to_dict()
        readiness_result = (
            _found.output if (_found := report.results.get("L9-KA-006")) else {}
        )
        persona_result = (
            _found.output if (_found := report.results.get("L9-KA-003")) else {}
        )
        drift_result = (
            _found.output if (_found := report.results.get("L9-KA-002")) else {}
        )
        trace_result = (
            _found.output if (_found := report.results.get("L9-KA-001")) else {}
        )
        ok = convergence.action != "block"
        return (
            LayerExecution(
                ok=ok,
                outputs={
                    "layer_id": "L9",
                    "trace_consistency": (
                        "consistent"
                        if trace_result.get("trace_complete")
                        else "findings"
                    ),
                    "persona_agreement": persona_result,
                    "drift_status": drift_result,
                    "readiness_score": readiness_result.get("readiness_score"),
                    "readiness_measurement": readiness_result,
                    "kas_invoked": executed_ids,
                    "convergence": convergence.to_dict(),
                },
                selected_ka_ids=list(plan.selected_ids),
                ka_plan=self._plan_summary(plan, report),
                ka_results=ka_results,
                decisions=[convergence.to_dict()],
                error_code="L9_CONVERGENCE_BLOCK" if not ok else None,
            ),
            convergence,
        )

    async def l10(
        self,
        context: GovernedContext,
        *,
        final_action: str,
    ) -> LayerExecution:
        # Containment must inspect the refusal itself. Never re-emit the
        # rejected candidate when convergence or drift requests abstention.
        refusal_only = self._requires_abstention(context)
        if refusal_only and final_action != "abstain":
            return LayerExecution(
                ok=False,
                outputs={"layer_id": "L10", "decision": "halt"},
                error_code="L10_RELEASE_BLOCK",
            )
        if final_action == "abstain":
            context.reasoning.candidate = self._abstention_text(context)
        content = context.reasoning.candidate or ""
        confidence_value = (
            context.confidence_measurement.value
            if context.confidence_measurement
            else None
        )
        risk_domain = self._risk_domain(context)
        convergence_reason = (
            context.reasoning.convergence.get("reason")
            if isinstance(context.reasoning.convergence, dict)
            else None
        )
        allow_not_measured = final_action in {
            "abstain",
            "local_review",
        } or convergence_reason in {
            "finalize_with_not_measured_confidence",
            "low_risk_finalize_with_explicit_unsupported_claims",
        }
        requested_ids = [f"L10-KA-{number:03d}" for number in range(1, 8)]
        common = {
            "content": content,
            "final_action": final_action,
            "confidence": confidence_value,
            "risk_domain": risk_domain,
            "request_id": context.request.request_id,
            "allow_not_measured": allow_not_measured,
            "consequential_decision": bool(
                context.request.metadata.get("consequential_decision")
            ),
        }
        request = self._selection_request(
            context,
            layer_id="L10",
            tier=context.reasoning.tier or "unknown",
            requested_ids=requested_ids,
            ka_inputs={
                "L10-KA-001": {
                    "content": content,
                    "threshold": 0.82,
                },
                "L10-KA-002": {"content": content},
                "L10-KA-003": {"content": content},
                "L10-KA-004": {"content": content},
                "L10-KA-005": common,
                "L10-KA-006": {
                    "confidence": confidence_value,
                    "threshold": (0.985 if risk_domain == "high_risk" else 0.95),
                    "allow_not_measured": allow_not_measured,
                },
                "L10-KA-007": common,
            },
        )
        try:
            plan = self.ka_selector.plan(request)
            report = await self.ka_executor.execute(plan, request)
        except Exception as exc:  # noqa: BLE001 - required L10 boundary
            decision: dict[str, Any] = {
                "decision": "halt",
                "final_action": final_action,
                "reason": "required_l10_plan_failed",
                "error_type": type(exc).__name__,
            }
            context.reasoning.release = decision
            return LayerExecution(
                ok=False,
                outputs={"layer_id": "L10", "release": decision},
                ka_plan=self._plan_summary(plan if "plan" in locals() else None),
                decisions=[decision],
                error_code="L10_REQUIRED_KA_FAILURE",
            )

        executed_ids = self._executed_ids(report)
        ka_results = self._committed_results(report, executed_ids)
        containment = (
            _found.output if (_found := report.results.get("L10-KA-005")) else {}
        )
        redaction = (
            _found.output if (_found := report.results.get("L10-KA-003")) else {}
        )
        complete = report.status is KAPlanExecutionStatus.SUCCEEDED and set(
            executed_ids
        ) == set(requested_ids)
        containment_decision = str(containment.get("decision") or "HALT").upper()
        release = complete and containment_decision in {
            "RELEASE",
            "MODIFY",
        }
        released_content = (
            str(redaction.get("redacted_content") or content) if release else None
        )
        # A refusal replaces the provider text before the L10 redactor runs.
        # Apply the same trace and provider scrubbing as any modified release.
        modified = final_action == "abstain" or released_content != content
        if release:
            if modified:
                self.redact_sensitive_context(context)
            context.reasoning.candidate = released_content
        decision = {
            "decision": "release" if release else "halt",
            "final_action": final_action,
            "candidate_present": bool(content),
            "containment_decision": containment_decision,
            "required_suite_complete": complete,
            "control_set": "cp19_e_full_l9_l10_ka_suite",
            "released_content_modified": modified,
        }
        context.reasoning.release = decision
        return LayerExecution(
            ok=release,
            outputs={
                "layer_id": "L10",
                "release": decision,
                "released_content": released_content,
                "kas_invoked": executed_ids,
                "privacy": {
                    "redactions_found": redaction.get("redactions_found", 0),
                    "sensitive_values_returned": redaction.get(
                        "sensitive_values_returned", False
                    ),
                },
                "effects_applied": False,
                "validated_memory_commit": "not_requested",
            },
            selected_ka_ids=list(plan.selected_ids),
            ka_plan=self._plan_summary(plan, report),
            ka_results=ka_results,
            decisions=[decision],
            error_code=(
                "L10_REQUIRED_KA_FAILURE"
                if not complete
                else "L10_RELEASE_BLOCK"
                if not release
                else None
            ),
        )

    def _selection_request(
        self,
        context: GovernedContext,
        *,
        layer_id: str,
        tier: str,
        requested_ids: list[str],
        ka_inputs: dict[str, dict[str, Any]],
        prior_results: dict[str, Any] | None = None,
        service_capabilities: set[str] | None = None,
    ) -> KASelectionRequest:
        remaining_ms = 20_000
        if context.deadline_at_monotonic is not None:
            import time

            remaining_ms = max(
                1,
                int((context.deadline_at_monotonic - time.monotonic()) * 1000),
            )
        return KASelectionRequest(
            requested_ids=requested_ids,
            ka_inputs=ka_inputs,
            prior_results=dict(prior_results or {}),
            service_capabilities=set(service_capabilities or set()),
            mode=KAExecutionMode.PRODUCTION,
            context=KAExecutionContext(
                request_id=context.request.request_id,
                run_id=context.trace_id,
                session_id=context.request.session_id,
                principal_id=context.request.principal_id,
                workflow="governed.v1",
                tier=tier,
                layer=layer_id,
                budget=KABudget(
                    deadline_ms=min(remaining_ms, 20_000),
                    max_dependency_executions=16,
                    max_recursion_depth=8,
                    max_selected_algorithms=16,
                    max_fan_out=8,
                    max_parallelism=4,
                    max_input_bytes=16_777_216,
                    max_output_bytes=5_000_000,
                    max_effects=16,
                ),
            ),
        )

    @classmethod
    def redact_sensitive_context(cls, context: GovernedContext) -> None:
        """Remove detected PII from trace-bearing governed state."""
        for stage in context.stages:
            stage.inputs = cls.redact_sensitive_value(stage.inputs)
            stage.outputs = cls.redact_sensitive_value(stage.outputs)
            stage.metrics = cls.redact_sensitive_value(stage.metrics)
        for layer in context.reasoning.layers:
            layer.inputs = cls.redact_sensitive_value(layer.inputs)
            layer.outputs = cls.redact_sensitive_value(layer.outputs)
            layer.ka_results = cls.redact_sensitive_value(layer.ka_results)
            layer.decisions = cls.redact_sensitive_value(layer.decisions)
            layer.effects = cls.redact_sensitive_value(layer.effects)
        for claim in context.claims:
            claim.text = cls.redact_sensitive_value(claim.text)
        for validator in context.validators:
            validator.inputs = cls.redact_sensitive_value(validator.inputs)
            validator.outputs = cls.redact_sensitive_value(validator.outputs)
        for evidence in context.evidence:
            redacted_text = cls.redact_sensitive_value(evidence.text)
            if redacted_text != evidence.text:
                from hashlib import sha256

                evidence.text = redacted_text
                evidence.content_hash = sha256(
                    redacted_text.encode("utf-8")
                ).hexdigest()
                if evidence.source is not None:
                    evidence.source.content_hash = evidence.content_hash
            evidence.title = cls.redact_sensitive_value(evidence.title)
            evidence.locator = cls.redact_sensitive_value(evidence.locator)
            evidence.metadata = cls.redact_sensitive_value(evidence.metadata)
        context.provider_messages = cls.redact_sensitive_value(
            context.provider_messages
        )
        context.reasoning.candidate = cls.redact_sensitive_value(
            context.reasoning.candidate
        )
        context.reasoning.claims = cls.redact_sensitive_value(context.reasoning.claims)
        context.reasoning.validators = cls.redact_sensitive_value(
            context.reasoning.validators
        )
        context.truthcore = cls.redact_sensitive_value(context.truthcore)
        context.dsqp = cls.redact_sensitive_value(context.dsqp)
        for decision in context.policy_decisions:
            decision.rationale = cls.redact_sensitive_value(decision.rationale)
            decision.flags = cls.redact_sensitive_value(decision.flags)
            decision.ka_results = cls.redact_sensitive_value(decision.ka_results)
        envelope = context.request.metadata_envelope()
        if envelope.knowledge_lifecycle:
            context.request.metadata["_knowledge_lifecycle"] = (
                cls.redact_sensitive_value(dict(envelope.knowledge_lifecycle))
            )
        if context.memory_proposal is not None:
            context.memory_proposal.content = cls.redact_sensitive_value(
                context.memory_proposal.content
            )

    @classmethod
    def redact_sensitive_value(cls, value: Any) -> Any:
        """Recursively redact supported PII patterns without returning matches."""
        if isinstance(value, str):
            redacted = value
            for pii_type, pattern in PII_PATTERNS.items():
                redacted = pattern.sub(
                    f"[REDACTED_{pii_type}]",
                    redacted,
                )
            return redacted
        if isinstance(value, dict):
            return {
                key: cls.redact_sensitive_value(item) for key, item in value.items()
            }
        if isinstance(value, list):
            return [cls.redact_sensitive_value(item) for item in value]
        if isinstance(value, tuple):
            return tuple(cls.redact_sensitive_value(item) for item in value)
        return value

    @staticmethod
    def _plan_summary(
        plan: KASelectionPlan | None,
        report: Any | None = None,
    ) -> dict[str, Any]:
        if plan is None:
            return {
                "schema_version": "dle.ka-stage-plan.v1",
                "selection_state": "plan_unavailable",
            }
        return {
            "schema_version": "dle.ka-stage-plan.v1",
            "plan_id": plan.plan_id,
            "manifest_version": plan.manifest_version,
            "selected_ids": list(plan.selected_ids),
            "execution_order": list(plan.execution_order),
            "selection_state": (
                report.status.value if report is not None else "planned"
            ),
            "required_failure": (
                report.required_failure if report is not None else None
            ),
            "effects_authorized": False,
        }

    @staticmethod
    def _executed_ids(report: Any) -> list[str]:
        return sorted(
            canonical_id
            for canonical_id, trace in report.traces.items()
            if any(event.state is KATraceState.EXECUTED for event in trace.events)
        )

    @staticmethod
    def _committed_results(
        report: Any,
        executed_ids: list[str],
    ) -> dict[str, dict[str, Any]]:
        return {
            canonical_id: report.results[canonical_id].model_dump(
                mode="json",
                exclude_none=True,
            )
            for canonical_id in executed_ids
            if canonical_id in report.results
        }

    @staticmethod
    def _committed_layer_trace(
        context: GovernedContext,
        *,
        through_layer: int,
    ) -> dict[str, Any]:
        trace: dict[str, Any] = {}
        for layer in context.reasoning.layers:
            layer_number = int(layer.layer_id.removeprefix("L"))
            if layer_number > through_layer:
                continue
            trace[f"layer{layer_number}"] = {
                "output": dict(layer.outputs),
                "selected_ka_ids": list(layer.selected_ka_ids),
                "ka_results": dict(layer.ka_results),
                "stage_id": layer.stage_id,
                "status": layer.status.value,
            }
        return trace

    @staticmethod
    def _persona_measurements(
        context: GovernedContext,
    ) -> list[dict[str, Any]]:
        measurements: list[dict[str, Any]] = []
        synthesis = context.dsqp.get("persona_synthesis")
        weighting = (
            _raw_value
            if isinstance(synthesis, dict)
            and isinstance(_raw_value := synthesis.get("weighting"), dict)
            else {}
        )
        weighted_results = weighting.get("weighted_results") or []
        for result in weighted_results:
            if not isinstance(result, dict):
                continue
            score = result.get("profile_coverage")
            if score is None:
                continue
            measurements.append(
                {
                    "domain": str(result.get("persona_type") or "unknown"),
                    "confidence": float(score),
                    "measurement_type": "dsqp_profile_coverage",
                }
            )
        if measurements:
            return measurements
        for axis, profile in context.reasoning.dsqp_profiles.items():
            if not isinstance(profile, dict):
                continue
            validation = (
                _raw_value
                if isinstance(_raw_value := profile.get("validation"), dict)
                else {}
            )
            score = validation.get("coverage_score")
            if score is None:
                continue
            measurements.append(
                {
                    "domain": str(
                        profile.get("persona_type")
                        or profile.get("persona_id")
                        or f"axis_{axis}"
                    ),
                    "confidence": float(score),
                    "measurement_type": "dsqp_profile_coverage",
                }
            )
        return measurements

    @staticmethod
    def _persona_profiles_by_type(
        profiles: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        output: dict[str, dict[str, Any]] = {}
        for profile in profiles.values():
            if not isinstance(profile, dict):
                continue
            persona_type = str(profile.get("persona_type") or "").strip().lower()
            if persona_type and persona_type not in output:
                output[persona_type] = profile
        return output

    @classmethod
    def _persona_domain(cls, context: GovernedContext) -> str:
        explicit = (
            str(
                context.request.metadata.get("persona_domain")
                or context.request.metadata.get("domain")
                or ""
            )
            .strip()
            .upper()
        )
        if explicit in {
            "TECHNICAL",
            "SECTOR",
            "REGULATORY",
            "COMPLIANCE",
            "HIGH_RISK",
        }:
            return explicit
        if cls._risk_domain(context) == "high_risk":
            return "HIGH_RISK"
        query = context.query.casefold()
        domains = (
            ("REGULATORY", ("regulation", "regulatory", "law", "legal")),
            ("COMPLIANCE", ("compliance", "audit", "control")),
            ("TECHNICAL", ("technical", "software", "system", "code")),
            ("SECTOR", ("industry", "market", "sector", "operations")),
        )
        for domain, terms in domains:
            if any(term in query for term in terms):
                return domain
        return "GENERAL"

    @staticmethod
    def _child_trace_ids(
        report: Any,
        executed_ids: list[str],
    ) -> list[str]:
        return sorted(
            {
                report.results[canonical_id].trace_id
                for canonical_id in executed_ids
                if canonical_id in report.results
                and report.results[canonical_id].trace_id
            }
        )

    @staticmethod
    def _axis_entry(coordinate: dict[str, Any], number: int) -> Any:
        axes = coordinate.get("axes") if isinstance(coordinate, dict) else {}
        if not isinstance(axes, dict):
            return None
        return axes.get(str(number), axes.get(number))

    @classmethod
    def _requires_human_review(cls, context: GovernedContext) -> bool:
        coordinate = context.reasoning.coordinate_17
        axis16 = cls._axis_entry(coordinate, 16)
        axis17 = cls._axis_entry(coordinate, 17)
        if isinstance(axis16, dict):
            if axis16.get("requires_human_review") is True:
                return True
            criticality = (
                str(axis16.get("criticality") or axis16.get("value") or "")
                .strip()
                .casefold()
            )
            if criticality in {"high", "critical"}:
                return True
        elif isinstance(axis16, str) and axis16.strip().casefold() in {
            "high",
            "critical",
        }:
            return True

        if isinstance(axis17, dict):
            if (
                axis17.get("requires_human_review") is True
                or axis17.get("unrecognized_tier") is True
            ):
                return True
            axis17_tier = (
                str(axis17.get("tier") or axis17.get("value") or "").strip().casefold()
            )
            if axis17_tier == "autonomous":
                return True
        elif isinstance(axis17, str) and axis17.strip().casefold() == "autonomous":
            return True

        return str(context.reasoning.tier or "").strip().casefold() == "autonomous"

    @staticmethod
    def _has_verified_human_approval(context: GovernedContext) -> bool:
        # Caller-supplied metadata["human_reviewed"] is never trusted.
        approval = getattr(context, "human_approval", None)
        if not isinstance(approval, dict):
            return False
        return (
            approval.get("verified") is True
            and approval.get("approved") is True
            and bool(approval.get("approver_id"))
        )

    @staticmethod
    def _axis15(coordinate: dict[str, Any]) -> Any:
        axes = coordinate.get("axes") if isinstance(coordinate, dict) else {}
        axis = axes.get("15", axes.get(15)) if isinstance(axes, dict) else None
        return axis.get("value") if isinstance(axis, dict) else axis

    @staticmethod
    def _effective_risk(tier: str | None, axis: Any) -> str:
        high = {
            "high",
            "high_risk",
            "high_stakes",
            "critical",
            "extreme",
            "autonomous",
            "healthcare",
            "finance",
            "legal",
            "safety",
        }
        signals = {
            str(value).strip().casefold().replace("-", "_").replace(" ", "_")
            for value in (tier, axis)
        }
        return "high_risk" if signals & high else "standard"

    @classmethod
    def _risk_domain(cls, context: GovernedContext) -> str:
        return cls._effective_risk(
            context.reasoning.tier, cls._axis15(context.reasoning.coordinate_17)
        )

    @classmethod
    def _original_risk_domain(cls, context: GovernedContext) -> str:
        raw_axis = cls._axis15(context.reasoning.coordinate_17)
        if raw_axis is not None:
            normalized = (
                str(raw_axis).strip().casefold().replace("-", "_").replace(" ", "_")
            )
            if normalized:
                return normalized
        raw_tier = context.reasoning.tier
        if raw_tier is not None:
            normalized = (
                str(raw_tier).strip().casefold().replace("-", "_").replace(" ", "_")
            )
            if normalized:
                return normalized
        return "standard"

    @staticmethod
    def _override_convergence(
        current: ConvergenceDecision,
        *,
        action: str,
        reason: str,
    ) -> ConvergenceDecision:
        return ConvergenceDecision(
            action=action,
            reason=reason,
            iteration=current.iteration,
            max_iterations=current.max_iterations,
            terminal=action != "refine",
            unsupported_claim_ids=list(current.unsupported_claim_ids),
            contradicted_claim_ids=list(current.contradicted_claim_ids),
            failed_validator_ids=list(current.failed_validator_ids),
            decision_version="dle-convergence.cp19-e.v1",
        )

    @staticmethod
    def _resolve_persona_runtime_metadata(
        context: GovernedContext,
        profiles: dict[str, Any],
    ) -> tuple[str, str, int | None, int | None]:
        """Derive persona construction mode and subcall budget from live state."""
        profile_modes = {
            str((profile.get("metadata") or {}).get("construction_mode") or "").strip()
            for profile in profiles.values()
            if isinstance(profile, dict)
            and isinstance(profile.get("metadata"), dict)
            and str(
                (profile.get("metadata") or {}).get("construction_mode") or ""
            ).strip()
        }
        dynamic_generation = (
            context.dsqp.get("dynamic_generation")
            if isinstance(context.dsqp.get("dynamic_generation"), dict)
            else None
        )
        if dynamic_generation is not None:
            raw_mode = str(dynamic_generation.get("mode") or "").strip()
            raw_status = str(dynamic_generation.get("status") or "").strip()
            raw_budget = dynamic_generation.get("provider_subcall_budget")
            raw_multiplier = dynamic_generation.get("subcall_multiplier")
            if raw_mode in {"dynamic_cloud", "static_template"}:
                persona_mode = raw_mode
            elif raw_status in {"generated", "partial", "failed"}:
                persona_mode = "dynamic_cloud"
            elif raw_status == "not_run":
                persona_mode = "static_template"
            else:
                persona_mode = "not_measured"
            if isinstance(raw_budget, int) and not isinstance(raw_budget, bool):
                subcall_budget: int | None = raw_budget
            elif persona_mode == "dynamic_cloud":
                subcall_budget = 4
            elif persona_mode == "static_template":
                subcall_budget = 0
            else:
                subcall_budget = None
            if isinstance(raw_multiplier, int) and not isinstance(raw_multiplier, bool):
                subcall_multiplier: int | None = raw_multiplier
            else:
                subcall_multiplier = subcall_budget
        elif profile_modes:
            if profile_modes <= {"deterministic", "deterministic_offline"}:
                persona_mode = "static_template"
                subcall_budget = 0
                subcall_multiplier = 0
            elif profile_modes & {"llm_assisted", "hybrid"}:
                persona_mode = "dynamic_cloud"
                subcall_budget = None
                subcall_multiplier = None
            else:
                persona_mode = "not_measured"
                subcall_budget = None
                subcall_multiplier = None
        else:
            persona_mode = "not_measured"
            subcall_budget = None
            subcall_multiplier = None

        if len(profile_modes) == 1:
            construction_mode = next(iter(profile_modes))
        elif len(profile_modes) > 1:
            construction_mode = "hybrid"
        elif persona_mode != "not_measured":
            construction_mode = persona_mode
        else:
            construction_mode = "not_measured"
        return construction_mode, persona_mode, subcall_budget, subcall_multiplier

    @staticmethod
    def _collect_l5_conflicts(
        context: GovernedContext,
        analysis: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Collect real L3/L4 conflict and dissent entries for KA-030."""
        conflicts: list[dict[str, Any]] = []
        for objection in analysis.get("objections") or []:
            if not isinstance(objection, dict):
                continue
            text = str(objection.get("text") or "").strip()
            if not text:
                continue
            conflicts.append(
                {
                    "id": str(objection.get("id") or ""),
                    "persona": str(objection.get("persona") or "unknown"),
                    "text": text,
                    "source": "L4:KA-012",
                }
            )
        for item in context.dsqp.get("conflicts") or []:
            if not isinstance(item, dict):
                continue
            text = str(
                item.get("text") or item.get("content") or item.get("objection") or ""
            ).strip()
            if not text:
                continue
            conflicts.append(dict(item))
        for item in context.evidence:
            meta = item.metadata if isinstance(item.metadata, dict) else {}
            if meta.get("disputed") is True or meta.get("conflicting") is True:
                conflicts.append(
                    {
                        "id": f"evidence-conflict:{item.source_id}",
                        "persona": "evidence_review",
                        "text": (
                            f"Retrieved evidence source {item.source_id} "
                            f"[{item.citation_label}] is marked disputed or conflicting."
                        ),
                        "source": "L3:evidence",
                    }
                )
        envelope_fn = getattr(context.request, "metadata_envelope", None)
        if callable(envelope_fn):
            retrieval_decisions = envelope_fn().retrieval_decisions
        else:
            raw_meta = getattr(context.request, "metadata", None)
            raw_decisions = (
                raw_meta.get("_retrieval_decisions")
                if isinstance(raw_meta, dict)
                else None
            )
            retrieval_decisions = (
                raw_decisions if isinstance(raw_decisions, list) else []
            )
        for decision in retrieval_decisions:
            if not isinstance(decision, dict):
                continue
            if decision.get("conflict") is True or decision.get("status") == "conflict":
                summary = str(
                    decision.get("reason")
                    or decision.get("message")
                    or decision.get("source_id")
                    or ""
                ).strip()
                if summary:
                    conflicts.append(
                        {
                            "id": str(
                                decision.get("id")
                                or f"retrieval-conflict:{decision.get('source_id') or len(conflicts)}"
                            ),
                            "persona": "retrieval",
                            "text": summary,
                            "source": "L3:retrieval_decision",
                        }
                    )
        return conflicts[:100]

    @staticmethod
    def _collect_l5_claims(
        context: GovernedContext,
        analysis: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Collect real L4 persona review claims for KA-038 without fabricating scores."""
        claims: list[dict[str, Any]] = []
        for finding in analysis.get("persona_findings") or []:
            if not isinstance(finding, dict):
                continue
            persona_type = str(finding.get("persona_type") or "").strip()
            if not persona_type:
                continue
            measurement_status = str(
                finding.get("measurement_status") or "not_measured"
            )
            for constraint in finding.get("constraints") or []:
                if not isinstance(constraint, dict):
                    continue
                claim_id = str(constraint.get("id") or "").strip()
                content = str(constraint.get("text") or "").strip()
                if not claim_id or not content:
                    continue
                claims.append(
                    {
                        "claim_id": claim_id,
                        "content": content,
                        "persona_type": persona_type,
                        "support_score": None,
                        "metadata": {
                            "source": "L4:KA-012",
                            "measurement_status": measurement_status,
                            "evidence_ids": list(context.reasoning.evidence_ids),
                        },
                    }
                )
        for item in context.dsqp.get("claims") or []:
            if not isinstance(item, dict):
                continue
            claim_id = str(item.get("claim_id") or "").strip()
            content = str(item.get("content") or item.get("text") or "").strip()
            persona_type = str(item.get("persona_type") or "evidence").strip()
            raw_score = item.get("support_score")
            support_score = (
                float(raw_score)
                if isinstance(raw_score, (int, float))
                and not isinstance(raw_score, bool)
                and 0.0 <= float(raw_score) <= 1.0
                else None
            )
            if claim_id and content:
                claims.append(
                    {
                        "claim_id": claim_id,
                        "content": content,
                        "persona_type": persona_type,
                        "support_score": support_score,
                        "metadata": dict(item.get("metadata") or {}),
                    }
                )
        return claims[:1_000]

    @staticmethod
    def _measure_linguistic_bias(candidate: str) -> tuple[bool | None, str]:
        """Run KA-010's deterministic bias scan to avoid fabricating False."""
        if not candidate:
            return None, "not_measured"
        result = KA010BiasDetection({"content": candidate}).run({"content": candidate})
        if not isinstance(result, dict) or result.get("success") is not True:
            return None, "not_measured"
        raw_output = result.get("output")
        payload = raw_output if isinstance(raw_output, dict) else result
        if payload.get("success") is False:
            return None, "not_measured"
        is_biased = payload.get("is_biased")
        if isinstance(is_biased, bool):
            return is_biased, "measured_via_ka010"
        return None, "not_measured"

    @staticmethod
    def build_replay_manifest(
        context: GovernedContext,
        *,
        policy_version: str = "dle.policy.v1",
        policy_payload: Any = None,
    ) -> ReplayManifest:
        """Build a deterministic SHA-256 ReplayManifest for a governed context."""
        return ReplayManifest.from_context(
            context,
            policy_version=policy_version,
            policy_payload=policy_payload,
        )

    @staticmethod
    def _collect_l8_risk_factors(
        context: GovernedContext,
        *,
        risk_score: float,
    ) -> list[dict[str, Any]]:
        """Build KA-027 risk factors from live declared risk signals."""
        factors: list[dict[str, Any]] = []
        allowed_categories = {"bias", "privacy", "harm", "equity", "rights", "other"}
        for raw in context.request.metadata.get("risk_factors") or []:
            if not isinstance(raw, dict):
                continue
            factor_id = str(raw.get("factor_id") or "").strip()
            category = str(raw.get("category") or "other").strip().lower()
            severity = raw.get("severity")
            if (
                not factor_id
                or category not in allowed_categories
                or isinstance(severity, bool)
                or not isinstance(severity, (int, float))
                or not 0.0 <= float(severity) <= 1.0
            ):
                continue
            refs = [
                str(ref) for ref in (raw.get("evidence_refs") or []) if str(ref).strip()
            ]
            factors.append(
                {
                    "factor_id": factor_id,
                    "category": category,
                    "severity": float(severity),
                    "evidence_refs": refs,
                }
            )
        if risk_score > 0.0:
            factors.append(
                {
                    "factor_id": "governed-risk-score",
                    "category": "harm",
                    "severity": risk_score,
                    "evidence_refs": [f"trace:{context.trace_id}"],
                }
            )
        return factors

    @staticmethod
    def _classify_candidate_privacy(
        context: GovernedContext,
        candidate: str,
    ) -> tuple[str, str, str]:
        """Classify candidate text without assuming 'public' when unverified."""
        rank = {"public": 0, "personal": 1, "sensitive": 2, "secret": 3}
        declared: str | None = None
        source = "not_measured"
        for container, key in (
            (context.request.constraints, "data_classification"),
            (context.request.metadata, "data_classification"),
            (context.request.metadata, "classification"),
        ):
            raw = str(container.get(key) or "").strip().lower()
            if raw in rank and (declared is None or rank[raw] > rank[declared]):
                declared = raw
                source = f"declared:{key}"
        for item in context.evidence:
            meta = item.metadata if isinstance(item.metadata, dict) else {}
            raw = str(meta.get("classification") or "").strip().lower()
            if raw in rank and (declared is None or rank[raw] > rank[declared]):
                declared = raw
                source = "evidence_metadata"

        detected: str | None = None
        for pii_type, pattern in PII_PATTERNS.items():
            if pattern.search(candidate):
                inferred = (
                    "sensitive" if pii_type in {"SSN", "CREDIT_CARD"} else "personal"
                )
                if detected is None or rank[inferred] > rank[detected]:
                    detected = inferred
        if detected is not None:
            if declared is None or rank[detected] > rank[declared]:
                declared = detected
                source = "pii_pattern_scan"

        if declared is None:
            # Fail closed when classification is unmeasured instead of fabricating "public".
            return "sensitive", "not_measured", "redact"
        strategy = "retain" if declared == "public" else "redact"
        return declared, source, strategy

    def _build_l8_boundary_inputs(
        self,
        context: GovernedContext,
        requested_l8_ids: list[str],
    ) -> tuple[list[dict[str, Any]], list[str], list[str], list[str]]:
        """Derive KA-1107 reasoning-boundary checks from real committed layers."""
        query_class = (
            str(
                context.request.metadata.get("query_class")
                or context.request.mode.value
            ).strip()
            or "standard"
        )
        planned_steps: list[dict[str, Any]] = []
        seen_steps: set[tuple[str, str]] = set()
        for layer in context.reasoning.layers:
            for ka_id in layer.selected_ka_ids:
                key = (layer.layer_id, str(ka_id))
                if key in seen_steps:
                    continue
                seen_steps.add(key)
                planned_steps.append(
                    {
                        "step_id": f"{layer.layer_id}:{ka_id}",
                        "capability_id": str(ka_id),
                        "layer": layer.layer_id,
                        "query_class": query_class,
                    }
                )
        for ka_id in requested_l8_ids:
            key = ("L8", str(ka_id))
            if key in seen_steps:
                continue
            seen_steps.add(key)
            planned_steps.append(
                {
                    "step_id": f"L8:{ka_id}",
                    "capability_id": str(ka_id),
                    "layer": "L8",
                    "query_class": query_class,
                }
            )

        explicit_caps = context.request.constraints.get("allowed_capability_ids")
        if isinstance(explicit_caps, list) and explicit_caps:
            allowed_caps = sorted({str(item) for item in explicit_caps if item})
        else:
            allowed_caps = sorted(
                {
                    canonical_id
                    for canonical_id, entry in self.ka_controller.manifest.entries.items()
                    if entry.admission.production_enabled
                }
                | set(requested_l8_ids)
            )

        explicit_layers = context.request.constraints.get("allowed_layers")
        if isinstance(explicit_layers, list) and explicit_layers:
            allowed_layers = [str(item) for item in explicit_layers if item]
        else:
            allowed_layers = [f"L{num}" for num in range(1, 10)]

        explicit_classes = context.request.constraints.get("allowed_query_classes")
        if isinstance(explicit_classes, list) and explicit_classes:
            allowed_query_classes = sorted(
                {str(item) for item in explicit_classes if item}
            )
        else:
            allowed_query_classes = sorted({mode.value for mode in GovernedMode})
        return planned_steps, allowed_caps, allowed_layers, allowed_query_classes

    @staticmethod
    def _stage_plan(
        layer_id: str,
        selected_ids: list[str],
        owner: str,
    ) -> dict[str, Any]:
        return {
            "schema_version": "dle.ka-stage-plan.v1",
            "layer_id": layer_id,
            "selected_ids": list(selected_ids),
            "executor_owner": owner,
            "selection_state": (
                "selected_and_executed"
                if selected_ids
                else "no_production_qualified_ka_required"
            ),
            "effects_authorized": False,
        }
