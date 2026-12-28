"""Exercise only fixture databases, temporary policies and stubbed capture storage."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from unittest.mock import patch
from uuid import uuid4

import pytest

from backend.retention_service import DataRetentionService, RetentionCategory
from extensions import db
from models import DataDeletionTombstone, TraceRun, TraceStage
from tests.conftest import login_test_client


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
