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
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationDispatcher,
)
from backend.storage.object_store import LocalFileBackend
from backend.storage.outbox import CrossStoreOutbox
from backend.storage.restore_relationships import verify_restored_relationships
from extensions import db
from models import (
    CrossStoreMaterializationState,
    CrossStoreOutboxEvent,
    KnowledgeGraphNode,
)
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


def _queue_knowledge_deletion(*, surviving_node, batch_size, peer_revision="delete:v1"):
    if surviving_node:
        db.session.add(KnowledgeGraphNode(uid="retired", content="still present"))
    outbox = CrossStoreOutbox(db.session)
    for destination, revision in (("chroma", "delete:v1"), ("neo4j", peer_revision)):
        outbox.enqueue(
            entity_type="knowledge_graph_node",
            entity_id="retired",
            destination=destination,
            operation="delete_knowledge_node",
            schema_version="knowledge-node.v1",
            source_revision=revision,
            payload={"node_uid": "retired"},
            correlation_id="fixture",
        )
    db.session.commit()
    if batch_size:
        handlers = {
            name: lambda event: event.source_revision for name in ("chroma", "neo4j")
        }
        result = CrossStoreMaterializationDispatcher(db.session, handlers).run_once(
            limit=batch_size
        )
        assert result == {"claimed": batch_size, "succeeded": batch_size, "failed": 0}


def _deletion_snapshot():
    db.session.remove()
    return (
        {e.id: (e.status, e.attempts) for e in CrossStoreOutboxEvent.query},
        {
            s.id: (s.state, s.source_revision, s.observed_revision)
            for s in CrossStoreMaterializationState.query
        },
        {n.uid for n in KnowledgeGraphNode.query},
    )


@pytest.mark.parametrize(
    "batch_size,surviving_node,peer_revision",
    [
        (1, True, "delete:v1"),
        (1, False, "delete:v1"),
        (2, True, "delete:v1"),
        (2, False, "delete:v2"),
    ],
)
def test_backup_refuses_unreconciled_knowledge_deletion(
    app, managed_runtime, archive_target, batch_size, surviving_node, peer_revision
):
    _queue_knowledge_deletion(
        surviving_node=surviving_node,
        batch_size=batch_size,
        peer_revision=peer_revision,
    )
    before = _deletion_snapshot()
    with pytest.raises(
        CoordinatedBackupError, match="restore_deleted_knowledge_receipt"
    ):
        verify_restored_relationships(
            db.session,
            store=Mock(),
            chroma=Mock(),
            graph=Mock(),
            outstanding=2 - batch_size,
        )
    with pytest.raises(
        CoordinatedBackupError, match="backup_deleted_knowledge_receipt"
    ):
        create_managed_backup(
            app, managed_runtime, archive_target, "disposable-fixture"
        )
    assert not archive_target.exists()
    app.extensions[
        "dle_data_plane_manager"
    ].export_postgresql_logical_backup.assert_not_called()
    assert _deletion_snapshot() == before


@pytest.mark.parametrize("batch_size,surviving_node", [(0, True), (2, False)])
def test_backup_accepts_pending_or_fully_reconciled_knowledge_deletion(
    app, managed_runtime, archive_target, batch_size, surviving_node
):
    _queue_knowledge_deletion(surviving_node=surviving_node, batch_size=batch_size)
    before = _deletion_snapshot()
    result = create_managed_backup(
        app, managed_runtime, archive_target, "disposable-fixture"
    )
    assert Path(result["artifact_path"]).is_file()
    if not batch_size:
        verify_restored_relationships(
            db.session, store=Mock(), chroma=Mock(), graph=Mock(), outstanding=2
        )
    assert _deletion_snapshot() == before


