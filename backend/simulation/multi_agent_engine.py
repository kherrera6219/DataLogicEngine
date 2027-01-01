"""
Multi-Agent Simulation Engine

Authoritative multi-agent counterfactual simulation using bounded provider calls.
This is the backend-layer engine for running adversarial multi-persona
debates and synthesizing conclusions through the LLM gateway.

The older engines under ``core/simulation`` are compatibility-only and are not
production entry points. This engine owns user-triggered simulation execution.
"""

import logging
import re
import uuid
import asyncio
import inspect
import json
from typing import Dict, List, Any, Optional
from datetime import datetime

from backend.dataset_exporter.privacy_redactor import PrivacyRedactor
from backend.simulation.contracts import (
    SIMULATION_CONTRACT_VERSION,
    SIMULATION_ENGINE_ID,
    SIMULATION_ENGINE_VERSION,
    SimulationPlan,
)

logger = logging.getLogger(__name__)

_EXPLICIT_NO_CONSENSUS_RE = re.compile(
    r"\b(?:no consensus|lack of consensus|without consensus|"
    r"consensus (?:was )?not reached|failed to reach consensus|"
    r"cannot agree|do not agree|don't agree|not in agreement|"
    r"remain divided|unresolved disagreement)\b",
    re.IGNORECASE,
)
_DISSENT_RE = re.compile(
    r"\b(?:disagree|disagrees|disagreed|disagreement|dissent|dissents|dissenting|"
    r"oppose|opposes|opposed|objection|refute|refutes|refuted|"
    r"reject|rejects|rejected|contradict|contradicts|contradicted|"
    r"conflicting|incompatible|divergent|veto)\b",
    re.IGNORECASE,
)
_NEGATED_DISSENT_PREFIX_RE = re.compile(
    r"\b(?:no|not|without|zero|resolved|never)\s+$",
    re.IGNORECASE,
)
_AGREEMENT_RE = re.compile(
    r"\b(?:agree|agrees|agreed|agreement|consensus reached|reached consensus|"
    r"concur|concurs|align|aligned|alignment|endorse|endorses|"
    r"shared conclusion|unanimous|both perspectives support|in favor)\b",
    re.IGNORECASE,
)
_NEGATED_AGREEMENT_PREFIX_RE = re.compile(
    r"\b(?:no|not|dis|cannot|don't|do not|never|without|lack of|failed to)\s+$",
    re.IGNORECASE,
)
_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "this",
        "with",
        "from",
        "are",
        "was",
        "were",
        "have",
        "has",
        "had",
        "not",
        "but",
        "you",
        "your",
        "our",
        "can",
        "will",
        "should",
        "would",
        "could",
    }
)
_ABS_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\|/(?:home|Users|var|etc|tmp|app|opt|root)/)[^\s'\"<>|]+"
)


def _has_unnegated_match(
    text: str,
    pattern: re.Pattern[str],
    negated_prefix_re: re.Pattern[str],
) -> bool:
    for match in pattern.finditer(text):
        prefix = text[max(0, match.start() - 24) : match.start()]
        if not negated_prefix_re.search(prefix):
            return True
    return False


def _has_dissent(text: str) -> bool:
    if not text:
        return False
    if _EXPLICIT_NO_CONSENSUS_RE.search(text):
        return True
    return _has_unnegated_match(text, _DISSENT_RE, _NEGATED_DISSENT_PREFIX_RE)


def _has_agreement(text: str) -> bool:
    if not text:
        return False
    return _has_unnegated_match(text, _AGREEMENT_RE, _NEGATED_AGREEMENT_PREFIX_RE)


def _content_tokens(text: str) -> set[str]:
    return {
        token
        for token in _TOKEN_RE.findall((text or "").lower())
        if token not in _STOPWORDS
    }


