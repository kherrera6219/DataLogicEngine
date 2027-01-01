"""Single backend-owned governed request orchestrator."""

from __future__ import annotations

import asyncio
import inspect
import logging
import os
import random
import time
from collections.abc import Callable
from contextlib import ExitStack, suppress
from contextvars import ContextVar
from datetime import UTC, datetime
from hashlib import sha256
from backend.llm_gateway.usage_counts import measured_tokens
from typing import Any

from backend.dmrf.truth_integration.core_adapter import TruthCoreDMRFAdapter
from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.governed_execution.contracts import (
    GovernedContext,
    GovernedFailure,
    GovernedFailureKind,
    GovernedMode,
    GovernedPolicyDecision,
    GovernedRequest,
    GovernedResult,
    GovernedStage,
    GovernedStageStatus,
    RefinementDisposition,
    RefinementDispositionStatus,
)
from backend.governed_execution.dynamic_personas import (
    PrecomputedPersonaClient,
    dynamic_personas_enabled,
    generate_persona_answers,
)
from backend.governed_execution.extended_subsystems import (
    ExtendedSubsystemCoordinator,
)
from backend.governed_execution.knowledge_lifecycle import (
    KnowledgeLifecycleCoordinator,
    KnowledgeLifecycleError,
    LifecycleTransitionPublisher,
    _memory_release_staged,
    _verified_memory_sources,
)
from backend.governed_execution.prompt import build_refinement_messages
from backend.governed_execution.public_trace import present_stage_event
from backend.governed_execution.quality import (
    build_governance_score_display,
    measure_evidence,
)
from backend.governed_execution.refinement import CanonicalRefinementWorkflow
from backend.governed_execution.retrieval import retrieve_evidence
from backend.governed_execution.web_evidence import (
    CLOUD_PROVIDER_TYPES,
    apply_web_grounding,
    index_cited_web_sources,
)
from backend.governed_execution.ten_layers import (
    LAYER_NAMES,
    GovernedTenLayerStages,
    LayerExecution,
)
from backend.llm_gateway.completion import (
    CompletionDisposition,
    ProviderCompletion,
)
from backend.llm_gateway.gateway import register_orchestrator_factory
from backend.llm_gateway.latency_metrics import (
    record_ai_request,
    record_ai_retry_backoff,
)
from backend.llm_gateway.provider_budget import (
    AttemptEstimate,
    ProviderBudgetPolicy,
    estimate_messages_tokens,
)
from backend.llm_gateway.web_grounding import web_search_enabled
from backend.llm_gateway.provider_manifest import (
    normalize_provider_type,
    provider_model_definition,
    validate_provider_model,
)
from backend.llm_gateway.provider_errors import (
    ProviderFailureClass,
    classify_provider_failure,
)
from backend.observability.context import (
    bound_trace_span,
    current_parent_span_id,
    current_span_id,
    current_trace_id,
    is_valid_trace_id,
    trace_id_from_run_id,
)
from backend.runtime.metrics import GATEWAY_PROMETHEUS_METRICS

logger = logging.getLogger(__name__)

_ACTIVE_TRACE: ContextVar[str | None] = ContextVar(
    "dle_active_governed_trace", default=None
)


class _PreferencesUnavailable(RuntimeError):
    """The account's processing and storage decisions could not be read."""


def _account_preferences(user_id: int) -> Any:
    from models import UserAIPreferences

    try:
        # Read the current decision even when the session still holds a
        # preference object from before the persona calls.
        return (
            UserAIPreferences.query.filter_by(user_id=user_id)
            .with_entities(
                UserAIPreferences.ai_processing_enabled,
                UserAIPreferences.store_chat_history,
                UserAIPreferences.preferred_provider,
                UserAIPreferences.preferred_model,
            )
            .first()
        )
    except Exception as exc:
        raise _PreferencesUnavailable from exc


