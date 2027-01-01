"""Encrypted coordinated backup, clean-root restore, and rollback tests."""

from __future__ import annotations

import json
from pathlib import Path
import shutil

import pytest

from backend.storage.coordinated_backup import (
    BackupComponent,
    CoordinatedBackupCoordinator,
    CoordinatedBackupError,
)


RECOVERY_SECRET = "owner-controlled-recovery-secret"


class JsonStoreAdapter:
    def __init__(
        self, name: str, records: dict[str, str], *, fail_export: bool = False
    ):
        self.name = name
        self.records = records
        self.fail_export = fail_export

    def export(self, destination: Path) -> BackupComponent:
        if self.fail_export:
            raise RuntimeError("provider detail must be redacted")
        payload = json.dumps(self.records, sort_keys=True)
        (destination / "records.json").write_text(payload, encoding="utf-8")
        return BackupComponent(
            name=self.name,
            schema_version=f"{self.name}.v1",
            service_version="test-1",
            source_revision="source-7",
            item_count=len(self.records),
            logical_size_bytes=len(payload.encode()),
        )

    def restore(self, source: Path, isolated_root: Path) -> None:
        destination = isolated_root / self.name
        destination.mkdir(parents=True, exist_ok=False)
        shutil.copy2(source / "records.json", destination / "records.json")

    def verify_restore(self, isolated_root: Path, component: BackupComponent):
        payload = json.loads(
            (isolated_root / self.name / "records.json").read_text(encoding="utf-8")
        )
        return {
            "status": "pass" if len(payload) == component.item_count else "fail",
            "item_count": len(payload),
        }


def _coordinator(*, fail_component: str | None = None):
    records = {
        "postgresql": {"entity-1": "sensitive postgres value"},
        "neo4j": {"entity-1": "node-1"},
        "chroma": {"entity-1": "vector-source-1"},
        "redis": {"job-1": "pending"},
        "minio": {"object-1": "sensitive object value"},
        "retained": {"memory-1": "structured memory"},
    }
    adapters = {
        name: JsonStoreAdapter(name, payload, fail_export=name == fail_component)
        for name, payload in records.items()
    }

    def cross_store(root: Path, _manifest):
        restored = {
            name: json.loads((root / name / "records.json").read_text(encoding="utf-8"))
            for name in adapters
        }
        shared = {
            restored[name].get("entity-1") is not None
            for name in ("postgresql", "neo4j", "chroma")
        }
        return {"status": "pass" if shared == {True} else "fail"}

    return CoordinatedBackupCoordinator(
        adapters=adapters,
        product_version="0.1.1",
        migration_versions={name: f"{name}.v1" for name in adapters},
        required_components=tuple(adapters),
        compatibility_check=lambda manifest: manifest["product_version"] == "0.1.1",
        cross_store_verifier=cross_store,
    )


def test_backup_is_encrypted_signed_complete_and_restorable(tmp_path):
    coordinator = _coordinator()
    result = coordinator.create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    archive = Path(result["artifact_path"])

    payload = archive.read_bytes()
    assert b"sensitive postgres value" not in payload
    assert b"sensitive object value" not in payload
    assert result["component_count"] == 6
    assert result["integrity_verified"] is True

    manifest = coordinator.inspect_archive(archive, recovery_secret=RECOVERY_SECRET)
    assert set(manifest["components"]) == set(coordinator.required_components)
    assert len(manifest["signature"]) == 64

    target = tmp_path / "restored-data"
    restored = coordinator.restore_to_clean_root(
        archive,
        target,
        recovery_secret=RECOVERY_SECRET,
    )
    assert restored["status"] == "restored"
    assert restored["cross_store"]["status"] == "pass"
    assert (
        json.loads(
            (target / "postgresql" / "records.json").read_text(encoding="utf-8")
        )["entity-1"]
        == "sensitive postgres value"
    )


