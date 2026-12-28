"""QUA-01/02. Check standard-run decisions against real ledger and trace transactions."""

import asyncio
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from backend.dataset_exporter.runtime_capture import (
    build_capture_row,
    capture_payload_from_run,
)
from backend.governed_execution import orchestrator, trace_persistence
from backend.governed_execution.contracts import EvidenceRecord, GovernedMode
from backend.llm_gateway.gateway import LLMGateway
from extensions import db
from models import (
    LLMProviderUsage,
    TraceClaim,
    TracePolicyDecision,
    TraceRun,
    TraceStage,
    UserAIPreferences,
)
from tests.conftest import create_test_user
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator, _request

pytestmark = pytest.mark.asyncio

_BEFORE_PROVIDER = [
    "admission",
    "dmrf_routing",
    "layer_1_normalize_route",
    "layer_2_retrieve_context",
    "layer_3_evidence_plan",
    "layer_4_persona_context",
    "layer_5_candidate_plan",
]
_THROUGH_RELEASE = [
    *_BEFORE_PROVIDER,
    "provider_execution",
    "layer_6_evidence_validation",
    "layer_7_reasoning_boundary",
    "layer_8_trust_policy_gate",
    "layer_9_convergence",
    "layer_10_release_gate",
]


def _completed(names):
    return [(name, "completed") for name in names]


def _check_trace(result, stages):
    expected = [*stages, ("persistence", "completed")]
    assert [(s.name, s.status.value) for s in result.stages] == expected
    # A separate reader must see a terminal row for every stage, in order.
    with Session(db.engine) as reader:
        run_id = UUID(result.trace_id)
        run = reader.get(TraceRun, run_id)
        assert (run.status, run.final_answer) == (result.status, result.answer)
        rows = (
            reader.query(TraceStage)
            .filter_by(run_id=run_id)
            .order_by(TraceStage.step_index)
        )
        assert [(s.name, s.status) for s in rows] == expected


def _spend(row):
    return row.tokens_in, row.tokens_out, row.estimated_cost_usd


class _ObservedGateway(_Gateway, LLMGateway):
    """Record external effects without using a live provider or chat storage."""

    def __init__(self):
        super().__init__()
        self.db = db.session
        self.events = []
        self.hold = None
        self.fault = None
        self._governance.record_audit_event = self._audit

    def _audit(self, **fields):
        self.events.append(
            "audit:" + ("ok" if fields["success"] else fields["error_code"])
        )

    async def _save_chat_message(self, session_id, user_id, role, *args):
        self.events.append("chat:" + role)

    async def _direct_llm_call(self, *args, **kwargs):
        # Capture what a second connection can actually see at dispatch.
        with Session(db.engine) as reader:
            row = reader.query(LLMProviderUsage).one()
            self.events.append("dispatch:" + row.status)
            self.hold = _spend(row)
        if self.fault == "cancel":
            raise asyncio.CancelledError
        if self.fault == "outage":
            raise ConnectionError("network error")
        return await super()._direct_llm_call(*args, **kwargs)

    async def _record_usage(self, *args, **kwargs):
        self.events.append("receipt:" + kwargs["status"])
        if self.fault == "unconfirmed":
            return False
        return await LLMGateway._record_usage(self, *args, **kwargs)

    async def _create_trace_run(self, payload, *args):
        self.events.append("trace:" + payload["status"])
        return await LLMGateway._create_trace_run(self, payload, *args)


@pytest.fixture
def gateway(app, tmp_path, monkeypatch):
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(tmp_path / "memory.json"))
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    evidence = EvidenceRecord(
        source_id="source-alpha", citation_label="S1", text="alpha evidence"
    )
    monkeypatch.setattr(
        orchestrator, "retrieve_evidence", lambda *a, **kw: ([evidence], [])
    )
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", Mock()
    )
    return _ObservedGateway()


def _standard(**metadata):
    return _request(mode=GovernedMode.STANDARD, session_id="fixture", metadata=metadata)


