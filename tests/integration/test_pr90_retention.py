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
        stamp = datetime.now(UTC) - timedelta(days=days)
        db.session.add(
            ChatSession(
                id=uid,
                user_id=owner,
                created_at=stamp,
                updated_at=stamp,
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


def test_session_cleanup_uses_updated_at_and_cascades_memory(app, client):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    login_test_client(client, role="admin", is_admin=True)
    owner = create_test_user(username="ret-active", email="ret-active@example.com")
    stale_id, active_id = uuid4(), uuid4()
    old_stamp = datetime.now(UTC) - timedelta(days=100)
    recent_stamp = datetime.now(UTC) - timedelta(days=1)
    db.session.add_all(
        [
            ChatSession(
                id=stale_id, user_id=owner, created_at=old_stamp, updated_at=old_stamp
            ),
            ChatSession(
                id=active_id,
                user_id=owner,
                created_at=old_stamp,
                updated_at=recent_stamp,
            ),
        ]
    )
    db.session.commit()

    root = app.extensions["dle_runtime"].runtime_root
    memory_path = root / "databases" / "memory" / "memory_graph.json"
    memory = UnifiedMemoryService(storage_path=memory_path, auto_load=False)
    memory.consolidate(
        "stale session note",
        metadata={"session_id": str(stale_id), "owner_user_id": str(owner)},
    )
    memory.consolidate(
        "active session note",
        metadata={"session_id": str(active_id), "owner_user_id": str(owner)},
    )
    memory.save()
    memory.save()

    service = DataRetentionService()
    service.set_policy(CATEGORIES.SESSIONS, 90, archive_before_delete=False)
    with patch("backend.services.rag_service.get_rag_service") as index:
        result = service.cleanup_sessions(dry_run=False)

    assert result["status"] == "success"
    assert result["eligible_count"] == 1
    assert result["deleted_count"] == 1
    index.return_value.delete_chat_session.assert_called_once_with(str(stale_id))
    assert db.session.get(ChatSession, stale_id) is None
    assert db.session.get(ChatSession, active_id) is not None

    reloaded = UnifiedMemoryService(storage_path=memory_path, auto_load=True)
    session_ids = {
        v.metadata.get("session_id") for v in reloaded.graph.vertices.values()
    }
    assert session_ids == {str(active_id)}
    tombstone = DataDeletionTombstone.query.filter_by(
        subject_type="session_memory"
    ).one()
    assert tombstone.status == "completed"
    assert tombstone.store_status == {"purged": 1, "memory_deleted": 1}


def test_trace_cleanup_cascades_memory_graph_deletion(app):
    from backend.memory.unified_memory_service import UnifiedMemoryService

    svc, old, recent = _records()
    root = app.extensions["dle_runtime"].runtime_root
    memory_path = root / "databases" / "memory" / "memory_graph.json"
    memory = UnifiedMemoryService(storage_path=memory_path, auto_load=False)
    memory.record_release_commit(
        content="old trace memory",
        simulation_id=str(old),
        metadata={"owner_user_id": "owner-1"},
    )
    memory.record_release_commit(
        content="recent trace memory",
        simulation_id=str(recent),
        metadata={"owner_user_id": "owner-1"},
    )
    memory.save()

    with patch(PURGE) as purge:
        result = svc.cleanup_trace_runs(dry_run=False)
    assert result["status"] == "success"
    assert result["deleted_count"] == 1
    purge.assert_called_once_with([str(old)])

    reloaded = UnifiedMemoryService(storage_path=memory_path, auto_load=True)
    run_ids = {
        v.metadata.get("source_run_id")
        for v in reloaded.graph.vertices.values()
        if v.metadata.get("owner_user_id") == "owner-1"
    }
    assert run_ids == {str(recent)}
    tombstone = DataDeletionTombstone.query.filter_by(
        subject_type="trace_capture"
    ).one()
    assert tombstone.status == "completed"
    assert tombstone.store_status == {"purged": 1, "memory_deleted": 1}


def test_all_six_retention_categories_sweep_and_honor_archive_defaults(
    app, client, monkeypatch
):
    import os
    from models import AuditLog, LLMProviderUsage

    login_test_client(client, role="admin", is_admin=True)
    root = app.extensions["dle_runtime"].runtime_root
    old_dt = datetime.now(UTC) - timedelta(days=800)
    recent_dt = datetime.now(UTC) - timedelta(days=1)

    # PUT temp_files without archive_before_delete preserves OG-08 default (False).
    resp = client.put(
        "/api/v1/retention/policies/temp_files", json={"retention_days": 7}
    )
    assert resp.status_code == 200
    assert resp.get_json()["data"]["archive_before_delete"] is False

    # Seed AuditLog (old + recent).
    old_audit = AuditLog(action="old_action", timestamp=old_dt)
    recent_audit = AuditLog(action="recent_action", timestamp=recent_dt)
    # Seed LLMProviderUsage (old + recent).
    old_usage = LLMProviderUsage(created_at=old_dt, model="test-m")
    recent_usage = LLMProviderUsage(created_at=recent_dt, model="test-m")
    db.session.add_all([old_audit, recent_audit, old_usage, recent_usage])
    db.session.commit()
    old_audit_id, recent_audit_id = old_audit.id, recent_audit.id
    old_usage_id, recent_usage_id = old_usage.id, recent_usage.id

    # Seed temp, archive, and api log files.
    tmp_dir = root / "tmp"
    arch_dir = root / "archives"
    logs_dir = root / "logs"
    for directory in (tmp_dir, arch_dir, logs_dir):
        directory.mkdir(parents=True, exist_ok=True)
    old_tmp = tmp_dir / "old.tmp"
    new_tmp = tmp_dir / "new.tmp"
    old_arch = arch_dir / "old.tar"
    new_arch = arch_dir / "new.tar"
    old_api_log = logs_dir / "api.log.1"
    old_other_log = logs_dir / "worker.log"
    for path, stamp in (
        (old_tmp, old_dt),
        (new_tmp, recent_dt),
        (old_arch, old_dt),
        (new_arch, recent_dt),
        (old_api_log, old_dt),
        (old_other_log, old_dt),
    ):
        path.write_text("synthetic", encoding="utf-8")
        os.utime(path, (stamp.timestamp(), stamp.timestamp()))

    service = DataRetentionService()
    with patch(PURGE), patch("backend.services.rag_service.get_rag_service"):
        default_run = service.run_cleanup(dry_run=False)

    by_category = {item["category"]: item for item in default_run["cleanups"]}
    assert set(by_category) == {c.value for c in CATEGORIES}
    # Temp files default to archive_before_delete=False and are deleted.
    assert by_category["temp_files"]["status"] == "success"
    assert by_category["temp_files"]["deleted_count"] == 1
    assert not old_tmp.exists() and new_tmp.exists()
    # Durable/regulatory categories default to archive_before_delete=True and refuse delete.
    for cat in ("audit_logs", "archived_data", "api_logs"):
        assert by_category[cat]["status"] == "error"
        assert by_category[cat]["deleted_count"] == 0
    assert old_arch.exists() and old_api_log.exists()

    # Explicitly disabling archive_before_delete enables real deletion + tombstones.
    for cat in (CATEGORIES.AUDIT_LOGS, CATEGORIES.ARCHIVED_DATA, CATEGORIES.API_LOGS):
        service.set_policy(cat, 30, archive_before_delete=False)
    with patch(PURGE), patch("backend.services.rag_service.get_rag_service"):
        delete_run = service.run_cleanup(dry_run=False)

    by_cat_deleted = {item["category"]: item for item in delete_run["cleanups"]}
    assert delete_run["status"] == "success"
    assert by_cat_deleted["audit_logs"]["deleted_count"] == 1
    assert by_cat_deleted["archived_data"]["deleted_count"] == 1
    assert by_cat_deleted["api_logs"]["deleted_count"] == 2
    assert db.session.get(AuditLog, old_audit_id) is None
    assert db.session.get(AuditLog, recent_audit_id) is not None
    assert db.session.get(LLMProviderUsage, old_usage_id) is None
    assert db.session.get(LLMProviderUsage, recent_usage_id) is not None
    assert not old_arch.exists() and new_arch.exists()
    assert not old_api_log.exists() and old_other_log.exists()
    assert (
        DataDeletionTombstone.query.filter_by(
            subject_type="audit_log_retention"
        ).count()
        == 1
    )
    assert (
        DataDeletionTombstone.query.filter_by(subject_type="api_log_retention").count()
        == 1
    )
    assert (
        DataDeletionTombstone.query.filter_by(
            subject_type="archived_data_retention"
        ).count()
        == 1
    )
