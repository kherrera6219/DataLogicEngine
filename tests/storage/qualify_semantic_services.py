"""Explicit R-3 service drill. Run this file by path with pytest on Docker Desktop.

No endpoints are accepted. Each invocation owns a disposable PostgreSQL and
Chroma pair. There is no installation, live routing or retained record access.
"""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from threading import Event
from types import SimpleNamespace
from uuid import UUID, uuid4

from flask import Flask
import pytest
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

import models
from backend.services.rag_service import RAGService
from backend.storage import semantic_sql_migration as migration
from backend.storage.chat_index_coordination import chat_index_guard
from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.semantic_family_verification import (
    SemanticFamilyVerificationError,
    _verify_family,
    verify_semantic_inventory,
)
from backend.storage.semantic_index_profile import (
    ProfiledChromaBackend,
    SemanticIndexProfile,
)
from backend.storage.semantic_sql_reconciliation import _metadata, _source_spans
from extensions import db
from tests.storage.semantic_disposable_services import disposable_services
from tests.storage import test_semantic_index_profile as synthetic


local_model = synthetic.local_model
KINDS = {
    "chat": (models.ChatMessage, "chat_history"),
    "knowledge": (models.IngestionChunk, "knowledge_nodes"),
}


def _seed(engine):
    """Use real mapped tables and foreign keys. Start from an empty database."""
    required = {
        model.__table__
        for model in (
            models.ChatMessage,
            models.DataDeletionTombstone,
            models.IngestionChunk,
            models.KnowledgeGraphNode,
        )
    }
    while True:
        parents = {fk.column.table for table in required for fk in table.foreign_keys}
        if parents <= required:
            break
        required.update(parents)
    db.metadata.create_all(engine, tables=list(required), checkfirst=False)
    digest = sha256(b"synthetic evidence").hexdigest()
    job, file, chat = uuid4(), uuid4(), uuid4()
    with engine.begin() as conn:
        conn.execute(
            insert(models.User),
            dict(id=7, username="fixture", email="synthetic@example.invalid"),
        )
        conn.execute(insert(models.ChatSession), dict(id=chat, user_id=7))
        conn.execute(
            insert(models.ChatMessage),
            [
                dict(
                    id=UUID(int=i),
                    session_id=chat,
                    role="user",
                    content=f"Message {i} with evidence spanning more than a single chunk.",
                )
                for i in (1, 2, 3)
            ],
        )
        conn.execute(
            insert(models.IngestionJob),
            dict(
                id=job,
                user_id=7,
                tenant_id="tenant",
                status="completed",
                source_path="fixture",
                source_digest=digest,
                chunk_size=512,
                max_file_bytes=1024,
                max_total_bytes=1024,
                max_files=1,
            ),
        )
        conn.execute(
            insert(models.IngestionFile),
            dict(
                id=file,
                job_id=job,
                relative_path="fixture",
                source_path="fixture",
                status="ready",
                object_status="ready",
                normalized_object_status="ready",
                defense_result={
                    "policy_version": "content-defense.v1",
                    "safe_for_retrieval": True,
                },
            ),
        )
        conn.execute(
            insert(models.KnowledgeGraphNode),
            dict(
                id=1,
                node_id="fixture",
                uid="ki_fixture",
                node_type="document",
                title="fixture",
                content="synthetic evidence",
                tenant_id="tenant",
                node_metadata={"user_id": 7, "source_revision": "rev"},
            ),
        )
        conn.execute(
            insert(models.IngestionChunk),
            dict(
                id=uuid4(),
                job_id=job,
                file_id=file,
                node_uid="ki_fixture",
                chunk_index=0,
                chunk_count=1,
                content_sha256=digest,
                chunk_sha256=digest,
                materialization_state="ready",
                source_revision="rev",
            ),
        )


def _parity(engine, runtime, rag, kind):
    """Rebuild expectations from *all* SQL IDs, independent of the resume UUID."""
    entity, logical = KINDS[kind]
    store = rag._get_vector_store()
    collection = store._get_collection(logical)
    assert collection.metadata["dle_disposable_test_data"] is True
    provider = rag._embedding_provider
    with Session(engine) as session:
        ids = list(session.scalars(select(entity.id).order_by(entity.id)))
        assert len(ids) == (3 if kind == "chat" else 1)
        sources = [
            migration._source(session, kind, uid, runtime.instance_id) for uid in ids
        ]
    items = [(source, _source_spans(provider, source["text"])) for source in sources]
    families = [(source["id"], len(spans)) for source, spans in items]
    count = verify_semantic_inventory(collection, families=families)
    for source, spans in items:
        _verify_family(
            collection,
            parent_id=source["id"],
            source_text=source["text"],
            spans=spans,
            expected_metadata={
                **_metadata(source),
                **store.profile.record_metadata,
                "embedding_revision": rag.embedding_revision,
            },
            dimensions=store.profile.dimensions,
            expected_vectors=[provider(part) for part, _, _ in spans],
            verified_inventory_size=count,
        )
    assert verify_semantic_inventory(collection, families=families) == count
    return count


