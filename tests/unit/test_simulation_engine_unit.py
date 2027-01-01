import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend.simulation.multi_agent_engine import (
    MultiAgentSimulationEngine as SimulationEngine,
    create_multi_agent_simulation_engine as create_simulation_engine,
)


def test_create_simulation_engine_factory():
    engine = create_simulation_engine()
    assert isinstance(engine, SimulationEngine)


def test_create_simulation_happy_path_strips_query():
    engine = SimulationEngine(max_concurrent_simulations=2)
    sim_id = engine.create_simulation("  summarize this  ", {"source": "test"})

    assert sim_id in engine.active_simulations
    assert engine.active_simulations[sim_id]["query"] == "summarize this"
    assert engine.simulation_count == 1


@pytest.mark.parametrize(
    "query,context,expected_error",
    [
        ("", {}, "non-empty string"),
        (None, {}, "non-empty string"),
        ("x" * 10001, {}, "maximum length"),
        ("valid", "not-a-dict", "dictionary"),
    ],
)
def test_create_simulation_validation(query, context, expected_error):
    engine = SimulationEngine()

    with pytest.raises(ValueError, match=expected_error):
        engine.create_simulation(query, context)


def test_create_simulation_rate_limit():
    engine = SimulationEngine(max_concurrent_simulations=1)
    engine.active_simulations["existing"] = {"status": "running"}

    with pytest.raises(RuntimeError, match="Maximum concurrent simulations"):
        engine.create_simulation("q", {})


@pytest.mark.asyncio
async def test_run_simulation_success_quick_depth():
    engine = SimulationEngine()
    sim_id = engine.create_simulation(
        "How should we store records?", {"tenant": "acme"}
    )

    responses = [
        "context analysis",
        "We should store records with encryption and immutable audit logs.",
        "I agree we should store records with encryption and immutable audit logs.",
        "Both experts agree to store records with encryption and immutable audit logs.",
    ]
    with patch.object(engine, "_call_llm", new=AsyncMock(side_effect=responses)):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "completed"
    assert result["consensus_reached"] is True
    assert result["metadata"]["consensus"]["reason"] == "explicit_agreement"
    assert result["budget"]["provider_calls_used"] == 4
    assert result["event_count"] == 5
    assert result["events"][-1]["action"] == "SYNTHESIZE"
    assert (
        result["final_conclusion"]
        == "Both experts agree to store records with encryption and immutable audit logs."
    )
    assert sim_id not in engine.active_simulations


@pytest.mark.asyncio
async def test_run_simulation_dissenting_agents_set_consensus_false():
    engine = SimulationEngine()
    sim_id = engine.create_simulation(
        "Should we migrate the ledger?", {"tenant": "acme"}
    )

    responses = [
        "context analysis",
        "We should migrate immediately to reduce maintenance.",
        "I disagree and oppose migrating because compliance controls are unverified.",
        "No consensus was reached due to unresolved disagreement on compliance risk.",
    ]
    with patch.object(engine, "_call_llm", new=AsyncMock(side_effect=responses)):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "completed"
    assert result["consensus_reached"] is False
    assert result["metadata"]["consensus"]["reason"] == "dissent_detected"
    assert result["metadata"]["consensus"]["dissenting_turns"] == 1
    assert result["metadata"]["consensus"]["synthesis_dissent"] is True


@pytest.mark.asyncio
async def test_run_simulation_disjoint_agents_do_not_claim_consensus():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("Prioritize Q4 roadmap", {"tenant": "acme"})

    responses = [
        "context analysis",
        "argument one",
        "argument two",
        "synthesized conclusion",
    ]
    with patch.object(engine, "_call_llm", new=AsyncMock(side_effect=responses)):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "completed"
    assert result["consensus_reached"] is False
    assert result["metadata"]["consensus"]["reason"] == "no_convergence_detected"


@pytest.mark.asyncio
async def test_run_simulation_preserves_evidence_block_across_all_turns():
    engine = SimulationEngine()
    sim_id = engine.create_simulation(
        "Assess retention obligations",
        {
            "_simulation_evidence": [
                {"citation_label": "S1", "text": "Records retained for 7 years."}
            ]
        },
    )
    prompts: list[str] = []

    async def recording_call(prompt, persona="default"):
        prompts.append(prompt)
        if persona == "Synthesizer":
            return "Both experts agree to retain records for 7 years [S1]."
        return "I agree records must be retained for 7 years [S1]."

    with patch.object(engine, "_call_llm", new=recording_call):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "completed"
    assert len(prompts) == 4
    assert all("[S1] Records retained for 7 years." in prompt for prompt in prompts)


