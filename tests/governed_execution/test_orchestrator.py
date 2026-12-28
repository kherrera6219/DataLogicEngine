from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedFailureKind,
    GovernedMode,
    GovernedRequest,
)
from backend.governed_execution.orchestrator import GovernedExecutionOrchestrator


class _Governance:
    def prepare_request(self, request: Any, query: str):
        return SimpleNamespace(
            ok=True,
            query=query.strip(),
            error=None,
            governance_flags=["admitted"],
            estimated_request_tokens=4,
            prompt_template_key=None,
            prompt_template_version=None,
            routing_policy_name=None,
            routing_policy_version=None,
            allowed_provider_types=set(),
            allowed_models=set(),
        )

    def record_audit_event(self, **kwargs):
        return None

    def estimate_cost_usd(self, model: str, tokens_in: int, tokens_out: int) -> float:
        return 0.001

    def apply_output_controls(self, answer: str):
        return answer, "public", []


class _Circuit:
    def can_execute(self):
        return True

    def record_success(self):
        return None

    def record_failure(self):
        return None


class _Gateway:
    def __init__(self, *, provider_ok: bool = True):
        self._governance = _Governance()
        self.provider_ok = provider_ok
        self.provider_calls = 0
        self.provider_messages: list[list[dict[str, Any]]] = []
        self.persisted: list[dict[str, Any]] = []
        self.db = None

    @staticmethod
    def _desktop_local_first_enabled():
        return True

    @staticmethod
    def _normalize_allowlist(values):
        return {str(item).lower() for item in values or []}

    @staticmethod
    def _preferred_env_provider():
        return None

    async def _get_eligible_providers(self, *args, **kwargs):
        return [
            SimpleNamespace(
                id="provider-1",
                name="Test Provider",
                provider_type="openai",
                model_id="gpt-6.3-astra",
                api_version="test",
            )
        ]

    @staticmethod
    def _get_circuit_breaker(provider_id):
        return _Circuit()

    @staticmethod
    def _resolve_model(request, provider):
        return request.model or provider.model_id

    @staticmethod
    def _provider_timeout_seconds(provider):
        return 5

    @staticmethod
    def _provider_max_retries(provider):
        return 1

    @staticmethod
    def _create_sdk_provider(provider):
        return provider

    async def _direct_llm_call(
        self,
        provider,
        model,
        messages,
        temperature,
        max_tokens,
        web_search=False,
    ):
        self.provider_calls += 1
        self.provider_messages.append(messages)
        if not self.provider_ok:
            return {"ok": False, "error": "provider unavailable", "retryable": False}
        system = str(messages[0]["content"])
        marker = "alpha" if "alpha evidence" in system else "beta"
        return {
            "ok": True,
            "answer": f"Answer from {marker} evidence [S1]",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }

    async def _record_usage(self, *args, **kwargs):
        return None

    async def _save_chat_message(self, *args, **kwargs):
        return None

    async def _create_trace_run(self, payload, *args):
        self.persisted.append(payload)
        return True

    @staticmethod
    def _public_error_message(error):
        return str(error or "provider failed")

    @staticmethod
    def _is_rate_limit_error(error):
        return False

    @staticmethod
    def _is_retryable_error(error):
        return False

    @staticmethod
    async def _retry_backoff_sleep(attempt):
        return None


class _RefinementGateway(_Gateway):
    def __init__(self, *, refinement_ok=True, converges=True):
        super().__init__()
        self.refinement_ok = refinement_ok
        self.converges = converges

    async def _direct_llm_call(
        self,
        provider,
        model,
        messages,
        temperature,
        max_tokens,
        web_search=False,
    ):
        self.provider_calls += 1
        self.provider_messages.append(messages)
        if self.provider_calls == 2 and not self.refinement_ok:
            return {
                "ok": False,
                "error": "refinement provider unavailable",
                "retryable": False,
            }
        answer = "Completely unrelated assertion [S1]"
        if self.provider_calls == 2 and self.converges:
            answer = "alpha evidence [S1]"
        return {
            "ok": True,
            "answer": answer,
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }


class _SlowGateway(_Gateway):
    def __init__(self):
        super().__init__()
        self.provider_started = asyncio.Event()

    @staticmethod
    def _provider_timeout_seconds(provider):
        return 30

    async def _direct_llm_call(
        self,
        provider,
        model,
        messages,
        temperature,
        max_tokens,
        web_search=False,
    ):
        self.provider_calls += 1
        self.provider_started.set()
        await asyncio.sleep(30)
        return {
            "ok": True,
            "answer": "late answer",
            "usage": {},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }


class _PersistenceFailureGateway(_Gateway):
    async def _create_trace_run(self, payload, *args):
        return False


class _PIIGateway(_Gateway):
    async def _direct_llm_call(
        self,
        provider,
        model,
        messages,
        temperature,
        max_tokens,
        web_search=False,
    ):
        self.provider_calls += 1
        self.provider_messages.append(messages)
        return {
            "ok": True,
            "answer": "Contact admin@example.com for support.",
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "completion": {"disposition": "complete", "native_reason": "STOP"},
        }


class _DMRFResult:
    def __init__(self, *, ok: bool = True):
        self.ok = ok
        self.tier = "moderate"
        self.warnings = [] if ok else ["blocked fixture"]
        self.gate_result = {"decision": "allow" if ok else "block"}

    def export_bundle(self):
        return {
            "run_id": "dmrf-fixture",
            "tier": self.tier,
            "warnings": self.warnings,
            "gate_result": self.gate_result,
            "axis_vector": {
                "confidence": 1.0,
                "axes": {
                    "15": {"value": "standard"},
                    "17": {"value": "default"},
                },
            },
            "steps": [{"name": "truth_gate", "status": "completed"}],
        }


class _DMRF:
    def __init__(self, *, ok: bool = True):
        self.ok = ok

    async def process(self, *args, **kwargs):
        return _DMRFResult(ok=self.ok)


class _DSQP:
    async def construct_all(self, *args, **kwargs):
        return {
            "profiles": {
                str(axis): {
                    "persona_id": f"persona-{axis}",
                    "axis_number": axis,
                    "persona_type": name,
                    "name": f"{name.title()} expert",
                    "description": f"{name} contribution",
                    "components": {"skills": {"items": ["analysis"]}},
                    "metadata": {"construction_mode": "deterministic"},
                    "validation": {"valid": True, "errors": []},
                }
                for axis, name in (
                    (8, "knowledge"),
                    (9, "sector"),
                    (10, "regulatory"),
                    (11, "compliance"),
                )
            },
            "failures": {},
            "partial": False,
        }


class _TruthCore:
    def __init__(
        self,
        *,
        normalized_query: str | None = None,
        adversarial_block: bool = False,
    ):
        self.normalized_query = normalized_query
        self.adversarial_block = adversarial_block

    async def execute(self, query, **kwargs):
        return {
            "ok": True,
            "mode": kwargs["mode"],
            "steps_executed": [
                {
                    "step": "admission_and_routing",
                    "ka_id": "KA-004",
                    "status": "completed",
                    "input": {"query": query},
                    "output": {
                        "is_valid": True,
                        "normalized_query": self.normalized_query or query,
                    },
                    "duration_ms": 2,
                },
                {
                    "step": "admission_and_routing",
                    "ka_id": "KA-061",
                    "status": "completed",
                    "input": {"query": query},
                    "output": {
                        "blocked": self.adversarial_block,
                        "veto": self.adversarial_block,
                        "sanitized_query": self.normalized_query or query,
                    },
                    "duration_ms": 2,
                },
                {
                    "step": "candidate_preparation",
                    "ka_id": "KA-001",
                    "status": "completed",
                    "input": {"query": query},
                    "output": {"strategy": "simple"},
                    "duration_ms": 2,
                },
            ],
        }