def _rehearse_switch(engine, runtime, rag, client, old):
    """Use a test-only SQL pointer. No application or runtime route reads it."""
    store = rag._get_vector_store()
    candidate = store._get_collection("chat_history")
    knowledge = store._get_collection("knowledge_nodes")
    expected = {c.name: c.id for c in (old, candidate, knowledge)}

    def catalog():
        rows = client.list_collections()
        assert len(rows) == 3 and {c.name: c.id for c in rows} == expected

    def read_route():
        with engine.connect() as conn:
            uid = conn.exec_driver_sql("SELECT uid FROM fixture_route").scalar_one()
        (name,) = (name for name, key in expected.items() if key == uid)
        target = client.get_collection(name)
        assert target.id == uid
        return target

    def switch(source, target, *, interrupt=None):
        cancelled = Event()
        budget = migration._Budget(cancelled)
        with chat_index_guard(runtime.runtime_root), engine.begin() as conn:
            conn.exec_driver_sql(
                "LOCK TABLE chat_messages, chat_sessions, data_deletion_tombstones, "
                "ingestion_chunks, ingestion_files, ingestion_jobs, ukg_knowledge_nodes "
                "IN SHARE MODE NOWAIT"
            )
            catalog()
            if target is candidate:
                # A second PostgreSQL session cannot update the snapshot while
                # index membership and source authority are being compared.
                with pytest.raises(OperationalError) as exc, engine.begin() as other:
                    other.exec_driver_sql("SET LOCAL lock_timeout = '150ms'")
                    other.exec_driver_sql(
                        "UPDATE chat_messages SET content = 'blocked'"
                    )
                assert exc.value.orig.pgcode == "55P03"
                assert _parity(engine, runtime, rag, "knowledge") == 1
                assert _parity(engine, runtime, rag, "chat") >= 3
            else:
                assert target.get(include=[])["ids"] == ["sentinel"]
            catalog()
            changed = conn.execute(
                text("UPDATE fixture_route SET uid = :new WHERE uid = :old"),
                {"new": target.id, "old": source.id},
            )
            assert changed.rowcount == 1
            assert read_route().id == source.id
            # A second writer must not replace an uncommitted route, even
            # during rollback. Ordinary readers still see the previous route.
            with pytest.raises(OperationalError) as exc, engine.begin() as other:
                other.exec_driver_sql("SELECT uid FROM fixture_route FOR UPDATE NOWAIT")
            assert exc.value.orig.pgcode == "55P03"
            if interrupt == "disconnect":
                # Discard the physical connection with the UPDATE in flight.
                # PostgreSQL, not a compensating UPDATE, rolls the change back.
                conn.invalidate()
                raise ConnectionAbortedError("fixture connection lost")
            if interrupt == "cancel":
                cancelled.set()
            budget.check()
        engine.dispose()
        assert read_route().id == target.id

    def rehearse_interruptions(source, target):
        with pytest.raises(
            migration.SemanticMigrationError, match="migration_cancelled"
        ):
            switch(source, target, interrupt="cancel")
        engine.dispose()
        assert read_route().id == source.id
        with pytest.raises(ConnectionAbortedError, match="fixture connection lost"):
            switch(source, target, interrupt="disconnect")
        engine.dispose()
        assert read_route().id == source.id
        catalog()

    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE fixture_route (uid text PRIMARY KEY)")
        conn.execute(text("INSERT INTO fixture_route VALUES (:uid)"), {"uid": old.id})
    rehearse_interruptions(old, candidate)
    switch(old, candidate)
    assert read_route().count() >= 3
    rehearse_interruptions(candidate, old)
    switch(candidate, old)
    assert read_route().get(include=[])["ids"] == ["sentinel"]


def test_disposable_service_restart_and_concurrent_sql_change(
    tmp_path, local_model, monkeypatch
):
    with disposable_services() as (url, port):
        app = Flask(__name__)
        app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=url)
        db.init_app(app)
        root = tmp_path / "isolated"
        (root / "migrations").mkdir(parents=True)
        runtime = SimpleNamespace(
            runtime_root=root,
            instance_id=uuid4().hex,
            ownership=SimpleNamespace(identity=None),
        )
        app.extensions.update(
            dle_runtime=runtime,
            dle_migration_ledger={"status": "ready"},
            dle_data_plane_manager=SimpleNamespace(
                connection_settings=lambda: {
                    "chroma_host": "127.0.0.1",
                    "chroma_port": port,
                }
            ),
        )
        with app.app_context():
            engine = db.engine
            try:
                _seed(engine)
                _exercise(engine, runtime, local_model, port, monkeypatch)
            finally:
                db.session.remove()
                engine.dispose()