@pytest.mark.asyncio
async def test_run_simulation_records_actual_call_count_on_resume():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("Evaluate resumed run", {})
    resume_state = {
        "context_analysis": "Already contextualized.",
        "debate_history": ["I agree on control A."],
        "events": [],
    }
    responses = [
        "I agree on control A.",
        "Consensus reached on control A.",
    ]
    with patch.object(engine, "_call_llm", new=AsyncMock(side_effect=responses)):
        result = await engine.run_simulation(
            sim_id, depth="quick", resume_state=resume_state
        )

    assert result["status"] == "completed"
    assert result["budget"]["provider_calls_used"] == 2
    assert result["budget"]["max_provider_calls"] == 4


@pytest.mark.asyncio
async def test_run_simulation_sanitizes_secrets_and_paths_in_error():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("q", {})

    async def leaky_call(*_args, **_kwargs):
        raise RuntimeError(
            "api_key=supersecret123 failed at C:\\Users\\admin\\keys.pem for ops@example.com"
        )

    with patch.object(engine, "_call_llm", new=leaky_call):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "failed"
    error = result["metadata"]["error"]
    assert "supersecret123" not in error
    assert "ops@example.com" not in error
    assert "C:\\Users\\admin" not in error
    assert "[REDACTED_SECRET]" in error
    assert "[REDACTED_PATH]" in error


@pytest.mark.asyncio
async def test_run_simulation_invalid_inputs():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("q", {})

    with pytest.raises(ValueError, match="Invalid depth"):
        await engine.run_simulation(sim_id, depth="invalid")

    with pytest.raises(ValueError, match="not found"):
        await engine.run_simulation("missing-id")


@pytest.mark.asyncio
async def test_run_simulation_timeout_returns_timeout_status():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("q", {})

    async def slow_call(*_args, **_kwargs):
        await asyncio.sleep(0.05)
        return "slow response"

    with patch.object(engine, "_call_llm", new=slow_call):
        result = await engine.run_simulation(sim_id, depth="quick", timeout=0.01)

    assert result["status"] == "timeout"
    assert "timeout" in result["metadata"]["error"].lower()
    assert sim_id not in engine.active_simulations


@pytest.mark.asyncio
async def test_run_simulation_failure_returns_failed_status():
    engine = SimulationEngine()
    sim_id = engine.create_simulation("q", {})

    async def failing_call(*_args, **_kwargs):
        raise RuntimeError("llm unavailable")

    with patch.object(engine, "_call_llm", new=failing_call):
        result = await engine.run_simulation(sim_id, depth="quick")

    assert result["status"] == "failed"
    assert result["metadata"]["error_type"] == "RuntimeError"
    assert "llm unavailable" in result["metadata"]["error"]
    assert sim_id not in engine.active_simulations


@pytest.mark.asyncio
async def test_call_llm_uses_phase10_turn_adapter():
    gateway = SimpleNamespace(
        generate_simulation_turn=AsyncMock(return_value="gateway-output")
    )
    engine = SimulationEngine(llm_gateway=gateway)

    result = await engine._call_llm("Prompt body", "Analyst")

    assert result == "gateway-output"
    gateway.generate_simulation_turn.assert_awaited_once_with(
        prompt="Prompt body", persona="Analyst", max_tokens=500
    )


@pytest.mark.asyncio
async def test_call_llm_raises_when_phase10_adapter_returns_empty():
    gateway = SimpleNamespace(generate_simulation_turn=AsyncMock(return_value=""))
    engine = SimulationEngine(llm_gateway=gateway)

    with pytest.raises(RuntimeError, match="empty response"):
        await engine._call_llm("Prompt body", "Analyst")


def test_process_query_without_running_loop():
    engine = SimulationEngine()
    expected = {"status": "completed", "final_conclusion": "ok"}

    with patch.object(engine, "create_simulation", return_value="sim-1"):
        with patch.object(
            engine, "run_simulation", new=AsyncMock(return_value=expected)
        ):
            result = engine.process_query("q", {})

    assert result == expected


@pytest.mark.asyncio
async def test_process_query_with_running_loop():
    engine = SimulationEngine()
    expected = {"status": "completed", "final_conclusion": "async-ok"}

    with patch.object(engine, "create_simulation", return_value="sim-2"):
        with patch.object(
            engine, "run_simulation", new=AsyncMock(return_value=expected)
        ):
            result = engine.process_query("q", {})

    assert result == expected
