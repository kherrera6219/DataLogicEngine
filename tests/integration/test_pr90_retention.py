"""Exercise only fixture databases, temporary policies and stubbed capture storage."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import Column, ForeignKey, MetaData, Table, event
from sqlalchemy.exc import IntegrityError

from backend.retention_service import DataRetentionService, RetentionCategory
from extensions import db
from models import ChatSession, DataDeletionTombstone, TraceRun, TraceStage
from tests._restart import restart_environment
from tests.conftest import create_test_user, login_test_client


CATEGORIES = RetentionCategory
PURGE = "backend.dataset_exporter.runtime_capture.purge_staged_capture_runs"


def test_retention_admin_restart_and_validation(client):
    login_test_client(client, role="admin", is_admin=True)
    path = "/api/v1/retention/policies/sessions"
    settings = {"retention_days": 47, "enabled": False, "archive_before_delete": False}
    assert client.put(path, json=settings).status_code == 200
    saved = client.get(path).get_json()["data"]
    assert settings.items() <= saved.items()
    for bad in (
        {"enabled": "false"},
        {"archive_before_delete": 0},
        {"retention_days": True},
        {"retention_days": 1.5},
        {"retention_days": 0},
        {"retention_days": 10**10},
    ):
        assert client.put(path, json={**settings, **bad}).status_code == 400
    assert settings.items() <= client.get(path).get_json()["data"].items()
    with patch.object(DataRetentionService, "run_cleanup") as cleanup:
        for query in ("dry_run=yes", "dry_run=0", "dry_run=false&dry_run=true"):
            assert client.post("/api/v1/retention/cleanup?" + query).status_code == 400
        cleanup.assert_not_called()


@pytest.mark.parametrize("archive", [True, False])
def test_saved_policy_survives_fresh_process_and_controls_cleanup(
    app, client, archive, tmp_path
):
    login_test_client(client, role="admin", is_admin=True)
    owner = create_test_user(username="retention", email="retention@example.com")
    old, recent = uuid4(), uuid4()
    for uid, days in ((old, 18), (recent, 16)):
        db.session.add(
            ChatSession(
                id=uid,
                user_id=owner,
                created_at=datetime.now(UTC) - timedelta(days=days),
            )
        )
    db.session.commit()
    settings = {"retention_days": 17, "archive_before_delete": archive, "enabled": True}
    assert (
        client.put("/api/v1/retention/policies/sessions", json=settings).status_code
        == 200
    )
    root = app.extensions["dle_runtime"].runtime_root
    # A newly launched reader cannot inherit the writer's in-memory policies.
    reader = """
import json, sys
from backend.retention_service import DataRetentionService, RetentionCategory
policy = DataRetentionService(runtime_root=sys.argv[1]).get_policy(RetentionCategory.SESSIONS)
print(json.dumps([policy.retention_days, policy.archive_before_delete, policy.enabled]))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", reader, str(root)],
        cwd=tmp_path,
        env=restart_environment(tmp_path, root),
        capture_output=True,
        text=True,
        check=True,
        timeout=45,
    )
    assert json.loads(result.stdout) == [17, archive, True]
    with patch("backend.services.rag_service.get_rag_service") as index:
        dry = DataRetentionService().cleanup_sessions(dry_run=True)
        assert dry["status"] == "success" and dry["eligible_count"] == 1
        assert dry["deleted_count"] == 0 and ChatSession.query.count() == 2
        index.assert_not_called()
        actual = DataRetentionService().cleanup_sessions()
        assert actual["eligible_count"] == dry["eligible_count"]
        assert actual["archived_count"] == 0
        db.session.remove()
        assert db.session.get(ChatSession, recent) is not None
        if archive:
            assert actual["status"] == "error" and actual["deleted_count"] == 0
            assert db.session.get(ChatSession, old) is not None
            index.assert_not_called()
        else:
            assert actual["status"] == "success" and actual["deleted_count"] == 1
            assert db.session.get(ChatSession, old) is None
            index.return_value.delete_chat_session.assert_called_once_with(str(old))


def test_policy_read_modify_write_atomic_and_fail_closed(tmp_path):
    first = DataRetentionService(runtime_root=tmp_path)
    second = DataRetentionService(runtime_root=tmp_path)
    first.set_policy(CATEGORIES.SESSIONS, 9, False, False)
    second.set_policy(CATEGORIES.TRACE_RUNS, 37, True, True)
    assert second.get_policy(CATEGORIES.SESSIONS).enabled is False
    assert first.get_policy(CATEGORIES.TRACE_RUNS).retention_days == 37
    with patch("backend.retention_store.os.replace", side_effect=OSError("fixture")):
        with pytest.raises(OSError):
            first.set_policy(CATEGORIES.SESSIONS, 10)
    assert first.get_policy(CATEGORIES.SESSIONS).retention_days == 9
    path = tmp_path / "config/retention-policies.json"
    for content in (
        "garbage",
        '{"version":2,"policies":{}}',
        '{"version":1,"policies":{"sessions":{}}}',
    ):
        path.write_text(content)
        with pytest.raises(RuntimeError, match="unreadable"):
            second.cleanup_sessions()
        with pytest.raises(RuntimeError):
            first.set_policy(CATEGORIES.SESSIONS, 15)
        assert path.read_text() == content


