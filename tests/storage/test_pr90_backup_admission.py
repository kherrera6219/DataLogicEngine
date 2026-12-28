"""Backup must wait for materialization and release the same worker afterwards."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

from flask import Flask
import pytest

from backend.storage import managed_backup
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationWorker,
    MaterializationDeliveryError,
)
from extensions import db


def test_delayed_cycle_blocks_snapshot_and_worker_resumes(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    worker = CrossStoreMaterializationWorker(app, poll_seconds=0.1)
    app.extensions["dle_materialization_worker"] = worker
    runtime = SimpleNamespace(track_thread=Mock(), drain_timeout_seconds=0.02)
    entered, release, resumed = Event(), Event(), Event()

    def cycle(_):
        if entered.is_set():
            resumed.set()
        else:
            entered.set()
            release.wait(4)

    monkeypatch.setattr(worker, "_run_cycle", cycle)
    coordinator = Mock()
    coordinator.create_backup.return_value = dict(
        backup_id="unit", component_count=6, encrypted=True, integrity_verified=True
    )
    build = Mock(return_value=coordinator)
    monkeypatch.setattr(managed_backup, "build_managed_backup_coordinator", build)
    worker.start(runtime)
    try:
        assert entered.wait(2)
        with pytest.raises(
            MaterializationDeliveryError, match="backup_materialization_busy"
        ):
            managed_backup.create_managed_backup(app, runtime, tmp_path, "fixture")
        build.assert_not_called()
        release.set()
        assert resumed.wait(2)
        with worker.pause_for_backup():
            resumed.clear()
            assert not resumed.wait(0.2)
        assert resumed.wait(2)
        coordinator.create_backup.side_effect = RuntimeError("test_failure")
        with pytest.raises(RuntimeError, match="test_failure"):
            managed_backup.create_managed_backup(app, runtime, tmp_path, "fixture")
        resumed.clear()
        assert resumed.wait(2)
        coordinator.create_backup.side_effect = None
        result = managed_backup.create_managed_backup(app, runtime, tmp_path, "fixture")
        assert result["manifest"]["backup_id"] == "unit"
        runtime.track_thread.assert_called_once()
    finally:
        release.set()
        worker.stop()
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_retained_policy_survives_restore(tmp_path):
    source = tmp_path / "source"
    (source / "config").mkdir(parents=True)
    (source / "config" / "migration-version.json").write_text('{"schema_version":"v1"}')
    (source / "config" / "retention-policies.json").write_text('{"sessions":17}')
    adapter = managed_backup.RetainedFilesBackupAdapter(source, "v1")
    component = adapter.export(tmp_path / "backup")
    restored = tmp_path / "restored"
    adapter.restore(tmp_path / "backup", restored)
    assert adapter.verify_restore(restored, component)["status"] == "pass"
    assert (
        restored / "config" / "retention-policies.json"
    ).read_text() == '{"sessions":17}'
