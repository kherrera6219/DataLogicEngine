"""TruthMemory reasoning-trace chain: verified on read, writes never dropped.

Approved by Kevin on 2026-12-11 as the CR-C3 follow-up. Mirrors the security
audit log contract: a valid chain reads back; an altered or removed event fails
with an error naming the broken link; a persistence failure raises instead of
being logged and dropped; and a database read failure is not replaced by the
in-memory chain.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy.exc import OperationalError

from backend.truth_engine.truth_memory.audit import (
    GENESIS_HASH,
    TruthAuditChainError,
    TruthAuditPersistenceError,
    TruthAuditRecorder,
)

SESSION = "chain-session-1"


@pytest.fixture
def db_session(app):
    from models import TruthAuditEvent, TruthSession, db

    with app.app_context():
        if db.session.query(TruthSession).filter_by(session_id=SESSION).first() is None:
            db.session.add(TruthSession(session_id=SESSION))
            db.session.commit()
        db.session.query(TruthAuditEvent).filter_by(session_id=SESSION).delete()
        db.session.commit()
        yield db.session
        db.session.query(TruthAuditEvent).filter_by(session_id=SESSION).delete()
        db.session.commit()


def _write_three(recorder: TruthAuditRecorder) -> list[dict]:
    return [
        recorder.log_event(
            SESSION, "reasoning_step", {"step": index, "note": f"n{index}"}
        )
        for index in range(3)
    ]


def _rows(db_session):
    from models import TruthAuditEvent

    return (
        db_session.query(TruthAuditEvent)
        .filter_by(session_id=SESSION)
        .order_by(TruthAuditEvent.id)
        .all()
    )


def test_persisted_chain_round_trips_and_verifies(db_session):
    recorder = TruthAuditRecorder(db_session=db_session)
    written = _write_three(recorder)

    trail = recorder.get_trail(SESSION)

    assert [event["event_id"] for event in trail] == [
        event["event_id"] for event in written
    ]
    assert trail[0]["previous_hash"] == GENESIS_HASH
    assert recorder.verify_chain(SESSION)["valid"] is True


def test_altered_event_names_the_broken_link(db_session):
    recorder = TruthAuditRecorder(db_session=db_session)
    written = _write_three(recorder)
    row = _rows(db_session)[1]
    row.event_data = {"step": 1, "note": "rewritten"}
    db_session.commit()

    with pytest.raises(TruthAuditChainError) as excinfo:
        recorder.get_trail(SESSION)
    assert (excinfo.value.index, excinfo.value.event_id, excinfo.value.reason) == (
        1,
        written[1]["event_id"],
        "event_hash_mismatch",
    )
    report = recorder.verify_chain(SESSION)
    assert report["valid"] is False and report["broken_at"] == 1


def test_removed_event_fails_verification(db_session):
    recorder = TruthAuditRecorder(db_session=db_session)
    written = _write_three(recorder)
    db_session.delete(_rows(db_session)[1])
    db_session.commit()

    with pytest.raises(TruthAuditChainError) as excinfo:
        recorder.get_trail(SESSION)
    assert excinfo.value.reason == "previous_hash_mismatch"
    assert excinfo.value.event_id == written[2]["event_id"]


def test_persistence_failure_raises_and_is_not_dropped():
    session = MagicMock()
    session.query.return_value.filter_by.return_value.order_by.return_value.first.return_value = None
    session.commit.side_effect = OperationalError("INSERT", {}, Exception("disk full"))
    recorder = TruthAuditRecorder(db_session=session)

    with pytest.raises(TruthAuditPersistenceError):
        recorder.log_event(SESSION, "reasoning_step", {"step": 0})
    session.rollback.assert_called_once()
    assert recorder.in_memory_chain == {}
    assert recorder.event_count == 0


def test_database_read_failure_is_not_replaced_by_memory():
    session = MagicMock()
    session.query.side_effect = OperationalError("SELECT", {}, Exception("locked"))
    recorder = TruthAuditRecorder(db_session=session)
    recorder.in_memory_chain[SESSION] = [{"hash_chain": "f" * 64}]

    with pytest.raises(OperationalError):
        recorder.get_trail(SESSION)
    with pytest.raises(OperationalError):
        recorder.log_event(SESSION, "reasoning_step", {"step": 0})


def test_in_memory_chain_is_verified_on_read():
    recorder = TruthAuditRecorder()
    _write_three(recorder)
    assert len(recorder.get_trail(SESSION)) == 3
    recorder.in_memory_chain[SESSION][2]["event_data"] = {"step": 9}
    with pytest.raises(TruthAuditChainError, match="event_hash_mismatch"):
        recorder.get_trail(SESSION)


def test_explainability_read_path_verifies_the_chain():
    from backend.truth_engine.truth_memory.manager import TruthMemoryManager

    manager = TruthMemoryManager(db_session=None)
    _write_three(manager.audit_logger)
    manager.audit_logger.in_memory_chain[SESSION].pop(0)
    with pytest.raises(TruthAuditChainError):
        manager.get_explainability_data(SESSION)