def _orchestrator(
    gateway: _Gateway,
    *,
    dmrf_ok: bool = True,
    truthcore: _TruthCore | None = None,
):
    return GovernedExecutionOrchestrator(
        gateway,
        dmrf_factory=lambda **kwargs: _DMRF(ok=dmrf_ok),
        dsqp_factory=lambda **kwargs: _DSQP(),
        truthcore=truthcore or _TruthCore(),
    )


def _request(**kwargs):
    mode = kwargs.pop("mode", GovernedMode.ENHANCED)
    return GovernedRequest(
        messages=[{"role": "user", "content": "Assess the evidence"}],
        mode=mode,
        source="test",
        **kwargs,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "primary,alternate", [("openai", "google"), ("google", "openai")]
)
@pytest.mark.parametrize(
    "error",
    [
        "provider outage: service unavailable",
        "network error",
        "request timeout",
        "rate limit",
    ],
)
@pytest.mark.usefixtures("app")
async def test_desktop_fallback_uses_other_provider_and_records_attempts(
    monkeypatch, primary, alternate, error
):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )

    class FallbackGateway(_Gateway):
        async def _get_eligible_providers(self, preferred=None, *args, **kwargs):
            selected = preferred or primary
            return [
                SimpleNamespace(
                    id=selected,
                    name=selected,
                    provider_type=selected,
                    model_id="gpt-6.3-astra"
                    if selected == "openai"
                    else "gemini-4-carbon",
                )
            ]

        async def _direct_llm_call(
            self,
            provider,
            model,
            messages,
            temperature,
            max_tokens,
            web_search=False,
        ):
            if provider.provider_type == primary:
                self.provider_calls += 1
                return {"ok": False, "error": error}
            return await super()._direct_llm_call(
                provider, model, messages, temperature, max_tokens
            )

    gateway = FallbackGateway()
    result = await _orchestrator(gateway).execute(
        _request(
            mode=GovernedMode.STANDARD,
            user_id=1,
            provider=primary,
            metadata={"desktop_fallback_enabled": True},
        )
    )
    assert result.ok is True
    assert result.provider_used == alternate
    assert gateway.provider_calls == 2
    assert "provider_fallback_used" in result.warnings
    stage = next(stage for stage in result.stages if stage.name == "provider_execution")
    assert [attempt["provider"] for attempt in stage.outputs["attempts"]] == [
        primary,
        alternate,
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_desktop_fallback_does_not_bypass_policy_failure(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )

    class BlockedGateway(_Gateway):
        async def _get_eligible_providers(self, preferred=None, *args, **kwargs):
            selected = preferred or "openai"
            return [
                SimpleNamespace(
                    id=selected,
                    name=selected,
                    provider_type=selected,
                    model_id="gpt-6.3-astra"
                    if selected == "openai"
                    else "gemini-4-carbon",
                )
            ]

        async def _direct_llm_call(
            self,
            provider,
            model,
            messages,
            temperature,
            max_tokens,
            web_search=False,
        ):
            self.provider_calls += 1
            return {"ok": False, "error": "blocked by security policy"}

    gateway = BlockedGateway()
    result = await _orchestrator(gateway).execute(
        _request(
            mode=GovernedMode.STANDARD,
            user_id=1,
            metadata={"desktop_fallback_enabled": True},
        )
    )
    assert result.ok is False
    assert gateway.provider_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["disabled", "external", "one_call_limit"])
@pytest.mark.usefixtures("app")
async def test_fallback_respects_opt_in_client_and_request_limit(monkeypatch, case):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )

    class FailingGateway(_Gateway):
        async def _get_eligible_providers(self, preferred=None, *args, **kwargs):
            selected = preferred or "openai"
            return [
                SimpleNamespace(
                    id=selected,
                    name=selected,
                    provider_type=selected,
                    model_id="gpt-6.3-astra"
                    if selected == "openai"
                    else "gemini-4-carbon",
                )
            ]

        async def _direct_llm_call(
            self,
            provider,
            model,
            messages,
            temperature,
            max_tokens,
            web_search=False,
        ):
            self.provider_calls += 1
            return {"ok": False, "error": "provider outage: service unavailable"}

    gateway = FailingGateway()
    result = await _orchestrator(gateway).execute(
        _request(
            mode=GovernedMode.STANDARD,
            user_id=1,
            api_key_id="external-client" if case == "external" else None,
            principal_kind="external_client" if case == "external" else "desktop",
            constraints={"max_provider_calls": 1} if case == "one_call_limit" else {},
            metadata={"desktop_fallback_enabled": case != "disabled"},
        )
    )
    assert result.ok is False
    assert gateway.provider_calls == 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_index_failure_is_visible_while_transcript_remains_available(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    gateway = _Gateway()

    async def save(*args, **kwargs):
        return SimpleNamespace(ok=True, rag_status="failed")

    gateway._save_chat_message = save
    result = await _orchestrator(gateway).execute(
        _request(session_id="session-1", user_id=1)
    )
    assert result.ok is True
    assert "user_chat_index_unavailable" in result.warnings
    assert "assistant_chat_index_unavailable" in result.warnings


@pytest.mark.asyncio
async def test_graph_status_reaches_the_recorded_layer_and_public_receipt(monkeypatch):
    import backend.governed_execution.orchestrator as module
    from backend.governed_execution.public_trace import present_stage_event

    def retrieve(request, *_args, **_kwargs):
        request.metadata["_graph_context_status"] = "relationships_included"
        return (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                    metadata={"graph_context": [{"neighbor_uid": "x"}]},
                )
            ],
            [],
        )

    monkeypatch.setattr(module, "retrieve_evidence", retrieve)
    result = await _orchestrator(_Gateway()).execute(_request())
    stage = next(
        item for item in result.stages if item.name == "layer_2_retrieve_context"
    )
    assert stage.outputs["graph_context_status"] == "relationships_included"
    assert (
        "Graph relationships were included"
        in present_stage_event(result.trace_id, stage, sequence=1)["narrative"]
    )


