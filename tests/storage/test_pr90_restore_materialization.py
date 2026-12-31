"""Cross-store authority, bounded work and delivery failure regressions."""

from datetime import UTC, datetime
from hashlib import sha256
import json
from unittest.mock import MagicMock, Mock
import uuid

import pytest
from sqlalchemy import event

from backend import storage
from backend.ingestion.reconciliation import IngestionCorpusReconciler
from backend.storage.artifact_materialization import persist_object_artifact
from backend.storage.chat_index_recovery import (
    enqueue_chat_index,
    complete_immediate_index,
)
from backend.storage.coordinated_backup import CoordinatedBackupError
from backend.storage.managed_backup import (
    Neo4jLogicalBackupAdapter,
    RedisDurableExportAdapter,
)
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationDispatcher,
)
from backend.storage.object_store import LocalFileBackend, ObjectStore
from backend.storage.outbox import CrossStoreOutbox
from backend.storage.restore_relationships import verify_restored_relationships
from extensions import db
from models import (
    ChatMessage,
    ChatSession,
    CrossStoreOutboxEvent,
    GatewayAsyncRun,
    IngestionJob,
    IngestionFile,
    KnowledgeGraphNode,
)
from tests.conftest import create_test_user
from tests.storage.test_managed_backup_adapters import (
    FakeRedis,
    FakeRedisRestore,
    FakeNeo4jSession,
)


def test_restored_references_have_matching_content_and_owner(app):
    owner = create_test_user()
    chat = ChatSession(user_id=owner)
    db.session.add(chat)
    db.session.flush()
    message = ChatMessage(session_id=chat.id, role="assistant", content="fixture")
    db.session.add(message)
    db.session.flush()
    enqueue_chat_index(db.session, message, chat)
    complete_immediate_index(db.session, str(message.id))
    job_id = uuid.uuid4()
    job = GatewayAsyncRun(
        id=job_id,
        user_id=owner,
        request_id="request",
        idempotency_key="key",
        request_sha256="a" * 64,
        request_encryption="fixture",
        request_ciphertext="fixture",
        expires_at=datetime.now(UTC),
        virtual_model="fixture",
        status="completed",
        response_storage="minio_ciphertext",
        response_object_bucket="gateway-results",
        response_object_key=f"jobs/{job_id}/result.enc",
        response_sha256=sha256(b"result").hexdigest(),
    )
    db.session.add(job)
    db.session.commit()
    chroma, store = Mock(), Mock()
    store.get.return_value = b"result"
    store.exists.return_value = True
    page = {
        "ids": [str(message.id)],
        "documents": ["fixture"],
        "metadatas": [
            {"session_id": str(chat.id), "role": "assistant", "user_id": str(owner)}
        ],
    }
    chroma.get_collection.return_value.get.return_value = page

    def verify():
        verify_restored_relationships(
            db.session, store=store, chroma=chroma, graph=Mock(), outstanding=0
        )

    verify()
    page["metadatas"][0]["user_id"] = "other"
    with pytest.raises(CoordinatedBackupError, match="restore_chat_owner_mismatch"):
        verify()
    page["ids"] = [str(uuid.uuid4())]
    with pytest.raises(
        CoordinatedBackupError, match="restore_vector_reference_mismatch"
    ):
        verify()
    store.get.return_value = b"stale"
    with pytest.raises(CoordinatedBackupError, match="restore_object_digest_mismatch"):
        verify()
    job.response_object_key = "jobs/swapped/result.enc"
    with pytest.raises(
        CoordinatedBackupError, match="restore_job_result_reference_mismatch"
    ):
        verify()


@pytest.mark.parametrize(
    "destination,operation",
    [("chroma", "upsert_knowledge_node"), ("neo4j", "merge_knowledge_node")],
)
@pytest.mark.parametrize("encoded", [False, True])
def test_receipt_and_store_cannot_override_sql_knowledge_revision(
    app, destination, operation, encoded
):
    def metadata(revision):
        values = {"user_id": "42"}
        if revision is not None:
            values["source_revision"] = revision
        return json.dumps(values) if encoded else values

    node = KnowledgeGraphNode(
        uid="fixture", content="same text", node_metadata=metadata(None)
    )
    db.session.add(node)
    outbox = CrossStoreOutbox(db.session)
    item = outbox.enqueue(
        entity_type="knowledge_graph_node",
        entity_id=node.uid,
        destination=destination,
        operation=operation,
        schema_version="knowledge-node.v1",
        source_revision="revision-1",
        payload={"node_uid": node.uid},
        correlation_id="fixture",
    )
    outbox.mark_succeeded(item, observed_revision="revision-1")
    db.session.commit()
    chroma, graph = Mock(), MagicMock()
    stored = {"source_revision": "revision-1", "user_id": "42"}
    chroma.get_collection.return_value.get.return_value = {
        "ids": [node.uid],
        "documents": [node.content],
        "metadatas": [stored],
    }
    reader = graph.session.return_value.__enter__.return_value
    reader.run.return_value = [{"props": {**stored, "content": node.content}}]

    def verify():
        verify_restored_relationships(
            db.session, store=Mock(), chroma=chroma, graph=graph, outstanding=0
        )

    verify()  # Historical rows can lack an explicit revision.
    node.node_metadata = metadata("revision-1")
    db.session.commit()
    verify()
    node.node_metadata = metadata("revision-2")
    db.session.commit()
    with pytest.raises(
        CoordinatedBackupError, match="restore_knowledge_revision_mismatch"
    ):
        verify()


