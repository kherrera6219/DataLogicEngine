"""
TruthCore Engine - Adaptive Reasoning with 5-Tier Workflows

Integrates with:
- UKG SimulationEngine
- KAMasterController
- QuadPersonaEngine
- 17-Axis System
"""

import asyncio
import logging
import time
import uuid
from datetime import UTC, datetime
from functools import partial
from typing import Optional, Any

from backend.knowledge_algorithms.consumer import (
    execute_required_ka,
    require_output_field,
)
from backend.truth_engine.truth_core.historical_embeddings import serialize_embedding
from backend.truth_engine.truth_core.persona_scaling_bridge import (
    orchestration_summary,
    scaling_decision_from_sufficiency,
)
from backend.truth_engine.truth_core.personas import PersonaEnhancer
from core.persona.quad.persona_scaling.sufficiency import (
    GatewayPersonaSufficiencyTool as PersonaSufficiencyTool,
)

logger = logging.getLogger(__name__)

# Test/compatibility injection point only. The legacy refinement module is
# imported lazily by the private historical workflow and is not part of the
# governed product assembly.
RefinementOrchestrator: Any = None

_default_gateway_factory: Any = None


def register_gateway_factory(factory: Any) -> None:
    """Register the LLMGateway constructor without introducing a static cycle."""
    global _default_gateway_factory
    _default_gateway_factory = factory