@pytest.fixture
def pending_result(app, managed_runtime, monkeypatch):
    from unittest.mock import AsyncMock

    from backend.llm_gateway import api, jobs
    from models import GatewayAsyncRun
    from tests.integration.test_pr90_gateway_worker import _queue

    monkeypatch.setitem(app.config, "DLE_GATEWAY_OBJECT_RESULT_THRESHOLD", 65536)
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "podman")
    settings = app.extensions["dle_data_plane_manager"].connection_settings()
    settings["object_buckets"] = ("audit-logs", "gateway-results")
    response = {"response": "synthetic" * 12000}
    provider = AsyncMock(return_value=(response, 200))
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    uid = _queue()
    worker = jobs.GatewayJobRunner(app, max_workers=1)
    try:
        worker._run(str(uid))
    finally:
        worker.stop()
    db.session.remove()
    job = db.session.get(GatewayAsyncRun, uid)
    assert job.status == "completed" and job.response_storage == "minio_ciphertext"
    event = CrossStoreOutboxEvent.query.one()
    assert event.status == "pending" and event.entity_id == str(uid)
    assert (
        event.payload["body_base64"] and event.payload["key"] == job.response_object_key
    )
    db.session.remove()
    yield uid, response
    provider.assert_awaited_once()


def _corrupt_pending_result(case):
    from backend.storage.outbox import canonical_payload_sha256
    from models import GatewayAsyncRun

    event = CrossStoreOutboxEvent.query.one()
    state = CrossStoreMaterializationState.query.one()
    job = GatewayAsyncRun.query.one()
    if case == "state_digest":
        state.payload_sha256 = "0" * 64
    elif case == "operation":
        event.operation = "unsupported"
    elif case == "job_digest":
        job.response_sha256 = "0" * 64
    elif case == "no_descriptor":
        job.response_encryption = None
    elif case == "inline_result":
        job.response_ciphertext = "competing result"
    elif case == "still_running":
        job.status = "running"
    elif case == "wrong_size":
        job.response_size_bytes += 1
    elif case == "missing_job":
        db.session.delete(job)
    else:
        # Use matching envelope digests to isolate reference and byte errors.
        change = {
            "key": {"key": "jobs/unrelated/result.enc"},
            "body": {"body_base64": "ZmFY"},
            "encoding": {"body_base64": "!invalid!"},
            "ambiguous_body": {"body": {"content": "unrelated"}},
            "broken_metadata": {"metadata": 1},
            "other_request": {
                "metadata": {**event.payload["metadata"], "request_id": "other"}
            },
        }[case]
        event.payload = {**event.payload, **change}
        event.payload_sha256 = state.payload_sha256 = canonical_payload_sha256(
            event.payload
        )
    db.session.commit()
    db.session.remove()


def _pending_result_snapshot():
    from models import GatewayAsyncRun

    event = CrossStoreOutboxEvent.query.one()
    state = CrossStoreMaterializationState.query.one()
    return (
        (event.status, event.attempts, event.operation, event.payload_sha256),
        (state.state, state.attempts, state.payload_sha256, state.observed_revision),
        [(job.id, job.status, job.response_sha256) for job in GatewayAsyncRun.query],
    )


@pytest.mark.parametrize(
    "case",
    [
        "key",
        "body",
        "encoding",
        "state_digest",
        "operation",
        "ambiguous_body",
        "job_digest",
        "missing_job",
        "no_descriptor",
        "inline_result",
        "still_running",
        "wrong_size",
        "broken_metadata",
        "other_request",
    ],
)
@pytest.mark.parametrize("phase", ["backup", "restore"])
def test_pending_result_requires_recoverable_delivery(
    app, managed_runtime, pending_result, archive_target, case, phase
):
    _corrupt_pending_result(case)
    before = _pending_result_snapshot()
    if phase == "backup":
        with pytest.raises(
            CoordinatedBackupError, match="^backup_pending_result_mismatch$"
        ):
            create_managed_backup(
                app, managed_runtime, archive_target, "disposable-fixture"
            )
        app.extensions[
            "dle_data_plane_manager"
        ].export_postgresql_logical_backup.assert_not_called()
        assert not archive_target.exists()
    else:
        with pytest.raises(
            CoordinatedBackupError, match="^restore_pending_result_mismatch$"
        ):
            verify_restored_relationships(
                db.session, store=Mock(), chroma=Mock(), graph=Mock(), outstanding=1
            )
    db.session.remove()
    assert _pending_result_snapshot() == before