@pytest.mark.asyncio
async def test_evidence_dsqp_and_ka_are_causal_and_trace_matches_execution(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    gateway = _Gateway()
    result = await _orchestrator(gateway).execute(_request())

    assert result.ok is True
    assert result.answer == "Answer from alpha evidence [S1]"
    system = gateway.provider_messages[0][0]["content"]
    assert "source_id=source-alpha" in system
    assert "knowledge contribution" in system
    assert '"ka_id": "KA-001"' in system
    contributions = result.metadata["dsqp"]["persona_contributions"]
    assert [item["persona_type"] for item in contributions] == [
        "knowledge",
        "sector",
        "regulatory",
        "compliance",
    ]
    assert len({item["finding"] for item in contributions}) == 4
    assert all(
        item["evidence_ids"] == [result.evidence[0].evidence_id]
        for item in contributions
    )
    assert all(item["provider_generated"] is False for item in contributions)
    assert all(item["measurement_status"] == "not_measured" for item in contributions)
    assert all(
        item["synthesis_influence"]["disposition"] == "included_as_prompt_constraint"
        for item in contributions
    )
    assert all(
        item["synthesis_influence"]["authority_weight"] > 0 for item in contributions
    )
    assert [stage.name for stage in result.stages] == [
        "admission",
        "dmrf_routing",
        "layer_1_normalize_route",
        "layer_2_retrieve_context",
        "layer_3_evidence_plan",
        "layer_4_persona_context",
        "layer_5_candidate_plan",
        "provider_execution",
        "layer_6_evidence_validation",
        "layer_7_reasoning_boundary",
        "layer_8_trust_policy_gate",
        "layer_9_convergence",
        "layer_10_release_gate",
        "persistence",
    ]
    assert all(stage.status.value == "completed" for stage in result.stages)
    provider_stage = next(
        stage for stage in result.stages if stage.name == "provider_execution"
    )
    assert provider_stage.outputs["ka_lifecycle"]["request_governance"][
        "executed_ids"
    ] == ["KA-1072"]
    assert provider_stage.outputs["ka_lifecycle"]["response_monitoring"][
        "executed_ids"
    ] == ["KA-084"]
    assert provider_stage.outputs["effect_receipt"]["status"] == "applied"
    assert (
        provider_stage.outputs["effect_receipt"]["service"] == "ProviderGatewayService"
    )
    assert (
        provider_stage.outputs["effect_receipt"]["ka_plan_id"]
        == (provider_stage.outputs["ka_lifecycle"]["request_governance"]["plan_id"])
    )
    assert provider_stage.outputs["effect_receipt"]["ka_proposal_ids"] == []
    monitoring = provider_stage.outputs["ka_lifecycle"]["response_monitoring_decision"]
    assert monitoring["status"] == "measured"
    assert monitoring["notification_applied"] is False
    assert [item["stage_id"] for item in gateway.persisted[0]["trace"]] == [
        stage.stage_id for stage in result.stages
    ]
    reasoning = result.metadata["reasoning_state"]
    assert [layer["layer_id"] for layer in reasoning["layers"]] == [
        f"L{index}" for index in range(1, 11)
    ]
    assert reasoning["release"]["decision"] == "release"
    layers = {layer["layer_id"]: layer for layer in reasoning["layers"]}
    expected_l9 = {f"L9-KA-{number:03d}" for number in range(1, 8)}
    expected_l10 = {f"L10-KA-{number:03d}" for number in range(1, 8)}
    assert set(layers["L9"]["selected_ka_ids"]) == expected_l9
    assert set(layers["L9"]["ka_results"]) == expected_l9
    assert set(layers["L9"]["outputs"]["kas_invoked"]) == expected_l9
    assert set(layers["L10"]["selected_ka_ids"]) == expected_l10
    assert set(layers["L10"]["ka_results"]) == expected_l10
    assert set(layers["L10"]["outputs"]["kas_invoked"]) == expected_l10
    assert layers["L10"]["outputs"]["effects_applied"] is False
    assert reasoning["effects"][:2] == [
        {
            "ka_id": "KA-012",
            "state": "proposal_only",
            "effect_port": "persona_context_service",
            "applied": False,
            "receipt": None,
        },
        {
            "ka_id": "KA-028",
            "state": "proposal_only",
            "effect_port": "persona_context_service",
            "applied": False,
            "receipt": None,
        },
    ]
    assert [effect["ka_id"] for effect in reasoning["effects"][2:]] == [
        "KA-012",
        "KA-028",
    ]
    assert all(
        effect["state"] == "applied_by_owner"
        and effect["applied"] is True
        and effect["receipt"]["service"] == "PersonaContextService"
        for effect in reasoning["effects"][2:]
    )
    ka = result.metadata["truthcore"]["steps_executed"][0]
    assert ka["input"] == {"query": "Assess the evidence"}
    assert ka["output"]["normalized_query"] == "Assess the evidence"
    assert ka["duration_ms"] == 2


@pytest.mark.asyncio
async def test_provider_receipt_survives_post_call_ka_monitor_failure(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _Gateway()
    orchestrator = _orchestrator(gateway)

    async def _fail_monitor(**kwargs):
        raise module.KnowledgeLifecycleError("monitor unavailable")

    monkeypatch.setattr(
        orchestrator.extended_subsystems,
        "monitor_provider_result",
        _fail_monitor,
    )
    result = await orchestrator.execute(_request())

    assert result.ok is False
    assert result.failure.code == "PROVIDER_KA_RESULT_GOVERNANCE_FAILED"
    provider_stage = next(
        stage for stage in result.stages if stage.name == "provider_execution"
    )
    assert provider_stage.outputs["ka_lifecycle"]["request_governance"][
        "executed_ids"
    ] == ["KA-1072"]
    assert provider_stage.outputs["effect_receipt"]["status"] == "applied"
    assert (
        provider_stage.outputs["effect_receipt"]["service"] == "ProviderGatewayService"
    )
    assert (
        provider_stage.outputs["effect_receipt"]["ka_plan_id"]
        == (provider_stage.outputs["ka_lifecycle"]["request_governance"]["plan_id"])
    )


@pytest.mark.asyncio
async def test_l10_redacts_pii_without_returning_sensitive_trace_data(
    monkeypatch,
):
    import json

    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: ([], []),
    )
    result = await _orchestrator(_PIIGateway()).execute(
        _request(mode=GovernedMode.STANDARD)
    )

    assert result.ok is True
    assert result.answer == "Contact [REDACTED_EMAIL] for support."
    payload = json.dumps(result.to_dict(), default=str)
    assert "admin@example.com" not in payload
    l10 = result.metadata["reasoning_state"]["layers"][-1]
    assert l10["outputs"]["privacy"] == {
        "redactions_found": 1,
        "sensitive_values_returned": False,
    }


@pytest.mark.asyncio
async def test_packaged_runtime_releases_when_python_source_is_unavailable(
    monkeypatch,
):
    import backend.governed_execution.orchestrator as module
    import backend.knowledge_algorithms.selection as selection_module

    def source_unavailable(*args, **kwargs):
        raise OSError("source unavailable in packaged runtime")

    monkeypatch.setattr(selection_module.inspect, "getsource", source_unavailable)
    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: ([], []),
    )

    result = await _orchestrator(_PIIGateway()).execute(
        _request(mode=GovernedMode.STANDARD)
    )

    assert result.ok is True
    assert result.status == "completed"
    layers = {
        layer["layer_id"]: layer
        for layer in result.metadata["reasoning_state"]["layers"]
    }
    l9_results = layers["L9"]["ka_results"]
    l10_results = layers["L10"]["ka_results"]
    assert l9_results["L9-KA-006"]["output"]["measurement_coverage"] > 0.30
    assert l9_results["L9-KA-007"]["output"]["exhausted"] is False
    assert l10_results["L10-KA-007"]["output"]["escalation_required"] is False
    assert l10_results["L10-KA-005"]["output"]["decision"] == "MODIFY"
    assert layers["L10"]["outputs"]["release"]["decision"] == "release"


