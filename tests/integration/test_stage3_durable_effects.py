"""Stage 3.2. Reopen durable records independently of the producer."""

import asyncio
import hashlib
import json
from uuid import uuid4

import pytest

from backend.security.audit_logger import AuditLogger
from backend.simulation.contracts import SimulationDepth, SimulationScenario
from backend.simulation.jobs import SimulationJobRunner
from backend.simulation.providers import FixedSeedSimulationTurnProvider
from backend.storage import get_object_store
from core.mcp.mcp_protocol import MCPMessage
from core.mcp.servers.system import SystemServer
from extensions import db
from models import (
    AuditLog,
    SimulationArtifact,
    SimulationCheckpoint,
    SimulationProviderCall,
    SimulationSession,
    SimulationStep,
    User,
)


def _owner():
    user = User(
        username="receipt-owner", _email="receipts@example.invalid", active=True
    )
    db.session.add(user)
    db.session.flush()
    return user.id


def _durable_snapshot(session_id):
    session = SimulationSession.query.filter_by(session_id=session_id).one()
    result = {"session_id": session_id, "status": session.status}
    for table in (
        SimulationProviderCall,
        SimulationStep,
        SimulationCheckpoint,
        SimulationArtifact,
    ):
        rows = table.query.filter_by(session_id=session_id).all()
        result[table.__tablename__] = sorted(str(row.id) for row in rows)
        if table is SimulationArtifact:
            for row in rows:
                assert row.state == "ready"
                blob = get_object_store().get(
                    row.metadata_json["bucket"], row.object_key
                )
                assert hashlib.sha256(blob).hexdigest() == row.sha256
    return result


@pytest.mark.parametrize("cancel_after", [None, 1], ids=["completed", "cancelled"])
def test_job_restart_and_duplicate_delivery_do_not_repeat_turns(
    app, monkeypatch, record_property, cancel_after
):
    session_id = str(uuid4())
    with app.app_context():
        scenario = SimulationScenario(
            query="Prove durable turn receipts",
            depth=SimulationDepth.QUICK,
            execution_mode="fixed_seed_local",
            seed=42,
        )
        payload = scenario.model_dump(mode="json")
        db.session.add(
            SimulationSession(
                session_id=session_id,
                user_id=_owner(),
                parameters=payload,
                status="queued",
                current_step=0,
                total_steps=scenario.plan.max_provider_calls,
                results={},
                seed=scenario.seed,
                plan=scenario.plan.to_dict(),
                scenario_revision=hashlib.sha256(
                    json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest(),
                budget={"max_provider_calls": scenario.plan.max_provider_calls},
            )
        )
        db.session.commit()

    dispatched = []
    first = SimulationJobRunner(app, max_workers=1)

    class ObservedTurns(FixedSeedSimulationTurnProvider):
        async def generate_turn(self, **kwargs):
            dispatched.append(kwargs["simulation_id"])
            turn = await super().generate_turn(**kwargs)
            if len(dispatched) == cancel_after:
                first.request_cancel(
                    SimulationSession.query.filter_by(session_id=session_id).one()
                )
                db.session.commit()
            return turn

    monkeypatch.setitem(
        app.extensions,
        "dle_simulation_provider_factory",
        lambda scenario: ObservedTurns(seed=scenario.seed),
    )
    try:
        first.run_now(session_id)
    finally:
        first.stop()
    with app.app_context():
        before = _durable_snapshot(session_id)
    expected = cancel_after or scenario.plan.max_provider_calls
    assert before["status"] == ("cancelled" if cancel_after else "completed")
    assert len(before["simulation_provider_calls"]) == expected
    assert dispatched == [session_id] * expected
    if cancel_after is None:
        assert (
            len(before["simulation_steps"])
            == len(before["simulation_checkpoints"])
            == expected
        )
        assert before["simulation_artifacts"]

    reopened = SimulationJobRunner(app, max_workers=1)
    try:
        reopened.start()
        reopened.run_now(session_id)
    finally:
        reopened.stop()
    with app.app_context():
        assert _durable_snapshot(session_id) == before
    assert dispatched == [session_id] * expected
    record_property("simulation_receipts", json.dumps(before))


def test_local_mcp_read_survives_audit_reopen_without_repeat(
    app, tmp_path, monkeypatch, record_property
):
    root = tmp_path / "connector"
    root.mkdir()
    marker = "private-fixture-" + uuid4().hex
    (root / "source.txt").write_text(marker, encoding="utf-8")
    config = {"log_dir": str(tmp_path / "audit"), "immutable_replica_enabled": False}
    writer = AuditLogger(config, auto_start=False)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", writer)
    with app.app_context():
        owner = _owner()
        db.session.commit()
        server = SystemServer(root_dir=str(root))
        request = MCPMessage(
            id=str(uuid4()),
            method="tools/call",
            params={
                "name": "read_file",
                "arguments": {"path": "source.txt"},
            },
        )
        response = asyncio.run(
            server.handle_request(
                request,
                execution_context={
                    "user_id": str(owner),
                    "scopes": ["mcp:execute", "connector:filesystem:read"],
                },
            )
        )
        assert response.error is None, response.error
        assert response.id == request.id
        assert response.result == {"content": [{"type": "text", "text": marker}]}

    # Reconstruct using a new logger and a new SQL session, with the source gone.
    (root / "source.txt").unlink()
    with app.app_context():
        reader = AuditLogger(config, auto_start=False)
        (event,) = reader.get_audit_events(
            event_type="mcp_tool_execution", resource_id="read_file"
        )
        assert event["status"] == "success"
        assert event["user_id"] == str(owner)
        assert marker not in json.dumps(event)
        assert "source.txt" not in json.dumps(event)
        (stored,) = AuditLog.query.filter_by(user_id=owner, action="TOOL_CALL").all()
        assert json.loads(stored.details) == event["details"]
        assert (
            event["details"]["arguments_sha256"]
            == hashlib.sha256(
                json.dumps(request.params["arguments"], sort_keys=True).encode()
            ).hexdigest()
        )
        record_property("connector_audit_id", event["id"])