@pytest.mark.parametrize("personas", ["false", "true"])
async def test_unavailable_account_preferences_stop_before_provider_selection(
    gateway, monkeypatch, caplog, personas
):
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", personas)
    request = _standard()
    request.user_id = create_test_user(password=None)
    query = Mock()
    query.filter_by.side_effect = OSError("private preference fixture")
    monkeypatch.setattr(UserAIPreferences, "query", query)
    select = AsyncMock(wraps=gateway._get_eligible_providers)
    monkeypatch.setattr(gateway, "_get_eligible_providers", select)

    result = await _orchestrator(gateway).execute(request)

    query.filter_by.assert_called_once_with(user_id=request.user_id)
    select.assert_not_awaited()
    assert not result.ok and not result.answer
    assert result.failure.code == "GOVERNED_INTERNAL_FAILURE"
    assert (
        result.failure.message
        == "Account AI preferences could not be verified. Try again later."
    )
    assert "private preference fixture" not in caplog.text + str(result.to_dict())
    assert gateway.events == ["trace:internal_failure"]
    assert LLMProviderUsage.query.count() == 0
    assert TraceRun.query.one().status == "internal_failure"


async def test_main_provider_rechecks_preferences_after_personas(gateway, monkeypatch):
    request = _standard()
    request.user_id = create_test_user(password=None)
    db.session.add(
        UserAIPreferences(user_id=request.user_id, ai_processing_enabled=True)
    )
    db.session.commit()
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")

    async def change_preference(*args, **kwargs):
        with Session(db.engine) as writer:
            row = (
                writer.query(UserAIPreferences).filter_by(user_id=request.user_id).one()
            )
            row.ai_processing_enabled = False
            writer.commit()
        return {}, {"status": "disabled"}

    monkeypatch.setattr(orchestrator, "generate_persona_answers", change_preference)
    select = AsyncMock(wraps=gateway._get_eligible_providers)
    monkeypatch.setattr(gateway, "_get_eligible_providers", select)
    result = await _orchestrator(gateway).execute(request)
    assert not result.ok and result.failure.code == "PROVIDER_FAILURE"
    select.assert_not_awaited()
    assert gateway.events == ["trace:provider_failure"]
    assert LLMProviderUsage.query.count() == 0


@pytest.mark.parametrize(
    "processing,history", [(False, True), (True, False), (True, True), (None, None)]
)
async def test_account_decisions_and_absent_preferences(
    gateway, monkeypatch, processing, history
):
    request = _standard()
    request.user_id = create_test_user(password=None)
    if processing is not None:
        db.session.add(
            UserAIPreferences(
                user_id=request.user_id,
                ai_processing_enabled=processing,
                store_chat_history=history,
            )
        )
        db.session.commit()
    if processing is False:
        monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "true")
    select = AsyncMock(wraps=gateway._get_eligible_providers)
    monkeypatch.setattr(gateway, "_get_eligible_providers", select)
    result = await _orchestrator(gateway).execute(request)
    if processing is False:
        assert not result.ok and not result.answer
        select.assert_not_awaited()
        assert gateway.events == ["trace:provider_failure"]
        assert LLMProviderUsage.query.count() == 0
    else:
        assert result.ok and result.answer
        select.assert_awaited_once()
        assert LLMProviderUsage.query.one().status == "completed"
        writes = [event for event in gateway.events if event.startswith("chat:")]
        assert writes == ([] if history is False else ["chat:user", "chat:assistant"])


async def test_policy_refusal_keeps_the_reason_without_spend(gateway):
    prepare = gateway._governance.prepare_request

    def refuse(*args):
        decision = prepare(*args)
        decision.ok = False
        decision.error = "fixture policy denial"
        return decision

    gateway._governance.prepare_request = refuse
    result = await _orchestrator(gateway).execute(_standard())
    assert not result.ok and not result.answer
    assert result.failure.code == "GOVERNANCE_BLOCK"
    assert gateway.events == ["audit:GOVERNANCE_BLOCK", "trace:policy_block"]
    assert LLMProviderUsage.query.count() == 0
    _check_trace(result, [("admission", "blocked")])
    policy = TracePolicyDecision.query.filter_by(run_id=UUID(result.trace_id)).one()
    assert (policy.decision, policy.rationale) == ("block", "fixture policy denial")