class TruthCoreEngine:
    """
    Central orchestrator for Truth Engine reasoning workflows.

    Provides 5-tier adaptive processing:
    - Trivial: Direct answer, temperature 0
    - Moderate: Hybrid RAG + Chain of Thought
    - High-Stakes: 12-step refinement workflow
    - Extreme: GNN/NN/Quantum simulations
    - Autonomous: Governed multi-agent planning
    """

    TIERS = {
        "trivial": {"sla_seconds": 1, "priority": 0, "description": "Direct Answer"},
        "moderate": {
            "sla_seconds": 3,
            "priority": 1,
            "description": "Hybrid Vector RAG + CoT",
        },
        "high_stakes": {
            "sla_seconds": 10,
            "priority": 2,
            "description": "12-Step Refinement Workflow",
        },
        "extreme": {
            "sla_seconds": 60,
            "priority": 3,
            "description": "GNN/NN/Quantum Simulations",
        },
        "autonomous": {
            "sla_seconds": 300,
            "priority": 4,
            "description": "Governed Multi-Agent",
        },
    }

    REFINEMENT_STEPS = [
        "intent_parsing",  # Layer 1
        "hybrid_retrieval",  # Layer 2
        "deep_research",  # Layer 3
        "pov_expansion",  # Layer 4
        "multi_persona_reasoning",  # Layer 5
        "quant_validation",  # Layer 6
        "agi_planning",  # Layer 7
        "trust_validation",  # Layer 8
        "meta_reasoning",  # Layer 9
        "final_safety_gate",  # Layer 10
    ]

    def get_workflow_steps(
        self,
        tier: str,
        axis17_context: dict[str, Any] | None = None,
    ) -> list[str]:
        """Dynamically define steps for each complexity tier.

        Phase B wires Axis 17 as the FROST mode selector. When supplied, its
        `truth_engine_mode` can force the full regulatory/refinement path.
        """
        if axis17_context:
            mode = str(axis17_context.get("truth_engine_mode") or "").lower()
            if mode in {"regulatory_strict", "full_refinement", "governed_agentic"}:
                tier = "high_stakes" if mode == "regulatory_strict" else "extreme"

        if tier == "trivial":
            return ["intent_parsing", "final_safety_gate"]
        elif tier == "moderate":
            return [
                "intent_parsing",
                "hybrid_retrieval",
                "multi_persona_reasoning",
                "final_safety_gate",
            ]
        elif tier == "high_stakes":
            return [
                "intent_parsing",
                "hybrid_retrieval",
                "multi_persona_reasoning",
                "quant_validation",
                "trust_validation",
                "meta_reasoning",
                "final_safety_gate",
            ]
        elif tier == "extreme":
            return [
                "intent_parsing",
                "hybrid_retrieval",
                "deep_research",
                "pov_expansion",
                "multi_persona_reasoning",
                "quant_validation",
                "agi_planning",
                "trust_validation",
                "meta_reasoning",
                "final_safety_gate",
            ]
        elif tier == "autonomous":
            # Autonomous adds loopback triggers and adaptive preemption
            return self.get_workflow_steps("extreme") + ["memory_patch"]
        return self.get_workflow_steps("moderate")

    def __init__(
        self,
        db_session=None,
        simulation_engine=None,
        ka_controller=None,
        axis_system=None,
        *,
        gateway_factory: Any = None,
    ):
        """Initialize TruthCore with optional integrations."""
        self.db_session = db_session
        self._gateway_factory = gateway_factory
        self.simulation_engine = simulation_engine
        self.ka_controller = ka_controller
        self.axis_system = axis_system

        # Initialize Layer 6 Service
        self.quant_service: Optional[Any]
        try:
            from backend.truth_engine.truth_gate.quant import QuantValidationService

            self.quant_service = QuantValidationService(ka_controller)
        except ImportError:
            logger.warning("Layer 6 QuantValidationService not found, skipping.")
            self.quant_service = None

        # Initialize Layer 7 AGI Planner
        self.agi_planner: Optional[Any]
        try:
            from backend.truth_engine.truth_core.agi_planner import AGIPlannerService

            self.agi_planner = AGIPlannerService(
                llm_gateway=ka_controller.llm_gateway if ka_controller else None,
                ka_controller=ka_controller,
            )
        except ImportError:
            logger.warning("Layer 7 AGIPlannerService not found, skipping.")
            self.agi_planner = None

        # Initialize Layer 8 Trust Validation Gateway
        self.trust_gateway: Optional[Any]
        try:
            from backend.truth_engine.truth_gate.trust_validation_gateway import (
                TrustValidationGateway,
            )

            self.trust_gateway = TrustValidationGateway(ka_controller=ka_controller)
        except ImportError:
            logger.warning("Layer 8 TrustValidationGateway not found, skipping.")
            self.trust_gateway = None

        # Initialize Layer 9 MetaReasoningController
        self.meta_reasoning: Optional[Any]
        try:
            from backend.truth_engine.truth_core.meta_reasoning_controller import (
                MetaReasoningController,
            )

            self.meta_reasoning = MetaReasoningController(ka_controller=ka_controller)
        except ImportError:
            logger.warning("Layer 9 MetaReasoningController not found, skipping.")
            self.meta_reasoning = None

        # Initialize Layer 10 EmergenceDetectionController
        self.emergence_gate: Optional[Any]
        try:
            from backend.truth_engine.truth_core.emergence_controller import (
                EmergenceDetectionController,
            )

            self.emergence_gate = EmergenceDetectionController(
                ka_controller=ka_controller
            )
        except ImportError:
            logger.warning("Layer 10 EmergenceDetectionController not found, skipping.")
            self.emergence_gate = None

        # Initialize Persona Enhancer and Sufficiency Tool
        self.persona_enhancer = PersonaEnhancer(
            quad_persona_engine=self.ka_controller
            if hasattr(self.ka_controller, "process_with_persona")
            else None
        )
        self.persona_construction: Optional[Any]
        try:
            from core.system.persona_construction_service import (
                PersonaConstructionService,
            )

            self.persona_construction = PersonaConstructionService()
        except Exception as exc:
            logger.warning("PersonaConstructionService unavailable: %s", exc)
            self.persona_construction = None
        self.sufficiency_tool = PersonaSufficiencyTool()
        self.refinement_orchestrator = (
            RefinementOrchestrator(ka_controller=self.ka_controller)
            if RefinementOrchestrator is not None
            else None
        )
        self.memory_service: Optional[Any]
        try:
            from backend.memory import get_unified_memory_service

            self.memory_service = get_unified_memory_service()
        except Exception as exc:
            logger.warning("UnifiedMemoryService unavailable: %s", exc)
            self.memory_service = None

        self.active_sessions: dict[str, Any] = {}
        logger.info("TruthCore Engine initialized with Final Assembly stack")

    async def execute_governed_preflight(
        self,
        query: str,
        context: dict[str, Any],
        *,
        mode: str = "standard",
    ) -> dict[str, Any]:
        """Execute the deterministic TruthCore work selected for a governed run.

        Provider invocation and final output validation are owned by the
        canonical gateway orchestrator. This preflight therefore runs only the
        KAs whose outputs are supplied to that provider request. It never emits
        planned or fabricated steps.
        """

        selected = [("complexity_routing", "KA-113")]
        if mode == "enhanced":
            selected.append(("algorithm_of_thought", "KA-001"))

        executed: list[dict[str, Any]] = []
        transitions: list[dict[str, Any]] = [
            {"from": "initialized", "to": "running", "reason": "contract_admitted"}
        ]
        for step_name, ka_id in selected:
            started_at = datetime.now(UTC)
            start = time.perf_counter()
            if self.ka_controller is None:
                executed.append(
                    {
                        "step": step_name,
                        "ka_id": ka_id,
                        "status": "failed",
                        "input": {"query": query},
                        "output": {},
                        "error": "ka_controller_unavailable",
                        "started_at": started_at.isoformat(),
                        "completed_at": datetime.now(UTC).isoformat(),
                        "duration_ms": max(
                            0, int((time.perf_counter() - start) * 1000)
                        ),
                    }
                )
                break
            try:
                ka_input = {"query": query, "_production_workflow": True}
                result = await asyncio.to_thread(
                    execute_required_ka,
                    self.ka_controller,
                    ka_id,
                    ka_input,
                    production_workflow=True,
                )
                status = "completed"
                item = {
                    "step": step_name,
                    "ka_id": result.canonical_id,
                    "status": status,
                    "input": ka_input,
                    "output": result.output,
                    "trace_id": result.trace_id,
                    "started_at": started_at.isoformat(),
                    "completed_at": datetime.now(UTC).isoformat(),
                    "duration_ms": max(0, int((time.perf_counter() - start) * 1000)),
                }
                executed.append(item)
                transitions.append(
                    {
                        "from": "running",
                        "to": "running",
                        "reason": f"{ka_id}:{status}",
                    }
                )
            except Exception as exc:
                executed.append(
                    {
                        "step": step_name,
                        "ka_id": ka_id,
                        "status": "failed",
                        "input": {"query": query},
                        "output": {},
                        "error": type(exc).__name__,
                        "started_at": started_at.isoformat(),
                        "completed_at": datetime.now(UTC).isoformat(),
                        "duration_ms": max(
                            0, int((time.perf_counter() - start) * 1000)
                        ),
                    }
                )
                break

        ok = bool(executed) and all(item["status"] == "completed" for item in executed)
        transitions.append(
            {
                "from": "running" if ok else "failed",
                "to": "completed" if ok else "failed",
                "reason": "all_selected_steps_completed"
                if ok
                else "selected_step_failed",
            }
        )
        failure = None
        if not ok:
            failed_step = next(
                (item for item in executed if item.get("status") == "failed"),
                None,
            )
            failure = {
                "kind": "ka_execution_failure",
                "code": "TRUTHCORE_KA_FAILURE",
                "step": failed_step.get("step") if failed_step else None,
                "ka_id": failed_step.get("ka_id") if failed_step else None,
                "message": failed_step.get("error")
                if failed_step
                else "No TruthCore step executed",
            }
        return {
            "contract_version": "truthcore-preflight.v1",
            "ok": ok,
            "state": "completed" if ok else "failed",
            "mode": mode,
            "input_contract": {
                "query": query,
                "mode": mode,
                "context_keys": sorted(context),
            },
            "steps_executed": executed,
            "context_keys": sorted(context),
            "state_transitions": transitions,
            "failure": failure,
        }

    async def determine_tier(
        self, query: str, context: dict[str, Any] | None = None
    ) -> str:
        """Determines workflow tier using rule-based fallback and AI-driven KA-005."""
        context = context or {}
        if context.get("force_tier"):
            return context["force_tier"]

        # Production Logic: Use KA-005 for Query Classification
        try:
            if self.ka_controller:
                loop = asyncio.get_event_loop()
                ka_result = await loop.run_in_executor(
                    None,
                    partial(
                        execute_required_ka,
                        self.ka_controller,
                        "KA-005",
                        {"query": query, "context": context},
                    ),
                )
                tier = require_output_field(ka_result, "suggested_tier")
                if tier in self.TIERS:
                    return tier
        except Exception as e:
            logger.warning(f"AI Tiering (KA-005) failed: {e}. Reverting to heuristics.")

        # Heuristic Fallback
        query_len = len(query.split())
        if query_len < 5:
            return "trivial"
        if any(kw in query.lower() for kw in ["risk", "safety", "legal", "compliance"]):
            return "high_stakes"
        return "moderate"

    async def get_routing_profile(
        self, query: str, context: dict[str, Any] | None = None
    ) -> str:
        """Determines routing profile using AI-driven KA-113."""
        context = context or {}
        if context.get("routing_profile"):
            return context["routing_profile"]

        try:
            if self.ka_controller:
                loop = asyncio.get_event_loop()
                ka_result = await loop.run_in_executor(
                    None,
                    partial(
                        execute_required_ka,
                        self.ka_controller,
                        "KA-113",
                        {"query": query, "context": context},
                    ),
                )
                target_pipeline = require_output_field(
                    ka_result,
                    "target_pipeline",
                )
                profile_by_pipeline = {
                    "standard_pipeline": "default",
                    "enhanced_pipeline": "long_context",
                    "code_pipeline": "code",
                }
                if target_pipeline in profile_by_pipeline:
                    return profile_by_pipeline[target_pipeline]
        except Exception as exc:
            logger.warning(
                "KA-113 routing failed: %s. Reverting to explicit heuristics.",
                exc,
            )

        query_lower = query.lower()
        if any(kw in query_lower for kw in ["code", "function", "program", "script"]):
            return "code"
        if len(query) > 5000:
            return "long_context"
        return "default"

    async def create_session(
        self,
        query: str,
        user_id: Optional[int] = None,
        tenant_id: Optional[str] = None,
        context: Optional[dict[str, Any]] = None,
        tier: Optional[str] = None,
    ) -> dict[str, Any]:
        """Create a new TruthCore processing session."""
        session_id = str(uuid.uuid4())
        tier = tier or await self.determine_tier(query, context)
        routing_profile = await self.get_routing_profile(query, context)
        tenant = tenant_id or f"tenant_{user_id or 'default'}"
        input_embedding = serialize_embedding(query)

        session: dict[str, Any] = {
            "session_id": session_id,
            "user_id": user_id,
            "tenant_id": tenant,
            "query": query,
            "input_embedding": input_embedding,
            "tier": tier,
            "routing_profile": routing_profile,
            "status": "created",
            "created_at": datetime.now(UTC).isoformat(),
            "workflow_steps": [],
            "context": context or {},
        }

        if self.db_session:
            try:
                from models import TruthSession

                db_session = TruthSession(
                    session_id=session_id,
                    user_id=user_id,
                    tenant_id=tenant,
                    tier=tier,
                    status="created",
                    query=query,
                    input_embedding=input_embedding,
                    routing_profile=routing_profile,
                    axis_context=context or {},
                )
                self.db_session.add(db_session)
                self.db_session.commit()
                logger.info(f"Persisted TruthSession {session_id} to database")
            except Exception as e:
                logger.error(f"Failed to persist session to DB: {e}")
                self.db_session.rollback()

        self.active_sessions[session_id] = session
        logger.info(
            f"Created TruthCore session {session_id} with tier={tier}, profile={routing_profile}"
        )

        return session

    async def process(self, session_id: str) -> dict[str, Any]:
        """Process a compatibility session through the canonical orchestrator.

        ``_execute_workflow`` remains an internal Phase 6 remediation surface;
        public TruthCore session processing must not create a parallel governed
        request path.
        """
        if session_id not in self.active_sessions:
            if self.db_session:
                try:
                    from models import TruthSession

                    db_sess = (
                        self.db_session.query(TruthSession)
                        .filter_by(session_id=session_id)
                        .first()
                    )
                    if db_sess:
                        self.active_sessions[session_id] = db_sess.to_dict()
                except Exception as e:
                    logger.error(f"Failed to load session from DB: {e}")

            if session_id not in self.active_sessions:
                raise ValueError(f"Session {session_id} not found")

        session = self.active_sessions[session_id]
        session["status"] = "processing"
        session["started_at"] = datetime.now(UTC).isoformat()

        tier = session["tier"]
        query = session["query"]
        context = session.get("context") or session.get("axis_context") or {}

        try:
            from backend.governed_execution.contracts import (
                GovernedMode,
                GovernedRequest,
            )

            gateway_factory = self._gateway_factory or _default_gateway_factory
            if gateway_factory is None:
                raise RuntimeError("truth_core_gateway_factory_not_registered")

            mode = (
                GovernedMode.ENHANCED
                if tier in {"high_stakes", "extreme", "autonomous"}
                else GovernedMode.STANDARD
            )
            governed = await gateway_factory(db_session=self.db_session).execute(
                GovernedRequest(
                    messages=[{"role": "user", "content": query}],
                    mode=mode,
                    source="truth_core_compatibility",
                    principal_kind="authenticated_user",
                    principal_id=str(session.get("user_id"))
                    if session.get("user_id")
                    else None,
                    user_id=session.get("user_id"),
                    session_id=session_id,
                    metadata={
                        **context,
                        "legacy_truth_tier": tier,
                        "legacy_routing_profile": session.get("routing_profile"),
                    },
                )
            )
            result = governed.to_dict()

            session["status"] = governed.status
            session["completed_at"] = datetime.now(UTC).isoformat()
            session["result"] = result
            session["context"] = context
            session["confidence_score"] = governed.confidence
            session["workflow_steps"] = result.get("trace", [])
            profiles = ((result.get("metadata") or {}).get("dsqp") or {}).get(
                "profiles"
            ) or {}
            session["personas_used"] = sorted(profiles)

            if self.db_session:
                try:
                    from models import TruthSession

                    db_sess = (
                        self.db_session.query(TruthSession)
                        .filter_by(session_id=session_id)
                        .first()
                    )
                    if db_sess:
                        db_sess.status = governed.status
                        db_sess.response = governed.answer
                        db_sess.confidence_score = governed.confidence
                        db_sess.workflow_steps = result.get("trace", [])
                        db_sess.personas_used = session["personas_used"]
                        db_sess.completed_at = datetime.now(UTC)
                        self.db_session.commit()
                except Exception as e:
                    logger.error(f"Failed to update session in DB: {e}")
                    self.db_session.rollback()

        except Exception as e:
            session["status"] = "failed"
            session["error"] = str(e)
            logger.error(f"TruthCore processing failed for session {session_id}: {e}")
            raise

        return session

    def _refresh_graph_context(
        self, query: str, working_context: dict[str, Any]
    ) -> None:
        """Populate live graph anchors from text and any available 17-axis vector."""
        try:
            from backend.storage import get_graph_store, get_uskd_memory_graph

            memory_graph = get_uskd_memory_graph()
            graph_store = get_graph_store()
            coordinate_vector = working_context.get("coordinate_vector") or {}
            axis_queries = self._axis_queries_from_coordinate_vector(coordinate_vector)

            memory_nodes = memory_graph.coordinate_nodes(text=query, limit=10)
            neo4j_nodes = graph_store.find_coordinate_nodes(text=query, limit=10)
            for axis_number, axis_text in axis_queries:
                memory_nodes.extend(
                    memory_graph.coordinate_nodes(
                        axis_number=axis_number, text=axis_text, limit=5
                    )
                )
                neo4j_nodes.extend(
                    graph_store.find_coordinate_nodes(
                        axis_number=axis_number, text=axis_text, limit=5
                    )
                )

            working_context["memory_graph_nodes"] = self._dedupe_graph_nodes(
                memory_nodes
            )
            working_context["neo4j_nodes"] = self._dedupe_graph_nodes(neo4j_nodes)
        except Exception as exc:
            logger.debug("Graph-grounded context bootstrap skipped: %s", exc)

    @staticmethod
    def _axis_queries_from_coordinate_vector(
        coordinate_vector: dict[str, Any],
    ) -> list[tuple[int, str]]:
        if not isinstance(coordinate_vector, dict):
            return []
        queries: list[tuple[int, str]] = []
        active_axes = coordinate_vector.get("active_axes")
        axes = (
            _raw_value
            if isinstance(_raw_value := coordinate_vector.get("axes"), dict)
            else coordinate_vector
        )
        candidates = active_axes if isinstance(active_axes, list) else list(axes.keys())
        for raw_axis in candidates:
            try:
                axis_number = int(str(raw_axis).removeprefix("axis_").removeprefix("A"))
            except (TypeError, ValueError):
                continue
            if not 1 <= axis_number <= 17:
                continue
            value = axes.get(
                raw_axis,
                axes.get(
                    str(raw_axis),
                    axes.get(f"axis_{axis_number}", axes.get(f"A{axis_number}")),
                ),
            )
            if isinstance(value, dict):
                value = (
                    value.get("uid")
                    or value.get("value")
                    or value.get("code")
                    or value.get("label")
                )
            queries.append((axis_number, str(value or "").strip()))
        return queries

    @staticmethod
    def _dedupe_graph_nodes(nodes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen = set()
        deduped = []
        for node in nodes:
            props = (
                _raw_value
                if isinstance(_raw_value := node.get("props"), dict)
                else node
            )
            key = (
                props.get("uid")
                or props.get("node_id")
                or props.get("code")
                or repr(node)
            )
            if key in seen:
                continue
            seen.add(key)
            deduped.append(node)
        return deduped

    @staticmethod
    def _active_persona_axes(working_context: dict[str, Any]) -> list[int]:
        """Return active persona axes, defaulting to the canonical 8-11 set."""
        coordinate_vector = working_context.get("coordinate_vector") or {}
        active_axes = (
            coordinate_vector.get("active_axes")
            if isinstance(coordinate_vector, dict)
            else None
        )
        if not active_axes:
            return [8, 9, 10, 11]
        axes: list[int] = []
        for raw_axis in active_axes:
            try:
                axis_number = int(str(raw_axis).removeprefix("axis_").removeprefix("A"))
            except (TypeError, ValueError):
                continue
            if 8 <= axis_number <= 11:
                axes.append(axis_number)
        return axes or [8, 9, 10, 11]

    @staticmethod
    def _coordinate_path_for_axis(
        axis_number: int, working_context: dict[str, Any]
    ) -> str:
        coordinate_vector = working_context.get("coordinate_vector") or {}
        axes: Any = (
            coordinate_vector.get("axes")
            if isinstance(coordinate_vector, dict)
            and isinstance(coordinate_vector.get("axes"), dict)
            else coordinate_vector
        )
        raw_value = (
            axes.get(axis_number)
            or axes.get(str(axis_number))
            or axes.get(f"axis_{axis_number}")
            or axes.get(f"A{axis_number}")
        )
        if isinstance(raw_value, dict):
            raw_value = (
                raw_value.get("uid")
                or raw_value.get("code")
                or raw_value.get("value")
                or raw_value.get("label")
            )
        return str(raw_value or f"axis_{axis_number}.default").strip()

    def _construct_l5_personas(self, working_context: dict[str, Any]) -> dict[str, Any]:
        """Construct 7-part profiles for persona axes 8-11."""
        if not self.persona_construction:
            return {}
        profiles: dict[str, Any] = {}
        persona_context = {
            **working_context,
            "dsqp_mode": working_context.get("dsqp_mode", True),
        }
        for axis_number in self._active_persona_axes(working_context):
            coordinate_path = self._coordinate_path_for_axis(
                axis_number, working_context
            )
            try:
                profile = self.persona_construction.construct_persona(
                    axis_number, coordinate_path, persona_context
                )
                profiles[str(axis_number)] = profile.to_dict()
            except Exception as exc:
                logger.debug(
                    "Persona construction skipped for axis %s: %s", axis_number, exc
                )
        return profiles

    @staticmethod
    def _layer_for_step(step: str) -> str:
        layer_map = {
            "intent_parsing": "L1",
            "hybrid_retrieval": "L2",
            "deep_research": "L3",
            "pov_expansion": "L4",
            "multi_persona_reasoning": "L5",
            "quant_validation": "L6",
            "agi_planning": "L7",
            "trust_validation": "L8",
            "meta_reasoning": "L9",
            "final_safety_gate": "L10",
            "memory_patch": "L10",
        }
        return layer_map.get(step, "global")

    @staticmethod
    def _memory_vertex_payload(vertex: Any) -> dict[str, Any]:
        return {
            "vertex_id": getattr(vertex, "vertex_id", ""),
            "content": getattr(vertex, "content", ""),
            "importance": getattr(vertex, "importance", 0),
            "access_count": getattr(vertex, "access_count", 0),
            "metadata": getattr(vertex, "metadata", {}),
        }

    async def _execute_workflow(
        self, query: str, context: dict[str, Any], steps: list[str], tier: str
    ) -> dict[str, Any]:
        """Unified execution loop for all tiers."""
        workflow_start = time.perf_counter()
        executed_steps = []
        working_context = context.copy()
        working_context["session_id"] = context.get("session_id", str(uuid.uuid4()))
        working_context["persona_results"] = {}
        working_context["memory_context"] = {}
        self._refresh_graph_context(query, working_context)
        if self.memory_service:
            try:
                self.memory_service.consolidate(
                    query,
                    layer="global",
                    persona="global",
                    metadata={
                        "session_id": working_context["session_id"],
                        "tier": tier,
                        "source": "truthcore_session_query",
                    },
                )
            except Exception as exc:
                logger.debug("TruthCore query memory consolidation skipped: %s", exc)
        personas_used: set[str] = set()

        for step in steps:
            layer = self._layer_for_step(step)
            if self.memory_service:
                try:
                    recalled = self.memory_service.recall(
                        query,
                        layer=layer,
                        context=working_context,
                        limit=5,
                    )
                    working_context["memory_context"][layer] = [
                        self._memory_vertex_payload(vertex) for vertex in recalled
                    ]
                except Exception as exc:
                    logger.debug(
                        "TruthCore memory recall skipped for %s: %s", layer, exc
                    )
            step_result = self._execute_refinement_step(step, query, working_context)
            executed_steps.append(step_result)
            if self.memory_service and step_result.get("status") == "completed":
                try:
                    vertex = self.memory_service.record_layer_result(
                        query=query,
                        layer=layer,
                        step=step,
                        result=step_result,
                        context=working_context,
                    )
                    working_context.setdefault("memory_writes", []).append(
                        {
                            "layer": layer,
                            "vertex_id": vertex.vertex_id,
                            "content": vertex.content[:240],
                        }
                    )
                except Exception as exc:
                    logger.debug(
                        "TruthCore memory consolidation skipped for %s: %s", layer, exc
                    )

            # Layer-Specific Data Piping & Context Injection
            if step_result["status"] == "completed":
                output = step_result.get("output", {})
                if not isinstance(output, dict):
                    output = {"raw_output": output}

                if step == "intent_parsing":
                    working_context["intent_id"] = output.get("intent_id")
                    working_context["coordinate_vector"] = output.get("coordinates", {})
                    self._refresh_graph_context(query, working_context)

                elif step == "hybrid_retrieval":
                    working_context["evidence"] = output.get("evidence", [])

                elif step == "multi_persona_reasoning":
                    # Standard Quad Persona Execution
                    working_context["claims"] = output.get("claims", [])
                    working_context["persona_results"] = output.get("personas", {})
                    constructed_profiles = self._construct_l5_personas(working_context)
                    if constructed_profiles:
                        output["constructed_persona_profiles"] = constructed_profiles
                        step_result["output"] = output
                        working_context["constructed_persona_profiles"] = (
                            constructed_profiles
                        )
                        working_context["dsqp_chain"] = {
                            axis: profile.get("metadata", {}).get("dsqp_chain", [])
                            for axis, profile in constructed_profiles.items()
                            if profile.get("metadata", {}).get("dsqp_chain")
                        }
                        personas_used.update(
                            profile.get("persona_type", str(axis))
                            for axis, profile in constructed_profiles.items()
                        )

                    # --- PERSONA SUFFICIENCY GATE ---
                    active_persona_axes = self._active_persona_axes(working_context)
                    sufficiency = self.sufficiency_tool.evaluate(
                        query,
                        active_persona_axes,
                        working_context["persona_results"],
                        {
                            "domain": working_context.get("risk_domain", "standard"),
                            "tags": working_context.get("tags", []),
                        },
                    )
                    logger.info(
                        f"SUFFICIENCY DECISION: {sufficiency['mode']} (Reasons: {sufficiency['reasons']})"
                    )
                    output["persona_sufficiency"] = sufficiency
                    step_result["output"] = output

                    if sufficiency["mode"] == "expanded_committee":
                        logger.info(
                            f"SUFFICIENCY TRIGGER: Expanding committee. Reasons: {sufficiency['reasons']}"
                        )
                        try:
                            from core.persona.quad.pod_orchestrator import (
                                create_pod_orchestrator,
                            )

                            scaling_decision = scaling_decision_from_sufficiency(
                                sufficiency
                            )
                            orchestration_state = create_pod_orchestrator().orchestrate(
                                query,
                                working_context,
                                scaling_decision,
                                base_persona_results=working_context["persona_results"],
                            )
                            pod_summary = orchestration_summary(orchestration_state)
                            working_context["pod_orchestration"] = (
                                orchestration_state.to_dict()
                            )
                            working_context["pod_orchestration_summary"] = pod_summary
                            working_context["persona_results"]["expanded_committee"] = {
                                "response": orchestration_state.final_synthesis,
                                "confidence": orchestration_state.final_confidence,
                                "source": "PodOrchestrator",
                                **pod_summary,
                            }
                            for pod_type, pod in orchestration_state.pods.items():
                                working_context["persona_results"][
                                    f"{pod_type}_pod"
                                ] = {
                                    "response": pod.synthesized_output,
                                    "confidence": pod.collective_confidence,
                                    "source": "PodOrchestrator",
                                    "specialist_count": pod.persona_count,
                                    "active_specialist_count": len(
                                        [
                                            persona
                                            for persona in pod.personas
                                            if persona.is_active
                                        ]
                                    ),
                                }
                            output["pod_orchestration"] = pod_summary
                            step_result["output"] = output
                            logger.info(
                                "Persona PodOrchestrator executed and synthesized expanded committee."
                            )
                        except Exception as e:
                            logger.error(
                                f"Persona Pod scaling failed: {e}. Reverting to base Quad."
                            )

                elif step == "quant_validation":
                    working_context["l6_quant_result"] = output

                elif step == "agi_planning":
                    working_context["l7_agi_plan"] = output

                elif step == "trust_validation":
                    working_context["l8_gate_result"] = output
                    if step_result.get("gate_decision") == "FAIL":
                        logger.warning("Layer 8 BLOCK: Workflow halted.")
                        break

                elif step == "meta_reasoning":
                    working_context["l9_result"] = output
                    # Handle L9 REFINE/FINALIZE decision
                    if step_result.get("gate_decision") == "REFINE":
                        logger.info("Layer 9 trigger: REFINING...")

                elif step == "final_safety_gate":
                    if step_result.get("decision") == "HALT":
                        logger.error("Layer 10 BLOCK: Output HALTED by Sentinel.")
                        break

                    # --- 12-STEP REFINEMENT ORCHESTRATOR ---
                    # Final polish before release
                    if tier in ["high_stakes", "extreme", "autonomous"]:
                        logger.info("Invoking 12-Step Refinement Orchestrator.")
                        try:
                            if self.refinement_orchestrator is None:
                                from backend.truth_engine.truth_core.refinement_orchestrator import (
                                    RefinementOrchestrator as LegacyRefinementOrchestrator,
                                )

                                self.refinement_orchestrator = (
                                    LegacyRefinementOrchestrator(
                                        ka_controller=self.ka_controller
                                    )
                                )
                            refined_result = await self.refinement_orchestrator.refine(
                                {
                                    "content": step_result.get(
                                        "final_answer",
                                        "",
                                    ),
                                    "confidence": step_result.get(
                                        "confidence",
                                        0.0,
                                    ),
                                },
                                working_context,
                            )
                            step_result["final_answer"] = refined_result["content"]
                            step_result["confidence"] = refined_result[
                                "final_confidence"
                            ]
                            working_context["refinement_history"] = refined_result[
                                "refinement_history"
                            ]
                        except Exception as e:
                            logger.error(
                                f"Refinement Orchestrator crashed: {e}. Falling back to unpolished output."
                            )
            else:
                logger.error(f"Step {step} failed: {step_result.get('error')}")
                if tier in ["high_stakes", "extreme", "autonomous"]:
                    break

        # Final result assembly
        last_success = next(
            (s for s in reversed(executed_steps) if s["status"] == "completed"), None
        )
        final_answer = ""
        if last_success:
            if "final_answer" in last_success:
                final_answer = last_success["final_answer"]
            else:
                final_answer = str(last_success.get("output", ""))

        if "persona_results" in working_context:
            logger.info(
                f"Final Persona Results Keys: {working_context['persona_results'].keys()}"
            )

        return {
            "tier": tier,
            "response": final_answer,
            "confidence": (
                executed_steps[-1].get("confidence", 0.0) if executed_steps else 0.0
            ),
            "steps_executed": executed_steps,
            "personas_used": list(personas_used) if personas_used else ["sentinel"],
            "processing_time_ms": int((time.perf_counter() - workflow_start) * 1000),
            "context": working_context,  # Include for audit parity
        }

    def _execute_refinement_step(
        self, step: str, query: str, context: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute a single layer/step and return its results."""
        mapping = {
            "intent_parsing": "KA-011",  # L1: Intent Parsing
            "hybrid_retrieval": "KA-079",  # L2: Retrieval
            "deep_research": "KA-029",  # L3: Deep Research
            "pov_expansion": "KA-028",  # L4: POV Expansion
            "multi_persona_reasoning": "KA-012",  # L5: Persona Deliberation
            "quant_validation": "KA-116",  # L6: Quantitative Validation
            "agi_planning": "KA-006",  # L7: AGI Mission Planning
            "trust_validation": "L8-GATEWAY",  # L8: Trust Gate
            "meta_reasoning": "L9-CONTROLLER",  # L9: Meta-Recursion
            "final_safety_gate": "L10-SENTINEL",  # L10: Safety Sentinel
            "memory_patch": "KA-016",
        }

        # --- Layer-Specific Service Overrides ---

        # L6: Quantitative Validation Service
        if step == "quant_validation" and self.quant_service:
            try:
                claims = context.get("claims", [])
                draft = context.get("draft_solution", query)
                result = self.quant_service.validate(
                    draft, claims, context.get("data_context")
                )
                return {
                    "step": step,
                    "ka_id": "L6-QUANT-SERVICE",
                    "status": "completed",
                    "output": result.model_dump()
                    if hasattr(result, "model_dump")
                    else result,
                    "confidence": (
                        result.confidence if hasattr(result, "confidence") else 0.0
                    ),
                }
            except Exception as e:
                logger.error(f"Layer 6 Service failed: {e}")

        # L7: AGI Planner Service
        if step == "agi_planning" and self.agi_planner:
            try:
                beliefs = context.get("beliefs", [])
                goal = context.get("draft_solution", query)
                plan = self.agi_planner.plan(goal, beliefs)
                return {
                    "step": step,
                    "ka_id": "L7-AGI-PLANNER",
                    "status": "completed",
                    "output": plan.model_dump()
                    if hasattr(plan, "model_dump")
                    else plan,
                    "confidence": (
                        plan.convergence_score
                        if hasattr(plan, "convergence_score")
                        else 0.0
                    ),
                }
            except Exception as e:
                logger.error(f"Layer 7 Service failed: {e}")

        # L3: RAG-backed evidence retrieval
        if step == "deep_research":
            try:
                from backend.services.rag_service import get_rag_service

                rag = get_rag_service()
                evidence = rag.search_knowledge(query, k=8)
                return {
                    "step": step,
                    "ka_id": "RAG-KNOWLEDGE-NODES",
                    "status": "completed",
                    "output": {
                        "evidence": evidence,
                        "citations": [
                            item.get("citation")
                            for item in evidence
                            if isinstance(item, dict) and item.get("citation")
                        ],
                        "source_node_ids": [
                            item.get("metadata", {}).get("node_id") or item.get("id")
                            for item in evidence
                        ],
                    },
                    "confidence": 0.85 if evidence else 0.5,
                }
            except Exception as e:
                logger.error(f"Layer 3 RAG retrieval failed: {e}")

        # L8: Trust Validation Gateway
        if step == "trust_validation" and self.trust_gateway:
            try:
                from backend.truth_engine.truth_gate.l8_schemas import L8Input

                l8_input = L8Input(
                    simulation_id=context.get("session_id", "unknown"),
                    query_text=query,
                    l5_synthesis=context.get("l5_synthesis"),
                    l6_quant_result=context.get("l6_quant_result"),
                    l7_agi_plan=context.get("l7_agi_plan"),
                    claims=context.get("claims", []),
                    evidence=context.get("evidence", []),
                    constraints=context.get("constraints", []),
                    persona_results=context.get("persona_results", {}),
                    risk_domain=context.get("risk_domain", "standard"),
                )
                l8_result = self.trust_gateway.validate(l8_input)
                return {
                    "step": step,
                    "ka_id": "L8-GATEWAY",
                    "status": "completed",
                    "gate_decision": l8_result.status.value,
                    "output": l8_result.model_dump(),
                    "confidence": l8_result.overall_confidence,
                }
            except Exception as e:
                logger.error(f"Layer 8 TrustValidationGateway failed: {e}")
                return {
                    "step": step,
                    "ka_id": "L8-GATEWAY",
                    "status": "error",
                    "gate_decision": "FAIL",
                    "error": str(e),
                    "confidence": 0.0,
                }

        # L9: Meta-Reasoning Controller
        if step == "meta_reasoning" and self.meta_reasoning:
            try:
                from backend.truth_engine.truth_core.l9_schemas import L9Input

                l9_input = L9Input(
                    simulation_id=context.get("session_id", "unknown"),
                    l8_gate_result=context.get("l8_gate_result", {}),
                    reasoning_trace=context.get("reasoning_trace", {}),
                    problem_spec={
                        "original_query": query,
                        "constraints": context.get("constraints", []),
                    },
                    iteration_state=context.get("iteration_state", {}),
                    risk_domain=context.get("risk_domain", "standard"),
                )
                l9_result = self.meta_reasoning.evaluate(l9_input)
                return {
                    "step": step,
                    "ka_id": "L9-CONTROLLER",
                    "status": "completed",
                    "gate_decision": l9_result.decision.value,
                    "output": l9_result.model_dump(),
                    "readiness_score": l9_result.readiness_score,
                }
            except Exception as e:
                logger.error(f"Layer 9 MetaReasoningController failed: {e}")
                return {
                    "step": step,
                    "ka_id": "L9-CONTROLLER",
                    "status": "error",
                    "gate_decision": "REFINE",
                    "error": str(e),
                    "readiness_score": 0.0,
                }

        # L10: Final Safety Gate (Sentinel)
        if step == "final_safety_gate" and self.emergence_gate:
            try:
                from backend.truth_engine.truth_core.l10_schemas import L10Input

                l10_input = L10Input(
                    simulation_id=context.get("session_id", "unknown"),
                    l9_result=context.get("l9_result", {}),
                    reasoning_trace=context.get("reasoning_trace", {}),
                    problem_spec={
                        "original_query": query,
                        "constraints": context.get("constraints", []),
                    },
                    coordinate_vector=context.get("coordinate_vector", {}),
                    risk_domain=context.get("risk_domain", "standard"),
                )
                l10_result = self.emergence_gate.authorize(l10_input)
                return {
                    "step": step,
                    "ka_id": "L10-SENTINEL",
                    "status": "completed",
                    "decision": l10_result.decision.value,
                    "output": l10_result.model_dump(),
                    "final_answer": l10_result.final_answer,
                }
            except Exception as e:
                logger.error(f"Layer 10 EmergenceDetectionController failed: {e}")
                return {
                    "step": step,
                    "ka_id": "L10-SENTINEL",
                    "status": "error",
                    "decision": "HALT",
                    "error": str(e),
                    "final_answer": "Final safety gate failure.",
                }

        # --- Default KA Execution ---
        ka_id = mapping.get(step)
        if ka_id and self.ka_controller:
            try:
                ka_input = {"query": query, **context}
                ka_result = execute_required_ka(
                    self.ka_controller,
                    ka_id,
                    ka_input,
                )
                output = ka_result.require_output()
                confidence = (
                    output["confidence"]
                    if "confidence" in output
                    else output.get("weighted_confidence")
                )

                return {
                    "step": step,
                    "ka_id": ka_result.canonical_id,
                    "status": "completed",
                    "output": output,
                    "confidence": confidence,
                    "trace_id": ka_result.trace_id,
                }
            except Exception as e:
                logger.error(f"KA {ka_id} failed for step {step}: {e}")

        # No executor available for this step (no layer service configured, the
        # step is unmapped, or the KA controller raised). Signal honest
        # degradation instead of fabricating a believable result: a fake
        # 'completed'/0.8 entry would be consolidated into the memory graph and
        # piped into downstream layer context as if it were real. The
        # 'status' != 'completed' return makes both gates skip it. (A1a-4)
        return {
            "step": step,
            "ka_id": mapping.get(step),
            "status": "skipped",
            "output": None,
            "confidence": 0.0,
            "reason": "no executor available (KA controller not configured or step unmapped)",
        }

    def _invoke_ka_algorithms(
        self, query: str, context: dict[str, Any]
    ) -> dict[str, Any]:
        """Invoke relevant Knowledge Algorithms dynamically based on complexity."""
        if not self.ka_controller:
            return {"status": "skipped", "reason": "No KA controller configured"}

        # Initial complexity assessment
        try:
            router_result = execute_required_ka(
                self.ka_controller,
                "KA-113",
                {"query": query},
            )
            tier = require_output_field(
                router_result,
                "complexity_tier",
            )
        except Exception as exc:
            return {
                "status": "failed",
                "reason": "KA-113 routing failed",
                "error": str(exc),
            }

        # Select KAs based on tier
        if tier == "high":
            relevant_kas = [
                "KA-001",
                "KA-002",
                "KA-013",
                "KA-020",
                "KA-028",
                "KA-041",
                "KA-114",
            ]
        else:
            relevant_kas = ["KA-001", "KA-020", "KA-028"]

        results = {}
        for ka_id in relevant_kas:
            try:
                result = execute_required_ka(
                    self.ka_controller,
                    ka_id,
                    {"query": query, **context},
                )
                results[ka_id] = {
                    "status": "success",
                    "result": result.model_dump(mode="json", exclude_none=True),
                }
            except Exception as e:
                results[ka_id] = {"status": "error", "error": str(e)}

        return results

    def get_session_status(self, session_id: str) -> dict[str, Any]:
        """Get current status of a session."""
        if session_id not in self.active_sessions:
            return {"error": "Session not found"}
        return self.active_sessions[session_id]

    def get_tier_info(self, tier: Optional[str] = None) -> dict[str, Any]:
        """Get information about processing tiers."""
        if tier:
            return self.TIERS.get(tier, {})
        return self.TIERS