def _evaluate_consensus(debate_history: List[str], synthesis: str) -> Dict[str, Any]:
    """Compute consensus deterministically from debate turns and synthesis."""
    turns = [
        str(turn or "").strip() for turn in debate_history if str(turn or "").strip()
    ]
    if len(turns) < 2:
        return {
            "reached": False,
            "reason": "insufficient_debate_turns",
            "turn_count": len(turns),
            "dissenting_turns": 0,
            "agreement_turns": 0,
            "synthesis_dissent": False,
            "synthesis_agreement": False,
            "mean_pairwise_jaccard": 0.0,
        }

    dissenting_turns = sum(1 for turn in turns if _has_dissent(turn))
    agreement_turns = sum(1 for turn in turns if _has_agreement(turn))
    synthesis_dissent = _has_dissent(synthesis)
    synthesis_agreement = _has_agreement(synthesis)

    token_sets = [_content_tokens(turn) for turn in turns]
    pair_scores: list[float] = []
    for idx in range(len(token_sets)):
        for jdx in range(idx + 1, len(token_sets)):
            left, right = token_sets[idx], token_sets[jdx]
            union = left | right
            pair_scores.append((len(left & right) / len(union)) if union else 0.0)
    mean_jaccard = round(sum(pair_scores) / len(pair_scores), 4) if pair_scores else 0.0

    has_dissent = synthesis_dissent or dissenting_turns > 0
    explicit_agreement = synthesis_agreement or (agreement_turns >= len(turns) - 1)
    lexical_alignment = mean_jaccard >= 0.5
    reached = (not has_dissent) and (explicit_agreement or lexical_alignment)

    if has_dissent:
        reason = "dissent_detected"
    elif explicit_agreement:
        reason = "explicit_agreement"
    elif lexical_alignment:
        reason = "lexical_alignment"
    else:
        reason = "no_convergence_detected"

    return {
        "reached": reached,
        "reason": reason,
        "turn_count": len(turns),
        "dissenting_turns": dissenting_turns,
        "agreement_turns": agreement_turns,
        "synthesis_dissent": synthesis_dissent,
        "synthesis_agreement": synthesis_agreement,
        "mean_pairwise_jaccard": mean_jaccard,
    }


def _sanitize_error_message(exc: Exception, *, max_length: int = 240) -> str:
    """Redact secrets, PII, and local filesystem paths from exception strings."""
    raw = str(exc or "").strip()
    if not raw:
        return type(exc).__name__
    scrubbed = PrivacyRedactor.redact_text(raw)
    scrubbed = _ABS_PATH_RE.sub("[REDACTED_PATH]", scrubbed)
    scrubbed = " ".join(scrubbed.split())
    if len(scrubbed) > max_length:
        scrubbed = scrubbed[: max_length - 3].rstrip() + "..."
    return scrubbed or type(exc).__name__


class SimulationEvent:
    """A discrete event within a simulation timeline."""

    def __init__(
        self,
        step: int,
        agent: str,
        action: str,
        content: str,
        impact_score: Optional[float] = None,
    ):
        self.step = step
        self.agent = agent
        self.action = action  # e.g., "ARGUE", "REBUT", "AGREE", "SYNTHESIZE"
        self.content = content
        self.impact_score = impact_score
        self.timestamp = datetime.now()

    def to_dict(self):
        return {
            "step": self.step,
            "agent": self.agent,
            "action": self.action,
            "content": self.content,
            "impact_score": self.impact_score,
            "timestamp": self.timestamp.isoformat(),
        }

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "SimulationEvent":
        return cls(
            int(payload.get("step") or 0),
            str(payload.get("agent") or "unknown"),
            str(payload.get("action") or "UNKNOWN"),
            str(payload.get("content") or ""),
            payload.get("impact_score"),
        )


class SimulationResult:
    """The final outcome of a simulation run."""

    def __init__(self, simulation_id: str):
        self.simulation_id = simulation_id
        self.status = "initialized"
        self.events: List[SimulationEvent] = []
        self.consensus_reached = False
        self.final_conclusion = ""
        self.confidence_score: Optional[float] = None
        self.validation = {"status": "not_measured", "validators": []}
        self.budget: Dict[str, Any] = {}
        self.metadata: Dict[str, Any] = {
            "contract_version": SIMULATION_CONTRACT_VERSION,
            "engine": SIMULATION_ENGINE_ID,
            "engine_version": SIMULATION_ENGINE_VERSION,
        }

    def add_event(self, event: SimulationEvent):
        self.events.append(event)

    def to_dict(self):
        return {
            "simulation_id": self.simulation_id,
            "status": self.status,
            "consensus_reached": self.consensus_reached,
            "final_conclusion": self.final_conclusion,
            "confidence_score": self.confidence_score,
            "validation": self.validation,
            "budget": self.budget,
            "event_count": len(self.events),
            "events": [e.to_dict() for e in self.events],
            "metadata": self.metadata,
        }