def _records():
    old, recent = uuid4(), uuid4()
    db.session.add_all(
        [
            TraceRun(run_id=old, created_at=datetime.now(UTC) - timedelta(days=20)),
            TraceRun(run_id=recent, created_at=datetime.now(UTC)),
        ]
    )
    db.session.flush()
    db.session.add(TraceStage(run_id=old, name="synthetic"))
    db.session.commit()
    svc = DataRetentionService()
    svc.set_policy(CATEGORIES.TRACE_RUNS, 7, archive_before_delete=False)
    return svc, old, recent


def test_postcommit_purge_restarts_without_losing_survivor(app):
    svc, old, recent = _records()
    with patch(PURGE, side_effect=OSError("fixture")) as purge:
        assert svc.cleanup_trace_runs(dry_run=True)["eligible_count"] == 1
        purge.assert_not_called()
        assert svc.cleanup_trace_runs()["status"] == "error"
        purge.assert_called_once_with([str(old)])
    assert db.session.get(TraceRun, old) is None
    assert db.session.get(TraceRun, recent) is not None
    assert TraceStage.query.filter_by(run_id=old).count() == 0
    assert DataDeletionTombstone.query.filter_by(status="pending").count() == 1
    with patch(PURGE) as retry:
        result = DataRetentionService().cleanup_trace_runs()
        assert result["status"] == "success" and result["deleted_count"] == 0
        retry.assert_called_once_with([str(old)])
    assert DataDeletionTombstone.query.one().store_status == {"purged": 1}


def test_failed_sql_transaction_never_purges_staged_files(app):
    svc, old, _ = _records()
    with (
        patch.object(db.session, "commit", side_effect=RuntimeError("fixture")),
        patch(PURGE) as purge,
    ):
        result = svc.cleanup_trace_runs()
        assert result["status"] == "error" and result["deleted_count"] == 0
        purge.assert_not_called()
    assert db.session.get(TraceRun, old) is not None
    assert TraceStage.query.filter_by(run_id=old).count() == 1
    assert DataDeletionTombstone.query.count() == 0


def test_unowned_foreign_key_blocks_trace_cleanup_until_reference_released(app):
    service, old, recent = _records()
    # Model a relation outside the trace-owned deletion set. Do not register it
    # on the application metadata or let the cleanup service manage its rows.
    reference = Table(
        "fixture_trace_reference",
        MetaData(),
        Column("run_id", ForeignKey(TraceRun.run_id), primary_key=True),
    )
    engine = db.engine
    reference.create(engine)
    errors = []

    def record_failure(context):
        errors.append(context.sqlalchemy_exception)

    event.listen(engine, "handle_error", record_failure)
    try:
        if engine.dialect.name == "sqlite":
            connection = db.session.connection()
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        db.session.execute(reference.insert().values(run_id=old))
        db.session.commit()
        with patch(PURGE) as purge:
            result = service.cleanup_trace_runs()
            assert result["status"] == "error" and result["deleted_count"] == 0
            assert len(errors) == 1 and isinstance(errors[0], IntegrityError)
            purge.assert_not_called()
            db.session.remove()
            assert db.session.execute(reference.select()).scalar_one() == old
            assert db.session.get(TraceRun, old) is not None
            assert TraceStage.query.filter_by(run_id=old).count() == 1
            assert DataDeletionTombstone.query.count() == 0
            db.session.execute(reference.delete().where(reference.c.run_id == old))
            db.session.commit()
            result = DataRetentionService().cleanup_trace_runs()
            assert result["status"] == "success" and result["deleted_count"] == 1
            purge.assert_called_once_with([str(old)])
            assert db.session.get(TraceRun, recent) is not None
            assert db.session.get(TraceRun, old) is None
            assert DataDeletionTombstone.query.one().status == "completed"
    finally:
        event.remove(engine, "handle_error", record_failure)
        db.session.remove()
        reference.drop(engine)


def test_stale_cleanup_cannot_run_after_owner_disables_deletion(app):
    service, old, _ = _records()
    stale = service.get_policy(CATEGORIES.TRACE_RUNS)
    DataRetentionService().set_policy(CATEGORIES.TRACE_RUNS, 365, enabled=False)
    with pytest.raises(RuntimeError, match="policy changed"):
        with service._confirmed_policy(stale):
            pytest.fail("Stale deletion was authorized")
    assert service.cleanup_trace_runs()["status"] == "skipped"
    assert db.session.get(TraceRun, old) is not None


def test_recovery_reports_work_remaining_without_new_traces(app):
    service = DataRetentionService()
    service.set_policy(CATEGORIES.TRACE_RUNS, 30, archive_before_delete=False)
    for _ in range(11):
        key = str(uuid4())
        db.session.add(
            DataDeletionTombstone(
                subject_type="trace_capture",
                subject_digest=sha256(key.encode()).hexdigest(),
                policy_version="trace-retention-v1",
                status="pending",
                store_status={"pending": [key]},
            )
        )
    db.session.commit()
    with patch(PURGE) as purge:
        assert service.cleanup_trace_runs()["status"] == "partial"
        assert purge.call_count == 10
        assert service.cleanup_trace_runs()["status"] == "success"
        assert purge.call_count == 11
    assert DataDeletionTombstone.query.filter_by(status="pending").count() == 0