class GovernedExecutionOrchestrator:
    """Own the only product request path from admission through persistence."""

    def __init__(
        self,
        gateway: Any,
        *,
        dmrf_factory: Callable[..., Any] | None = None,
        dsqp_factory: Callable[..., Any] | None = None,
        truthcore: TruthCoreDMRFAdapter | None = None,
        rag_service: Any | None = None,
        event_sink: Callable[[str, dict[str, Any]], None] | None = None,
        knowledge_lifecycle: KnowledgeLifecycleCoordinator | None = None,
        extended_subsystems: ExtendedSubsystemCoordinator | None = None,
        transition_publisher: LifecycleTransitionPublisher | None = None,
    ) -> None:
        self.gateway = gateway
        self.dmrf_factory = dmrf_factory
        self.dsqp_factory = dsqp_factory
        self.truthcore = truthcore or TruthCoreDMRFAdapter(
            db_session=getattr(gateway, "db", None)
        )
        self.layer_stages = GovernedTenLayerStages(self.truthcore)
        self.refinement_workflow = CanonicalRefinementWorkflow(
            ka_controller=self.layer_stages.ka_controller
        )
        self.knowledge_lifecycle = knowledge_lifecycle or KnowledgeLifecycleCoordinator(
            ka_controller=self.layer_stages.ka_controller
        )
        self.extended_subsystems = extended_subsystems or ExtendedSubsystemCoordinator(
            ka_controller=self.layer_stages.ka_controller
        )
        self.transition_publisher = (
            transition_publisher or LifecycleTransitionPublisher()
        )
        self.rag_service = rag_service
        self.event_sink = event_sink

    async def execute(self, request: GovernedRequest) -> GovernedResult:
        active_trace = _ACTIVE_TRACE.get()
        if active_trace is not None:
            context = GovernedContext(request=request)
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="GOVERNED_REENTRY_BLOCKED",
                message="Recursive governed execution is not allowed",
                stage="admission",
                details={"active_trace_id": active_trace},
            )

        context = GovernedContext(request=request)
        request.metadata["_trace_id"] = context.trace_id
        token = _ACTIVE_TRACE.set(context.trace_id)
        active_w3c_trace_id = (
            current_trace_id()
            if is_valid_trace_id(current_trace_id())
            else trace_id_from_run_id(context.trace_id)
        )
        parent_w3c_span_id = current_span_id() or current_parent_span_id()
        server_deadline = self._bounded_int(
            os.environ.get("GOVERNED_REQUEST_DEADLINE_SECONDS"), 240, 5, 300
        )
        requested_deadline = self._bounded_int(
            request.constraints.get("deadline_seconds"),
            server_deadline,
            1,
            server_deadline,
        )
        context.deadline_at_monotonic = time.monotonic() + requested_deadline
        request.metadata["deadline_seconds"] = requested_deadline
        context.cancellation_entry = CANCELLATION_REGISTRY.register(
            request.request_id, context.trace_id
        )
        execution_task: asyncio.Task[GovernedResult] | None = None
        cancellation_task: asyncio.Task[bool] | None = None
        try:
            with bound_trace_span(
                trace_id=active_w3c_trace_id,
                parent_span_id=parent_w3c_span_id,
            ):
                execution_task = asyncio.create_task(self._execute(context))
                cancellation_task = asyncio.create_task(
                    context.cancellation_entry.event.wait()
                )
                async with asyncio.timeout(requested_deadline):
                    done, _ = await asyncio.wait(
                        {execution_task, cancellation_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if cancellation_task in done:
                        execution_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await execution_task
                        return await self._failure(
                            context,
                            kind=GovernedFailureKind.CANCELLED,
                            code="REQUEST_CANCELLED",
                            message="Request cancelled",
                            stage=context.stages[-1].name
                            if context.stages
                            else "admission",
                        )
                    cancellation_task.cancel()
                    with suppress(asyncio.CancelledError):
                        await cancellation_task
                    return await execution_task
        except _PreferencesUnavailable:
            logger.warning(
                "Account AI preferences unavailable for trace %s", context.trace_id
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="GOVERNED_INTERNAL_FAILURE",
                message="Account AI preferences could not be verified. Try again later.",
                stage=context.stages[-1].name if context.stages else "admission",
            )
        except TimeoutError:
            if execution_task is not None:
                execution_task.cancel()
                with suppress(asyncio.CancelledError):
                    await execution_task
            return await self._failure(
                context,
                kind=GovernedFailureKind.TIMEOUT,
                code="REQUEST_DEADLINE_EXCEEDED",
                message=f"Request exceeded its {requested_deadline}s deadline",
                stage=context.stages[-1].name if context.stages else "admission",
                details={"deadline_seconds": requested_deadline},
            )
        except asyncio.CancelledError:
            if execution_task is not None:
                execution_task.cancel()
                with suppress(asyncio.CancelledError):
                    await execution_task
            return await self._failure(
                context,
                kind=GovernedFailureKind.CANCELLED,
                code="REQUEST_CANCELLED",
                message="Request cancelled",
                stage=context.stages[-1].name if context.stages else "admission",
            )
        except Exception as exc:
            logger.exception("Governed execution failed")
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="GOVERNED_INTERNAL_FAILURE",
                message="Governed execution failed",
                stage=context.stages[-1].name if context.stages else "admission",
                details={"error_type": type(exc).__name__},
            )
        finally:
            if cancellation_task is not None:
                cancellation_task.cancel()
            CANCELLATION_REGISTRY.unregister(context.cancellation_entry)
            _ACTIVE_TRACE.reset(token)

    async def _execute(self, context: GovernedContext) -> GovernedResult:
        request = context.request

        admission = self._begin(
            context, "admission", "policy", {"request_id": request.request_id}
        )
        query = request.query_text()
        decision = self.gateway._governance.prepare_request(request, query)
        context.policy_decisions.append(
            GovernedPolicyDecision(
                policy_id="ai_governance_admission",
                decision="allow" if decision.ok else "block",
                rationale=decision.error,
                flags=list(decision.governance_flags),
                stage="admission",
            )
        )
        if not decision.ok:
            self._finish(
                context,
                admission,
                GovernedStageStatus.BLOCKED,
                outputs={"decision": "block", "flags": decision.governance_flags},
                error_code="GOVERNANCE_BLOCK",
            )
            self._audit_failure(context, "GOVERNANCE_BLOCK", decision.error)
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code="GOVERNANCE_BLOCK",
                message=decision.error or "Request blocked by governance policy",
                stage="admission",
            )

        context.query = decision.query
        self._apply_governance_decision(request, decision)
        entry_policy = await self._execute_entry_truthgate(context)
        if entry_policy.blocked:
            self._finish(
                context,
                admission,
                GovernedStageStatus.BLOCKED,
                outputs={
                    "decision": "block",
                    "governance_flags": decision.governance_flags,
                    "truthgate": entry_policy.to_dict(),
                },
                error_code="TRUTHGATE_ENTRY_BLOCK",
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code="TRUTHGATE_ENTRY_BLOCK",
                message="Request blocked by the canonical entry policy gate",
                stage="admission",
            )
        self._finish(
            context,
            admission,
            GovernedStageStatus.COMPLETED,
            outputs={
                "decision": "allow",
                "governance_flags": decision.governance_flags,
                "estimated_request_tokens": decision.estimated_request_tokens,
                "truthgate": entry_policy.to_dict(),
            },
        )
        if self._cancel_requested(request):
            return await self._cancel(context, "admission")

        if request.mode is GovernedMode.SIMULATION:
            boundary = self._begin(
                context,
                "simulation_job_contract",
                "contract",
                {"successor": "/api/v1/simulations"},
            )
            self._finish(
                context,
                boundary,
                GovernedStageStatus.FAILED,
                outputs={
                    "available": True,
                    "requires_durable_session": True,
                    "successor": "/api/v1/simulations",
                },
                error_code="SIMULATION_DURABLE_JOB_REQUIRED",
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.VALIDATION_FAILURE,
                code="SIMULATION_DURABLE_JOB_REQUIRED",
                message=(
                    "Simulation execution requires the durable simulation session API "
                    "at /api/v1/simulations"
                ),
                stage="simulation_job_contract",
            )

        routing_stage = self._begin(
            context,
            "dmrf_routing",
            "control_plane",
            {"query": context.query, "mode": request.mode.value},
        )
        try:
            if self.dmrf_factory is None:
                from backend.dmrf import DMRFOrchestrator

                dmrf = DMRFOrchestrator(
                    desktop_mode=self.gateway._desktop_local_first_enabled(),
                    db_session=getattr(self.gateway, "db", None),
                    ka_controller=getattr(
                        getattr(self.truthcore, "engine", None),
                        "ka_controller",
                        None,
                    ),
                )
            else:
                dmrf = self.dmrf_factory(
                    desktop_mode=self.gateway._desktop_local_first_enabled(),
                    db_session=getattr(self.gateway, "db", None),
                )
            dmrf_result = await dmrf.process(
                context.query,
                context={
                    **request.metadata,
                    "constraints": request.constraints,
                    "_canonical_defer_dsqp": True,
                    "dsqp_llm_assisted": False,
                },
                offline=bool(
                    request.metadata.get("offline")
                    or request.metadata.get("providers_unreachable")
                ),
            )
        except Exception as exc:  # noqa: BLE001 - DMRF boundary fails closed
            self._finish(
                context,
                routing_stage,
                GovernedStageStatus.FAILED,
                outputs={"error_type": type(exc).__name__},
                error_code="DMRF_FAILURE",
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="DMRF_FAILURE",
                message="Governed routing failed",
                stage="dmrf_routing",
            )

        context.routing = dmrf_result.export_bundle()
        request.metadata["dmrf"] = context.routing
        request.metadata["dmrf_tier"] = dmrf_result.tier
        request.metadata["axis_vector"] = context.routing.get("axis_vector", {})
        gate_result = (
            _raw_value
            if isinstance(_raw_value := context.routing.get("gate_result"), dict)
            else {}
        )
        context.policy_decisions.append(
            GovernedPolicyDecision(
                policy_id="dmrf_truth_gate",
                decision="allow" if dmrf_result.ok else "block",
                rationale=gate_result.get("reason") or "; ".join(dmrf_result.warnings),
                stage="dmrf_routing",
                rule_id=gate_result.get("rule_id"),
            )
        )
        if not dmrf_result.ok:
            self._finish(
                context,
                routing_stage,
                GovernedStageStatus.BLOCKED,
                outputs={"decision": "block", "dmrf": context.routing},
                error_code="TRUTH_GATE_BLOCK",
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code="TRUTH_GATE_BLOCK",
                message="Request blocked by the governed policy gate",
                stage="dmrf_routing",
                details={"warnings": list(dmrf_result.warnings)},
            )
        self._finish(
            context,
            routing_stage,
            GovernedStageStatus.COMPLETED,
            outputs={
                "tier": dmrf_result.tier,
                "gate_result": dmrf_result.gate_result,
                "axis_vector": context.routing.get("axis_vector", {}),
                "dmrf_steps": context.routing.get("steps", []),
            },
        )
        axis_vector = context.routing.get("axis_vector", {})

        l1_stage = self._begin_layer(
            context,
            "L1",
            {
                "query": context.query,
                "tier": dmrf_result.tier,
                "axis_vector": context.routing.get("axis_vector", {}),
            },
        )
        axis17 = (
            ((axis_vector.get("axes") or {}).get("17") or {})
            if isinstance(axis_vector, dict)
            else {}
        )
        l1 = await self.layer_stages.l1(
            context,
            tier=dmrf_result.tier,
            axis17_context=axis17,
        )
        self._finish_layer(
            context,
            l1_stage,
            "L1",
            l1,
            terminal_status=(GovernedStageStatus.BLOCKED if not l1.ok else None),
        )
        if not l1.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code=l1.error_code or "L1_INPUT_BLOCKED",
                message="The request did not pass governed L1 admission and routing",
                stage=l1_stage.name,
                details=l1.outputs,
            )
        if self._cancel_requested(request):
            return await self._cancel(context, l1_stage.name)

        retrieval_stage = self._begin_layer(
            context,
            "L2",
            {"query": context.query},
        )
        context.evidence, retrieval_warnings = await asyncio.to_thread(
            retrieve_evidence,
            request,
            context.query,
            rag_service=self.rag_service,
            memory_service=self.knowledge_lifecycle.memory_service,
        )
        await self._execute_retrieval_owners(context)
        for item in context.evidence:
            item.bind_to_trace(context.trace_id)
            measure_evidence(item)
        context.warnings.extend(retrieval_warnings)
        graph_status = request.metadata.get("_graph_context_status")
        if graph_status in {"relationships_included", "partial"} and not any(
            item.metadata.get("graph_context") for item in context.evidence
        ):
            graph_status = (
                "unavailable"
                if graph_status == "partial"
                else "no_selected_relationships"
            )
        l2 = self.layer_stages.l2(context)
        l2.outputs.update(
            {
                "decisions": list(request.metadata.get("_retrieval_decisions") or []),
                "warnings": retrieval_warnings,
                "graph_context_status": graph_status,
            }
        )
        self._finish_layer(
            context,
            retrieval_stage,
            "L2",
            l2,
            metrics={"retrieval_count": len(context.evidence)},
        )
        if self._cancel_requested(request):
            return await self._cancel(context, retrieval_stage.name)

        l3_stage = self._begin_layer(
            context,
            "L3",
            {
                "evidence_ids": [item.evidence_id for item in context.evidence],
                "external_research_requested": bool(
                    request.metadata.get("external_research_requested")
                ),
            },
        )
        l3 = self.layer_stages.l3(context)
        self._finish_layer(
            context,
            l3_stage,
            "L3",
            l3,
            terminal_status=(GovernedStageStatus.BLOCKED if not l3.ok else None),
        )
        if not l3.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code=l3.error_code or "L3_EVIDENCE_PLAN_BLOCKED",
                message="The evidence acquisition plan was not authorized",
                stage=l3_stage.name,
                details=l3.outputs,
            )

        dsqp_stage = self._begin_layer(
            context,
            "L4",
            {
                "query": context.query,
                "source_ids": [item.source_id for item in context.evidence],
            },
        )
        axis_vector = context.routing.get("axis_vector", {})
        risk_domain = (
            ((axis_vector.get("axes") or {}).get("15") or {}).get("value")
            if isinstance(axis_vector, dict)
            else None
        ) or "standard"
        # Persona generation can select a provider before the main attempt.
        # Recheck at each main or refinement attempt in case the policy changed.
        if (
            request.user_id is not None
            and request.mode is not GovernedMode.LOCAL_REVIEW
            and dynamic_personas_enabled()
        ):
            preferences = _account_preferences(request.user_id)
            if preferences is not None and not preferences.ai_processing_enabled:
                return await self._failure(
                    context,
                    kind=GovernedFailureKind.PROVIDER_FAILURE,
                    code="PROVIDER_FAILURE",
                    message=self.gateway._public_error_message(
                        "AI processing is disabled in your account settings."
                    ),
                    stage=dsqp_stage.name,
                )
        persona_answers, persona_generation = await generate_persona_answers(
            context,
            self.gateway,
            risk_domain=str(risk_domain),
            remaining_seconds=self._remaining_seconds(context),
        )
        if persona_generation["status"] in {"partial", "failed"}:
            context.warnings.append(
                f"dynamic_persona_generation_{persona_generation['status']}"
            )
        if persona_generation.get("reason") == "PROVIDER_LEDGER_PERSISTENCE_FAILED":
            code = "PROVIDER_LEDGER_PERSISTENCE_FAILED"
            self._finish_layer(
                context,
                dsqp_stage,
                "L4",
                LayerExecution(
                    ok=False,
                    outputs={"dsqp": {"dynamic_generation": persona_generation}},
                    error_code=code,
                ),
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code=code,
                message="Provider usage ledger persistence failed",
                stage=dsqp_stage.name,
            )
        if self.dsqp_factory is None:
            from backend.dsqp import DSQPAnswerGenerator, DSQPChain, DSQPOrchestrator

            dsqp = DSQPOrchestrator(
                chain=DSQPChain(
                    answer_generator=DSQPAnswerGenerator(
                        client=PrecomputedPersonaClient(persona_answers)
                    )
                ),
                timeout_seconds=30,
            )
        else:
            dsqp = self.dsqp_factory(timeout_seconds=30)
        context.dsqp = await dsqp.construct_all(
            context.query,
            axis_vector=axis_vector,
            context={
                **request.metadata,
                "risk_domain": risk_domain,
                "evidence_source_ids": [item.source_id for item in context.evidence],
                "dsqp_llm_assisted": bool(persona_answers),
            },
        )
        context.dsqp["dynamic_generation"] = persona_generation
        expected_persona_axes = {"8", "9", "10", "11"}
        constructed_persona_axes = set((context.dsqp.get("profiles") or {}).keys())
        dsqp_failures = context.dsqp.get("failures") or {}
        dsqp_complete = (
            expected_persona_axes.issubset(constructed_persona_axes)
            and not dsqp_failures
            and not context.dsqp.get("partial")
        )
        dsqp_status = (
            GovernedStageStatus.COMPLETED
            if dsqp_complete
            else GovernedStageStatus.FAILED
        )
        l4 = await self._resolve_layer_execution(self.layer_stages.l4(context))
        l4.ok = l4.ok and dsqp_status is GovernedStageStatus.COMPLETED
        l4.outputs.update(
            {
                "dsqp": context.dsqp,
                "expected_persona_axes": sorted(expected_persona_axes),
                "constructed_persona_axes": sorted(constructed_persona_axes),
            }
        )
        if not l4.ok:
            l4.error_code = "L4_PERSONA_CONTEXT_FAILURE"
        self._finish_layer(
            context,
            dsqp_stage,
            "L4",
            l4,
        )
        if not l4.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="L4_PERSONA_CONTEXT_FAILURE",
                message="Deterministic persona construction failed",
                stage=dsqp_stage.name,
            )

        prompt_stage = self._begin_layer(
            context,
            "L5",
            {
                "source_ids": [item.source_id for item in context.evidence],
                "persona_ids": [
                    profile.get("persona_id")
                    for profile in (context.dsqp.get("profiles") or {}).values()
                    if isinstance(profile, dict)
                ],
                "ka_ids": [
                    item.get("ka_id")
                    for item in context.truthcore.get("steps_executed") or []
                    if isinstance(item, dict)
                ],
            },
        )
        l5 = await self._resolve_layer_execution(self.layer_stages.l5(context))
        self._finish_layer(
            context,
            prompt_stage,
            "L5",
            l5,
        )
        if not l5.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code=l5.error_code or "L5_CANDIDATE_PLAN_FAILURE",
                message="The governed candidate plan could not be constructed",
                stage=prompt_stage.name,
                details=l5.outputs,
            )
        if self._cancel_requested(request):
            return await self._cancel(context, prompt_stage.name)
        if request.mode is GovernedMode.LOCAL_REVIEW:
            return await self._complete_local_review(context)

        provider_stage = self._begin(
            context,
            "provider_execution",
            "provider",
            {"message_count": len(context.provider_messages)},
        )
        provider_result = await self._execute_provider(context)
        if not provider_result.get("ok"):
            if self._cancel_requested(request):
                return await self._cancel(context, provider_stage.name)
            self._finish(
                context,
                provider_stage,
                GovernedStageStatus.FAILED,
                outputs={
                    "attempts": provider_result.get("attempts", []),
                    "provider_call_count": context.provider_call_count,
                    "ka_lifecycle": provider_result.get("ka_lifecycle", {}),
                    "effect_receipt": provider_result.get("effect_receipt"),
                },
                metrics={"provider_call_count": context.provider_call_count},
                error_code="PROVIDER_FAILURE",
            )
            return await self._failure(
                context,
                kind=GovernedFailureKind.PROVIDER_FAILURE,
                code=str(
                    (provider_result.get("failure") or {}).get("code")
                    or "PROVIDER_FAILURE"
                ),
                message=self.gateway._public_error_message(
                    provider_result.get("error")
                ),
                stage="provider_execution",
                retryable=bool(provider_result.get("retryable")),
                details={"provider_failure": provider_result.get("failure") or {}},
            )
        provider_answer = str(provider_result.get("answer") or "")
        web_search_summary: dict[str, Any] = {"requested": False}
        if provider_result.get("web_search_requested"):
            provider_answer, web_search_summary = apply_web_grounding(
                context,
                provider_answer,
                provider_result.get("web_grounding"),
                provider=str(provider_result.get("provider_used") or ""),
                model=str(provider_result.get("model_used") or ""),
            )
        self._finish(
            context,
            provider_stage,
            GovernedStageStatus.COMPLETED,
            outputs={
                "provider": provider_result.get("provider_used"),
                "model": provider_result.get("model_used"),
                "web_search": web_search_summary,
                "attempts": provider_result.get("attempts", []),
                "ka_lifecycle": provider_result.get("ka_lifecycle", {}),
                "effect_receipt": provider_result.get("effect_receipt"),
                "completion": provider_result.get("completion"),
            },
            metrics={
                "provider_call_count": context.provider_call_count,
                "tokens_in": provider_result.get("usage", {}).get("prompt_tokens"),
                "tokens_out": provider_result.get("usage", {}).get("completion_tokens"),
            },
        )
        if self._cancel_requested(request):
            return await self._cancel(context, "provider_execution")

        max_refinements = self._bounded_int(
            request.constraints.get("max_refinement_cycles"),
            1 if request.mode is GovernedMode.ENHANCED else 0,
            0,
            1,
        )
        provider_completion = ProviderCompletion.from_value(
            provider_result.get("completion")
        )
        if (
            provider_completion is not None
            and provider_completion.disposition is not CompletionDisposition.COMPLETE
        ):
            max_refinements = 0
        requires_evidence = bool(request.constraints.get("requires_evidence")) or (
            request.mode is GovernedMode.ENHANCED
            or str(dmrf_result.tier).lower()
            in {"high", "high_stakes", "extreme", "autonomous"}
        )
        evaluation = await self._evaluate_candidate(
            context,
            answer=provider_answer,
            tier=dmrf_result.tier,
            iteration=0,
            max_iterations=max_refinements,
            requires_evidence=requires_evidence,
        )
        if evaluation["failure"]:
            failure = evaluation["failure"]
            return await self._failure(
                context,
                kind=failure["kind"],
                code=failure["code"],
                message=failure["message"],
                stage=failure["stage"],
                details=failure["details"],
            )
        validation = evaluation["validation"]
        convergence = evaluation["convergence"]
        self._record_refinement_decision(context, convergence)

        if convergence.action == "refine":
            refinement_stage = self._begin(
                context,
                "refinement_1",
                "refinement",
                convergence.to_dict(),
            )
            context.refinement_cycles = 1
            refinement_step_stages: dict[int, GovernedStage] = {}

            def record_refinement_progress(event: dict[str, Any]) -> None:
                step = int(event["step"])
                if event["phase"] == "started":
                    refinement_step_stages[step] = self._begin(
                        context,
                        f"refinement_step_{step}_{event['step_id']}",
                        "refinement_step",
                        {
                            "step": step,
                            "step_id": event["step_id"],
                            "name": event["name"],
                        },
                    )
                    return
                record = dict(event.get("record") or {})
                status = str(record.get("status") or "failed")
                terminal_status = {
                    "executed": GovernedStageStatus.COMPLETED,
                    "skipped": GovernedStageStatus.SKIPPED,
                    "blocked": GovernedStageStatus.BLOCKED,
                    "failed": GovernedStageStatus.FAILED,
                }.get(status, GovernedStageStatus.FAILED)
                self._finish(
                    context,
                    refinement_step_stages[step],
                    terminal_status,
                    outputs={"refinement_step": record},
                    error_code=(
                        "REFINEMENT_STEP_BLOCKED"
                        if status == "blocked"
                        else "REFINEMENT_STEP_FAILED"
                        if status == "failed"
                        else None
                    ),
                )

            refinement = await self.refinement_workflow.execute(
                context,
                prior_answer=validation["answer"],
                decision=convergence,
                progress_callback=record_refinement_progress,
            )
            refinement_payload = refinement.to_dict()
            if not refinement.ok or not refinement.rewrite_authorized:
                failed_step = any(
                    step.status.value == "failed" for step in refinement.steps
                )
                context.refinement_disposition = RefinementDisposition(
                    status=(
                        RefinementDispositionStatus.FAILED
                        if failed_step
                        else RefinementDispositionStatus.BLOCKED
                    ),
                    reason=(
                        "refinement_step_failed"
                        if failed_step
                        else "refinement_step_blocked"
                    ),
                    enabled=True,
                    measurement_status=self._measurement_status(context),
                    convergence_action=convergence.action,
                    workflow_status=refinement.status,
                    step_count=len(refinement.steps),
                )
                self._finish(
                    context,
                    refinement_stage,
                    GovernedStageStatus.BLOCKED,
                    outputs={"refinement": refinement_payload},
                    metrics={
                        "step_count": len(refinement.steps),
                        "provider_subcalls_used": refinement.provider_subcalls_used,
                    },
                    error_code="REFINEMENT_WORKFLOW_BLOCKED",
                )
                return await self._failure(
                    context,
                    kind=GovernedFailureKind.VALIDATION_FAILURE,
                    code="REFINEMENT_WORKFLOW_BLOCKED",
                    message="The canonical refinement workflow did not authorize a rewrite",
                    stage="refinement_1",
                    details={
                        "blocked_by_step": refinement.blocked_by_step,
                        "step_status_counts": refinement_payload["step_status_counts"],
                    },
                )
            context.provider_messages = build_refinement_messages(
                context,
                validation["answer"],
                convergence,
                refinement_payload,
            )
            refined_result = await self._execute_provider(
                context, save_user_message=False
            )
            if not refined_result.get("ok"):
                context.refinement_disposition = RefinementDisposition(
                    status=RefinementDispositionStatus.FAILED,
                    reason="provider_rewrite_failed",
                    enabled=True,
                    measurement_status=self._measurement_status(context),
                    convergence_action=convergence.action,
                    workflow_status=refinement.status,
                    step_count=len(refinement.steps),
                )
                self._finish(
                    context,
                    refinement_stage,
                    GovernedStageStatus.FAILED,
                    outputs={
                        "attempts": refined_result.get("attempts", []),
                        "refinement": refinement_payload,
                    },
                    error_code="PROVIDER_REFINEMENT_FAILURE",
                )
                return await self._failure(
                    context,
                    kind=GovernedFailureKind.PROVIDER_FAILURE,
                    code=str(
                        (refined_result.get("failure") or {}).get("code")
                        or "PROVIDER_REFINEMENT_FAILURE"
                    ),
                    message=self.gateway._public_error_message(
                        refined_result.get("error")
                    ),
                    stage="refinement_1",
                    retryable=bool(refined_result.get("retryable")),
                    details={"provider_failure": refined_result.get("failure") or {}},
                )
            self._finish(
                context,
                refinement_stage,
                GovernedStageStatus.COMPLETED,
                outputs={
                    "provider": refined_result.get("provider_used"),
                    "model": refined_result.get("model_used"),
                    "attempts": refined_result.get("attempts", []),
                    "refinement": refinement_payload,
                    "ka_lifecycle": refined_result.get("ka_lifecycle", {}),
                    "effect_receipt": refined_result.get("effect_receipt"),
                },
                metrics={
                    "provider_call_count": context.provider_call_count,
                    "provider_rewrites": 1,
                    "provider_subcalls_used": refinement.provider_subcalls_used,
                    "step_count": len(refinement.steps),
                },
            )
            refined_evaluation = await self._evaluate_candidate(
                context,
                answer=str(refined_result.get("answer") or ""),
                tier=dmrf_result.tier,
                iteration=1,
                max_iterations=max_refinements,
                requires_evidence=requires_evidence,
            )
            if refined_evaluation["failure"]:
                context.refinement_disposition = RefinementDisposition(
                    status=RefinementDispositionStatus.FAILED,
                    reason="post_rewrite_validation_failed",
                    enabled=True,
                    measurement_status=self._measurement_status(context),
                    convergence_action=convergence.action,
                    workflow_status=refinement.status,
                    step_count=len(refinement.steps),
                    rewrite_performed=True,
                )
                failure = refined_evaluation["failure"]
                return await self._failure(
                    context,
                    kind=failure["kind"],
                    code=failure["code"],
                    message=failure["message"],
                    stage=failure["stage"],
                    details=failure["details"],
                )
            provider_result = refined_result
            provider_completion = ProviderCompletion.from_value(
                provider_result.get("completion")
            )
            validation = refined_evaluation["validation"]
            convergence = refined_evaluation["convergence"]
            context.refinement_disposition = RefinementDisposition(
                status=RefinementDispositionStatus.EXECUTED,
                reason="canonical_workflow_and_rewrite_completed",
                enabled=True,
                measurement_status=self._measurement_status(context),
                convergence_action="refine",
                workflow_status=refinement.status,
                step_count=len(refinement.steps),
                rewrite_performed=True,
            )

        result_status = (
            "completed"
            if provider_completion is not None
            and provider_completion.disposition is CompletionDisposition.COMPLETE
            else provider_completion.disposition.value
            if provider_completion is not None
            else CompletionDisposition.PROVIDER_INCOMPLETE.value
        )
        result_answer = validation["answer"]
        if convergence.action == "abstain":
            result_status = "abstained"
            result_answer = (
                "DataLogicEngine could not produce an evidence-supported answer from the "
                "available sources. Review the cited evidence or provide additional sources."
            )

        self._stage_memory_proposal(context, result_answer)
        l10_stage = self._begin_layer(
            context,
            "L10",
            {
                "convergence": convergence.to_dict(),
                "candidate_status": result_status,
            },
        )
        l10 = await self._resolve_layer_execution(
            self.layer_stages.l10(
                context,
                final_action=convergence.action,
            )
        )
        self._finish_layer(
            context,
            l10_stage,
            "L10",
            l10,
            terminal_status=(GovernedStageStatus.BLOCKED if not l10.ok else None),
        )
        if not l10.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code=l10.error_code or "L10_RELEASE_BLOCK",
                message="The candidate did not pass the governed release gate",
                stage=l10_stage.name,
                details=l10.outputs,
            )
        if l10.outputs.get("release", {}).get("released_content_modified"):
            provider_result = self.layer_stages.redact_sensitive_value(provider_result)
            validation = self.layer_stages.redact_sensitive_value(validation)
        result_answer = str(l10.outputs.get("released_content") or result_answer)
        if context.lifecycle_failures:
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="LIFECYCLE_PUBLICATION_FAILURE",
                message="The governed result was not released because lifecycle publication failed",
                stage=l10_stage.name,
                details={"failure_count": len(context.lifecycle_failures)},
            )
        if context.memory_proposal is not None:
            context.memory_proposal.content = result_answer
        await self._qualify_and_commit_memory(context)

        confidence_measurement = context.confidence_measurement
        if confidence_measurement is None:
            raise RuntimeError("governed success requires a confidence measurement")
        result = GovernedResult(
            trace_id=context.trace_id,
            ok=True,
            status=result_status,
            mode=request.mode,
            answer=result_answer,
            provider_used=provider_result.get("provider_used"),
            model_used=provider_result.get("model_used"),
            usage=provider_result.get("usage", {}),
            completion=provider_completion,
            confidence=confidence_measurement.value,
            coordinate=context.routing.get("axis_vector"),
            tier=context.routing.get("tier"),
            stages=context.stages,
            evidence=context.evidence,
            claims=context.claims,
            citations=context.citations,
            validators=context.validators,
            confidence_measurement=context.confidence_measurement,
            convergence=convergence,
            warnings=context.warnings,
            metadata=self._metadata(
                context, provider_result=provider_result, validation=validation
            ),
        )
        GATEWAY_PROMETHEUS_METRICS.record_governance_score(
            context.confidence_measurement.value
            if context.confidence_measurement is not None
            else None
        )
        await asyncio.to_thread(self._index_web_sources, context, result)
        await self._persist_release(context, result)
        if (
            request.session_id
            and result.ok
            and request.metadata.get("_store_chat_history", True)
        ):
            persistence_result = await self.gateway._save_chat_message(
                request.session_id,
                request.user_id,
                "assistant",
                result.answer,
                context.trace_id,
                request.mode.value,
            )
            if getattr(persistence_result, "ok", True) is False:
                context.warnings.append("assistant_transcript_persistence_failed")
                self._apply_chat_persistence_failure(
                    context,
                    result,
                    code=str(
                        getattr(
                            persistence_result,
                            "code",
                            "CHAT_MESSAGE_PERSISTENCE_FAILED",
                        )
                    ),
                )
            elif getattr(persistence_result, "rag_status", None) == "failed":
                context.warnings.append("assistant_chat_index_unavailable")
        return result

    def _index_web_sources(self, context: GovernedContext, result: Any) -> None:
        """Grow the local web-source index from a released, cited answer."""
        try:
            status = index_cited_web_sources(context.evidence, result.answer)
        except Exception as exc:
            status = {"attempted": None, "error_type": type(exc).__name__}
            context.warnings.append(
                f"web_source_index_unavailable:{type(exc).__name__}"
            )
        else:
            if status["failed"]:
                context.warnings.append(f"web_source_index_failed:{status['failed']}")
        result.metadata["web_source_index"] = status

    async def _evaluate_candidate(
        self,
        context: GovernedContext,
        *,
        answer: str,
        tier: str,
        iteration: int,
        max_iterations: int,
        requires_evidence: bool,
    ) -> dict[str, Any]:
        l6_stage = self._begin_layer(
            context,
            "L6",
            {
                "iteration": iteration,
                "source_ids": [item.source_id for item in context.evidence],
                "answer_length": len(answer),
            },
            iteration=iteration,
        )
        l6, validation = self.layer_stages.l6(
            context,
            answer=answer,
            governance_engine=self.gateway._governance,
        )
        self._finish_layer(
            context,
            l6_stage,
            "L6",
            l6,
            iteration=iteration,
            metrics={
                "claim_count": len(context.claims),
                "validation_score": validation["validation_score"],
            },
        )
        if not l6.ok:
            return {
                "validation": validation,
                "convergence": None,
                "failure": {
                    "kind": GovernedFailureKind.VALIDATION_FAILURE,
                    "code": l6.error_code or "L6_OUTPUT_VALIDATION_FAILURE",
                    "message": (
                        "Provider output did not pass governed evidence "
                        "and confidence validation"
                    ),
                    "stage": l6_stage.name,
                    "details": {
                        "checks": validation.get("checks") or {},
                    },
                },
            }

        l7_stage = self._begin_layer(
            context,
            "L7",
            {
                "iteration": iteration,
                "claim_ids": [claim.claim_id for claim in context.claims],
            },
            iteration=iteration,
        )
        l7 = self.layer_stages.l7(context)
        self._finish_layer(
            context,
            l7_stage,
            "L7",
            l7,
            iteration=iteration,
        )
        if not l7.ok:
            return {
                "validation": validation,
                "convergence": None,
                "failure": {
                    "kind": GovernedFailureKind.VALIDATION_FAILURE,
                    "code": l7.error_code or "L7_REASONING_BOUNDARY_FAILURE",
                    "message": "The candidate exceeded its governed reasoning boundary",
                    "stage": l7_stage.name,
                    "details": l7.outputs,
                },
            }

        l8_stage = self._begin_layer(
            context,
            "L8",
            {
                "iteration": iteration,
                "validator_ids": [
                    validator.validator_id for validator in context.validators
                ],
            },
            iteration=iteration,
        )
        l8 = await self.layer_stages.l8(context)
        self._finish_layer(
            context,
            l8_stage,
            "L8",
            l8,
            iteration=iteration,
            terminal_status=(GovernedStageStatus.BLOCKED if not l8.ok else None),
        )
        if not l8.ok:
            return {
                "validation": validation,
                "convergence": None,
                "failure": {
                    "kind": GovernedFailureKind.POLICY_BLOCK,
                    "code": l8.error_code or "L8_TRUST_POLICY_BLOCK",
                    "message": "The candidate was blocked by the governed trust and policy gate",
                    "stage": l8_stage.name,
                    "details": l8.outputs,
                },
            }

        l9_stage = self._begin_layer(
            context,
            "L9",
            {
                "iteration": iteration,
                "max_iterations": max_iterations,
                "requires_evidence": requires_evidence,
            },
            iteration=iteration,
        )
        l9, convergence = await self._resolve_layer_execution(
            self.layer_stages.l9(
                context,
                tier=tier,
                iteration=iteration,
                max_iterations=max_iterations,
                requires_evidence=requires_evidence,
            )
        )
        self._finish_layer(
            context,
            l9_stage,
            "L9",
            l9,
            iteration=iteration,
            terminal_status=(GovernedStageStatus.BLOCKED if not l9.ok else None),
        )
        if not l9.ok:
            return {
                "validation": validation,
                "convergence": convergence,
                "failure": {
                    "kind": GovernedFailureKind.POLICY_BLOCK,
                    "code": l9.error_code or "L9_CONVERGENCE_BLOCK",
                    "message": "The candidate was blocked by governed convergence policy",
                    "stage": l9_stage.name,
                    "details": convergence.to_dict(),
                },
            }
        return {
            "validation": validation,
            "convergence": convergence,
            "failure": None,
        }

    async def _execute_entry_truthgate(
        self,
        context: GovernedContext,
    ) -> GovernedPolicyDecision:
        request = context.request
        requested_ids = ["KA-022", "KA-172", "KA-174", "KA-176", "KA-177"]
        sensitive_values = request.metadata.get("sensitive_values")
        if isinstance(sensitive_values, list) and sensitive_values:
            requested_ids.append("KA-173")
        risk_level = str(request.metadata.get("safety_risk_level") or "low").lower()
        if risk_level not in {"low", "medium", "high", "critical"}:
            risk_level = "critical"
        inputs: dict[str, dict[str, Any]] = {
            "KA-022": {
                "recommendation": context.query or request.query_text(),
                "impact_scores": dict(
                    _raw_value
                    if isinstance(
                        _raw_value := request.metadata.get("impact_scores"), dict
                    )
                    else {}
                ),
            },
            "KA-172": {
                "candidates": [
                    {
                        "candidate_id": request.request_id,
                        "risk_level": risk_level,
                        "hazard_ids": list(
                            _raw_value
                            if isinstance(
                                _raw_value := request.metadata.get("hazard_ids"), list
                            )
                            else []
                        ),
                        "required_safeguard_ids": list(
                            _raw_value
                            if isinstance(
                                _raw_value := request.metadata.get(
                                    "required_safeguard_ids"
                                ),
                                list,
                            )
                            else []
                        ),
                        "verified_safeguard_ids": list(
                            _raw_value
                            if isinstance(
                                _raw_value := request.metadata.get(
                                    "verified_safeguard_ids"
                                ),
                                list,
                            )
                            else []
                        ),
                        "human_reviewed": GovernedTenLayerStages._has_verified_human_approval(
                            context
                        ),
                    }
                ]
            },
            "KA-173": {
                "text": context.query or request.query_text(),
                "sensitive_values": sensitive_values or [],
            },
            "KA-174": {
                "controls": [
                    {
                        "control_id": "governed-entry-policy",
                        "applicability": "applicable",
                        "implementation_status": "implemented",
                        "required_evidence_types": ["policy_decision"],
                        "evidence": {"policy_decision": ["ai_governance_admission"]},
                    }
                ]
            },
            "KA-176": {
                "decisions": [
                    {
                        "decision_id": "ai_governance_admission",
                        "risk_class": risk_level,
                        "policy_refs": ["governed.v1"],
                        "evidence_refs": [context.trace_id],
                        "approval_roles": [],
                        "owner_recorded": True,
                    }
                ],
                "required_approval_roles": {},
            },
            "KA-177": {
                "attributes": {"gateway_admitted": True},
                "rules": [
                    {
                        "rule_id": "allow-governed-admission",
                        "attribute": "gateway_admitted",
                        "operator": "equals",
                        "expected": True,
                        "effect": "allow",
                    }
                ],
                "default_effect": "deny",
            },
        }
        try:
            execution = await self.knowledge_lifecycle.execute_operation(
                owner="truthgate",
                operation="entry",
                requested_ids=requested_ids,
                ka_inputs=inputs,
                request_id=request.request_id,
                run_id=context.trace_id,
                max_effects=8,
                session_id=request.session_id,
                principal_id=request.principal_id,
                tier="entry",
                layer="L1",
                service_capabilities={
                    "truthgate_policy_service",
                    "privacy_filter_service",
                    "policy_decision_service",
                },
                deadline_ms=self._remaining_deadline_ms(context),
            )
            outputs = {
                canonical_id: payload.get("output", {})
                for canonical_id, payload in execution.results.items()
            }
            blocked = (
                outputs.get("KA-022", {}).get("mitigation_required") is True
                or any(
                    row.get("decision") == "block"
                    for row in outputs.get("KA-172", {}).get("decisions", [])
                    if isinstance(row, dict)
                )
                or outputs.get("KA-174", {}).get("all_applicable_controls_pass")
                is not True
                or any(
                    row.get("valid") is not True
                    for row in outputs.get("KA-176", {}).get("assessments", [])
                    if isinstance(row, dict)
                )
                or outputs.get("KA-177", {}).get("decision") != "allow"
            )
            policy = GovernedPolicyDecision(
                policy_id="canonical_truthgate_entry",
                decision="block" if blocked else "allow",
                rationale=(
                    "canonical_entry_ka_block"
                    if blocked
                    else "canonical_entry_ka_plan_committed"
                ),
                stage="admission",
                flags=(["truthgate_entry_ka_block"] if blocked else []),
                ka_results=execution.results,
            )
        except KnowledgeLifecycleError as exc:
            policy = GovernedPolicyDecision(
                policy_id="canonical_truthgate_entry",
                decision="block",
                rationale=str(exc),
                stage="admission",
                flags=["truthgate_entry_execution_failure"],
            )
        context.policy_decisions.append(policy)
        return policy

    async def _execute_retrieval_owners(
        self,
        context: GovernedContext,
    ) -> None:
        records = [
            {
                "id": item.source_id,
                "content": item.text,
                "source_type": item.source_type,
                "score": item.score,
                "content_hash": item.content_hash,
            }
            for item in context.evidence
        ]
        known_ids = {item.source_id for item in context.evidence}
        dependency_edges = sorted(
            {
                (str(upstream), item.source_id)
                for item in context.evidence
                for upstream in item.metadata.get("depends_on_source_ids", [])
                if str(upstream) in known_ids and str(upstream) != item.source_id
            }
        )
        requested_ids = ["KA-079"]
        inputs: dict[str, dict[str, Any]] = {
            "KA-079": {
                "query": context.query,
                "records": records,
                "max_results": len(records) or 1,
            }
        }
        if records:
            first_source = context.evidence[0]
            requested_ids.extend(["KA-018", "KA-1077", "KA-1092"])
            inputs.update(
                {
                    "KA-018": {
                        "source_id": first_source.source_id,
                        "source_type": first_source.source_type,
                        "content_sha256": first_source.content_hash,
                        "provenance_checks": first_source.metadata.get(
                            "provenance_checks", []
                        ),
                    },
                    "KA-1077": {
                        "candidates": [
                            {
                                "knowledge_id": item.source_id,
                                "relevance": self._bounded_signal(item.score),
                                "confidence": self._bounded_signal(
                                    item.quality_score
                                    if item.quality_score is not None
                                    else item.provenance_completeness
                                ),
                                "freshness": self._bounded_signal(item.freshness_score),
                                "reuse_count": self._bounded_count(
                                    item.metadata.get("reuse_count")
                                ),
                                "dependent_count": self._bounded_count(
                                    item.metadata.get("dependent_count")
                                ),
                            }
                            for item in context.evidence
                        ]
                    },
                    "KA-025": {
                        "nodes": [
                            {
                                "id": item.source_id,
                                "deps": sorted(
                                    str(value)
                                    for value in item.metadata.get(
                                        "depends_on_source_ids", []
                                    )
                                    if str(value) in known_ids
                                ),
                            }
                            for item in context.evidence
                        ]
                    },
                    "KA-1092": {
                        "changed_knowledge_ids": sorted(known_ids),
                        "known_knowledge_ids": sorted(known_ids),
                        "dependencies": [
                            {"upstream_id": upstream, "downstream_id": downstream}
                            for upstream, downstream in dependency_edges
                        ],
                    },
                }
            )
            if len(records) >= 2:
                requested_ids.append("KA-1049")
                inputs["KA-1049"] = {
                    "knowledge_nodes": [
                        {"node_id": item.source_id, "content": item.text}
                        for item in context.evidence
                    ]
                }
        execution = await self.knowledge_lifecycle.execute_operation(
            owner="retrieval_graph_memory",
            operation="retrieval",
            requested_ids=requested_ids,
            ka_inputs=inputs,
            request_id=context.request.request_id,
            run_id=context.trace_id,
            max_effects=4,
            session_id=context.request.session_id,
            principal_id=context.request.principal_id,
            tier=context.reasoning.tier,
            layer="L2",
            service_capabilities={
                "authorized_retrieval_service",
                "provenance_service",
            },
            deadline_ms=self._remaining_deadline_ms(context),
        )
        retrieval_output = execution.results.get("KA-079", {}).get("output", {})
        ranked_ids = [
            str(row.get("id"))
            for row in retrieval_output.get("results", [])
            if isinstance(row, dict) and row.get("id")
        ]
        rank = {source_id: index for index, source_id in enumerate(ranked_ids)}
        context.evidence.sort(
            key=lambda item: (
                rank.get(item.source_id, len(rank)),
                -(item.score or 0.0),
                item.source_id,
            )
        )
        for index, item in enumerate(context.evidence, start=1):
            item.citation_label = f"S{index}"
        lifecycle_evidence = execution.to_dict()
        lifecycle_evidence["traces"] = {
            canonical_id: {
                "parent_ids": list(trace.parent_ids),
                "events": [
                    event.model_dump(mode="json", exclude_none=True)
                    for event in trace.events
                ],
            }
            for canonical_id, trace in execution.report.traces.items()
            if canonical_id in execution.executed_ids
        }
        context.request.metadata.setdefault("_knowledge_lifecycle", {})["retrieval"] = (
            lifecycle_evidence
        )
        context.request.metadata.setdefault("_retrieval_decisions", []).append(
            {
                "disposition": "selected",
                "reason": "canonical_ka_retrieval_order",
                "ka_id": "KA-079",
                "ranked_source_ids": ranked_ids,
            }
        )

    @staticmethod
    def _bounded_signal(value: Any) -> float:
        try:
            return round(max(0.0, min(1.0, float(value))), 8)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _bounded_count(value: Any) -> int:
        try:
            return max(0, min(1_000_000, int(value)))
        except (TypeError, ValueError):
            return 0

    def _stage_memory_proposal(
        self,
        context: GovernedContext,
        content: str,
    ) -> None:
        if not context.request.session_id:
            return
        context.memory_proposal = self.knowledge_lifecycle.stage_validated_memory(
            content=content,
            session_id=context.request.session_id,
            source_run_id=context.trace_id,
            source_ids=[item.source_id for item in context.evidence],
            owner_user_id=context.request.user_id,
            principal_id=context.request.principal_id,
            tenant_id=(
                str(context.request.metadata.get("tenant_id"))
                if context.request.metadata.get("tenant_id") is not None
                else None
            ),
        )

    async def _qualify_and_commit_memory(
        self,
        context: GovernedContext,
    ) -> None:
        proposal = context.memory_proposal
        if proposal is None:
            return
        confidence = (
            context.confidence_measurement.value
            if context.confidence_measurement
            and context.confidence_measurement.value is not None
            else 0.0
        )
        contradiction_count = sum(
            claim.status == "contradicted" for claim in context.claims
        )
        knowledge_id = context.trace_id
        snapshot = {
            "nodes": [
                {
                    "id": knowledge_id,
                    "confidence": confidence,
                    "content_hash": (
                        sha256(context.reasoning.candidate.encode("utf-8")).hexdigest()
                        if context.reasoning.candidate
                        else None
                    ),
                }
            ],
            "edges": [],
        }
        provenance_nodes: list[dict[str, Any]] = [
            {
                "node_id": f"source-{index}",
                "node_type": "source",
                "source_ref": item.source_id,
                "content_sha256": item.content_hash,
            }
            for index, item in enumerate(context.evidence, start=1)
        ]
        if provenance_nodes:
            provenance_nodes.append(
                {
                    "node_id": "released-knowledge",
                    "node_type": "claim",
                    "source_ref": knowledge_id,
                    "parent_node_ids": [item["node_id"] for item in provenance_nodes],
                }
            )
        else:
            provenance_nodes.append(
                {
                    "node_id": "request-source",
                    "node_type": "source",
                    "source_ref": context.request.source,
                }
            )
        risk_class = str(
            context.request.metadata.get("safety_risk_level") or "low"
        ).lower()
        if risk_class not in {"low", "medium", "high", "critical"}:
            risk_class = "critical"
        evidence_inputs = [
            {
                "source": item.source_type,
                "source_id": item.source_id,
                "content_hash": item.content_hash,
            }
            for item in context.evidence
        ]
        candidate = str(context.reasoning.candidate or proposal.content)
        trust_source = evidence_inputs[0] if evidence_inputs else {}
        inputs: dict[str, dict[str, Any]] = {
            "KA-004": {"query": context.query},
            "KA-005": {"query": context.query},
            "KA-018": {
                "source_id": (
                    evidence_inputs[0]["source_id"]
                    if evidence_inputs
                    else "request-source"
                ),
                "source_type": (
                    evidence_inputs[0]["source"]
                    if evidence_inputs
                    else context.request.source
                ),
                "content_sha256": (
                    evidence_inputs[0]["content_hash"]
                    if evidence_inputs
                    else sha256(context.request.source.encode("utf-8")).hexdigest()
                ),
                "provenance_checks": [],
            },
            "KA-022": {
                "recommendation": candidate,
                "impact_scores": {"governed_risk": 0.0},
            },
            "KA-024": {"confidence": confidence, "risk_score": 0.0},
            "KA-062": {
                "source_id": trust_source.get("source_id", "request-source"),
                "signature_verified": False,
                "authority_verified": False,
                "independently_corrobated": len(evidence_inputs) > 1,
            },
            "KA-065": {"snapshot": snapshot, "baseline": snapshot},
            "KA-1071": {
                "knowledge_id": knowledge_id,
                "nodes": provenance_nodes,
            },
            "KA-1074": {
                "fields": [
                    {
                        "field_id": "released_knowledge",
                        "value": candidate,
                        "classification": "public",
                        "strategy": "retain",
                    }
                ]
            },
            "KA-1094": {
                "candidates": [
                    {
                        "knowledge_id": knowledge_id,
                        "validation_status": "validated",
                        "confidence": confidence,
                        "contradiction_count": contradiction_count,
                    }
                ]
            },
            "KA-1107": {
                "planned_steps": [
                    {
                        "step_id": "validated-memory-release",
                        "capability_id": "KA-1096",
                        "layer": "L10",
                        "query_class": "knowledge_release",
                    }
                ],
                "allowed_capability_ids": ["KA-1096"],
                "allowed_layers": ["L10"],
                "allowed_query_classes": ["knowledge_release"],
            },
            "KA-1109": {
                "candidates": [
                    {
                        "knowledge_id": knowledge_id,
                        "declared_sensitivity": "public",
                        "contains_personal_data": False,
                        "consent_verified": True,
                        "redistribution_allowed": True,
                        "risk_signals": [],
                    }
                ]
            },
            "KA-1079": {
                "knowledge_id": knowledge_id,
                "validation_status": "validated",
                "confidence": confidence,
                "evidence_count": len(context.evidence),
                "citation_count": len(context.citations),
                "contradiction_count": contradiction_count,
                "provenance_complete": bool(context.evidence),
                "risk_class": risk_class,
            },
            "KA-1096": {
                "candidates": [
                    {
                        "release_id": f"release-{knowledge_id}",
                        "knowledge_version_ids": [knowledge_id],
                        "validation_status": "passed",
                        "required_approvals": 0,
                        "recorded_approvals": 0,
                        "dependencies_ready": True,
                        "rollback_plan_ref": f"rollback-{knowledge_id}",
                        "rollout_percent": 100,
                    }
                ]
            },
            "KA-117": {"snapshot": snapshot},
        }
        try:
            execution = await self.knowledge_lifecycle.execute_operation(
                owner="truthmemory_truthlink_frost",
                operation="release",
                requested_ids=["KA-1096"],
                ka_inputs=inputs,
                request_id=context.request.request_id,
                run_id=context.trace_id,
                max_effects=8,
                session_id=context.request.session_id,
                principal_id=context.request.principal_id,
                tier=context.reasoning.tier,
                layer="L10",
                service_capabilities={"knowledge_lifecycle_service"},
                deadline_ms=self._remaining_deadline_ms(context),
            )
        except KnowledgeLifecycleError as exc:
            proposal.state = "qualification_failed"
            proposal.receipt = {
                "service": "KnowledgeLifecycleCoordinator",
                "status": "failed",
                "error_type": type(exc).__name__,
            }
            context.warnings.append("validated_memory_qualification_failed")
            return
        context.request.metadata.setdefault("_knowledge_lifecycle", {})["release"] = (
            execution.to_dict()
        )
        outputs = {
            canonical_id: payload["output"]
            for canonical_id, payload in execution.results.items()
            if payload.get("success") is True
            and payload.get("run_id") == knowledge_id
            and isinstance(payload.get("output"), dict)
        }
        containment = outputs.get("KA-1109", {}).get("decisions")
        quarantine_decisions = outputs.get("KA-1094", {}).get("decisions")
        promotion_result = outputs.get("KA-1079", {})
        promotion = promotion_result.get("decision")
        release_staged = _memory_release_staged(outputs, knowledge_id)
        retained = (
            isinstance(quarantine_decisions, list)
            and len(quarantine_decisions) == 1
            and isinstance(quarantine_decisions[0], dict)
            and quarantine_decisions[0].get("knowledge_id") == knowledge_id
            and quarantine_decisions[0].get("decision") == "retain"
            and quarantine_decisions[0].get("human_release_review_required") is False
        )
        persistable = (
            isinstance(containment, list)
            and len(containment) == 1
            and isinstance(containment[0], dict)
            and containment[0].get("knowledge_id") == knowledge_id
            and containment[0].get("persistence_rule") == "approved_public_store"
            and containment[0].get("containment_class") == "public"
        )
        approved = (
            execution.ok
            and promotion == "approve"
            and promotion_result.get("knowledge_id") == knowledge_id
            and promotion_result.get("failed_criteria") == []
        )
        verified_sources = _verified_memory_sources(context, proposal)
        if not (
            retained
            and persistable
            and approved
            and release_staged
            and verified_sources
        ):
            proposal.state = (
                "quarantined" if not retained or not persistable else "not_promoted"
            )
            proposal.receipt = {
                "service": "KnowledgeLifecycleCoordinator",
                "status": proposal.state,
                "promotion_decision": promotion,
                "release_staged": release_staged,
            }
            if not verified_sources:
                context.warnings.append("validated_memory_proof_incomplete")
            return
        proposal.source_ids = verified_sources
        self.knowledge_lifecycle.commit_validated_memory(proposal, awaiting_trace=True)

    @staticmethod
    def _remaining_deadline_ms(context: GovernedContext) -> int:
        if context.deadline_at_monotonic is None:
            return 20_000
        return max(
            1,
            min(
                20_000,
                int((context.deadline_at_monotonic - time.monotonic()) * 1000),
            ),
        )

    def _price_provider_usage(
        self,
        provider_output: dict[str, Any],
        model: str,
        started: datetime,
        *,
        web_search: bool,
    ) -> tuple[dict[str, Any], int | None, int | None, float | None]:
        """Annotate the provider's usage with price availability and elapsed time."""
        usage = (
            _raw_value
            if isinstance(_raw_value := provider_output.get("usage"), dict)
            else {}
        )
        tokens_in, tokens_out = measured_tokens(usage)
        cost = (
            None
            if web_search or tokens_in is None or tokens_out is None
            else self.gateway._governance.estimate_cost_usd(
                model, tokens_in, tokens_out
            )
        )
        usage["estimated_cost_usd"] = cost
        usage["pricing_status"] = "available" if cost is not None else "unknown"
        usage["latency_ms"] = max(
            0, int((datetime.now(UTC) - started).total_seconds() * 1000)
        )
        return usage, tokens_in, tokens_out, cost

    async def _execute_provider(
        self,
        context: GovernedContext,
        *,
        save_user_message: bool = True,
    ) -> dict[str, Any]:
        with ExitStack() as leases:
            return await self._execute_provider_attempts(
                context, leases, save_user_message=save_user_message
            )

    async def _execute_provider_attempts(
        self, context: GovernedContext, leases: ExitStack, *, save_user_message: bool
    ) -> dict[str, Any]:
        request = context.request
        allowed_provider_types = self.gateway._normalize_allowlist(
            request.metadata.get("allowed_provider_types")
            or request.metadata.get("allowed_providers")
        )
        allowed_models = self.gateway._normalize_allowlist(
            request.metadata.get("allowed_models")
        )

        # A request can narrow storage. It cannot override an account opt-out.
        store_history = request.metadata.get("_store_chat_history", True) is True
        if request.user_id is not None:
            preferences = _account_preferences(request.user_id)
            if preferences is not None:
                if not preferences.ai_processing_enabled:
                    return {
                        "ok": False,
                        "error": "AI processing is disabled in your account settings.",
                    }
                request.provider = request.provider or preferences.preferred_provider
                request.model = request.model or preferences.preferred_model
                store_history = store_history and bool(preferences.store_chat_history)

        providers = await self.gateway._get_eligible_providers(
            request.provider,
            request.metadata,
            allowed_provider_types=allowed_provider_types or None,
            allowed_models=allowed_models or None,
        )
        if not providers:
            return {"ok": False, "error": "No active providers found", "attempts": []}

        first_provider = providers[0]
        desktop_fallback = (
            request.api_key_id is None
            and request.principal_kind == "desktop"
            and request.user_id is not None
            and request.metadata.get("desktop_fallback_enabled") is True
        )
        if desktop_fallback:
            raw_fallback = request.metadata.get("fallback_provider_allowlist")
            if raw_fallback is None:
                raw_fallback = request.metadata.get("fallback_providers")
            if raw_fallback is not None:
                items = (
                    [raw_fallback]
                    if isinstance(raw_fallback, str)
                    else list(raw_fallback)
                    if isinstance(raw_fallback, (list, tuple))
                    else []
                )
                fallback_order: list[str] = []
                for item in items:
                    try:
                        candidate_type = normalize_provider_type(str(item))
                    except ValueError:
                        continue
                    if (
                        candidate_type in {"openai", "google", "anthropic"}
                        and candidate_type != first_provider.provider_type
                        and candidate_type not in fallback_order
                    ):
                        fallback_order.append(candidate_type)
            elif first_provider.provider_type in {"google", "openai"}:
                fallback_order = [
                    "openai" if first_provider.provider_type == "google" else "google"
                ]
            else:
                # No implicit asymmetric fallback from anthropic without opt-in list.
                fallback_order = []
            for alternate in fallback_order:
                providers += await self.gateway._get_eligible_providers(
                    alternate,
                    request.metadata,
                    allowed_provider_types=allowed_provider_types or None,
                    allowed_models=allowed_models or None,
                )
        first_model = self.gateway._resolve_model(request, first_provider)
        model_contract = provider_model_definition(
            first_provider.provider_type, first_model
        )
        if request.max_tokens > model_contract.max_output_tokens:
            return {
                "ok": False,
                "error": "Requested max_tokens exceeds the selected model output limit",
                "retryable": False,
                "attempts": [],
                "failure": {
                    "class": ProviderFailureClass.POLICY_BLOCK.value,
                    "code": "MODEL_OUTPUT_LIMIT_EXCEEDED",
                    "replayable": False,
                },
            }
        output_reserve = min(request.max_tokens, model_contract.max_output_tokens)
        model_input_limit = model_contract.max_input_tokens
        if model_contract.max_context_tokens is not None:
            model_input_limit = min(
                model_input_limit,
                model_contract.max_context_tokens - output_reserve,
            )
        requested_input_limit = request.constraints.get("max_input_tokens")
        input_token_budget = (
            min(
                self._bounded_int(
                    requested_input_limit, model_input_limit, 1, model_input_limit
                ),
                model_input_limit,
            )
            if requested_input_limit is not None
            else model_input_limit
        )
        if desktop_fallback and len(providers) > 1:
            for alternate_provider in providers[1:]:
                alternate_contract = provider_model_definition(
                    alternate_provider.provider_type,
                    getattr(alternate_provider, "model_id", None),
                )
                alternate_input_limit = alternate_contract.max_input_tokens
                if alternate_contract.max_context_tokens is not None:
                    alternate_input_limit = min(
                        alternate_input_limit,
                        alternate_contract.max_context_tokens - output_reserve,
                    )
                if (
                    request.max_tokens <= alternate_contract.max_output_tokens
                    and alternate_input_limit > 0
                ):
                    input_token_budget = min(input_token_budget, alternate_input_limit)

        calibrated_input_tokens = estimate_messages_tokens(context.provider_messages)
        request.metadata["estimated_input_tokens"] = calibrated_input_tokens
        request.metadata["output_token_reserve"] = output_reserve
        if calibrated_input_tokens > input_token_budget:
            return {
                "ok": False,
                "error": "Prompt exceeds the selected model input token budget",
                "retryable": False,
                "attempts": [],
                "failure": {
                    "class": ProviderFailureClass.POLICY_BLOCK.value,
                    "code": "MODEL_INPUT_LIMIT_EXCEEDED",
                    "replayable": False,
                },
            }

        try:
            provider_plan = await self.extended_subsystems.plan_provider_request(
                request_id=request.request_id,
                trace_id=context.trace_id,
                principal_id=str(request.user_id or request.api_key_id or "") or None,
                messages=context.provider_messages,
                token_budget=input_token_budget,
            )
        except KnowledgeLifecycleError:
            logger.warning(
                "Canonical provider KA admission blocked request %s",
                request.request_id,
            )
            return {
                "ok": False,
                "error": "Provider request governance blocked the request",
                "retryable": False,
                "attempts": [],
                "failure": {
                    "class": ProviderFailureClass.POLICY_BLOCK.value,
                    "code": "PROVIDER_KA_ADMISSION_BLOCKED",
                    "replayable": False,
                },
            }

        request.metadata["_store_chat_history"] = store_history

        if (
            request.session_id
            and store_history
            and save_user_message
            and request.saved_retry_message != context.query
        ):
            persistence_result = await self.gateway._save_chat_message(
                request.session_id,
                request.user_id,
                "user",
                context.query,
                context.trace_id,
                request.mode.value,
            )
            if getattr(persistence_result, "ok", True) is False:
                return {
                    "ok": False,
                    "error": "Chat transcript could not be persisted",
                    "retryable": False,
                    "attempts": [],
                    "failure": {
                        "class": ProviderFailureClass.PERSISTENCE.value,
                        "code": str(
                            getattr(
                                persistence_result,
                                "code",
                                "CHAT_MESSAGE_PERSISTENCE_FAILED",
                            )
                        ),
                        "replayable": False,
                    },
                }
            if getattr(persistence_result, "rag_status", None) == "failed":
                context.warnings.append("user_chat_index_unavailable")

        budget_policy = ProviderBudgetPolicy.for_gateway(self.gateway)
        max_calls = budget_policy.request_call_limit(
            request.mode, request.constraints, desktop_fallback=desktop_fallback
        )
        request.metadata["_provider_call_limit"] = max_calls
        attempts: list[dict[str, Any]] = []
        last_error = "Provider failed to generate a response"
        last_failure = classify_provider_failure(last_error)
        last_failure_payload: dict[str, Any] | None = None
        started = datetime.now(UTC)
        total_backoff_ms = 0.0
        purpose = "refinement" if context.refinement_cycles else "answer"
        # A refinement rewrites an already-cited answer against the same
        # evidence, so only the answer call searches the web.
        web_search_allowed = purpose == "answer" and web_search_enabled()
        disclosed_categories = self._disclosed_categories(context)

        for provider_index, provider_record in enumerate(providers):
            if context.provider_call_count >= max_calls:
                break
            if provider_index and last_failure.failure_class not in {
                ProviderFailureClass.NETWORK,
                ProviderFailureClass.PROVIDER_OUTAGE,
                ProviderFailureClass.TIMEOUT,
                ProviderFailureClass.RATE_LIMITED,
            }:
                break
            model = (
                validate_provider_model(
                    provider_record.provider_type,
                    getattr(provider_record, "model_id", None),
                )
                if provider_index
                else self.gateway._resolve_model(request, provider_record)
            )
            provider_type = str(getattr(provider_record, "provider_type", "unknown"))
            web_search = (
                web_search_allowed and provider_type.lower() in CLOUD_PROVIDER_TYPES
            )
            if provider_index:
                alternate_contract = provider_model_definition(provider_type, model)
                alternate_input_limit = alternate_contract.max_input_tokens
                if alternate_contract.max_context_tokens is not None:
                    alternate_input_limit = min(
                        alternate_input_limit,
                        alternate_contract.max_context_tokens - request.max_tokens,
                    )
                if (
                    request.max_tokens > alternate_contract.max_output_tokens
                    or alternate_input_limit < input_token_budget
                    or calibrated_input_tokens > alternate_input_limit
                ):
                    return {
                        "ok": False,
                        "error": "Fallback model cannot accept this request within its configured token limits",
                        "attempts": attempts,
                    }
            if allowed_models and model.strip().lower() not in allowed_models:
                attempts.append(
                    {
                        "provider": provider_record.name,
                        "model": model,
                        "status": "policy_skipped",
                    }
                )
                continue
            circuit = self.gateway._get_circuit_breaker(f"{provider_type}:{model}")
            if desktop_fallback:
                configured_retries = 1
            else:
                effective_budget_fn = getattr(
                    self.gateway, "effective_retry_budget", None
                )
                if callable(effective_budget_fn):
                    configured_retries = effective_budget_fn(
                        provider_record, request.mode
                    )
                else:
                    configured_retries = self.gateway._provider_max_retries(
                        provider_record
                    )
            max_attempts = min(
                configured_retries,
                max_calls - context.provider_call_count,
            )
            request.metadata["effective_retry_budget"] = max_attempts
            for retry_index in range(max_attempts):
                # Every retry must be admitted again. Another request can open
                # the circuit while we are awaiting a call or backing off.
                acquire = getattr(circuit, "acquire_attempt", None)
                if callable(acquire):
                    admission = acquire(leases)
                else:
                    admission = circuit if circuit.can_execute() else None
                if admission is None:
                    attempts.append(
                        {
                            "provider": provider_type,
                            "model": model,
                            "status": "circuit_open",
                        }
                    )
                    if retry_index == 0:
                        last_error = "Provider circuit is open"
                        last_failure = classify_provider_failure(
                            "provider outage: circuit open"
                        )
                    break
                probing = getattr(admission, "probing", False) is True
                request.metadata["last_provider_used"] = provider_type
                request.metadata["last_model_used"] = model
                timeout_seconds = self.gateway._provider_timeout_seconds(
                    provider_record
                )
                if self._cancel_requested(request):
                    return {
                        "ok": False,
                        "error": "Request cancelled before provider attempt",
                        "retryable": False,
                        "attempts": attempts,
                        "failure": {"class": ProviderFailureClass.CANCELLED.value},
                    }
                if self._remaining_seconds(context) <= 0:
                    return {
                        "ok": False,
                        "error": "Request deadline exceeded before provider attempt",
                        "retryable": False,
                        "attempts": attempts,
                        "failure": {"class": ProviderFailureClass.TIMEOUT.value},
                    }
                # Reserve a calibrated input token projection including prompt framing.
                # Hosted search has no tool price in the installed token price table.
                estimated_input_tokens = estimate_messages_tokens(
                    context.provider_messages
                )
                attempt = AttemptEstimate(
                    provider_id=provider_record.id,
                    provider_type=provider_type,
                    model=model,
                    purpose=purpose,
                    request_stage="refinement_1"
                    if purpose == "refinement"
                    else "provider_execution",
                    attempt_number=context.provider_call_count + 1,
                    retry_index=retry_index,
                    idempotency_key=f"{request.request_id}:{purpose}:{context.provider_call_count + 1}",
                    tokens_in=estimated_input_tokens,
                    tokens_out=request.max_tokens,
                    cost_usd=None
                    if web_search
                    else self.gateway._governance.estimate_cost_usd(
                        model,
                        estimated_input_tokens,
                        request.max_tokens,
                    ),
                )
                budget, reservations = budget_policy.reserve(
                    context=context,
                    attempts=[attempt],
                    desktop_fallback=desktop_fallback,
                )
                request.metadata["provider_budget"] = {
                    "code": budget.code,
                    "usage": budget.usage,
                    "limits": budget.limits,
                    "warning_threshold_crossed": budget.warning_threshold_crossed,
                }
                if not budget.allowed:
                    return {
                        "ok": False,
                        "error": budget.message,
                        "retryable": False,
                        "attempts": attempts,
                        "failure": {
                            "class": ProviderFailureClass.POLICY_BLOCK.value,
                            "code": budget.code,
                            "replayable": False,
                        },
                    }

                context.provider_call_count += 1
                attempt_started = datetime.now(UTC)
                reservation_id = reservations[0]
                try:
                    provider = None
                    try:
                        provider = self.gateway._create_sdk_provider(provider_record)
                        remaining = self._remaining_seconds(context)
                        if remaining <= 0:
                            raise TimeoutError(
                                "Request deadline exceeded before provider call"
                            )
                        provider_output = await asyncio.wait_for(
                            self.gateway._direct_llm_call(
                                provider,
                                model,
                                context.provider_messages,
                                request.temperature,
                                request.max_tokens,
                                web_search=web_search,
                            ),
                            timeout=min(float(timeout_seconds), remaining),
                        )
                    except TimeoutError as exc:
                        provider_output = {
                            "ok": False,
                            "error": f"Provider request timed out after {timeout_seconds}s",
                            "exception": exc,
                        }
                    except Exception as exc:  # provider boundary
                        provider_output = {
                            "ok": False,
                            "error": str(exc),
                            "exception": exc,
                        }
                    finally:
                        close_provider = getattr(provider, "close", None)
                        if callable(close_provider):
                            try:
                                await close_provider()
                            except Exception:
                                logger.debug(
                                    "Provider client close failed", exc_info=True
                                )
                except asyncio.CancelledError:
                    budget_policy.cancel(reservation_id)
                    raise

                duration_ms = max(
                    0, int((datetime.now(UTC) - attempt_started).total_seconds() * 1000)
                )
                context.provider_latency_ms += duration_ms
                if provider_output.get("ok"):
                    admission.record_success()
                    usage, tokens_in, tokens_out, cost = self._price_provider_usage(
                        provider_output, model, started, web_search=web_search
                    )
                    attempts.append(
                        {
                            "provider": provider_type,
                            "model": model,
                            "call_index": context.provider_call_count,
                            "retry_index": retry_index,
                            "status": "completed",
                            "duration_ms": duration_ms,
                            "completion": provider_output.get("completion"),
                        }
                    )
                    total_latency_ms = max(
                        0,
                        int((datetime.now(UTC) - started).total_seconds() * 1000),
                    )
                    record_ai_request(
                        provider=provider_type,
                        duration_ms=duration_ms,
                        success=True,
                        attempt_latency_ms=duration_ms,
                        total_latency_ms=total_latency_ms,
                        retry_backoff_ms=total_backoff_ms,
                        mode=request.mode.value,
                    )
                    GATEWAY_PROMETHEUS_METRICS.record_usage(
                        provider_type,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                        estimated_cost_usd=cost,
                    )
                    persisted = await self.gateway._record_usage(
                        provider_record.id,
                        provider_type,
                        request.user_id,
                        request.api_key_id,
                        context.trace_id,
                        request.session_id,
                        model,
                        tokens_in,
                        tokens_out,
                        duration_ms,
                        True,
                        estimated_cost_usd=cost,
                        purpose=attempt.purpose,
                        request_stage=attempt.request_stage,
                        attempt_number=attempt.attempt_number,
                        retry_index=attempt.retry_index,
                        reservation_id=reservation_id,
                        status="completed",
                        disclosed_categories=disclosed_categories,
                        idempotency_key=attempt.idempotency_key,
                        started_at=attempt_started,
                        ended_at=datetime.now(UTC),
                    )
                    if persisted is False or (
                        reservation_id is not None and not persisted
                    ):
                        return {
                            "ok": False,
                            "error": "Provider usage ledger persistence failed",
                            "retryable": False,
                            "attempts": attempts,
                            "failure": {
                                "class": ProviderFailureClass.PERSISTENCE.value,
                                "code": "PROVIDER_LEDGER_PERSISTENCE_FAILED",
                                "replayable": False,
                            },
                        }
                    effect_receipt = self.extended_subsystems.bind_effect_receipt(
                        service="ProviderGatewayService",
                        operation=f"{purpose}:provider_call",
                        resource_id=(
                            f"{context.trace_id}:{context.provider_call_count}"
                        ),
                        request_payload={
                            "provider": provider_type,
                            "model": model,
                            "message_sha256": (
                                self.extended_subsystems.sha256_payload(
                                    context.provider_messages
                                )
                            ),
                        },
                        result_payload={
                            "answer_sha256": sha256(
                                str(provider_output.get("answer") or "").encode("utf-8")
                            ).hexdigest(),
                            "usage": usage,
                            "ledger_persisted": True,
                        },
                        idempotency_key=(
                            f"{request.request_id}:{purpose}:"
                            f"{context.provider_call_count}"
                        ),
                        ka_execution=provider_plan,
                        proposal_ids=[],
                    )
                    try:
                        provider_monitor = (
                            await self.extended_subsystems.monitor_provider_result(
                                request_id=request.request_id,
                                trace_id=context.trace_id,
                                principal_id=str(
                                    request.user_id or request.api_key_id or ""
                                )
                                or None,
                                duration_ms=duration_ms,
                            )
                        )
                        provider_monitoring_decision = (
                            self.extended_subsystems.provider_monitoring_decision(
                                provider_monitor
                            )
                        )
                    except KnowledgeLifecycleError:
                        logger.exception(
                            "Provider result KA monitoring failed for request %s",
                            request.request_id,
                        )
                        return {
                            "ok": False,
                            "error": "Provider result governance failed",
                            "retryable": False,
                            "attempts": attempts,
                            "ka_lifecycle": {
                                "request_governance": (
                                    self.extended_subsystems.lifecycle_evidence(
                                        provider_plan
                                    )
                                ),
                            },
                            "effect_receipt": effect_receipt.to_dict(),
                            "failure": {
                                "class": ProviderFailureClass.POLICY_BLOCK.value,
                                "code": "PROVIDER_KA_RESULT_GOVERNANCE_FAILED",
                                "replayable": False,
                            },
                        }
                    self._audit_success(context, provider_record, model, usage)
                    fallback_disclosure: dict[str, Any] | None = None
                    if provider_index:
                        fallback_disclosure = {
                            "fallback_used": True,
                            "from_provider": first_provider.provider_type,
                            "to_provider": provider_type,
                            "reason": last_failure.failure_class.value,
                            "header": {
                                "X-DLE-Provider-Fallback": (
                                    f"{first_provider.provider_type}->{provider_type}"
                                )
                            },
                        }
                        request.metadata["provider_fallback_disclosure"] = (
                            fallback_disclosure
                        )
                        context.warnings.append("provider_fallback_used")
                        context.warnings.append(
                            f"provider_fallback_reason:{last_failure.failure_class.value}"
                        )
                        context.warnings.append(
                            f"provider_fallback_from:{first_provider.provider_type}"
                        )
                    return {
                        "ok": True,
                        "answer": provider_output.get("answer", ""),
                        "web_grounding": provider_output.get("web_grounding"),
                        "web_search_requested": web_search,
                        "usage": usage,
                        "provider_used": provider_type,
                        "model_used": model,
                        "completion": provider_output.get("completion"),
                        "attempts": attempts,
                        "fallback_disclosure": fallback_disclosure,
                        "ka_lifecycle": {
                            "request_governance": (
                                self.extended_subsystems.lifecycle_evidence(
                                    provider_plan
                                )
                            ),
                            "response_monitoring": (
                                self.extended_subsystems.lifecycle_evidence(
                                    provider_monitor
                                )
                            ),
                            "response_monitoring_decision": (
                                provider_monitoring_decision
                            ),
                        },
                        "effect_receipt": effect_receipt.to_dict(),
                    }

                last_error = str(
                    provider_output.get("error") or "Provider request failed"
                )
                last_failure = classify_provider_failure(
                    provider_output.get("exception") or last_error
                )
                explicit_failure = provider_output.get("failure")
                last_failure_payload = (
                    dict(explicit_failure)
                    if isinstance(explicit_failure, dict)
                    else None
                )
                retryable = last_failure.retryable
                attempts.append(
                    {
                        "provider": provider_type,
                        "model": model,
                        "call_index": context.provider_call_count,
                        "retry_index": retry_index,
                        "status": "failed",
                        "retryable": retryable,
                        "failure_class": last_failure.failure_class.value,
                        "duration_ms": duration_ms,
                    }
                )
                if last_failure.failure_class in {
                    ProviderFailureClass.NETWORK,
                    ProviderFailureClass.PROVIDER_OUTAGE,
                    ProviderFailureClass.TIMEOUT,
                }:
                    admission.record_failure()
                total_latency_ms = max(
                    0, int((datetime.now(UTC) - started).total_seconds() * 1000)
                )
                record_ai_request(
                    provider=provider_type,
                    duration_ms=duration_ms,
                    success=False,
                    attempt_latency_ms=duration_ms,
                    total_latency_ms=total_latency_ms,
                    retry_backoff_ms=total_backoff_ms,
                    mode=request.mode.value,
                )
                _, failed_in, failed_out, failed_cost = self._price_provider_usage(
                    provider_output, model, started, web_search=web_search
                )
                GATEWAY_PROMETHEUS_METRICS.record_usage(
                    provider_type,
                    tokens_in=failed_in,
                    tokens_out=failed_out,
                    estimated_cost_usd=failed_cost,
                )
                persisted = await self.gateway._record_usage(
                    provider_record.id,
                    provider_type,
                    request.user_id,
                    request.api_key_id,
                    context.trace_id,
                    request.session_id,
                    model,
                    failed_in,
                    failed_out,
                    duration_ms,
                    False,
                    estimated_cost_usd=failed_cost,
                    purpose=attempt.purpose,
                    request_stage=attempt.request_stage,
                    attempt_number=attempt.attempt_number,
                    retry_index=attempt.retry_index,
                    reservation_id=reservation_id,
                    status="failed",
                    error_class=last_failure.failure_class.value,
                    error_code="PROVIDER_FAILURE",
                    error_message=last_error,
                    disclosed_categories=disclosed_categories,
                    idempotency_key=attempt.idempotency_key,
                    started_at=attempt_started,
                    ended_at=datetime.now(UTC),
                )
                if persisted is False or (reservation_id is not None and not persisted):
                    return {
                        "ok": False,
                        "error": "Provider usage ledger persistence failed",
                        "retryable": False,
                        "attempts": attempts,
                        "failure": {
                            "class": ProviderFailureClass.PERSISTENCE.value,
                            "code": "PROVIDER_LEDGER_PERSISTENCE_FAILED",
                            "replayable": False,
                        },
                    }
                if not probing and retry_index + 1 < max_attempts and retryable:
                    delay = last_failure.retry_after_seconds
                    if delay is None:
                        ceiling = min(4.0, 0.5 * (2**retry_index))
                        delay = random.uniform(ceiling / 2, ceiling)
                    remaining = self._remaining_seconds(context)
                    if remaining > delay:
                        backoff_ms = max(0.0, float(delay) * 1000.0)
                        total_backoff_ms += backoff_ms
                        record_ai_retry_backoff(
                            provider=provider_type,
                            backoff_ms=backoff_ms,
                            mode=request.mode.value,
                        )
                        GATEWAY_PROMETHEUS_METRICS.record_retry(provider_type)
                        await asyncio.sleep(delay)
                        continue
                break

        self._audit_failure(context, "PROVIDER_FAILURE", last_error)
        return {
            "ok": False,
            "error": last_error,
            "retryable": last_failure.retryable,
            "attempts": attempts,
            "failure": last_failure_payload or last_failure.to_dict(),
        }

    async def _complete_local_review(self, context: GovernedContext) -> GovernedResult:
        for layer_id in ("L6", "L7", "L8", "L9"):
            skipped_stage = self._begin_layer(
                context,
                layer_id,
                {"mode": GovernedMode.LOCAL_REVIEW.value},
            )
            skipped = LayerExecution(
                ok=True,
                outputs={
                    "layer_id": layer_id,
                    "reason": "no_provider_candidate_in_local_review_mode",
                },
                ka_plan={
                    "schema_version": "dle.ka-stage-plan.v1",
                    "layer_id": layer_id,
                    "selected_ids": [],
                    "selection_state": "not_applicable",
                    "effects_authorized": False,
                },
            )
            self._finish_layer(
                context,
                skipped_stage,
                layer_id,
                skipped,
                terminal_status=GovernedStageStatus.SKIPPED,
            )
        if context.evidence:
            source_lines = "\n".join(
                f"- [{item.citation_label}] {item.title or item.source_id} "
                f"(source_id={item.source_id})"
                for item in context.evidence
            )
            answer = (
                "Local review completed without a provider answer. "
                "Retrieved sources:\n" + source_lines
            )
        else:
            answer = (
                "Local review completed without a provider answer. "
                "No matching local sources were retrieved."
            )
        context.reasoning.candidate = answer
        self._stage_memory_proposal(context, answer)
        l10_stage = self._begin_layer(
            context,
            "L10",
            {"mode": GovernedMode.LOCAL_REVIEW.value},
        )
        l10 = await self._resolve_layer_execution(
            self.layer_stages.l10(
                context,
                final_action="local_review",
            )
        )
        self._finish_layer(context, l10_stage, "L10", l10)
        if not l10.ok:
            return await self._failure(
                context,
                kind=GovernedFailureKind.POLICY_BLOCK,
                code=l10.error_code or "L10_RELEASE_BLOCK",
                message="The local review did not pass the release gate",
                stage=l10_stage.name,
                details=l10.outputs,
            )

        stage = self._begin(
            context,
            "local_review",
            "result",
            {"source_ids": [item.source_id for item in context.evidence]},
        )
        answer = str(l10.outputs.get("released_content") or answer)
        if context.lifecycle_failures:
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="LIFECYCLE_PUBLICATION_FAILURE",
                message="The local review was not released because lifecycle publication failed",
                stage=l10_stage.name,
                details={"failure_count": len(context.lifecycle_failures)},
            )
        if context.memory_proposal is not None:
            context.memory_proposal.content = answer
        await self._qualify_and_commit_memory(context)
        self._finish(
            context,
            stage,
            GovernedStageStatus.COMPLETED,
            outputs={"provider_called": False, "source_count": len(context.evidence)},
        )
        if context.lifecycle_failures:
            return await self._failure(
                context,
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="LIFECYCLE_PUBLICATION_FAILURE",
                message="The local review was not released because lifecycle publication failed",
                stage=stage.name,
                details={"failure_count": len(context.lifecycle_failures)},
            )
        result = GovernedResult(
            trace_id=context.trace_id,
            ok=True,
            status="completed",
            mode=context.request.mode,
            answer=answer,
            usage={"provider_call_count": 0},
            coordinate=context.routing.get("axis_vector"),
            tier=context.routing.get("tier"),
            stages=context.stages,
            evidence=context.evidence,
            claims=[],
            warnings=context.warnings,
            metadata=self._metadata(context),
        )
        await self._persist_release(context, result)
        return result

    async def _cancel(self, context: GovernedContext, stage: str) -> GovernedResult:
        return await self._failure(
            context,
            kind=GovernedFailureKind.CANCELLED,
            code="REQUEST_CANCELLED",
            message="Request cancelled",
            stage=stage,
        )

    async def _failure(
        self,
        context: GovernedContext,
        *,
        kind: GovernedFailureKind,
        code: str,
        message: str,
        stage: str,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> GovernedResult:
        # A logged failure is not the successful release receipt. Withdraw
        # any pending write before constructing the failure's audit payload.
        if (
            context.memory_proposal is not None
            and context.memory_proposal.awaiting_trace
        ):
            self._withdraw_memory(context)
        if context.stages and context.stages[-1].status is GovernedStageStatus.RUNNING:
            terminal_status = (
                GovernedStageStatus.CANCELLED
                if kind in {GovernedFailureKind.CANCELLED, GovernedFailureKind.TIMEOUT}
                else GovernedStageStatus.FAILED
            )
            self._finish(
                context,
                context.stages[-1],
                terminal_status,
                error_code=code,
            )
        failure = GovernedFailure(
            kind=kind,
            code=code,
            message=message,
            stage=stage,
            retryable=retryable,
            details=details or {},
        )
        result = GovernedResult(
            trace_id=context.trace_id,
            ok=False,
            status=kind.value,
            mode=context.request.mode,
            provider_used=context.request.metadata.get("last_provider_used"),
            model_used=context.request.metadata.get("last_model_used")
            or context.request.model,
            coordinate=context.routing.get("axis_vector") if context.routing else None,
            tier=context.routing.get("tier") if context.routing else None,
            stages=context.stages,
            evidence=context.evidence,
            claims=context.claims,
            citations=context.citations,
            validators=context.validators,
            confidence_measurement=context.confidence_measurement,
            convergence=context.convergence_decisions[-1]
            if context.convergence_decisions
            else None,
            warnings=context.warnings,
            failure=failure,
            metadata=self._metadata(context),
        )
        await self._persist(context, result)
        return result

    def _withhold_unpublished_result(
        self, context: GovernedContext, result: GovernedResult
    ) -> None:
        """Keep a failure receipt without staging an unpublished answer."""
        self._withdraw_memory(context)
        if result.ok:
            result.ok = False
            result.status = GovernedFailureKind.INTERNAL_FAILURE.value
            result.failure = GovernedFailure(
                kind=GovernedFailureKind.INTERNAL_FAILURE,
                code="LIFECYCLE_PUBLICATION_FAILURE",
                message="The governed result was not released because lifecycle publication failed",
                stage="persistence",
                retryable=False,
                details={"failure_count": len(context.lifecycle_failures)},
            )
        elif result.failure is not None:
            # A prior refusal keeps its code and stage. Its detailed policy
            # outputs may contain the rejected candidate.
            result.failure.details = {"failure_count": len(context.lifecycle_failures)}
        result.answer = ""
        result.claims = []
        result.citations = []
        result.evidence = []
        result.validators = []
        result.completion = None
        result.convergence = None
        result.warnings = context.warnings
        # Intermediate layers, claims and policy outputs can contain the
        # full candidate even when the final answer field is empty.
        for stage in context.stages:
            stage.inputs = {}
            stage.outputs = {}
        result.metadata = {
            "contract_version": context.request.contract_version,
            "request_id": context.request.request_id,
            "source": context.request.source,
            "principal_kind": context.request.principal_kind,
            "lifecycle_failures": list(context.lifecycle_failures),
            "provider_call_count": context.provider_call_count,
            "provider_call_budget": result.metadata.get("provider_call_budget"),
            "memory_lifecycle": context.memory_proposal.to_dict()
            if context.memory_proposal is not None
            else None,
            "policy_decisions": [
                {
                    "stage": decision.stage,
                    "policy_id": decision.policy_id,
                    "rule_id": decision.rule_id,
                    "decision": decision.decision,
                }
                for decision in context.policy_decisions
            ],
        }

    async def _persist(self, context: GovernedContext, result: GovernedResult) -> bool:
        persistence = self._begin(
            context,
            "persistence",
            "persistence",
            {
                "trace_id": context.trace_id,
                "stage_count_before_persistence": len(context.stages),
            },
        )
        try:
            # Internal lifecycle publication gates the answer. Client
            # notification must wait for the SQL transaction to commit.
            persistence.finish(
                GovernedStageStatus.COMPLETED,
                outputs={"trace_id": context.trace_id},
            )
            self._publish_transition(context, persistence)
            if context.lifecycle_failures:
                from backend.governed_execution.trace_persistence import (
                    extract_release_governance,
                )

                # Retain containment decisions without their candidate-bearing KA outputs.
                restrictions = extract_release_governance({"metadata": result.metadata})
                self._withhold_unpublished_result(context, result)
                payload = {**result.to_dict(), **restrictions}
            else:
                payload = result.to_dict()
                payload["metadata"] = self._metadata(context, **result.metadata)
            payload["trace"] = [stage.to_dict() for stage in context.stages]
            payload["latency_ms"] = sum(
                stage.duration_ms or 0
                for stage in context.stages
                if stage is not persistence
            )
            persisted = await self.gateway._create_trace_run(
                payload,
                context.query or context.request.query_text(),
                context.trace_id,
                str(context.request.user_id)
                if context.request.user_id is not None
                else "anonymous",
                context.request.session_id,
                result.model_used or context.request.model or "unknown",
            )
            if not persisted:
                raise RuntimeError("governed trace transaction did not commit")
            self._notify_stage(context, persistence)
            if (
                result.ok
                and context.memory_proposal is not None
                and context.memory_proposal.awaiting_trace
            ):
                await asyncio.to_thread(
                    self.knowledge_lifecycle.confirm_validated_memory,
                    context.memory_proposal,
                )
            result.stages = context.stages
            return True
        except Exception as exc:  # noqa: BLE001 - persistence boundary
            self._finish(
                context,
                persistence,
                GovernedStageStatus.FAILED,
                outputs={"error_type": type(exc).__name__},
                error_code="TRACE_PERSISTENCE_FAILURE",
            )
            context.warnings.append("trace_persistence_failed")
            result.stages = context.stages
            return False

    def _withdraw_memory(self, context: GovernedContext) -> None:
        proposal = context.memory_proposal
        if proposal is None:
            return
        proposal.content = ""
        if not proposal.applied:
            return
        try:
            restored = self.knowledge_lifecycle.rollback_validated_memory(proposal)
        except (OSError, ValueError, KnowledgeLifecycleError) as exc:
            logger.error(
                "Memory rollback failed for %s (%s)",
                context.trace_id,
                type(exc).__name__,
            )
            restored = False
        if not restored:
            proposal.state = "rollback_failed"
            proposal.receipt = {
                "service": "UnifiedMemoryService",
                "status": proposal.state,
            }
            context.warnings.append("validated_memory_rollback_failed")

    async def _persist_release(
        self, context: GovernedContext, result: GovernedResult
    ) -> None:
        try:
            if await self._persist(context, result):
                return
        except asyncio.CancelledError:
            self._withdraw_memory(context)
            raise
        self._withdraw_memory(context)
        if context.memory_proposal is not None:
            result.metadata["memory_lifecycle"] = context.memory_proposal.to_dict()
        self._apply_persistence_failure(context, result)

    @staticmethod
    def _apply_persistence_failure(
        context: GovernedContext, result: GovernedResult
    ) -> None:
        result.ok = False
        result.status = GovernedFailureKind.INTERNAL_FAILURE.value
        result.answer = ""
        result.failure = GovernedFailure(
            kind=GovernedFailureKind.INTERNAL_FAILURE,
            code="TRACE_PERSISTENCE_FAILURE",
            message="Provider result was not released because its governed trace did not persist",
            stage="persistence",
            retryable=False,
            details={"provider_succeeded": True},
        )
        result.warnings = context.warnings

    @staticmethod
    def _apply_chat_persistence_failure(
        context: GovernedContext,
        result: GovernedResult,
        *,
        code: str,
    ) -> None:
        result.ok = False
        result.status = GovernedFailureKind.INTERNAL_FAILURE.value
        result.answer = ""
        result.failure = GovernedFailure(
            kind=GovernedFailureKind.INTERNAL_FAILURE,
            code=code,
            message="Provider result was not released because the chat transcript did not persist",
            stage="persistence",
            retryable=False,
            details={"provider_succeeded": True},
        )
        result.warnings = context.warnings

    def _begin(
        self,
        context: GovernedContext,
        name: str,
        stage_type: str,
        inputs: dict[str, Any],
    ) -> GovernedStage:
        stage = context.add_stage(name, stage_type, inputs)
        self._emit(context, stage)
        return stage

    def _begin_layer(
        self,
        context: GovernedContext,
        layer_id: str,
        inputs: dict[str, Any],
        *,
        iteration: int = 0,
    ) -> GovernedStage:
        layer_number = int(layer_id.removeprefix("L"))
        suffix = f"_{iteration}" if iteration else ""
        return self._begin(
            context,
            f"layer_{layer_number}_{LAYER_NAMES[layer_id]}{suffix}",
            "reasoning_layer",
            {
                "layer_id": layer_id,
                "iteration": iteration,
                **inputs,
            },
        )

    def _finish_layer(
        self,
        context: GovernedContext,
        stage: GovernedStage,
        layer_id: str,
        execution: LayerExecution,
        *,
        iteration: int = 0,
        metrics: dict[str, Any] | None = None,
        terminal_status: GovernedStageStatus | None = None,
    ) -> None:
        status = terminal_status or (
            GovernedStageStatus.COMPLETED
            if execution.ok
            else GovernedStageStatus.FAILED
        )
        outputs = {
            **execution.outputs,
            "ka_plan": execution.ka_plan,
            "selected_ka_ids": execution.selected_ka_ids,
            "ka_results": execution.ka_results,
        }
        self._finish(
            context,
            stage,
            status,
            outputs=outputs,
            metrics=metrics,
            error_code=execution.error_code,
        )
        context.reasoning.record_layer(
            layer_id=layer_id,
            name=LAYER_NAMES[layer_id],
            iteration=iteration,
            stage=stage,
            selected_ka_ids=execution.selected_ka_ids,
            ka_plan=execution.ka_plan,
            ka_results=execution.ka_results,
            decisions=execution.decisions,
            effects=execution.effects,
        )

    def _finish(
        self,
        context: GovernedContext,
        stage: GovernedStage,
        status: GovernedStageStatus,
        *,
        outputs: dict[str, Any] | None = None,
        metrics: dict[str, Any] | None = None,
        error_code: str | None = None,
    ) -> None:
        stage.finish(status, outputs=outputs, metrics=metrics, error_code=error_code)
        self._emit(context, stage)

    def _emit(self, context: GovernedContext, stage: GovernedStage) -> None:
        self._publish_transition(context, stage)
        self._notify_stage(context, stage)

    def _publish_transition(
        self, context: GovernedContext, stage: GovernedStage
    ) -> None:
        trace_id = context.trace_id
        try:
            transition = self.transition_publisher.publish_stage(trace_id, stage)
            context.lifecycle_transitions.append(
                {
                    "stage_id": stage.stage_id,
                    "status": stage.status.value,
                    **transition,
                }
            )
            if stage.status is not GovernedStageStatus.RUNNING:
                context.lifecycle_transitions.extend(
                    self.transition_publisher.publish_ka_results(trace_id, stage)
                )
        except Exception as exc:  # noqa: BLE001 - recorded release dependency
            failure = {
                "stage_id": stage.stage_id,
                "stage_name": stage.name,
                "status": stage.status.value,
                "error_type": type(exc).__name__,
            }
            if failure not in context.lifecycle_failures:
                context.lifecycle_failures.append(failure)
            if "lifecycle_transition_publication_failed" not in context.warnings:
                context.warnings.append("lifecycle_transition_publication_failed")

    def _notify_stage(self, context: GovernedContext, stage: GovernedStage) -> None:
        trace_id = context.trace_id
        context.trace_event_sequence += 1
        stage.metrics["trace_sequence"] = context.trace_event_sequence
        payload = present_stage_event(
            trace_id,
            stage,
            sequence=context.trace_event_sequence,
        )
        if self.event_sink is not None:
            self.event_sink(trace_id, payload)
            return
        try:
            from backend.websocket import emit_trace_stage_update

            emit_trace_stage_update(trace_id, payload)
        except Exception:
            logger.debug(
                "Trace stage update could not be emitted",
                exc_info=True,
            )

    @staticmethod
    def _apply_governance_decision(request: GovernedRequest, decision: Any) -> None:
        request.metadata["governance_flags"] = list(decision.governance_flags)
        request.metadata["estimated_request_tokens"] = decision.estimated_request_tokens
        if decision.prompt_template_key:
            request.metadata["prompt_template_key"] = decision.prompt_template_key
            request.metadata["prompt_template_version"] = (
                decision.prompt_template_version
            )
        if decision.routing_policy_name:
            request.metadata["routing_policy_name"] = decision.routing_policy_name
            request.metadata["routing_policy_version"] = decision.routing_policy_version
        if decision.allowed_provider_types:
            requested = set(request.metadata.get("allowed_provider_types") or ())
            request.metadata["allowed_provider_types"] = sorted(
                requested & decision.allowed_provider_types
                if requested
                else decision.allowed_provider_types
            )
        if decision.allowed_models:
            requested = set(request.metadata.get("allowed_models") or ())
            request.metadata["allowed_models"] = sorted(
                requested & decision.allowed_models
                if requested
                else decision.allowed_models
            )

    def _audit_success(
        self, context: GovernedContext, provider: Any, model: str, usage: dict[str, Any]
    ) -> None:
        self.gateway._governance.record_audit_event(
            run_id=context.trace_id,
            user_id=context.request.user_id,
            api_key_id=context.request.api_key_id,
            provider=getattr(provider, "provider_type", "unknown"),
            model=model,
            model_version=getattr(provider, "api_version", None) or "unknown",
            governance_flags=context.request.metadata.get("governance_flags"),
            request_tokens_estimate=context.request.metadata.get(
                "estimated_request_tokens"
            ),
            tokens_in=usage.get("prompt_tokens"),
            tokens_out=usage.get("completion_tokens"),
            estimated_cost_usd=usage.get("estimated_cost_usd"),
            success=True,
            metadata={
                "timestamp": datetime.now(UTC).isoformat(),
                "contract_version": context.request.contract_version,
            },
        )

    def _audit_failure(
        self, context: GovernedContext, code: str, message: str | None
    ) -> None:
        self.gateway._governance.record_audit_event(
            run_id=context.trace_id,
            user_id=context.request.user_id,
            api_key_id=context.request.api_key_id,
            provider=context.request.metadata.get("last_provider_used")
            or context.request.provider,
            model=context.request.metadata.get("last_model_used")
            or context.request.model
            or "unknown",
            model_version="unknown",
            governance_flags=context.request.metadata.get("governance_flags"),
            request_tokens_estimate=context.request.metadata.get(
                "estimated_request_tokens"
            ),
            success=False,
            error_code=code,
            error_message=message,
            metadata={
                "timestamp": datetime.now(UTC).isoformat(),
                "contract_version": context.request.contract_version,
            },
        )

    @staticmethod
    async def _resolve_layer_execution(value: Any) -> Any:
        """Await production stages while retaining synchronous adapter compatibility."""
        if inspect.isawaitable(value):
            return await value
        return value

    @staticmethod
    def _metadata(context: GovernedContext, **extra: Any) -> dict[str, Any]:
        total_elapsed_ms = max(
            0, int((time.monotonic() - context.started_monotonic) * 1000)
        )
        return {
            "contract_version": context.request.contract_version,
            "request_id": context.request.request_id,
            "source": context.request.source,
            "principal_kind": context.request.principal_kind,
            "dmrf": context.routing,
            "dsqp": context.dsqp,
            "truthcore": context.truthcore,
            "reasoning_state": context.reasoning.to_dict(),
            "policy_decisions": [
                decision.to_dict() for decision in context.policy_decisions
            ],
            "knowledge_lifecycle": dict(
                context.request.metadata.get("_knowledge_lifecycle") or {}
            ),
            "lifecycle_transitions": list(context.lifecycle_transitions),
            "lifecycle_failures": list(context.lifecycle_failures),
            "memory_lifecycle": (
                context.memory_proposal.to_dict()
                if context.memory_proposal is not None
                else None
            ),
            "provider_call_count": context.provider_call_count,
            "provider_latency_ms": context.provider_latency_ms,
            "orchestration_overhead_ms": max(
                0, total_elapsed_ms - context.provider_latency_ms
            ),
            "deadline_seconds": context.request.metadata.get("deadline_seconds"),
            "provider_budget": context.request.metadata.get("provider_budget"),
            "provider_call_budget": {
                "max_calls": int(
                    context.request.metadata.get("_provider_call_limit") or 0
                ),
                "calls_used": context.provider_call_count,
            },
            "refinement_cycles": context.refinement_cycles,
            "refinement_disposition": context.refinement_disposition.to_dict(),
            "confidence_measurement": context.confidence_measurement.to_dict()
            if context.confidence_measurement
            else None,
            "confidence_display": build_governance_score_display(
                context.confidence_measurement,
                validators=context.validators,
                evidence_count=len(context.evidence),
            ),
            "convergence_decisions": [
                item.to_dict() for item in context.convergence_decisions
            ],
            "source_ids": [item.source_id for item in context.evidence],
            **extra,
        }

    @staticmethod
    def _measurement_status(context: GovernedContext) -> str:
        return (
            str(context.confidence_measurement.status)
            if context.confidence_measurement is not None
            else "not_measured"
        )

    @classmethod
    def _record_refinement_decision(
        cls,
        context: GovernedContext,
        convergence: Any,
    ) -> None:
        if context.request.mode is GovernedMode.STANDARD:
            context.refinement_disposition.convergence_action = convergence.action
            context.refinement_disposition.measurement_status = cls._measurement_status(
                context
            )
            return
        measurement_status = cls._measurement_status(context)
        if measurement_status != "measured":
            context.refinement_disposition = RefinementDisposition(
                status=RefinementDispositionStatus.NOT_MEASURED,
                reason="candidate_measurement_unavailable",
                enabled=True,
                measurement_status=measurement_status,
                convergence_action=convergence.action,
            )
            return
        if convergence.action != "refine":
            context.refinement_disposition = RefinementDisposition(
                status=RefinementDispositionStatus.NOT_NEEDED,
                reason=(
                    "measured_candidate_met_release_gate"
                    if convergence.action == "finalize"
                    else "convergence_did_not_request_refinement"
                ),
                enabled=True,
                measurement_status=measurement_status,
                convergence_action=convergence.action,
            )
            return
        context.refinement_disposition.measurement_status = measurement_status
        context.refinement_disposition.convergence_action = convergence.action

    @staticmethod
    def _cancel_requested(request: GovernedRequest) -> bool:
        value = request.metadata.get("cancel_requested")
        if callable(value):
            try:
                return bool(value())
            except Exception:  # noqa: BLE001 - callback is caller-owned
                return True
        return bool(value)

    @staticmethod
    def _remaining_seconds(context: GovernedContext) -> float:
        if context.deadline_at_monotonic is None:
            return 300.0
        return max(0.0, context.deadline_at_monotonic - time.monotonic())

    @staticmethod
    def _disclosed_categories(context: GovernedContext) -> list[str]:
        categories = ["user_prompt"]
        if context.evidence:
            categories.append("retrieved_text")
        if context.dsqp:
            categories.append("persona_content")
        if context.truthcore:
            categories.append("truthcore_results")
        if any(
            message.get("role") == "assistant" for message in context.provider_messages
        ):
            categories.append("prior_provider_output")
        return categories

    @staticmethod
    def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError):
            parsed = default
        return max(minimum, min(maximum, parsed))


def _build_governed_orchestrator(gateway: Any, **kwargs: Any) -> Any:
    """Resolve GovernedExecutionOrchestrator via module globals for test patching."""
    return GovernedExecutionOrchestrator(gateway, **kwargs)


def register_default_orchestrator() -> None:
    """Ensure GovernedExecutionOrchestrator is registered with LLMGateway."""
    register_orchestrator_factory(_build_governed_orchestrator)


register_default_orchestrator()