def test_wrong_recovery_secret_and_corruption_fail_closed(tmp_path):
    coordinator = _coordinator()
    result = coordinator.create_backup(tmp_path, recovery_secret=RECOVERY_SECRET)
    archive = Path(result["artifact_path"])

    with pytest.raises(CoordinatedBackupError, match="authentication_failed"):
        coordinator.inspect_archive(archive, recovery_secret="different-owner-secret")

    corrupted = tmp_path / "corrupted.dlebackup"
    data = bytearray(archive.read_bytes())
    data[len(data) // 2] ^= 0x01
    corrupted.write_bytes(data)
    with pytest.raises(CoordinatedBackupError, match="authentication_failed"):
        coordinator.inspect_archive(corrupted, recovery_secret=RECOVERY_SECRET)


def test_partial_export_leaves_no_claimed_backup(tmp_path):
    coordinator = _coordinator(fail_component="neo4j")

    with pytest.raises(CoordinatedBackupError, match="coordinated_backup_failed"):
        coordinator.create_backup(tmp_path, recovery_secret=RECOVERY_SECRET)

    assert not list(tmp_path.glob("*.dlebackup"))
    assert not list(tmp_path.glob(".dle-backup-*"))


def test_failed_post_swap_validation_rolls_back_prior_root(tmp_path):
    coordinator = _coordinator()
    result = coordinator.create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    target = tmp_path / "active-data"
    target.mkdir()
    (target / "prior.txt").write_text("preserve me", encoding="utf-8")

    with pytest.raises(CoordinatedBackupError, match="post_restore_validation_failed"):
        coordinator.restore_to_clean_root(
            result["artifact_path"],
            target,
            recovery_secret=RECOVERY_SECRET,
            post_swap_validator=lambda _root: False,
        )

    assert (target / "prior.txt").read_text(encoding="utf-8") == "preserve me"
    assert not (target / "postgresql").exists()


def test_short_recovery_secret_is_rejected_before_export(tmp_path):
    with pytest.raises(CoordinatedBackupError, match="recovery_secret_too_short"):
        _coordinator().create_backup(tmp_path, recovery_secret="too-short")


@pytest.mark.parametrize("fault", ["first", "second", "validator", "rollback"])
def test_activation_failure_preserves_prior_and_gates_startup(
    tmp_path, monkeypatch, fault
):
    import os
    import uuid
    from backend.runtime.ownership import RuntimeOwnership, RuntimeOwnershipError
    from backend.storage.coordinated_backup import (
        _activate_restore,
        recover_pending_restore,
        restore_marker,
    )

    target, incoming = tmp_path / "live", tmp_path / "incoming"
    target.mkdir()
    incoming.mkdir()
    (target / "sentinel").write_text("prior")
    (incoming / "sentinel").write_text("rejected")
    replace = os.replace

    def move(source, dest):
        if (
            (fault == "first" and ".previous-" in dest.name)
            or (fault == "second" and source == incoming)
            or (fault == "rollback" and ".failed-" in dest.name)
        ):
            raise PermissionError("simulated denial")
        replace(source, dest)

    def validate(_):
        if fault == "validator":
            raise ValueError("unexpected validator failure")
        return False

    with monkeypatch.context() as ctx:
        ctx.setattr(os, "replace", move)
        expected = {"rollback": CoordinatedBackupError, "validator": ValueError}.get(
            fault, PermissionError
        )
        with pytest.raises(expected):
            _activate_restore(target, incoming, uuid.uuid4().hex, validate)
    if fault == "rollback":
        assert restore_marker(target).exists()
        with pytest.raises(RuntimeOwnershipError, match="restore_recovery_required"):
            RuntimeOwnership(target, version="4.5.0").prepare()
        assert recover_pending_restore(target)
    assert (target / "sentinel").read_text() == "prior"
    assert not recover_pending_restore(target)


def test_managed_restore_replays_pending_retention_tombstones(app, tmp_path):
    import hashlib
    from unittest.mock import Mock
    import uuid

    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.storage.managed_backup import MANAGED_BACKUP_COMPONENTS
    from backend.storage.managed_restore import ManagedRestoreEnvironment
    from extensions import db
    from models import DataDeletionTombstone

    isolated_root = tmp_path / "isolated"
    memory_path = isolated_root / "databases" / "memory" / "memory_graph.json"
    backup_path = memory_path.with_suffix(memory_path.suffix + ".bak")
    trace_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())

    svc = UnifiedMemoryService(storage_path=memory_path, auto_load=False, strict=True)
    svc.record_release_commit(content="deleted trace memory", simulation_id=trace_id)
    svc.consolidate("deleted session memory", metadata={"session_id": session_id})
    keep = svc.record_release_commit(content="live memory", simulation_id="live-run")
    svc.save()

    db_file = tmp_path / "restored.sqlite3"
    with app.app_context():
        for subject_type, key in (
            ("trace_capture", trace_id),
            ("session_memory", session_id),
        ):
            db.session.add(
                DataDeletionTombstone(
                    subject_type=subject_type,
                    subject_digest=hashlib.sha256(key.encode("utf-8")).hexdigest(),
                    policy_version=f"{subject_type}-v1",
                    status="pending",
                    store_status={"pending": [key]},
                )
            )
        db.session.commit()
        import sqlite3
        from contextlib import closing

        with (
            db.engine.connect() as source,
            closing(sqlite3.connect(db_file)) as dest,
        ):
            source.connection.driver_connection.backup(dest)

    env = ManagedRestoreEnvironment(
        product_version="4.6.0",
        lock_path=tmp_path / "restore.lock",
        profile="qualification",
        runtime_binary="unused",
    )
    manager = Mock()
    manager.connection_settings.return_value = {
        "database_url": f"sqlite:///{db_file.as_posix()}"
    }
    env.manager = manager
    env.adapters = {
        name: Mock(_restore_result={"status": "pass"})
        for name in MANAGED_BACKUP_COMPONENTS
    }
    manifest = {
        "components": {
            name: {"outstanding_work": 0} for name in MANAGED_BACKUP_COMPONENTS
        }
    }

    result = env.verify_cross_store(isolated_root, manifest)
    assert result["status"] == "pass"
    assert result["tombstone_replay"]["replayed_count"] == 2
    assert result["tombstone_replay"]["memory_deleted"] == 2

    for copy_path in (memory_path, backup_path):
        payload = json.loads(copy_path.read_text(encoding="utf-8"))
        assert [v["vertex_id"] for v in payload["vertices"]] == [keep.vertex_id]

    # Tampered tombstone digest fails closed with CoordinatedBackupError.
    with app.app_context():
        db.session.add(
            DataDeletionTombstone(
                subject_type="session_memory",
                subject_digest="f" * 64,
                policy_version="session-retention-v1",
                status="pending",
                store_status={"pending": [str(uuid.uuid4())]},
            )
        )
        db.session.commit()
        with (
            db.engine.connect() as source,
            closing(sqlite3.connect(db_file)) as dest,
        ):
            source.connection.driver_connection.backup(dest)

    with pytest.raises(CoordinatedBackupError, match="restore_tombstone_replay_failed"):
        env.verify_cross_store(isolated_root, manifest)
