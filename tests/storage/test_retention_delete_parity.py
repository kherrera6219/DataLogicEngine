"""Cross-store retention, deletion parity, remnant, and tombstone tests."""

from __future__ import annotations

import json

import pytest

from extensions import db
from backend.storage.retention import (
    RETENTION_CLASSES,
    DeleteResult,
    DeletionSubject,
    RetentionDeleteCoordinator,
    RetentionDeleteError,
)
from models import DataDeletionTombstone
from backend.storage.user_deletion import ChromaUserDeletionAdapter


def test_user_deletion_requires_the_same_chat_index_lock(tmp_path, monkeypatch):
    from types import SimpleNamespace

    import backend.storage.chat_index_coordination as coordination
    import backend.storage.user_deletion as deletion

    real_guard = coordination.chat_index_guard
    monkeypatch.setattr(
        coordination,
        "chat_index_guard",
        lambda root: real_guard(root, timeout_seconds=0.1),
    )
    calls = []
    monkeypatch.setattr(
        deletion, "_run_user_deletion_locked", lambda *_args: calls.append(True)
    )
    app = SimpleNamespace(
        extensions={"dle_runtime": SimpleNamespace(runtime_root=tmp_path)}
    )
    with real_guard(tmp_path):
        with pytest.raises(RetentionDeleteError, match="chat_index_lock_unavailable"):
            deletion.run_user_deletion(app, DeletionSubject("user", "1"))
    assert calls == []


class FakeDeletionAdapter:
    def __init__(self, count: int, *, retained: int = 0, basis: str | None = None):
        self.count = count
        self.retained = retained
        self.basis = basis

    def delete(self, _subject):
        deleted = self.count - self.retained
        self.count = self.retained
        return DeleteResult(deleted, self.retained, self.basis)

    def remnant_count(self, _subject):
        return self.count


REQUIRED_STORES = (
    "postgresql",
    "neo4j",
    "chroma",
    "redis",
    "minio",
    "local_json",
    "logs",
)


def _coordinator(db_session, adapters):
    return RetentionDeleteCoordinator(
        session=db_session,
        adapters=adapters,
        required_stores=REQUIRED_STORES,
        digest_key="installation-scoped-tombstone-key",
    )


def test_required_retention_classes_are_explicit():
    assert {
        "chats",
        "traces",
        "prompts",
        "provider_responses",
        "external_client_requests",
        "idempotency_state",
        "gateway_jobs_results",
        "usage",
        "client_key_metadata",
        "gateway_audits",
        "evidence",
        "logs",
        "simulations",
        "ingested_content",
        "exports",
        "backups",
        "cache",
    } == set(RETENTION_CLASSES)


def test_delete_parity_completes_only_after_every_store_has_no_remnants(app):
    with app.app_context():
        adapters = {name: FakeDeletionAdapter(2) for name in REQUIRED_STORES}
        tombstone = _coordinator(db.session, adapters).run(
            DeletionSubject("user", "raw-user-id", tenant_id="tenant-1")
        )

        assert tombstone.status == "completed"
        assert set(tombstone.store_status) == set(REQUIRED_STORES)
        assert all(item["status"] == "pass" for item in tombstone.store_status.values())
        persisted = DataDeletionTombstone.query.one()
        serialized = json.dumps(persisted.store_status) + persisted.subject_digest
        assert "raw-user-id" not in serialized
        assert len(persisted.subject_digest) == 64


def test_explicit_immutable_audit_retention_is_visible_and_allowed(app):
    with app.app_context():
        adapters = {name: FakeDeletionAdapter(1) for name in REQUIRED_STORES}
        adapters["logs"] = FakeDeletionAdapter(
            1,
            retained=1,
            basis="security_audit_legal_hold_2026",
        )
        tombstone = _coordinator(db.session, adapters).run(
            DeletionSubject("user", "user-7")
        )

        assert tombstone.status == "completed"
        assert tombstone.store_status["logs"]["status"] == "retained_by_policy"
        assert tombstone.store_status["logs"]["retention_basis"]