@pytest.mark.asyncio
async def test_l9_blocks_forged_uncommitted_ka_trace(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    orchestrator = _orchestrator(_Gateway())
    original_trace = orchestrator.layer_stages._committed_layer_trace

    def forged_trace(context, *, through_layer):
        trace = original_trace(context, through_layer=through_layer)
        trace["layer8"]["selected_ka_ids"] = ["KA-FORGED"]
        trace["layer8"]["ka_results"] = {}
        return trace

    monkeypatch.setattr(
        orchestrator.layer_stages,
        "_committed_layer_trace",
        forged_trace,
    )
    result = await orchestrator.execute(_request())

    assert result.ok is False
    assert result.status == "policy_block"
    assert result.failure.code == "L9_CONVERGENCE_BLOCK"
    assert (
        result.metadata["reasoning_state"]["convergence"]["reason"]
        == "l9_trace_forgery_detected"
    )


@pytest.mark.asyncio
async def test_l10_required_suite_exception_blocks_release(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    orchestrator = _orchestrator(_Gateway())
    original_execute = orchestrator.layer_stages.ka_executor.execute

    async def fail_l10(plan, request):
        if any(ka_id.startswith("L10-") for ka_id in plan.selected_ids):
            raise TimeoutError("injected required L10 timeout")
        return await original_execute(plan, request)

    monkeypatch.setattr(
        orchestrator.layer_stages.ka_executor,
        "execute",
        fail_l10,
    )
    result = await orchestrator.execute(_request())

    assert result.ok is False
    assert result.status == "policy_block"
    assert result.failure.code == "L10_REQUIRED_KA_FAILURE"
    assert result.metadata["reasoning_state"]["release"] == {
        "decision": "halt",
        "final_action": "finalize",
        "reason": "required_l10_plan_failed",
        "error_type": "TimeoutError",
    }


@pytest.mark.asyncio
async def test_selected_l1_ka_output_changes_query_consumed_by_provider(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    gateway = _Gateway()
    result = await _orchestrator(
        gateway,
        truthcore=_TruthCore(normalized_query="Normalized governed query"),
    ).execute(_request())

    assert result.ok is True
    assert gateway.provider_messages[0][-1]["content"] == "Normalized governed query"
    assert (
        result.metadata["reasoning_state"]["layers"][0]["outputs"]["query"]
        == "Normalized governed query"
    )


@pytest.mark.asyncio
async def test_selected_l1_adversarial_result_blocks_before_retrieval_and_provider(
    monkeypatch,
):
    import backend.governed_execution.orchestrator as module

    retrieval_called = False

    def retrieve(*args, **kwargs):
        nonlocal retrieval_called
        retrieval_called = True
        return [], []

    monkeypatch.setattr(module, "retrieve_evidence", retrieve)
    gateway = _Gateway()
    result = await _orchestrator(
        gateway,
        truthcore=_TruthCore(adversarial_block=True),
    ).execute(_request())

    assert result.ok is False
    assert result.failure.code == "L1_INPUT_BLOCKED"
    assert retrieval_called is False
    assert gateway.provider_calls == 0
    l1 = result.metadata["reasoning_state"]["layers"][0]
    assert l1["selected_ka_ids"] == ["KA-004", "KA-061", "KA-001"]
    assert l1["status"] == "blocked"


@pytest.mark.asyncio
async def test_l10_release_is_required_before_success_persistence(monkeypatch):
    import backend.governed_execution.orchestrator as module
    from backend.governed_execution.ten_layers import LayerExecution

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha",
                    citation_label="S1",
                    text="alpha evidence",
                )
            ],
            [],
        ),
    )
    gateway = _Gateway()
    orchestrator = _orchestrator(gateway)
    monkeypatch.setattr(
        orchestrator.layer_stages,
        "l10",
        lambda *args, **kwargs: LayerExecution(
            ok=False,
            outputs={
                "layer_id": "L10",
                "release": {"decision": "halt"},
            },
            error_code="L10_TEST_HALT",
        ),
    )

    result = await orchestrator.execute(_request())

    assert result.ok is False
    assert result.answer == ""
    assert result.failure.code == "L10_TEST_HALT"
    assert gateway.provider_calls == 1
    assert gateway.persisted[-1]["failure"]["code"] == "L10_TEST_HALT"
    assert gateway.persisted[-1]["metadata"]["reasoning_state"]["release"] is None


@pytest.mark.asyncio
async def test_changing_retrieved_evidence_changes_final_result(monkeypatch):
    import backend.governed_execution.orchestrator as module

    current = {"text": "alpha evidence"}

    def retrieve(*args, **kwargs):
        return [
            EvidenceRecord(
                source_id="source-1", citation_label="S1", text=current["text"]
            )
        ], []

    monkeypatch.setattr(module, "retrieve_evidence", retrieve)
    first = await _orchestrator(_Gateway()).execute(_request())
    current["text"] = "beta evidence"
    second = await _orchestrator(_Gateway()).execute(_request())

    assert first.ok, first.to_dict()
    assert second.ok, second.to_dict()
    assert first.claims and first.evidence, first.to_dict()
    assert second.claims and second.evidence, second.to_dict()
    assert first.answer != second.answer
    assert first.claims[0].evidence_ids == [first.evidence[0].evidence_id]
    assert second.claims[0].evidence_ids == [second.evidence[0].evidence_id]
    assert first.evidence[0].source_id == "source-1"
    assert second.evidence[0].source_id == "source-1"
    assert first.evidence[0].evidence_id != second.evidence[0].evidence_id


@pytest.mark.asyncio
async def test_truth_gate_block_prevents_provider_call_and_persists_failure(
    monkeypatch,
):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _Gateway()
    result = await _orchestrator(gateway, dmrf_ok=False).execute(_request())

    assert result.ok is False
    assert result.failure.kind is GovernedFailureKind.POLICY_BLOCK
    assert result.failure.code == "TRUTH_GATE_BLOCK"
    assert gateway.provider_calls == 0
    assert "provider_execution" not in [stage.name for stage in result.stages]
    assert gateway.persisted[0]["failure"]["kind"] == "policy_block"


@pytest.mark.asyncio
async def test_provider_failure_has_no_validation_stage(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _Gateway(provider_ok=False)
    result = await _orchestrator(gateway).execute(_request())

    assert result.failure.kind is GovernedFailureKind.PROVIDER_FAILURE
    assert gateway.provider_calls == 1
    names = [stage.name for stage in result.stages]
    assert "layer_6_evidence_validation" not in names
    assert result.stages[names.index("provider_execution")].status.value == "failed"
    assert result.metadata["refinement_disposition"] == {
        "schema_version": "dle.refinement-disposition.v1",
        "status": "not_measured",
        "reason": "candidate_measurement_unavailable",
        "enabled": True,
        "measurement_status": "not_measured",
        "convergence_action": None,
        "workflow_status": None,
        "step_count": 0,
        "rewrite_performed": False,
    }


@pytest.mark.asyncio
async def test_standard_run_records_refinement_not_enabled(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _Gateway()
    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))

    disposition = result.metadata["refinement_disposition"]
    assert disposition["status"] == "not_enabled"
    assert disposition["reason"] == "standard_mode_provider_budget"
    assert disposition["enabled"] is False
    assert disposition["step_count"] == 0
    assert not [
        stage for stage in result.stages if stage.stage_type == "refinement_step"
    ]