def _exercise(engine, runtime, provider, port, monkeypatch):
    profile = SemanticIndexProfile(
        provider.expected_weights_sha256, provider.expected_manifest_sha256
    )

    def connect():
        return ChromaHttpClient(host="127.0.0.1", port=port, timeout_seconds=1.0)

    def service(client):
        return RAGService(
            vector_store=ProfiledChromaBackend(client, profile),
            embedding_provider=provider,
        )

    def stage(rag, kind="chat", **options):
        return migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind=kind, resume=True, **options
        )

    with connect() as client:
        assert client.list_collections() == []
        for _, logical in KINDS.values():
            client.create_collection(
                profile.collection_name(logical),
                metadata={
                    **profile.collection_metadata,
                    "dle_disposable_test_data": True,
                },
                configuration={"hnsw": {"space": "cosine"}},
            )
        old = client.create_collection(
            "chat_history", metadata={"dle_disposable_test_data": True}
        )
        old.add(ids=["sentinel"], embeddings=[[1.0] + [0.0] * 383])
        rag = service(client)
        with pytest.raises(migration.SemanticMigrationError, match="staging_disabled"):
            stage(rag)
        # The same test-only entry guard substitution as the coordinator unit
        # tests. Keep the real SQL, HTTP, destination and deletion checks intact.
        with monkeypatch.context() as patch:
            patch.setattr(migration, "_require_staging_prerequisites", lambda: None)
            assert stage(rag, limit=1)["cursor"] == str(UUID(int=1))
        checkpoint = runtime.runtime_root / "migrations" / "semantic-chat.checkpoint"
        previous = checkpoint.read_bytes()
    engine.dispose()

    def edit(message, text):
        with engine.begin() as conn:
            result = conn.execute(
                update(models.ChatMessage)
                .where(models.ChatMessage.id == UUID(int=message))
                .values(content=text)
            )
            assert result.rowcount == 1

    with connect() as client, monkeypatch.context() as patch:
        rag = service(client)
        patch.setattr(migration, "_require_staging_prerequisites", lambda: None)
        original = provider.chunk_spans

        # Prove the server cancels a blocked source read, and the transaction
        # cannot leak a less restrictive timeout back into the connection pool.
        with Session(engine) as session:
            session.execute(text("SET LOCAL statement_timeout = '100ms'"))
            migration._Budget(None).bound_sql(session)
            assert session.scalar(text("SHOW statement_timeout")) == "100ms"
        with engine.begin() as blocker, monkeypatch.context() as limits:
            blocker.exec_driver_sql(
                "SET LOCAL idle_in_transaction_session_timeout = '10s'"
            )
            blocker.exec_driver_sql(
                "LOCK TABLE chat_messages IN ACCESS EXCLUSIVE MODE NOWAIT"
            )
            limits.setattr(migration, "_GUARD_SECONDS", 0.4)
            with pytest.raises(OperationalError) as interrupted:
                stage(rag)
            assert interrupted.value.orig.pgcode == "57014"
        assert checkpoint.read_bytes() == previous

        def change_during_planning(text, **kwargs):
            if text.startswith("Message 2"):
                with ThreadPoolExecutor(max_workers=1) as worker:
                    worker.submit(
                        edit, 2, "new version committed by another writer"
                    ).result(timeout=10)
            return original(text, **kwargs)

        with monkeypatch.context() as concurrent:
            concurrent.setattr(provider, "chunk_spans", change_during_planning)
            with pytest.raises(
                migration.SemanticMigrationError, match="source_changed"
            ):
                stage(rag)
        assert checkpoint.read_bytes() == previous
        cancelled = Event()
        cancelled.set()
        with pytest.raises(
            migration.SemanticMigrationError, match="migration_cancelled"
        ):
            stage(rag, cancel_event=cancelled)
        assert checkpoint.read_bytes() == previous
        assert stage(rag)["processed"] == 2
        assert stage(rag)["processed"] == 0
        assert stage(rag, "knowledge")["processed"] == 1
        assert stage(rag, "knowledge")["processed"] == 0
        assert _parity(engine, runtime, rag, "knowledge") == 1
        assert _parity(engine, runtime, rag, "chat") >= 3
        _rehearse_switch(
            engine, runtime, rag, client, client.get_collection("chat_history")
        )
        # The cursor cannot certify unchanged rows behind it.
        edit(1, "a stale source behind the checkpoint")
        assert stage(rag)["processed"] == 0
        with pytest.raises(SemanticFamilyVerificationError):
            _parity(engine, runtime, rag, "chat")
        _verify_deleted_owner(engine, runtime, rag, stage)
        protected = client.get_collection("chat_history")
        assert protected.id == old.id and protected.get(include=[])["ids"] == [
            "sentinel"
        ]
    with pytest.raises(migration.SemanticMigrationError, match="staging_disabled"):
        stage(rag)


