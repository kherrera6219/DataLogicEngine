"""Cloud-generated, query-specific DSQP personas on the governed path."""

from __future__ import annotations

import json

import pytest

from backend.governed_execution.contracts import EvidenceRecord, GovernedMode
from backend.governed_execution.dynamic_personas import PrecomputedPersonaClient
from backend.governed_execution.orchestrator import GovernedExecutionOrchestrator

from tests.governed_execution.test_orchestrator import (
    _DMRF,
    _Gateway,
    _request,
    _TruthCore,
)

PERSONA_JSON = {
    "job_role": {
        "title": "Electric Propulsion Engineer",
        "level": "senior",
        "focus_area": "Hall-effect and gridded ion thrusters",
    },
    "education": {"degree": "PhD Aerospace Engineering", "focus": "plasma physics"},
    "certifications": {"list": ["AIAA Electric Propulsion"], "required_for": "flight"},
    "skills": {
        "items": ["xenon feed systems", "thrust measurement"],
        "domain_focus": "EP",
    },
    "training": {"modules": ["vacuum chamber testing"], "risk_domain": "standard"},
    "career_path": {"stages": ["test engineer", "lead"], "years_in_field": 12},
    "related_jobs": {
        "overlapping_roles": ["plasma physicist"],
        "blind_spot_coverage": ["spacecraft power"],
    },
}


class _PersonaGateway(_Gateway):
    def __init__(self, *, persona_ok: bool = True):
        super().__init__()
        self.persona_ok = persona_ok
        self.persona_calls: list[str] = []
        self.usage_rows: list[dict] = []

    async def _direct_llm_call(
        self, provider, model, messages, temperature, max_tokens, web_search=False
    ):
        system = str(messages[0]["content"])
        if system.startswith("You construct an expert persona"):
            axis = json.loads(messages[1]["content"])["persona_axis"]
            self.persona_calls.append(axis)
            if not self.persona_ok:
                return {"ok": False, "error": "unavailable"}
            return {
                "ok": True,
                "answer": json.dumps(PERSONA_JSON),
                "usage": {"prompt_tokens": 50, "completion_tokens": 80},
            }
        return await super()._direct_llm_call(
            provider, model, messages, temperature, max_tokens, web_search
        )

    async def _record_usage(self, *args, **kwargs):
        self.usage_rows.append(kwargs)
        return True


@pytest.fixture(autouse=True)
def _alpha_evidence(monkeypatch):
    import backend.governed_execution.orchestrator as module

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


def _orchestrator(gateway):
    # dsqp_factory=None runs the real DSQP chain fed by the cloud answers.
    return GovernedExecutionOrchestrator(
        gateway,
        dmrf_factory=lambda **kwargs: _DMRF(ok=True),
        dsqp_factory=None,
        truthcore=_TruthCore(),
    )


@pytest.mark.asyncio
async def test_cloud_model_builds_query_specific_personas(monkeypatch):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")
    gateway = _PersonaGateway()

    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))

    assert result.ok, result.to_dict()
    assert sorted(gateway.persona_calls) == [
        "compliance",
        "knowledge",
        "regulatory",
        "sector",
    ]
    # Persona sub-calls do not use the answer-call budget.
    assert gateway.provider_calls == 1
    persona_rows = [
        row for row in gateway.usage_rows if row.get("purpose") == "persona"
    ]
    assert len(persona_rows) == 4
    assert {row["request_stage"] for row in persona_rows} == {"layer_4_persona_context"}
    l4 = next(stage for stage in result.stages if stage.name.startswith("layer_4"))
    generation = l4.outputs["dsqp"]["dynamic_generation"]
    assert generation["status"] == "generated"
    assert generation["mode"] == "dynamic_cloud"
    assert generation["provider_subcall_budget"] == 4
    assert generation["subcall_multiplier"] == 4
    assert generation["generated_axes"] == 4
    assert generation["prompt"]["prompt_id"] == "dsqp_persona_construction"
    assert len(generation["prompt"]["sha256"]) == 64
    assert l4.outputs["persona_generation_mode"] == "dynamic_cloud"
    assert l4.outputs["provider_subcall_budget"] == 4
    assert l4.outputs["subcall_multiplier"] == 4
    assert (
        l4.outputs["prompt_metadata"]["dsqp_persona_construction"]["prompt_id"]
        == "dsqp_persona_construction"
    )
    profile = l4.outputs["dsqp"]["profiles"]["8"]
    assert profile["components"]["job_role"]["title"] == "Electric Propulsion Engineer"
    assert profile["metadata"]["construction_mode"] == "llm_assisted"
    assert "Electric Propulsion Engineer" in gateway.provider_messages[-1][0]["content"]