def test_unapproved_remnant_fails_closed_but_preserves_retry_tombstone(app):
    with app.app_context():
        adapters = {name: FakeDeletionAdapter(1) for name in REQUIRED_STORES}
        adapters["minio"] = FakeDeletionAdapter(1, retained=1, basis=None)

        with pytest.raises(
            RetentionDeleteError, match="cross_store_deletion_incomplete"
        ):
            _coordinator(db.session, adapters).run(DeletionSubject("user", "user-8"))

        tombstone = DataDeletionTombstone.query.one()
        assert tombstone.status == "partial_failure"
        assert tombstone.store_status["minio"]["status"] == "failed"
        assert tombstone.safe_reason == "cross_store_deletion_incomplete"


def test_chroma_lookup_failure_cannot_be_reported_as_complete_deletion(app):
    class BrokenCollection:
        def get(self, **kwargs):
            raise RuntimeError("private storage detail")

    class BrokenClient:
        def list_collections(self, limit=100, offset=0):
            return ["synthetic"]

        def get_collection(self, **kwargs):
            return BrokenCollection()

    subject = DeletionSubject("user", "user-9")
    adapter = ChromaUserDeletionAdapter(BrokenClient())
    with pytest.raises(RetentionDeleteError, match="chroma_deletion_lookup_failed"):
        adapter.delete(subject)
    with pytest.raises(RetentionDeleteError, match="chroma_deletion_lookup_failed"):
        adapter.remnant_count(subject)

    with app.app_context():
        adapters = {name: FakeDeletionAdapter(0) for name in REQUIRED_STORES}
        adapters["chroma"] = adapter
        with pytest.raises(
            RetentionDeleteError, match="cross_store_deletion_incomplete"
        ):
            _coordinator(db.session, adapters).run(subject)
        tombstone = DataDeletionTombstone.query.one()
        assert tombstone.status == "partial_failure"
        assert tombstone.store_status["chroma"]["status"] == "failed"
        assert tombstone.store_status["chroma"]["retained_count"] is None
        assert "private storage detail" not in json.dumps(tombstone.store_status)


def test_failed_external_store_preserves_authority_for_a_successful_retry(app):
    from backend.storage.user_deletion import PostgreSQLUserDeletionAdapter
    from models import User, KnowledgeGraphNode
    from tests.conftest import create_test_user

    class UnavailableStore:
        def delete(self, subject):
            raise RetentionDeleteError("synthetic_store_unavailable")

        def remnant_count(self, subject):
            raise RetentionDeleteError("synthetic_store_unavailable")

    with app.app_context():
        owner = create_test_user(
            username="deletion-retry-owner",
            email="deletion-retry@example.com",
            password="SecureTest789$#@",
        )
        node = KnowledgeGraphNode(
            uid="retry-owned",
            node_type="ingested_document_chunk",
            content="synthetic retained authority",
            node_metadata={"permissions": {"owner_user_id": owner}},
        )
        db.session.add(node)
        db.session.commit()
        adapters = {name: FakeDeletionAdapter(0) for name in REQUIRED_STORES}
        adapters["postgresql"] = PostgreSQLUserDeletionAdapter(db.session, db.metadata)
        adapters["chroma"] = UnavailableStore()
        subject = DeletionSubject("user", str(owner))
        with pytest.raises(
            RetentionDeleteError, match="cross_store_deletion_incomplete"
        ):
            _coordinator(db.session, adapters).run(subject)
        assert db.session.get(User, owner) is not None
        assert KnowledgeGraphNode.query.filter_by(uid="retry-owned").count() == 1
        pending = DataDeletionTombstone.query.order_by(
            DataDeletionTombstone.requested_at.desc()
        ).first()
        assert (
            pending.store_status["postgresql"]["safe_reason"]
            == "authority_retained_for_retry"
        )
        adapters["chroma"] = FakeDeletionAdapter(0)
        assert _coordinator(db.session, adapters).run(subject).status == "completed"
        assert db.session.get(User, owner) is None
        assert KnowledgeGraphNode.query.filter_by(uid="retry-owned").count() == 0