def _verify_deleted_owner(engine, runtime, rag, stage):
    """A failed deletion leaves real SQL authority and stale vectors for retry."""
    from unittest.mock import Mock

    from backend.storage.retention import (
        DeletionSubject,
        RetentionDeleteCoordinator,
        RetentionDeleteError,
    )
    from backend.storage.user_deletion import ChromaUserDeletionAdapter

    root = runtime.runtime_root / "migrations"
    checkpoints = [root / f"semantic-{kind}.checkpoint" for kind in KINDS]
    previous = [path.read_bytes() for path in checkpoints]
    store = rag._get_vector_store()
    for _, logical in KINDS.values():
        collection = store._get_collection(logical)
        assert collection.metadata["dle_disposable_test_data"] is True
        assert collection.count() > 0

    # Exercise the public coordinator's identity normalization and keyed digest
    # without actually erasing the evidence that must now be ineligible.
    unavailable, authority = Mock(), Mock()
    unavailable.delete.side_effect = RetentionDeleteError("fixture_unavailable")
    with migration.chat_index_guard(runtime.runtime_root), Session(engine) as session:
        coordinator = RetentionDeleteCoordinator(
            session=session,
            adapters={"chroma": unavailable, "postgresql": authority},
            required_stores=("chroma", "postgresql"),
            digest_key=migration._installation_key(runtime),
            knowledge_lifecycle=Mock(),
        )
        with pytest.raises(
            RetentionDeleteError, match="cross_store_deletion_incomplete"
        ):
            coordinator.run(DeletionSubject("user", "7"))
        authority.delete.assert_not_called()
        proof = session.scalars(select(models.DataDeletionTombstone)).one()
        assert proof.subject_type == "user" and proof.status == "partial_failure"
        deletion_id = proof.deletion_id

    reason = "^semantic_source_owner_deleted$"
    for kind in KINDS:
        with pytest.raises(migration.SemanticMigrationError, match=reason):
            stage(rag, kind)
        with pytest.raises(migration.SemanticMigrationError, match=reason):
            _parity(engine, runtime, rag, kind)
        assert [path.read_bytes() for path in checkpoints] == previous

    # Retry with the real catalog-wide adapter. Hold SQL deletion unavailable
    # to keep the source rows for inspection. Verify both collections directly,
    # independently of the adapter's own remnant count.
    subject = DeletionSubject("user", "7")
    with chat_index_guard(runtime.runtime_root), Session(engine) as session:
        collections = [store._get_collection(name) for _, name in KINDS.values()]
        expected = sum(c.count() for c in collections)
        for collection in collections:
            assert collection.metadata["dle_disposable_test_data"] is True
            collection.add(
                ids=["other-owner"],
                metadatas=[{"user_id": "8"}],
                embeddings=[[0.0, 1.0] + [0.0] * 382],
            )
        vectors = ChromaUserDeletionAdapter(
            store._client, knowledge_uids={"ki_fixture"}
        )
        assert vectors.remnant_count(subject) == expected
        authority.delete.side_effect = RetentionDeleteError("fixture_sql_retained")
        coordinator = RetentionDeleteCoordinator(
            session=session,
            adapters={"chroma": vectors, "postgresql": authority},
            required_stores=("chroma", "postgresql"),
            digest_key=migration._installation_key(runtime),
            knowledge_lifecycle=Mock(),
        )
        with pytest.raises(
            RetentionDeleteError, match="cross_store_deletion_incomplete"
        ):
            coordinator.run(subject)
        proof = session.scalars(select(models.DataDeletionTombstone)).one()
        assert proof.deletion_id == deletion_id and proof.attempts == 2
        assert proof.status == "partial_failure"
        assert proof.store_status["chroma"]["status"] == "pass"
        assert proof.store_status["chroma"]["deleted_count"] == expected
        assert proof.store_status["postgresql"]["status"] == "failed"
        assert vectors.remnant_count(subject) == 0
        for collection in collections:
            rows = collection.get(include=["metadatas"])
            assert rows["ids"] == ["other-owner"] and rows["metadatas"] == [
                {"user_id": "8"}
            ]
        assert [path.read_bytes() for path in checkpoints] == previous