@pytest.mark.parametrize(
    "case", ["body", "encoding", "ambiguous_body", "operation", "broken_metadata"]
)
def test_corrupt_pending_result_cannot_be_delivered(
    pending_result, tmp_path, monkeypatch, case
):
    from backend import storage
    from models import GatewayAsyncRun

    _corrupt_pending_result(case)
    store = LocalFileBackend(str(tmp_path / "delivery"))
    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    outcome = CrossStoreMaterializationDispatcher(db.session).run_once()
    assert outcome == {"claimed": 1, "succeeded": 0, "failed": 1}
    assert not store.list("gateway-results")
    db.session.remove()
    assert CrossStoreOutboxEvent.query.one().status == "failed"
    assert CrossStoreMaterializationState.query.one().state == "failed"
    assert db.session.get(GatewayAsyncRun, pending_result[0]).status == "completed"


@pytest.fixture
def sqlite_snapshot_source(app, tmp_path):
    """Provide the native SQLite backup API even in a PostgreSQL test selection."""
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{(tmp_path / 'source.sqlite3').as_posix()}")
    db.session.remove()
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(db.engines, None, engine)
        try:
            db.create_all()
            yield
        finally:
            db.session.remove()
            engine.dispose()


@pytest.mark.usefixtures("sqlite_snapshot_source")
def test_pending_result_round_trip_then_exactly_one_delivery(
    app, managed_runtime, pending_result, archive_target, monkeypatch
):
    from contextlib import closing
    import shutil
    import sqlite3

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from backend import storage
    from backend.llm_gateway.payload_cipher import decrypt_payload
    from backend.storage.managed_restore import ManagedRestoreEnvironment
    from models import GatewayAsyncRun
    from tests.storage.test_managed_backup_adapters import (
        FakeChromaRestore,
        FakeNeo4jRestore,
        FakeRedisRestore,
    )

    uid, response = pending_result
    manager = app.extensions["dle_data_plane_manager"]
    settings = manager.connection_settings()
    versions = app.extensions["dle_migration_ledger"]["stores"]
    for name in ("redis", "chroma", "neo4j"):
        versions[name]["observed_version"] = f"dle.{name}.v1"

    # Substitute an actual SQLite snapshot for pg_dump and restore it to a
    # different database. No verifier or dispatcher reads the source session.
    restored = archive_target.parent / "restored.sqlite3"
    settings["database_url"] = f"sqlite:///{restored.as_posix()}"

    def export_sql(destination):
        assert db.engine.dialect.name == "sqlite"
        with (
            db.engine.connect() as source,
            closing(sqlite3.connect(destination)) as dump,
        ):
            source.connection.driver_connection.backup(dump)

    def restore_sql(source):
        shutil.copyfile(source, restored)
        return {"schema_revision": "v1"}

    manager.export_postgresql_logical_backup.side_effect = export_sql
    manager.restore_postgresql_logical_backup.side_effect = restore_sql
    target = archive_target.parent / "new"
    store = LocalFileBackend(str(archive_target.parent / "objects"))
    resources = ManagedBackupResources()
    try:
        coordinator = build_managed_backup_coordinator(app, managed_runtime, resources)
        archive = coordinator.create_backup(
            archive_target, recovery_secret="disposable-fixture"
        )
        environment = ManagedRestoreEnvironment(
            product_version=coordinator.product_version,
            lock_path=target / "lock",
            profile="qualification",
            runtime_binary="unused",
        )
        environment.manager = manager
        environment.adapters = coordinator.adapters
        environment.adapters["redis"].client = FakeRedisRestore()
        environment.adapters["neo4j"].driver = FakeNeo4jRestore()
        environment.adapters["chroma"].client = FakeChromaRestore()
        environment.adapters["minio"].store = store
        coordinator.cross_store_verifier = environment.verify_cross_store
        result = coordinator.restore_to_clean_root(
            archive["artifact_path"], target, recovery_secret="disposable-fixture"
        )
        assert result["status"] == "restored"
        assert result["cross_store"]["outstanding_work"] == 1
    finally:
        resources.close()

    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    engine = create_engine(settings["database_url"])
    try:
        with Session(engine) as authority:
            assert not store.list("gateway-results")
            dispatcher = CrossStoreMaterializationDispatcher(authority)
            assert dispatcher.run_once() == {"claimed": 1, "succeeded": 1, "failed": 0}
            assert dispatcher.run_once()["claimed"] == 0
            verify_restored_relationships(
                authority, store=store, chroma=Mock(), graph=Mock(), outstanding=0
            )
            job = authority.get(GatewayAsyncRun, uid)
            assert job.status == "completed" and job.attempt_count == 1
            ciphertext = store.get("gateway-results", f"jobs/{uid}/result.enc")
            assert (
                decrypt_payload(job.response_encryption, ciphertext.decode())
                == response
            )
    finally:
        engine.dispose()
    assert CrossStoreOutboxEvent.query.one().status == "pending"


