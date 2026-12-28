"""DAT-05 / OPS-05: archive only work the offline restore can accept."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from backend.storage.coordinated_backup import CoordinatedBackupError
from backend.storage.managed_backup import (
    MANAGED_BACKUP_COMPONENTS,
    ManagedBackupResources,
    build_managed_backup_coordinator,
    create_managed_backup,
)
from backend.storage.object_store import LocalFileBackend
from backend.storage.outbox import CrossStoreOutbox
from backend.storage.restore_relationships import verify_restored_relationships
from extensions import db
from models import CrossStoreOutboxEvent
from tests.storage.test_managed_backup_adapters import (
    FakeChroma,
    FakeNeo4j,
    FakePostgresManager,
    FakeRedis,
)


@pytest.fixture
def archive_target():
    # Keep the staging path short enough for content-addressed filenames on Windows.
    with TemporaryDirectory(prefix="b") as root:
        yield Path(root) / "backup"


@pytest.fixture
def managed_runtime(app, tmp_path, monkeypatch):
    manager = Mock(wraps=FakePostgresManager())
    manager.connection_settings = Mock(
        return_value={
            "redis_url": "fixture",
            "neo4j_uri": "fixture",
            "neo4j_user": "fixture",
            "neo4j_password": "fixture",
            "chroma_host": "fixture",
            "chroma_port": 1,
            "object_buckets": ("audit-logs",),
        }
    )
    manager.service_metadata = Mock(
        return_value={name: {"version": "v1"} for name in MANAGED_BACKUP_COMPONENTS}
    )
    versions = {
        name: {"observed_version": "v1"}
        for name in (*MANAGED_BACKUP_COMPONENTS, "retained_configuration")
    }
    monkeypatch.setitem(app.extensions, "dle_data_plane_manager", manager)
    monkeypatch.setitem(
        app.extensions,
        "dle_migration_ledger",
        {
            "status": "ready",
            "stores": versions,
        },
    )
    monkeypatch.setattr("redis.Redis.from_url", Mock(return_value=FakeRedis()))
    monkeypatch.setattr("neo4j.GraphDatabase.driver", Mock(return_value=FakeNeo4j()))
    monkeypatch.setattr(
        "backend.storage.chroma_http.ChromaHttpClient", Mock(return_value=FakeChroma())
    )
    store = LocalFileBackend(str(tmp_path / "objects"))
    store.create_bucket("audit-logs")
    store.put(
        "audit-logs", "_system/data-plane-schema.json", b'{"schema_version":"v1"}'
    )
    monkeypatch.setattr("backend.storage.object_store.get_object_store", lambda: store)
    (tmp_path / "config").mkdir()
    (tmp_path / "config/migration-version.json").write_text('{"schema_version":"v1"}')
    return SimpleNamespace(runtime_root=tmp_path)


def _enqueue(key, status, payload):
    event = CrossStoreOutbox(db.session).enqueue(
        entity_type="ingestion_file_source",
        entity_id=key,
        destination="minio",
        operation="put_object",
        schema_version="v1",
        source_revision="v1",
        payload=payload,
        correlation_id=key,
    )
    event.status = status
    db.session.commit()
    return event


@pytest.mark.parametrize(
    "status,case,reason",
    [
        ("pending", "spool", "outstanding_work_needs_reconciliation"),
        ("processing", "inline", "outstanding_work_needs_reconciliation"),
        ("failed", "inline", "outstanding_work_needs_reconciliation"),
        ("pending", "corrupt", "pending_payload_mismatch"),
    ],
)
def test_backup_refuses_unrestorable_work_without_mutating_it(
    app, tmp_path, managed_runtime, archive_target, status, case, reason
):
    spool = tmp_path / "fixture.bin"
    spool.write_bytes(b"fixture")
    payload = {"body_path": str(spool)} if case == "spool" else {"body_base64": "YQ=="}
    event = _enqueue("file", status, payload)
    if case == "corrupt":
        event.payload_sha256 = "0" * 64
        db.session.commit()
    digest = event.payload_sha256
    with pytest.raises(CoordinatedBackupError, match=f"restore_{reason}"):
        verify_restored_relationships(
            db.session, store=Mock(), chroma=Mock(), graph=Mock(), outstanding=1
        )

    with pytest.raises(CoordinatedBackupError, match=f"backup_{reason}"):
        create_managed_backup(
            app, managed_runtime, archive_target, "disposable-fixture"
        )
    assert not archive_target.exists()
    app.extensions[
        "dle_data_plane_manager"
    ].export_postgresql_logical_backup.assert_not_called()
    db.session.remove()
    saved = CrossStoreOutboxEvent.query.one()
    assert (saved.status, saved.payload, saved.payload_sha256) == (
        status,
        payload,
        digest,
    )
    assert spool.read_bytes() == b"fixture"


def test_portable_pending_work_and_acknowledged_spool_are_allowed(
    app, tmp_path, managed_runtime, archive_target
):
    _enqueue("completed", "succeeded", {"body_path": str(tmp_path / "gone")})
    _enqueue("inline", "pending", {"body_base64": "YQ=="})
    resources = ManagedBackupResources()
    try:
        coordinator = build_managed_backup_coordinator(app, managed_runtime, resources)
        result = coordinator.create_backup(
            archive_target, recovery_secret="disposable-fixture"
        )
        archive = Path(result["artifact_path"])
        manifest = coordinator.inspect_archive(
            archive, recovery_secret="disposable-fixture"
        )
        outstanding = manifest["components"]["postgresql"]["outstanding_work"]
        assert outstanding == 1
        verify_restored_relationships(
            db.session,
            store=Mock(),
            chroma=Mock(),
            graph=Mock(),
            outstanding=outstanding,
        )
    finally:
        resources.close()