def _seed_memory_graph(path):
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from core.persona.quad.mathematical_framework import MemoryEdge

    service = UnifiedMemoryService(storage_path=path, auto_load=False, strict=True)
    v1 = service.record_release_commit(
        content="user one private memory",
        simulation_id="sim-u1",
        metadata={"owner_user_id": "user-1", "tenant_id": "tenant-a"},
    )
    v2 = service.record_release_commit(
        content="user two retained memory",
        simulation_id="sim-u2",
        metadata={"owner_user_id": "user-2", "tenant_id": "tenant-b"},
    )
    service.graph.add_edge(MemoryEdge(v1.vertex_id, v2.vertex_id, "related"))
    service.save()
    # Second save guarantees .bak exists with pre-deletion state including user-1.
    service.save()
    return v1.vertex_id, v2.vertex_id


def test_local_json_delete_recomputes_hash_and_prevents_backup_resurrection(tmp_path):
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    v1_id, v2_id = _seed_memory_graph(path)

    # Confirm stale backup initially holds user-1.
    assert any(
        v["vertex_id"] == v1_id
        for v in json.loads(backup.read_text(encoding="utf-8"))["vertices"]
    )

    subject = DeletionSubject("user", "user-1")
    adapter = LocalJsonUserDeletionAdapter(path)
    result = adapter.delete(subject)
    assert result.deleted_count == 2  # 1 vertex + 1 incident edge
    assert adapter.remnant_count(subject) == 0

    for copy_path in (path, backup):
        payload = json.loads(copy_path.read_text(encoding="utf-8"))
        assert payload["integrity_sha256"] == UnifiedMemoryService._payload_sha256(
            payload
        )
        assert [v["vertex_id"] for v in payload["vertices"]] == [v2_id]
        assert payload["edges"] == []

    # Re-instantiate service normally -> 0 resurrected vertices.
    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert v1_id not in reloaded.graph.vertices
    assert list(reloaded.graph.vertices.keys()) == [v2_id]

    # Corrupt primary to force .bak recovery -> still 0 resurrected vertices.
    path.write_text("{corrupt", encoding="utf-8")
    recovered = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert v1_id not in recovered.graph.vertices
    assert list(recovered.graph.vertices.keys()) == [v2_id]
    primary_after = json.loads(path.read_text(encoding="utf-8"))
    assert primary_after["integrity_sha256"] == UnifiedMemoryService._payload_sha256(
        primary_after
    )


def test_local_json_delete_fails_closed_on_hash_mismatch_without_backup_fallback(
    tmp_path,
):
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    _seed_memory_graph(path)

    tampered = json.loads(path.read_text(encoding="utf-8"))
    tampered["integrity_sha256"] = "0" * 64
    path.write_text(json.dumps(tampered, sort_keys=True, indent=2), encoding="utf-8")

    subject = DeletionSubject("user", "user-1")
    adapter = LocalJsonUserDeletionAdapter(path)
    with pytest.raises(RetentionDeleteError, match="memory_deletion_integrity_invalid"):
        adapter.delete(subject)
    with pytest.raises(RetentionDeleteError, match="memory_deletion_integrity_invalid"):
        adapter.remnant_count(subject)

    # Tampered primary must not be silently replaced from stale .bak.
    assert json.loads(path.read_text(encoding="utf-8"))["integrity_sha256"] == "0" * 64


def test_local_json_delete_fails_closed_on_backup_write_failure(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    v1_id, v2_id = _seed_memory_graph(path)

    real_replace = os.replace

    def fail_backup_replace(src, dst):
        if Path(dst) == backup:
            raise OSError("backup write failed")
        return real_replace(src, dst)

    subject = DeletionSubject("user", "user-1")
    adapter = LocalJsonUserDeletionAdapter(path)
    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_backup_replace)
        with pytest.raises(RetentionDeleteError, match="memory_deletion_write_failed"):
            adapter.delete(subject)

    # Reload after outage completes durable post-deletion intent with 0 resurrections.
    reloaded = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert v1_id not in reloaded.graph.vertices
    assert list(reloaded.graph.vertices.keys()) == [v2_id]
    assert adapter.remnant_count(subject) == 0