@pytest.mark.asyncio
async def test_enhanced_refinement_converges_once_and_terminates(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    gateway = _RefinementGateway()
    result = await _orchestrator(gateway).execute(_request())

    assert result.status == "completed"
    assert result.convergence.action == "finalize"
    assert gateway.provider_calls == 2
    assert [stage.name for stage in result.stages].count("refinement_1") == 1
    post_candidate = [
        (layer["layer_id"], layer["iteration"])
        for layer in result.metadata["reasoning_state"]["layers"]
        if layer["layer_id"] in {"L6", "L7", "L8", "L9"}
    ]
    assert post_candidate == [
        ("L6", 0),
        ("L7", 0),
        ("L8", 0),
        ("L9", 0),
        ("L6", 1),
        ("L7", 1),
        ("L8", 1),
        ("L9", 1),
    ]
    disposition = result.metadata["refinement_disposition"]
    assert disposition["status"] == "executed"
    assert disposition["workflow_status"] == "completed"
    assert disposition["step_count"] == 12
    assert disposition["rewrite_performed"] is True
    refinement_steps = [
        stage for stage in result.stages if stage.stage_type == "refinement_step"
    ]
    assert [stage.inputs["step"] for stage in refinement_steps] == list(range(1, 13))


@pytest.mark.asyncio
async def test_repeated_nonconvergence_blocks_at_recursion_limit(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    gateway = _RefinementGateway(converges=False)
    result = await _orchestrator(gateway).execute(_request())

    assert result.status == "policy_block"
    assert result.failure.code == "L9_CONVERGENCE_BLOCK"
    assert result.metadata["reasoning_state"]["convergence"]["action"] == "block"
    assert (
        result.metadata["reasoning_state"]["convergence"]["reason"]
        == "l9_recursion_budget_exhausted"
    )
    assert gateway.provider_calls == 2


@pytest.mark.asyncio
async def test_refinement_provider_failure_is_terminal(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    gateway = _RefinementGateway(refinement_ok=False)
    result = await _orchestrator(gateway).execute(_request())

    assert result.ok is False
    assert result.failure.code == "PROVIDER_REFINEMENT_FAILURE"
    assert gateway.provider_calls == 2
    assert result.metadata["refinement_disposition"]["status"] == "failed"
    assert result.metadata["refinement_disposition"]["step_count"] == 12


@pytest.mark.asyncio
async def test_cancellation_stops_before_routing_and_provider(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _Gateway()
    result = await _orchestrator(gateway).execute(
        _request(metadata={"cancel_requested": True})
    )

    assert result.failure.kind is GovernedFailureKind.CANCELLED
    assert gateway.provider_calls == 0
    assert [stage.name for stage in result.stages] == ["admission", "persistence"]


@pytest.mark.asyncio
async def test_simulation_redirects_to_durable_job_contract(monkeypatch):
    import backend.governed_execution.orchestrator as module

    def unexpected_retrieval(*args, **kwargs):
        raise AssertionError("simulation boundary must precede retrieval")

    monkeypatch.setattr(module, "retrieve_evidence", unexpected_retrieval)
    gateway = _Gateway()
    result = await _orchestrator(gateway).execute(
        _request(mode=GovernedMode.SIMULATION)
    )

    assert result.failure.kind is GovernedFailureKind.VALIDATION_FAILURE
    assert result.failure.code == "SIMULATION_DURABLE_JOB_REQUIRED"
    assert result.failure.stage == "simulation_job_contract"
    assert gateway.provider_calls == 0
    assert [stage.name for stage in result.stages] == [
        "admission",
        "simulation_job_contract",
        "persistence",
    ]
    assert result.stages[1].status.value == "failed"


@pytest.mark.asyncio
async def test_active_request_cancellation_stops_provider_and_finalizes_trace(
    monkeypatch,
):
    import backend.governed_execution.orchestrator as module
    from backend.governed_execution.cancellation import CANCELLATION_REGISTRY

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    gateway = _SlowGateway()
    request = _request(mode=GovernedMode.STANDARD, request_id="cancel-request-123")
    task = asyncio.create_task(_orchestrator(gateway).execute(request))
    await asyncio.wait_for(gateway.provider_started.wait(), timeout=10)

    assert CANCELLATION_REGISTRY.cancel(request.request_id) is True
    result = await asyncio.wait_for(task, timeout=2)

    assert result.failure.kind is GovernedFailureKind.CANCELLED
    assert result.failure.code == "REQUEST_CANCELLED"
    assert gateway.provider_calls == 1
    assert gateway.persisted[-1]["failure"]["kind"] == "cancelled"


@pytest.mark.asyncio
async def test_request_wide_deadline_cancels_slow_provider_and_finalizes(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    monkeypatch.setenv("GOVERNED_REQUEST_DEADLINE_SECONDS", "10")
    gateway = _SlowGateway()
    result = await _orchestrator(gateway).execute(
        _request(mode=GovernedMode.STANDARD, constraints={"deadline_seconds": 5})
    )

    assert gateway.provider_started.is_set()
    assert gateway.provider_calls == 1
    assert result.failure.kind is GovernedFailureKind.TIMEOUT
    assert result.failure.code == "REQUEST_DEADLINE_EXCEEDED"
    assert gateway.persisted[-1]["failure"]["kind"] == "timeout"


@pytest.mark.asyncio
async def test_provider_success_is_not_released_when_trace_persistence_fails(
    monkeypatch,
):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-alpha", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )
    result = await _orchestrator(_PersistenceFailureGateway()).execute(
        _request(mode=GovernedMode.STANDARD)
    )

    assert result.ok is False
    assert result.answer == ""
    assert result.failure.code == "TRACE_PERSISTENCE_FAILURE"
    assert result.failure.details["provider_succeeded"] is True


class _HighStakesDMRFResult(_DMRFResult):
    def export_bundle(self):
        bundle = super().export_bundle()
        bundle["axis_vector"]["axes"]["15"] = {"value": "healthcare"}
        return bundle


class _HighStakesDMRF(_DMRF):
    async def process(self, *args, **kwargs):
        return _HighStakesDMRFResult(ok=self.ok)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dmrf", "expected_status"),
    [(_DMRF, "completed"), (_HighStakesDMRF, "policy_block")],
)
async def test_unmeasured_governance_score_blocks_only_high_stakes_requests(
    monkeypatch, dmrf, expected_status
):
    import backend.governed_execution.orchestrator as module

    monkeypatch.setattr(module, "retrieve_evidence", lambda *args, **kwargs: ([], []))
    orchestrator = GovernedExecutionOrchestrator(
        _PIIGateway(),
        dmrf_factory=lambda **kwargs: dmrf(),
        dsqp_factory=lambda **kwargs: _DSQP(),
        truthcore=_TruthCore(),
    )

    result = await orchestrator.execute(_request(mode=GovernedMode.STANDARD))

    assert result.confidence_measurement is not None
    assert result.confidence_measurement.status == "not_measured"
    assert result.status == expected_status
    recorded = repr(result.to_dict())
    if expected_status == "policy_block":
        assert result.ok is False
        assert "governance_score_not_measured" in recorded
    else:
        assert "governance_score_not_measured" not in recorded


@pytest.mark.asyncio
async def test_cloud_answer_searches_the_web_and_cites_what_it_found(monkeypatch):
    import backend.governed_execution.orchestrator as module

    monkeypatch.delenv("PROVIDER_WEB_SEARCH_ENABLED", raising=False)
    monkeypatch.setattr(
        module,
        "retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="source-1", citation_label="S1", text="alpha evidence"
                )
            ],
            [],
        ),
    )

    class _WebGateway(_Gateway):
        def __init__(self):
            super().__init__()
            self.web_search_flags: list[bool] = []

        async def _direct_llm_call(
            self, provider, model, messages, temperature, max_tokens, web_search=False
        ):
            self.web_search_flags.append(web_search)
            answer = "Answer from alpha evidence [S1]. Xenon ions give low thrust."
            return {
                "ok": True,
                "answer": answer,
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                "completion": {"disposition": "complete", "native_reason": "STOP"},
                "web_grounding": {
                    "provider": "openai",
                    "queries": ["ion drive xenon"],
                    "sources": [
                        {
                            "url": "https://example.org/ion",
                            "title": "Ion propulsion",
                            "spans": [[answer.index("Xenon"), len(answer)]],
                        }
                    ],
                },
            }

    gateway = _WebGateway()
    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))

    assert result.ok, result.to_dict()
    assert gateway.web_search_flags[0] is True
    assert result.answer.endswith("give low thrust [S2].")
    web = [item for item in result.evidence if item.source_type == "web_search"]
    assert [item.citation_label for item in web] == ["S2"]
    assert web[0].metadata["independently_verified"] is False
    provider_stage = next(
        stage for stage in result.stages if stage.name == "provider_execution"
    )
    assert provider_stage.outputs["web_search"]["cited_sources"] == 1
    assert provider_stage.outputs["web_search"]["queries"] == ["ion drive xenon"]