@pytest.mark.parametrize("failure", ["none", "digest", "commit"])
def test_spool_survives_until_success_commit(app, tmp_path, monkeypatch, failure):
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "podman")
    monkeypatch.setenv("DATALOGIC_INGESTION_ARTIFACT_SPOOL_ROOT", str(tmp_path))
    store = ObjectStore(LocalFileBackend(str(tmp_path / "store")))
    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    spool = tmp_path / "fixture.bin"
    spool.write_bytes(b"x" * 2_100_000)
    persist_object_artifact(
        entity_type="fixture",
        entity_id="fixture",
        bucket="deliverables",
        key="fixture",
        body_path=spool,
        schema_version="v1",
        content_type="application/octet-stream",
    )
    if failure == "digest":
        monkeypatch.setattr(
            storage.object_store, "object_sha256", lambda *args: "0" * 64
        )
    if failure == "commit":
        commit = db.session.commit
        calls = []

        def interrupt():
            calls.append(True)
            if len(calls) == 2:
                raise RuntimeError("interrupt ack")
            commit()

        monkeypatch.setattr(db.session, "commit", interrupt)
    result = CrossStoreMaterializationDispatcher(db.session).run_once()
    if failure == "none":
        assert result["succeeded"] == 1 and not spool.exists()
        assert len(store.get("deliverables", "fixture")) == 2_100_000
    else:
        assert result["failed"] == 1 and spool.exists()
        assert CrossStoreOutboxEvent.query.one().status == "failed"


def test_reconciliation_touches_only_changed_jobs_and_resumes_sweep(app):
    def add_job():
        job = IngestionJob(
            source_path="fixture",
            source_digest="0" * 64,
            status="completed",
            chunk_size=50,
            max_file_bytes=1000,
            max_total_bytes=1000,
            max_files=1,
        )
        db.session.add(job)
        db.session.flush()
        return job.id

    source = IngestionFile(
        job_id=add_job(),
        source_path="fixture",
        relative_path="fixture",
        status="rejected",
    )
    db.session.add(source)
    db.session.flush()
    file_id = source.id
    reconciler = IngestionCorpusReconciler()

    def measure(extra):
        for _ in range(extra):
            add_job()
        db.session.commit()
        statements = []

        def count(conn, cursor, query, params, context, many):
            if query.startswith("SELECT"):
                statements.append(query)

        engine = db.engine
        event.listen(engine, "before_cursor_execute", count)
        try:
            result = reconciler.scan_changed(node_uids=set(), file_ids={file_id})
            assert result["scanned_jobs"] == 1
        finally:
            event.remove(engine, "before_cursor_execute", count)
        return len(statements)

    assert measure(10) == measure(90)
    cursor = reconciler.sweep_page(after=None, limit=60)
    assert cursor and reconciler.sweep_page(after=cursor, limit=60) is None


def test_streaming_graph_json_round_trip_and_truncation(tmp_path):
    class Session(FakeNeo4jSession):
        def run(self, query):
            if query.startswith("MATCH (n)"):
                return (
                    {"backup_id": str(i), "properties": {"uid": str(i)}}
                    for i in range(1000)
                )
            return super().run(query)

    driver = Mock()
    driver.session.return_value = Session()
    adapter = Neo4jLogicalBackupAdapter(driver, "v", "s")
    component = adapter.export(tmp_path)
    path = tmp_path / "neo4j-logical.json"
    assert len(json.loads(path.read_text())["nodes"]) == component.item_count == 1000
    assert sum(section == "nodes" for section, _ in adapter._records(path)) == 1000
    path.write_text(path.read_text()[:-2])
    with pytest.raises(CoordinatedBackupError, match="invalid"):
        list(adapter._records(path))


def test_redis_scan_duplicate_keys_do_not_duplicate_restore(tmp_path):
    redis = FakeRedis()
    redis.scan_iter = lambda **kwargs: iter(list(redis.values) * 2)
    source = RedisDurableExportAdapter(redis, "v", "dle.redis.v1")
    component = source.export(tmp_path)
    target = RedisDurableExportAdapter(FakeRedisRestore(), "v", "dle.redis.v1")
    target.restore(tmp_path, tmp_path)
    assert target.verify_restore(tmp_path, component)["status"] == "pass"
    assert component.item_count == 2