def test_local_json_delete_cleans_stale_backup_when_primary_already_clean(tmp_path):
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    backup = path.with_suffix(path.suffix + ".bak")
    v1_id, v2_id = _seed_memory_graph(path)
    stale_backup = backup.read_text(encoding="utf-8")

    # Delete user-1 from primary via regular service, then restore stale .bak.
    service = UnifiedMemoryService(storage_path=path, auto_load=True, strict=True)
    assert service.delete(v1_id) is True
    backup.write_text(stale_backup, encoding="utf-8")

    subject = DeletionSubject("user", "user-1")
    adapter = LocalJsonUserDeletionAdapter(path)
    assert adapter.remnant_count(subject) == 1
    assert adapter.delete(subject).deleted_count == 0
    assert adapter.remnant_count(subject) == 0

    backup_payload = json.loads(backup.read_text(encoding="utf-8"))
    assert backup_payload["integrity_sha256"] == UnifiedMemoryService._payload_sha256(
        backup_payload
    )
    assert [v["vertex_id"] for v in backup_payload["vertices"]] == [v2_id]


def test_local_json_delete_fails_closed_when_primary_missing_with_backup(tmp_path):
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    _seed_memory_graph(path)
    path.unlink()

    subject = DeletionSubject("user", "user-1")
    adapter = LocalJsonUserDeletionAdapter(path)
    with pytest.raises(RetentionDeleteError, match="memory_deletion_primary_missing"):
        adapter.delete(subject)
    with pytest.raises(RetentionDeleteError, match="memory_deletion_primary_missing"):
        adapter.remnant_count(subject)


def test_local_json_delete_supports_encrypted_memory_graph(tmp_path):
    import os
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.storage.user_deletion import LocalJsonUserDeletionAdapter

    path = tmp_path / "memory_graph.json"
    key = os.urandom(32)
    scope = "tenant-enc"
    service = UnifiedMemoryService(
        storage_path=path,
        auto_load=False,
        strict=True,
        encryption_key=key,
        principal_scope=scope,
    )
    v1 = service.record_release_commit(
        content="encrypted user one memory",
        simulation_id="enc-sim-1",
        metadata={"owner_user_id": "user-1"},
    )
    v2 = service.record_release_commit(
        content="encrypted user two memory",
        simulation_id="enc-sim-2",
        metadata={"owner_user_id": "user-2"},
    )
    service.save()

    subject = DeletionSubject("user", "user-1")
    wrong_adapter = LocalJsonUserDeletionAdapter(
        path, encryption_key=os.urandom(32), principal_scope=scope
    )
    with pytest.raises(
        RetentionDeleteError, match="memory_deletion_encryption_invalid"
    ):
        wrong_adapter.remnant_count(subject)

    adapter = LocalJsonUserDeletionAdapter(
        path, encryption_key=key, principal_scope=scope
    )
    assert adapter.remnant_count(subject) == 1
    assert adapter.delete(subject).deleted_count == 1
    assert adapter.remnant_count(subject) == 0

    reloaded = UnifiedMemoryService(
        storage_path=path,
        auto_load=True,
        strict=True,
        encryption_key=key,
        principal_scope=scope,
    )
    assert v1.vertex_id not in reloaded.graph.vertices
    assert list(reloaded.graph.vertices.keys()) == [v2.vertex_id]

    path.write_text("{corrupt", encoding="utf-8")
    recovered = UnifiedMemoryService(
        storage_path=path,
        auto_load=True,
        strict=True,
        encryption_key=key,
        principal_scope=scope,
    )
    assert v1.vertex_id not in recovered.graph.vertices
    assert list(recovered.graph.vertices.keys()) == [v2.vertex_id]