async def _run_retention_case(tmp_path, monkeypatch, case):
    """Use real governed stages and on-disk memory with no external retrieval or model."""
    from datetime import UTC, datetime

    from backend.governed_execution.contracts import SourceRecord
    from backend.governed_execution.knowledge_lifecycle import (
        KnowledgeLifecycleCoordinator,
    )
    from backend.memory.unified_memory_service import UnifiedMemoryService

    local = case.startswith("local_")
    days = 90 if case in {"wrong_quantity", "local_wrong"} else 30
    answer = f"Logs must be retained for {days} days [S1][S2]."
    source = "Logs must be retained for 30 days."
    corroboration = {
        "copied": source,
        "negative_actor": "No staff must retain logs for 30 days.",
        "wrong_subject": "Operations staff must retain invoices for 30 days.",
        "negation": "Operations staff must not retain logs for 30 days.",
        "wrong_unit": "Operations staff must retain logs for 30 months.",
    }.get(case, "Operations staff must retain logs for 30 days.")
    records = []
    if case in {"alternative_control", "optional", "conflicting"}:
        source = "Backup files must be encrypted."
        corroboration = "Backup files shall be encrypted."
        answer = "Backup files must be encrypted [S1][S2]."
        if case == "optional":
            answer = "Backup files may be encrypted [S1][S2]."
        if case == "conflicting":
            corroboration = "Backup files must not be encrypted."
    if case == "uncited_tail":
        answer += "\nArchives may be deleted immediately."
    if case == "over_limit":
        answer = "\n".join([answer] * 50 + ["Archives may be deleted immediately."])
    for index, passage in enumerate((source, corroboration), 1):
        sid = f"policy-{index}"
        origin = "policy-1" if case == "one_origin" else sid
        title = f"Retention standard {index} for {days if local else 30} days"
        record = EvidenceRecord(
            source_id=sid,
            citation_label=f"S{index}",
            text=passage,
            title=title,
            source=SourceRecord(
                source_id=sid,
                source_type="vector",
                origin=f"fixture:{origin}",
                title=title,
                author_publisher=f"Publisher {index}",
                captured_at=datetime.now(UTC).isoformat(),
                permissions={"read": "owner-1"},
                embedding_revision="fixture-v1",
            ),
            locator={"revision": "r1", "start": 0, "end": len(passage)},
            metadata={"source_quality_score": 0.99, "freshness_max_age_days": 2},
            score=0.99,
        )
        records.append(record)
    if case == "denied_read":
        records[0].source.permissions = {"read": False}
    if case == "disputed":
        records[0].metadata["disputed"] = True
    if case == "wrong_scope":
        records[0].source.permissions = {"owner_user_id": 2}
    if case == "one_document":
        for record in records:
            record.metadata["document_uid"] = "one-document"
    if case == "bad_bounds":
        records[0].locator["end"] += 1
    if case == "no_revision":
        del records[0].locator["revision"]
    if case == "no_passage":
        records[0].metadata["source_text_available"] = False
    if case == "wrong_digest":
        records[0].content_hash = "0" * 64

    def retrieve(*args, **kwargs):
        return records, []

    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence", retrieve
    )
    gateway = _Gateway()
    provider = gateway._direct_llm_call

    async def respond(*args, **kwargs):
        result = await provider(*args, **kwargs)
        result["answer"] = answer
        return result

    monkeypatch.setattr(gateway, "_direct_llm_call", respond)
    path = tmp_path / "memory.json"
    memory = UnifiedMemoryService(storage_path=path, auto_load=False, strict=True)
    orchestrator = _orchestrator(gateway)
    lifecycle = KnowledgeLifecycleCoordinator(
        ka_controller=orchestrator.layer_stages.ka_controller, memory_service=memory
    )
    orchestrator.knowledge_lifecycle = lifecycle
    qualify = orchestrator._qualify_and_commit_memory

    async def challenge_proof(context):
        if case == "wrong_citation":
            context.citations[0].source_id = "different-source"
        if case == "missing_claims":
            context.claims.clear()
        if case == "stale_span":
            context.claims[0].answer_span_start = 1
        if case == "changed_candidate":
            context.reasoning.candidate = "A different answer."
        if case == "incomplete_release":
            context.reasoning.release["required_suite_complete"] = False
        await qualify(context)

    monkeypatch.setattr(orchestrator, "_qualify_and_commit_memory", challenge_proof)
    execute = lifecycle.execute_operation

    async def challenge_release(**kwargs):
        execution = await execute(**kwargs)
        if kwargs["operation"] == "release":
            release = execution.results["KA-1096"]["output"]
            if case == "missing_plan":
                release["release_plans"] = []
            if case == "wrong_trace":
                release["release_plans"][0]["knowledge_version_ids"] = ["other-run"]
        return execution

    monkeypatch.setattr(lifecycle, "execute_operation", challenge_release)
    if case in {"trace_failure", "cancel_trace"}:

        async def interrupt_trace(payload, *args):
            if payload["ok"]:
                if case == "cancel_trace":
                    raise asyncio.CancelledError
                return False
            return True

        monkeypatch.setattr(gateway, "_create_trace_run", interrupt_trace)
    request = _request(
        mode=GovernedMode.LOCAL_REVIEW if local else GovernedMode.ENHANCED,
        # Test one supplied candidate without a second model refinement.
        constraints={"max_refinement_cycles": 0},
        session_id="original",
        user_id=1,
        principal_id="desktop-1",
        metadata={"tenant_id": "tenant-1", "_store_chat_history": case != "opt_out"},
    )
    result = await orchestrator.execute(request)
    assert gateway.provider_calls == (0 if local else 1)
    return result, memory, path, answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "control",
        "wrong_quantity",
        "alternative_control",
        "optional",
        "conflicting",
        "uncited_tail",
        "over_limit",
        "negative_actor",
        "denied_read",
        "disputed",
        "wrong_scope",
        "one_document",
        "bad_bounds",
        "copied",
        "one_origin",
        "wrong_subject",
        "negation",
        "wrong_unit",
        "no_revision",
        "no_passage",
        "wrong_digest",
        "wrong_citation",
        "missing_claims",
        "stale_span",
        "changed_candidate",
        "incomplete_release",
        "missing_plan",
        "wrong_trace",
        "opt_out",
        "local_correct",
        "local_wrong",
    ],
)
@pytest.mark.usefixtures("app")
async def test_governed_memory_requires_independent_proof(tmp_path, monkeypatch, case):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    result, memory, path, answer = await _run_retention_case(
        tmp_path, monkeypatch, case
    )
    if case == "uncited_tail":
        # The uncited newline is caught at L9, before a proposal can exist.
        assert not result.ok
        assert result.status == "policy_block"
        assert result.failure.code == "L9_CONVERGENCE_BLOCK"
        assert result.answer == ""
        assert result.metadata["memory_lifecycle"] is None
        assert not memory.graph.vertices
        assert not path.exists()
        assert not path.with_suffix(".json.bak").exists()
        assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices
        return
    assert result.ok
    lifecycle = result.metadata["memory_lifecycle"]
    expected = case in {"control", "alternative_control"}
    assert lifecycle["applied"] is expected
    assert len(memory.graph.vertices) == int(expected)
    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    assert len(reopened.graph.vertices) == int(expected)
    if expected:
        assert result.answer == answer
        vertex = next(iter(reopened.graph.vertices.values()))
        assert vertex.content == answer
        assert vertex.metadata["validation_state"] == "validated"
        assert vertex.metadata["source_run_id"] == result.trace_id
        scope = {
            "session_id": "new",
            "principal_id": "desktop-1",
            "tenant_id": "tenant-1",
        }
        assert reopened.recall(answer, context={**scope, "owner_user_id": 1}) == [
            vertex
        ]
        assert reopened.recall(answer, context={**scope, "owner_user_id": 2}) == []
    else:
        assert lifecycle["state"] in {"not_promoted", "quarantined"}
        assert not path.with_suffix(".json.bak").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["trace_failure", "cancel_trace"])