@pytest.mark.parametrize(
    "fault,code,stages",
    [
        ("admission", "GOVERNED_INTERNAL_FAILURE", [("admission", "failed")]),
        ("cancel_check", "REQUEST_CANCELLED", [("admission", "completed")]),
        (
            "routing",
            "DMRF_FAILURE",
            [("admission", "completed"), ("dmrf_routing", "failed")],
        ),
    ],
)
async def test_unavailable_policy_inputs_stop_before_spend(
    gateway, fault, code, stages
):
    runner = _orchestrator(gateway)
    unavailable = Mock(side_effect=OSError("synthetic fault"))
    metadata = {}
    if fault == "admission":
        gateway._governance.prepare_request = unavailable
    elif fault == "routing":
        runner.dmrf_factory = unavailable
    else:
        metadata["cancel_requested"] = unavailable
    result = await runner.execute(_standard(**metadata))
    unavailable.assert_called_once()
    assert not result.ok and not result.answer
    assert result.failure.code == code
    assert gateway.events == [
        "trace:cancelled" if fault == "cancel_check" else "trace:internal_failure"
    ]
    assert LLMProviderUsage.query.count() == 0
    _check_trace(result, stages)


async def test_spend_refusal_precedes_dispatch(gateway, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_SPEND_USD_PER_MONTH", "0.0001")
    result = await _orchestrator(gateway).execute(_standard())
    assert not result.ok and not result.answer
    assert result.failure.code == "MONTHLY_SPEND_USD_HARD_LIMIT"
    assert gateway.events == ["chat:user", "trace:provider_failure"]
    assert LLMProviderUsage.query.count() == 0
    _check_trace(
        result, [*_completed(_BEFORE_PROVIDER), ("provider_execution", "failed")]
    )


@pytest.mark.parametrize(
    "fault,code,ledger_status,effects",
    [
        ("cancel", "REQUEST_CANCELLED", "cancelled", ["trace:cancelled"]),
        (
            "outage",
            "PROVIDER_FAILURE",
            "failed",
            ["receipt:failed", "audit:PROVIDER_FAILURE", "trace:provider_failure"],
        ),
        (
            "unconfirmed",
            "PROVIDER_LEDGER_PERSISTENCE_FAILED",
            "reserved",
            ["receipt:completed", "trace:provider_failure"],
        ),
    ],
)
async def test_uncertain_spend_keeps_the_hold_and_withholds_the_answer(
    gateway, fault, code, ledger_status, effects
):
    gateway.fault = fault
    result = await _orchestrator(gateway).execute(_standard())
    assert not result.ok and not result.answer
    assert result.failure.code == code
    assert gateway.events == ["chat:user", "dispatch:reserved", *effects]
    receipt = LLMProviderUsage.query.filter_by(run_id=UUID(result.trace_id)).one()
    assert (receipt.status, receipt.pricing_status) == (ledger_status, "reserved")
    assert _spend(receipt) == gateway.hold
    assert all(value > 0 for value in gateway.hold)
    terminal = "cancelled" if fault == "cancel" else "failed"
    _check_trace(
        result, [*_completed(_BEFORE_PROVIDER), ("provider_execution", terminal)]
    )


_PAID = [
    "chat:user",
    "dispatch:reserved",
    "receipt:completed",
    "audit:ok",
    "trace:completed",
]


def _check_paid_once(result):
    row = LLMProviderUsage.query.filter_by(run_id=UUID(result.trace_id)).one()
    assert (row.status, row.pricing_status) == ("completed", "available")
    assert _spend(row) == (10, 5, 0.001)


@pytest.mark.parametrize(
    "fault",
    [
        ("provider_execution", "completed"),
        ("persistence", "running"),
        ("persistence", "completed"),
        None,
    ],
)
@pytest.mark.parametrize("session_id", ["fixture", None])
async def test_internal_publication_gates_release_before_terminal_notification(
    gateway, monkeypatch, fault, session_id
):
    runner = _orchestrator(gateway)
    publish = runner.transition_publisher.publish_stage
    observations = []

    def record_internal(trace_id, stage):
        pair = (stage.name, stage.status.value)
        if pair == ("persistence", "completed"):
            with Session(db.engine) as reader:
                observations.append(("publish", reader.query(TraceRun).count()))
        if pair == fault:
            raise OSError("private publisher exception")
        return publish(trace_id, stage)

    def record_client(trace_id, event):
        if event["stage_type"] == "persistence" and event["status"] == "completed":
            with Session(db.engine) as reader:
                stored = reader.get(TraceRun, UUID(trace_id))
                observations.append(("notify", stored.status if stored else "missing"))

    monkeypatch.setattr(runner.transition_publisher, "publish_stage", record_internal)
    runner.event_sink = record_client
    request = _standard()
    request.session_id = session_id
    result = await runner.execute(request)
    terminal = "internal_failure" if fault else "completed"
    assert observations == [("publish", 0), ("notify", terminal)]
    if fault != ("persistence", "completed"):
        assert (
            runner.transition_publisher.truth_link.message_queue[-1]["payload"][
                "status"
            ]
            == "prepared"
        )
    _check_paid_once(result)
    _check_trace(result, _completed(_THROUGH_RELEASE))
    run = TraceRun.query.one()
    assert run.status == run.data_snapshot["governed_status"] == terminal
    assert TracePolicyDecision.query.count() == 4
    assert "trace_persistence_failed" not in result.warnings
    if session_id and (fault is None or fault[0] == "persistence"):
        assert run.data_snapshot["quarantine"] is True
        assert run.data_snapshot["containment_class"] == "never_persist"
        assert run.security_pass is False
    if fault is None:
        assert result.ok and run.final_answer == "Answer from alpha evidence [S1]"
        if session_id:
            assert build_capture_row(capture_payload_from_run(run)) is None
            assert gateway.events == [*_PAID, "chat:assistant"]
        else:
            assert build_capture_row(capture_payload_from_run(run)) is not None
            assert gateway.events == _PAID[1:]
        return

    assert not result.ok and not result.answer and not run.final_answer
    assert result.failure.code == "LIFECYCLE_PUBLICATION_FAILURE"
    assert run.data_snapshot["failure"]["code"] == result.failure.code
    assert "lifecycle_transition_publication_failed" in run.data_snapshot["warnings"]
    assert result.warnings.count("lifecycle_transition_publication_failed") == 1
    assert [
        (f["stage_name"], f["status"]) for f in result.metadata["lifecycle_failures"]
    ] == [fault]
    before_trace = _PAID[:-1] if session_id else _PAID[1:-1]
    assert gateway.events == [*before_trace, "trace:internal_failure"]
    assert build_capture_row(capture_payload_from_run(run)) is None
    assert TraceClaim.query.count() == 0
    snapshots = [(s.inputs, s.outputs) for s in TraceStage.query.all()]
    for value in [run.data_snapshot, snapshots, result.to_dict()]:
        assert "Answer from alpha evidence" not in str(value)
        assert "private publisher exception" not in str(value)


async def test_publication_failure_with_policy_block_omits_candidate(
    gateway, monkeypatch
):
    from backend.governed_execution import ten_layers

    monkeypatch.setattr(
        ten_layers,
        "evaluate_model_screening",
        lambda *args, **kwargs: {"allowed": False, "action": "block"},
    )
    runner = _orchestrator(gateway)
    publish = runner.transition_publisher.publish_stage

    def interrupt(trace_id, stage):
        if stage.name == "persistence" and stage.status.value == "completed":
            raise OSError("synthetic publication fault")
        return publish(trace_id, stage)

    monkeypatch.setattr(runner.transition_publisher, "publish_stage", interrupt)
    result = await runner.execute(_standard())
    run = TraceRun.query.one()
    assert not result.ok and not result.answer and not run.final_answer
    assert run.status == result.status == "policy_block"
    assert (
        run.data_snapshot["failure"]["code"]
        == result.failure.code
        == "L8_TRUST_POLICY_BLOCK"
    )
    assert "lifecycle_transition_publication_failed" in result.warnings
    assert "trace_persistence_failed" not in result.warnings
    assert build_capture_row(capture_payload_from_run(run)) is None
    assert TraceClaim.query.count() == 0
    assert "Answer from alpha evidence" not in str(run.data_snapshot)
    assert "Answer from alpha evidence" not in str(result.to_dict())


async def test_trace_rollback_preserves_settled_usage_and_prevents_release(gateway):
    flushed = []

    def fail_commit():
        db.session.flush()
        flushed.append(
            (
                TraceRun.query.count(),
                TraceStage.query.count(),
                TracePolicyDecision.query.count(),
            )
        )
        raise OSError("synthetic commit failure")

    runner = _orchestrator(gateway)
    notifications = []
    runner.event_sink = lambda trace_id, event: notifications.append(event)
    with patch.object(db.session, "commit", fail_commit):
        result = await runner.execute(_standard())
    assert not result.ok and not result.answer
    assert result.failure.code == "TRACE_PERSISTENCE_FAILURE"
    assert "trace_persistence_failed" in result.warnings
    assert gateway.events == _PAID
    expected = [*_completed(_THROUGH_RELEASE), ("persistence", "failed")]
    assert [(s.name, s.status.value) for s in result.stages] == expected
    assert flushed == [(1, len(expected), 4)]
    assert [
        msg["payload"]["status"]
        for msg in runner.transition_publisher.truth_link.message_queue
        if msg["payload"].get("stage_name") == "persistence"
    ] == ["running", "prepared", "failed"]
    assert [
        event["status"]
        for event in notifications
        if event["stage_type"] == "persistence"
    ] == ["running", "failed"]
    for table in (TraceRun, TraceStage, TracePolicyDecision):
        assert table.query.count() == 0
    _check_paid_once(result)


async def test_secondary_trace_failure_keeps_the_provider_error(gateway):
    gateway.fault = "outage"
    with patch.object(db.session, "commit", side_effect=OSError("trace commit")):
        result = await _orchestrator(gateway).execute(_standard())

    assert not result.ok and not result.answer
    assert result.failure.code == "PROVIDER_FAILURE"
    assert "trace_persistence_failed" in result.warnings
    assert [(s.name, s.status.value) for s in result.stages] == [
        *_completed(_BEFORE_PROVIDER),
        ("provider_execution", "failed"),
        ("persistence", "failed"),
    ]
    assert gateway.events == [
        "chat:user",
        "dispatch:reserved",
        "receipt:failed",
        "audit:PROVIDER_FAILURE",
        "trace:provider_failure",
    ]
    assert TraceRun.query.count() == 0
    row = LLMProviderUsage.query.filter_by(run_id=UUID(result.trace_id)).one()
    assert (row.status, row.pricing_status) == ("failed", "reserved")
    assert _spend(row) == gateway.hold


@pytest.mark.parametrize("capture_fails", [False, True])
async def test_capture_is_best_effort_after_the_governed_transaction(
    gateway, monkeypatch, capture_fails
):
    def capture(run_id):
        with Session(db.engine) as reader:
            run = reader.get(TraceRun, UUID(run_id))
            gateway.events.append("capture:" + run.status)
        if capture_fails:
            raise OSError("synthetic post-commit failure")

    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", capture
    )
    with patch.object(trace_persistence.logger, "warning") as warning:
        result = await _orchestrator(gateway).execute(_standard())
    if capture_fails:
        warning.assert_called_once()
        assert str(warning.call_args.args[1]) == result.trace_id
    else:
        warning.assert_not_called()
    assert result.ok and result.answer == "Answer from alpha evidence [S1]"
    assert gateway.events == [*_PAID, "capture:completed", "chat:assistant"]
    _check_trace(result, _completed(_THROUGH_RELEASE))
    _check_paid_once(result)