def test_six_category_retention_diff_receipt_is_deterministic_and_complete():
    import hashlib
    from unittest.mock import patch
    from backend.retention_service import DataRetentionService, RetentionCategory

    expected = [category.value for category in RetentionCategory]
    assert len(expected) == 6

    srv = DataRetentionService()
    with (
        patch.object(
            srv,
            "cleanup_sessions",
            return_value={
                "category": "sessions",
                "status": "success",
                "eligible_count": 3,
                "deleted_count": 3,
                "archived_count": 0,
            },
        ),
        patch.object(
            srv,
            "cleanup_audit_logs",
            return_value={
                "category": "audit_logs",
                "status": "success",
                "eligible_count": 5,
                "deleted_count": 5,
                "archived_count": 0,
            },
        ),
        patch.object(
            srv,
            "cleanup_temp_files",
            return_value={
                "category": "temp_files",
                "status": "success",
                "eligible_count": 2,
                "deleted_count": 2,
                "archived_count": 0,
            },
        ),
        patch.object(
            srv,
            "cleanup_archived_data",
            return_value={
                "category": "archived_data",
                "status": "success",
                "eligible_count": 1,
                "deleted_count": 1,
                "archived_count": 0,
            },
        ),
        patch.object(
            srv,
            "cleanup_trace_runs",
            return_value={
                "category": "trace_runs",
                "status": "success",
                "eligible_count": 4,
                "deleted_count": 4,
                "archived_count": 0,
            },
        ),
        patch.object(
            srv,
            "cleanup_api_logs",
            return_value={
                "category": "api_logs",
                "status": "success",
                "eligible_count": 6,
                "deleted_count": 6,
                "archived_count": 0,
            },
        ),
    ):
        first = srv.run_cleanup(dry_run=False)
        second = srv.run_cleanup(dry_run=False)

    receipt = first["diff_receipt"]
    assert receipt == second["diff_receipt"]
    assert receipt["schema_version"] == "retention-diff-receipt.v1"
    assert receipt["expected_categories"] == expected
    assert set(receipt["processed_categories"]) == set(expected)
    assert receipt["eligible_total"] == 21
    assert receipt["deleted_total"] == 21
    assert receipt["remaining_total"] == 0
    assert receipt["parity_ok"] is True

    unsigned = dict(receipt)
    digest = unsigned.pop("receipt_sha256")
    expected_digest = hashlib.sha256(
        json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    assert digest == expected_digest

    # Partial failure marks parity_ok=False.
    with patch.object(
        srv,
        "cleanup_api_logs",
        return_value={
            "category": "api_logs",
            "status": "partial",
            "eligible_count": 6,
            "deleted_count": 2,
            "archived_count": 0,
        },
    ):
        partial = srv.run_cleanup(dry_run=False)
    assert partial["status"] == "error"
    assert partial["diff_receipt"]["parity_ok"] is False
    assert partial["diff_receipt"]["categories"]["api_logs"]["remaining_count"] == 4


def test_offline_replay_pending_retention_tombstones(app, tmp_path):
    import hashlib
    import uuid
    from sqlalchemy.orm import Session
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from backend.retention_service import replay_pending_retention_tombstones

    memory_path = tmp_path / "memory_graph.json"
    backup_path = memory_path.with_suffix(memory_path.suffix + ".bak")
    trace_id = str(uuid.uuid4())
    session_id = str(uuid.uuid4())

    svc = UnifiedMemoryService(storage_path=memory_path, auto_load=False, strict=True)
    svc.record_release_commit(content="trace doomed", simulation_id=trace_id)
    svc.consolidate("session doomed", metadata={"session_id": session_id})
    keep = svc.record_release_commit(content="keep me", simulation_id="keep-run")
    svc.save()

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

        # Run via a plain SQLAlchemy Session (no Flask query helpers).
        with Session(db.engine) as plain_session:
            summary = replay_pending_retention_tombstones(
                plain_session, memory_path=memory_path, purge_captures=False
            )
            assert summary == {
                "status": "pass",
                "replayed_count": 2,
                "trace_tombstones": 1,
                "session_tombstones": 1,
                "memory_deleted": 2,
            }

        for copy_path in (memory_path, backup_path):
            payload = json.loads(copy_path.read_text(encoding="utf-8"))
            assert [v["vertex_id"] for v in payload["vertices"]] == [keep.vertex_id]

        rows = DataDeletionTombstone.query.filter(
            DataDeletionTombstone.subject_type.in_(("trace_capture", "session_memory"))
        ).all()
        assert len(rows) == 2
        assert all(row.status == "completed" for row in rows)
        assert all(row.store_status.get("replayed") is True for row in rows)

        # Tampered digest fails closed.
        bad_id = str(uuid.uuid4())
        db.session.add(
            DataDeletionTombstone(
                subject_type="session_memory",
                subject_digest="0" * 64,
                policy_version="session-retention-v1",
                status="pending",
                store_status={"pending": [bad_id]},
            )
        )
        db.session.commit()
        with Session(db.engine) as plain_session:
            with pytest.raises(RuntimeError, match="Inconsistent retention tombstone"):
                replay_pending_retention_tombstones(
                    plain_session, memory_path=memory_path, purge_captures=False
                )