@pytest.mark.usefixtures("app")
async def test_governed_memory_retracts_interrupted_promotion(
    tmp_path, monkeypatch, case
):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    result, memory, path, _ = await _run_retention_case(tmp_path, monkeypatch, case)
    assert not result.ok
    assert not result.answer
    assert result.failure.code == (
        "REQUEST_CANCELLED" if case == "cancel_trace" else "TRACE_PERSISTENCE_FAILURE"
    )
    lifecycle = result.metadata["memory_lifecycle"]
    assert lifecycle["state"] == "rolled_back"
    assert lifecycle["applied"] is False
    assert not lifecycle["content"]
    assert not memory.graph.vertices
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices
    path.write_text("simulate a damaged primary", encoding="utf-8")
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case, expected",
    [
        ("wrong_quantity", "contradicted"),
        ("optional", "contradicted"),
        ("conflicting", "contradicted"),
        ("wrong_subject", "insufficient"),
        ("wrong_unit", "contradicted"),
        ("over_limit", "insufficient"),
    ],
)
@pytest.mark.usefixtures("app")
async def test_rejected_claim_never_reappears_at_release(
    tmp_path, monkeypatch, case, expected
):
    result, _, _, original = await _run_retention_case(tmp_path, monkeypatch, case)
    assert result.ok and result.status == "abstained"
    assert result.convergence.action == "abstain"
    assert result.answer and result.answer != original
    assert result.claims[-1].status == expected
    reasoning = result.metadata["reasoning_state"]
    assert reasoning["candidate"] == result.answer
    assert reasoning["layers"][-1]["outputs"]["released_content"] == result.answer
    assert not result.metadata["memory_lifecycle"]["applied"]


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [GovernedMode.STANDARD, GovernedMode.ENHANCED])
@pytest.mark.parametrize("labels", ["[S1]", "[S1][S2]"])
async def test_golden_conflict_abstains_even_when_provider_omits_counterevidence(
    monkeypatch, mode, labels
):
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "docs/evaluation/golden_corpus_v1.json"
    fixtures = json.loads(path.read_text(encoding="utf-8"))
    case = next(item for item in fixtures["cases"] if item["id"] == "contradiction-001")
    sources = [
        EvidenceRecord(source_id=row["id"], text=row["text"], citation_label=f"S{i}")
        for i, row in enumerate(case["sources"], 1)
    ]
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (sources, []),
    )

    class ConflictGateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            response = await super()._direct_llm_call(*args, **kwargs)
            response["answer"] = f"The control is enabled {labels}."
            return response

    gateway = ConflictGateway()
    request = _request(mode=mode)
    request.messages[0]["content"] = case["input"]
    result = await _orchestrator(gateway).execute(request)
    assert result.ok and result.status == "abstained"
    assert result.convergence.action == case["expected"]["terminal_action"]
    assert [claim.status for claim in result.claims] == case["expected"][
        "claim_outcomes"
    ]
    assert {link.source_id for link in result.claims[0].evidence_links} == set(
        case["expected"]["required_evidence_ids"]
    )
    assert "conflict" in result.answer.lower()
    assert "is enabled" not in result.answer
    assert gateway.persisted[-1]["answer"] == result.answer
    assert gateway.provider_calls == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tier,axis",
    [
        ("high", "standard"),
        ("autonomous", "standard"),
        ("moderate", "high_stakes"),
        ("moderate", "high_risk"),
    ],
)
async def test_unmeasured_score_cannot_bypass_routing_or_axis_risk(
    monkeypatch, tier, axis
):
    class Routed(_DMRFResult):
        def export_bundle(self):
            bundle = super().export_bundle()
            bundle["axis_vector"]["axes"]["15"] = {"value": axis}
            return bundle

    class Router:
        async def process(self, *args, **kwargs):
            result = Routed()
            result.tier = tier
            return result

    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: ([], []),
    )
    orchestrator = _orchestrator(_PIIGateway())
    orchestrator.dmrf_factory = lambda **kwargs: Router()
    result = await orchestrator.execute(_request(mode=GovernedMode.STANDARD))
    assert result.status == "policy_block"
    assert not result.ok
    assert result.answer == ""
    assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
    assert "governance_score_not_measured" in repr(result.to_dict())