@pytest.mark.asyncio
async def test_failed_persona_calls_fall_back_visibly(monkeypatch):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")
    gateway = _PersonaGateway(persona_ok=False)

    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))

    assert result.ok, result.to_dict()
    assert "dynamic_persona_generation_failed" in result.warnings
    l4 = next(stage for stage in result.stages if stage.name.startswith("layer_4"))
    generation = l4.outputs["dsqp"]["dynamic_generation"]
    assert generation["status"] == "failed"
    assert all(not axis["ok"] for axis in generation["axes"].values())
    profile = l4.outputs["dsqp"]["profiles"]["8"]
    assert profile["metadata"]["construction_mode"] == "deterministic_offline"


def test_operator_can_turn_dynamic_personas_off(monkeypatch):
    from backend.governed_execution.dynamic_personas import dynamic_personas_enabled

    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    assert dynamic_personas_enabled() is False
    monkeypatch.delenv("DSQP_DYNAMIC_PERSONAS")
    assert dynamic_personas_enabled() is True


def test_precomputed_client_serves_by_persona_axis():
    client = PrecomputedPersonaClient({"sector": "{}"})
    assert client.generate(prompt=json.dumps({"persona_axis": "sector"})) == {
        "ok": True,
        "response": "{}",
    }
    assert (
        client.generate(prompt=json.dumps({"persona_axis": "knowledge"}))["ok"] is False
    )


@pytest.mark.asyncio
async def test_disabled_dynamic_personas_report_static_template_mode(monkeypatch):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    gateway = _PersonaGateway()

    result = await _orchestrator(gateway).execute(_request(mode=GovernedMode.STANDARD))

    assert result.ok, result.to_dict()
    assert gateway.persona_calls == []
    l4 = next(stage for stage in result.stages if stage.name.startswith("layer_4"))
    generation = l4.outputs["dsqp"]["dynamic_generation"]
    assert generation["status"] == "not_run"
    assert generation["mode"] == "static_template"
    assert generation["provider_subcall_budget"] == 0
    assert generation["subcall_multiplier"] == 0
    assert generation["prompt"]["prompt_id"] == "dsqp_persona_construction"
    assert l4.outputs["persona_generation_mode"] == "static_template"
    assert l4.outputs["provider_subcall_budget"] == 0
    assert l4.outputs["subcall_multiplier"] == 0


@pytest.mark.asyncio
async def test_nn_r2_30_polling_does_not_retry_or_burn_quota(monkeypatch):
    from flask import Flask

    from backend.llm_gateway.gateway import LLMGateway
    from extensions import db
    from models import LLMProviderUsage

    class _MeteredPersonaGateway(_PersonaGateway):
        _record_usage = LLMGateway._record_usage

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "5")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_DAY", "100")
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_MONTH", "100")

    with app.app_context():
        db.create_all()
        try:
            gateway = _MeteredPersonaGateway(persona_ok=False)
            gateway.db = db.session
            # First run fails all 4 persona calls: must issue exactly 4 calls (no retry loop).
            first = await _orchestrator(gateway).execute(
                _request(
                    mode=GovernedMode.STANDARD,
                    session_id="poll-quota-session",
                    metadata={"budget_warning_confirmed": True},
                )
            )
            assert first.ok, first.to_dict()
            assert len(gateway.persona_calls) == 4
            assert gateway.provider_calls == 1

            # Subsequent poll hits the exhausted session ceiling: 0 extra persona calls.
            monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "8")
            polled = _MeteredPersonaGateway(persona_ok=True)
            polled.db = db.session
            second = await _orchestrator(polled).execute(
                _request(
                    mode=GovernedMode.STANDARD,
                    session_id="poll-quota-session",
                    metadata={"budget_warning_confirmed": True},
                )
            )
            assert second.ok, second.to_dict()
            assert polled.persona_calls == []
            assert polled.provider_calls == 1
            l4 = next(
                stage for stage in second.stages if stage.name.startswith("layer_4")
            )
            generation = l4.outputs["dsqp"]["dynamic_generation"]
            assert generation["status"] == "not_run"
            assert generation["reason"] == "provider_budget:SESSION_CALLS_HARD_LIMIT"
            total_persona_rows = (
                db.session.query(LLMProviderUsage)
                .filter_by(session_id="poll-quota-session", purpose="persona")
                .count()
            )
            assert total_persona_rows == 4
        finally:
            db.session.remove()
            db.engine.dispose()