@pytest.mark.parametrize("encoded", [False, True])
def test_backup_rejects_stale_live_knowledge_receipt(
    app, managed_runtime, archive_target, encoded
):
    import json

    metadata = {"source_revision": "revision-2"}
    node = KnowledgeGraphNode(
        uid="live",
        content="same text",
        node_metadata=json.dumps(metadata) if encoded else metadata,
    )
    db.session.add(node)
    outbox = CrossStoreOutbox(db.session)
    event = outbox.enqueue(
        entity_type="knowledge_graph_node",
        entity_id=node.uid,
        destination="chroma",
        operation="upsert_knowledge_node",
        schema_version="knowledge-node.v1",
        source_revision="revision-1",
        payload={"node_uid": node.uid},
        correlation_id="fixture",
    )
    outbox.mark_succeeded(event, observed_revision="revision-1")
    db.session.commit()
    before = _deletion_snapshot()
    with pytest.raises(
        CoordinatedBackupError, match="backup_knowledge_revision_mismatch"
    ):
        create_managed_backup(
            app, managed_runtime, archive_target, "disposable-fixture"
        )
    app.extensions[
        "dle_data_plane_manager"
    ].export_postgresql_logical_backup.assert_not_called()
    assert not archive_target.exists()
    assert _deletion_snapshot() == before


def test_backup_cannot_cross_an_inflight_result_write(
    app, pending_result, archive_target, tmp_path, monkeypatch
):
    from threading import Event

    from backend import storage
    from backend.storage.materialization_dispatcher import (
        CrossStoreMaterializationWorker,
        MaterializationDeliveryError,
    )

    entered, release = Event(), Event()
    store = LocalFileBackend(str(tmp_path / "delivery"))
    put = store.put

    def held_write(*args, **kwargs):
        entered.set()
        if not release.wait(10):
            raise TimeoutError("fixture write was not released")
        return put(*args, **kwargs)

    writer = Mock(side_effect=held_write)
    monkeypatch.setattr(store, "put", writer)
    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    runtime = app.extensions["dle_runtime"]
    monkeypatch.setattr(runtime, "drain_timeout_seconds", 0.1)
    worker = CrossStoreMaterializationWorker(app, poll_seconds=0.1)
    monkeypatch.setitem(app.extensions, "dle_materialization_worker", worker)
    worker.start(runtime)
    try:
        assert entered.wait(5)
        with runtime.exclusive_operation("backup"):
            with pytest.raises(
                MaterializationDeliveryError, match="backup_materialization_busy"
            ):
                create_managed_backup(
                    app, runtime, archive_target, "disposable-fixture"
                )
        assert not archive_target.exists()
        app.extensions[
            "dle_data_plane_manager"
        ].export_postgresql_logical_backup.assert_not_called()
        release.set()
        with worker.pause_for_backup(timeout_seconds=5):
            db.session.remove()
            assert CrossStoreOutboxEvent.query.one().status == "succeeded"
            assert CrossStoreMaterializationState.query.one().state == "succeeded"
            assert store.exists(
                "gateway-results", f"jobs/{pending_result[0]}/result.enc"
            )
    finally:
        release.set()
        worker.stop()
    writer.assert_called_once()