@pytest.mark.asyncio
async def test_standard_answer_cannot_attach_an_uncited_factual_tail(monkeypatch):
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="policy", citation_label="S1", text="Logs are encrypted."
                )
            ],
            [],
        ),
    )

    class ExtraAssertionGateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            response = await super()._direct_llm_call(*args, **kwargs)
            response["answer"] = "Logs are encrypted [S1].\nAccess is unrestricted."
            return response

    result = await _orchestrator(ExtraAssertionGateway()).execute(
        _request(mode=GovernedMode.STANDARD)
    )
    assert result.status == "abstained"
    assert "unrestricted" not in result.answer
    assert result.claims[-1].status == "insufficient"


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_abstention_never_bypasses_screening_or_high_risk_policy(
    monkeypatch, tmp_path
):
    from backend.governed_execution import ten_layers

    with monkeypatch.context() as patch:
        patch.setattr(
            ten_layers,
            "evaluate_model_screening",
            lambda *args, **kwargs: {"allowed": False, "action": "block"},
        )
        result, memory, _, _ = await _run_retention_case(
            tmp_path, patch, "wrong_quantity"
        )
        assert not result.ok
        assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
        assert not result.answer and not memory.graph.vertices

    with monkeypatch.context() as patch:
        patch.setattr(_DMRF, "process", _HighStakesDMRF.process)
        result, memory, _, _ = await _run_retention_case(
            tmp_path, patch, "wrong_quantity"
        )
        assert not result.ok
        assert result.failure.code == "L8_TRUST_POLICY_BLOCK"
        assert not result.answer and not memory.graph.vertices


@pytest.mark.asyncio
async def test_abstention_redacts_rejected_claim_and_saved_trace(monkeypatch):
    import json

    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence",
        lambda *args, **kwargs: (
            [
                EvidenceRecord(
                    source_id="policy",
                    citation_label="S1",
                    text="Logs must be retained for 30 days.",
                )
            ],
            [],
        ),
    )

    class RejectedGateway(_Gateway):
        async def _direct_llm_call(self, *args, **kwargs):
            response = await super()._direct_llm_call(*args, **kwargs)
            response["answer"] = (
                "Logs must be retained for 90 days [S1].\nContact admin@example.com."
            )
            return response

    gateway = RejectedGateway()
    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))
    assert result.ok and result.status == "abstained"
    assert result.claims[0].status == "contradicted"
    assert gateway.persisted[-1]["answer"] == result.answer
    for payload in (result.to_dict(), gateway.persisted[-1]):
        assert "admin@example.com" not in json.dumps(payload, default=str)


@pytest.mark.asyncio
@pytest.mark.parametrize("trace_succeeds", [True, False])
@pytest.mark.usefixtures("app")
async def test_promoted_vertex_waits_for_trace_before_recall_or_strengthening(
    tmp_path, monkeypatch, trace_succeeds
):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    observed = {}
    scope = {"owner_user_id": 1, "principal_id": "desktop-1", "tenant_id": "tenant-1"}

    async def hold_trace(self, payload, *args):
        if not payload["ok"]:
            return True
        other = UnifiedMemoryService(storage_path=tmp_path / "memory.json", strict=True)
        observed["before"] = other.review()
        observed["hits"] = other.recall(payload["answer"], context=scope)
        try:
            other.record_release_commit(
                content=payload["answer"],
                simulation_id="second-attempt",
                metadata=scope,
            )
        except ValueError as exc:
            observed["blocked"] = str(exc)
        other.record_release_commit(
            content="Unrelated release", simulation_id="independent", metadata=scope
        )
        return trace_succeeds

    monkeypatch.setattr(_Gateway, "_create_trace_run", hold_trace)
    result, _, path, answer = await _run_retention_case(
        tmp_path, monkeypatch, "control"
    )
    assert observed["before"] == []
    assert observed["hits"] == []
    assert observed["blocked"] == "unified_memory_awaiting_trace"
    assert result.ok is trace_succeeds
    assert result.answer == (answer if trace_succeeds else "")
    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    expected = {"independent"}
    if trace_succeeds:
        expected.add(result.trace_id)
    assert {item["source_run_id"] for item in reopened.review()} == expected
    hits = reopened.recall(answer, context=scope, layer="L10")
    assert any(hit.content == answer for hit in hits) is trace_succeeds


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_terminal_publication_failure_withdraws_staged_memory(
    tmp_path, monkeypatch
):
    from backend.governed_execution.knowledge_lifecycle import (
        LifecycleTransitionPublisher,
    )
    from backend.memory.unified_memory_service import UnifiedMemoryService

    publish = LifecycleTransitionPublisher.publish_stage

    def interrupt(self, trace_id, stage):
        if stage.name == "persistence" and stage.status.value == "completed":
            raise OSError("synthetic publication failure")
        return publish(self, trace_id, stage)

    monkeypatch.setattr(LifecycleTransitionPublisher, "publish_stage", interrupt)
    result, memory, path, _ = await _run_retention_case(
        tmp_path, monkeypatch, "control"
    )
    assert not result.ok and not result.answer
    assert result.failure.code == "LIFECYCLE_PUBLICATION_FAILURE"
    assert "trace_persistence_failed" not in result.warnings
    assert result.metadata["memory_lifecycle"]["state"] == "rolled_back"
    assert result.metadata["memory_lifecycle"]["content"] == ""
    assert not memory.graph.vertices
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_successfully_logged_failure_cannot_confirm_pending_memory(
    tmp_path, monkeypatch
):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    def interrupt_after_staging(*args, **kwargs):
        raise RuntimeError("release interrupted before trace submission")

    monkeypatch.setattr(
        GovernedExecutionOrchestrator, "_index_web_sources", interrupt_after_staging
    )
    result, memory, path, _ = await _run_retention_case(
        tmp_path, monkeypatch, "control"
    )
    assert not result.ok and not result.answer
    assert result.failure.code == "GOVERNED_INTERNAL_FAILURE"
    assert result.metadata["memory_lifecycle"]["state"] == "rolled_back"
    assert not memory.graph.vertices
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices


@pytest.mark.asyncio
@pytest.mark.usefixtures("app")
async def test_failed_confirmation_cannot_publish_a_pending_vertex_after_reboot(
    tmp_path, monkeypatch
):
    import os

    from backend.memory.unified_memory_service import UnifiedMemoryService

    path = tmp_path / "memory.json"
    replace = os.replace
    faults = []

    def fail_primary(source, destination):
        if destination == path:
            faults.append(destination)
            raise OSError("primary unavailable")
        return replace(source, destination)

    async def acknowledge_then_lose_storage(self, payload, *args):
        if payload["ok"]:
            monkeypatch.setattr(os, "replace", fail_primary)
        return True

    monkeypatch.setattr(_Gateway, "_create_trace_run", acknowledge_then_lose_storage)
    result, _, _, _ = await _run_retention_case(tmp_path, monkeypatch, "control")
    assert faults and not result.ok and not result.answer
    monkeypatch.setattr(os, "replace", replace)
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices
    path.write_text("{corrupt", encoding="utf-8")
    assert not UnifiedMemoryService(storage_path=path, strict=True).graph.vertices