class MultiAgentSimulationEngine:
    """
    Orchestrates multi-agent counterfactual simulations using bounded provider calls.

    Runs an adversarial multi-persona debate loop and synthesizes a conclusion.
    This is the sole production engine for user-triggered simulation routes.

    Architecture:
    1. Scenario Contextualization (Axis Mapping)
    2. Persona Selection (Quad/Hexa configurations)
    3. Initial Stance Generation
    4. Adversarial Debate (Turn-based)
    5. Fact Checking (Truth Link)
    6. Bias Detection (KA-010 Integration)
    7. Convergence/Synthesis
    8. Outcome Projection
    9. Final Drafting
    10. Meta-Review
    """

    def __init__(self, llm_gateway=None, max_concurrent_simulations: int = 100):
        self.logger = logging.getLogger(__name__)
        self.llm_gateway = llm_gateway
        self.active_simulations: dict[str, Any] = {}
        self.max_concurrent_simulations = max_concurrent_simulations
        self.simulation_count = 0
        self.logger.info(
            "MultiAgentSimulationEngine v%s initialized (max concurrent: %s).",
            SIMULATION_ENGINE_VERSION,
            max_concurrent_simulations,
        )

    def create_simulation(
        self,
        query: str,
        context: Dict[str, Any],
        *,
        simulation_id: str | None = None,
    ) -> str:
        """
        Initialize a new simulation session with input validation and rate limiting.

        Returns:
            Simulation ID

        Raises:
            ValueError: If input validation fails
            RuntimeError: If rate limit exceeded
        """
        if not query or not isinstance(query, str):
            raise ValueError("Query must be a non-empty string")

        if len(query) > 10000:
            raise ValueError("Query exceeds maximum length of 10000 characters")

        if not isinstance(context, dict):
            raise ValueError("Context must be a dictionary")

        if len(self.active_simulations) >= self.max_concurrent_simulations:
            raise RuntimeError(
                f"Maximum concurrent simulations ({self.max_concurrent_simulations}) reached. "
                "Please wait for existing simulations to complete."
            )

        sanitized_query = query.strip()

        try:
            sim_id = str(simulation_id or uuid.uuid4())
            if sim_id in self.active_simulations:
                raise ValueError("Simulation id is already active")
            self.active_simulations[sim_id] = {
                "id": sim_id,
                "query": sanitized_query,
                "context": context,
                "created_at": datetime.now(),
                "status": "Ready",
            }
            self.simulation_count += 1
            self.logger.info(
                f"Created simulation {sim_id} (total: {self.simulation_count})"
            )
            return sim_id
        except Exception as e:
            sanitized = _sanitize_error_message(e)
            self.logger.error(f"Failed to create simulation: {sanitized}")
            raise RuntimeError(f"Simulation creation failed: {sanitized}") from e

    async def _call_llm(self, prompt: str, persona: str = "default") -> str:
        """Use only the Phase 10 simulation-specific bounded provider adapter.

        Calling ``LLMGateway.process`` here would recursively start the complete
        governed workflow for every debate turn. Until Phase 10 selects and
        qualifies one simulation engine, no default provider adapter is wired.
        """

        adapter = self.llm_gateway
        if adapter is None or not hasattr(adapter, "generate_simulation_turn"):
            raise RuntimeError(
                "SIMULATION_PROVIDER_ADAPTER_UNAVAILABLE: bounded provider adapter is unavailable"
            )
        content = await adapter.generate_simulation_turn(
            prompt=prompt,
            persona=persona,
            max_tokens=500,
        )
        if not str(content or "").strip():
            raise RuntimeError("Simulation provider adapter returned an empty response")
        return str(content)

    async def run_simulation(
        self,
        simulation_id: str,
        depth: str = "standard",
        timeout: int = 300,
        *,
        resume_state: Dict[str, Any] | None = None,
        checkpoint_callback=None,
        plan: SimulationPlan | None = None,
    ) -> Dict[str, Any]:
        """
        Execute the simulation loop with real LLM calls.

        Raises:
            ValueError: If simulation not found or invalid depth
            asyncio.TimeoutError: If simulation exceeds timeout
        """
        if simulation_id not in self.active_simulations:
            raise ValueError(f"Simulation {simulation_id} not found.")

        plan = plan or SimulationPlan.for_depth(depth)

        sim_data = self.active_simulations[simulation_id]
        result = SimulationResult(simulation_id)
        result.status = "running"
        state = dict(resume_state or {})
        for event_payload in state.get("events") or []:
            if isinstance(event_payload, dict):
                result.add_event(SimulationEvent.from_dict(event_payload))

        async def checkpoint(step_key: str) -> None:
            if checkpoint_callback is None:
                return
            state["events"] = [event.to_dict() for event in result.events]
            payload = checkpoint_callback(step_key, dict(state))
            if inspect.isawaitable(payload):
                await payload

        actual_calls_used = 0

        def _build_budget_snapshot() -> Dict[str, Any]:
            usage_snapshot = getattr(self.llm_gateway, "usage_snapshot", None)
            if callable(usage_snapshot):
                return usage_snapshot()
            return {
                "provider_calls_used": actual_calls_used,
                "max_provider_calls": plan.max_provider_calls,
                "tokens_in": None,
                "tokens_out": None,
                "max_total_tokens": None,
                "estimated_cost_usd": None,
                "pricing_status": "not_measured",
            }

        try:
            async with asyncio.timeout(timeout):
                query = sim_data["query"]
                supplied_evidence = list(
                    (sim_data.get("context") or {}).get("_simulation_evidence") or []
                )
                participant_specs = {
                    str(item.get("id")): item
                    for item in (
                        (sim_data.get("context") or {}).get("_simulation_participants")
                        or []
                    )
                    if isinstance(item, dict) and item.get("id")
                }
                scenario_context = {
                    key: value
                    for key, value in (sim_data.get("context") or {}).items()
                    if not str(key).startswith("_simulation_")
                }
                scenario_context_block = json.dumps(
                    scenario_context,
                    sort_keys=True,
                    default=str,
                )
                evidence_block = "\n".join(
                    f"[{item.get('citation_label')}] {item.get('text')}"
                    for item in supplied_evidence
                    if isinstance(item, dict)
                )

                context_analysis = str(state.get("context_analysis") or "")
                if not context_analysis:
                    context_prompt = (
                        "Analyze this query and identify relevant knowledge domains. "
                        "Use only supplied evidence for factual claims and retain citation labels "
                        "in the form [S1]. State when evidence is insufficient.\n\n"
                        f"Query: {query}\n\nScenario context:\n"
                        f"{scenario_context_block or '{}'}\n\nSupplied evidence:\n"
                        f"{evidence_block or 'None'}"
                    )
                    actual_calls_used += 1
                    context_analysis = await self._call_llm(
                        context_prompt, "Orchestrator"
                    )
                    state["context_analysis"] = context_analysis
                    result.add_event(
                        SimulationEvent(
                            1, "Orchestrator", "CONTEXTUALIZE", context_analysis
                        )
                    )
                    await checkpoint("contextualize")

                personas = list(plan.participants)
                if not any(event.action == "SELECT_AGENTS" for event in result.events):
                    result.add_event(
                        SimulationEvent(
                            2, "Orchestrator", "SELECT_AGENTS", f"Selected: {personas}"
                        )
                    )
                result.metadata["personas"] = personas

                turns = plan.debate_turns
                debate_history = [
                    str(value) for value in state.get("debate_history") or []
                ]

                for i in range(len(debate_history), turns):
                    agent = personas[i % len(personas)]
                    participant = participant_specs.get(agent) or {}
                    participant_context = "\n".join(
                        part
                        for part in (
                            (
                                f"Assigned role: {participant.get('role')}"
                                if participant.get("role")
                                else ""
                            ),
                            (
                                f"Perspective: {participant.get('perspective')}"
                                if participant.get("perspective")
                                else ""
                            ),
                        )
                        if part
                    )
                    history_context = "\n".join(
                        [f"{e.agent}: {e.content}" for e in result.events[-3:]]
                    )
                    debate_prompt = f"""Previous discussion:
{history_context}

Supplied evidence (cite labels such as [S1] when referencing factual claims; do not invent citations):
{evidence_block or "None"}

As {agent}, provide your expert perspective on: {query}
{participant_context}
Consider the previous arguments and either support, refute, or extend them."""

                    actual_calls_used += 1
                    argument = await self._call_llm(debate_prompt, agent)
                    debate_history.append(argument)

                    result.add_event(SimulationEvent(3 + i, agent, "ARGUE", argument))
                    state["debate_history"] = list(debate_history)
                    await checkpoint(f"debate_{i + 1}")

                synthesis_prompt = f"""Based on this multi-expert debate about '{query}':

{chr(10).join([f"{i + 1}. {arg}" for i, arg in enumerate(debate_history)])}

Supplied evidence:
{evidence_block or "None"}

Provide a synthesized conclusion that integrates all perspectives. Preserve any
supplied evidence labels such as [S1] beside the claims they support. Do not add
labels or factual claims that were not present in the debate."""

                synthesis = str(state.get("final_conclusion") or "")
                if not synthesis:
                    actual_calls_used += 1
                    synthesis = await self._call_llm(synthesis_prompt, "Synthesizer")
                    state["final_conclusion"] = synthesis
                    result.add_event(
                        SimulationEvent(
                            3 + turns, "Synthesizer", "SYNTHESIZE", synthesis
                        )
                    )
                    await checkpoint("synthesis")
                result.final_conclusion = synthesis
                consensus = _evaluate_consensus(debate_history, synthesis)
                result.consensus_reached = bool(consensus["reached"])
                result.metadata["consensus"] = consensus

                result.budget = _build_budget_snapshot()
                result.metadata["plan"] = plan.to_dict()
                result.status = "completed"

                self.logger.info(
                    "Simulation %s completed successfully with %s provider calls.",
                    simulation_id,
                    result.budget.get("provider_calls_used", actual_calls_used),
                )
                return result.to_dict()

        except asyncio.TimeoutError:
            self.logger.error(f"Simulation {simulation_id} timed out after {timeout}s")
            result.status = "timeout"
            result.budget = _build_budget_snapshot()
            result.metadata["error"] = (
                f"Simulation exceeded timeout of {timeout} seconds"
            )
            return result.to_dict()
        except Exception as e:
            sanitized_error = _sanitize_error_message(e)
            self.logger.error(
                f"Simulation {simulation_id} failed: {sanitized_error}",
                exc_info=True,
            )
            result.status = "failed"
            result.budget = _build_budget_snapshot()
            result.metadata["error"] = sanitized_error
            result.metadata["error_type"] = type(e).__name__
            return result.to_dict()
        finally:
            if simulation_id in self.active_simulations:
                del self.active_simulations[simulation_id]
                self.logger.debug(f"Cleaned up simulation {simulation_id}")

    def process_query(self, query: str, context: Dict[str, Any]) -> Dict[str, Any]:
        """Synchronous wrapper for API endpoints."""
        import asyncio

        sim_id = self.create_simulation(query, context)

        try:
            asyncio.get_running_loop()
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor() as executor:
                future = executor.submit(
                    asyncio.run, self.run_simulation(sim_id, depth="standard")
                )
                return future.result()
        except RuntimeError:
            return asyncio.run(self.run_simulation(sim_id, depth="standard"))


def create_multi_agent_simulation_engine(
    llm_gateway=None,
) -> MultiAgentSimulationEngine:
    """Factory function to create a MultiAgentSimulationEngine instance."""
    return MultiAgentSimulationEngine(llm_gateway=llm_gateway)
