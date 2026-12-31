"""DAT-05 / PRV-02: a delete receipt cannot establish absence after restore."""

from unittest.mock import MagicMock, Mock

import pytest

from backend.storage.coordinated_backup import CoordinatedBackupError
from backend.storage.outbox import CrossStoreOutbox
from backend.storage.restore_relationships import verify_restored_relationships
from extensions import db
from models import KnowledgeGraphNode
from tests.storage.test_coordinated_backup_restore import RECOVERY_SECRET, _coordinator


def _receipt(destination, revision="delete:fixture"):
    outbox = CrossStoreOutbox(db.session)
    event = outbox.enqueue(
        entity_type="knowledge_graph_node",
        entity_id="withdrawn",
        destination=destination,
        operation="delete_knowledge_node",
        schema_version="knowledge-node.v1",
        source_revision=revision,
        payload={"node_uid": "withdrawn"},
        correlation_id="fixture",
    )
    outbox.mark_succeeded(event, observed_revision=revision)
    db.session.commit()


@pytest.fixture
def restored(app):
    chroma = Mock()
    graph = MagicMock()
    collection = chroma.get_collection.return_value
    collection.get.return_value = {"ids": [], "metadatas": []}
    reader = graph.session.return_value.__enter__.return_value
    reader.run.return_value = [{"remaining": 0}]

    def verify():
        verify_restored_relationships(
            db.session, store=Mock(), chroma=chroma, graph=graph, outstanding=0
        )

    return collection, reader, verify


def test_restore_accepts_explicit_absence_in_both_stores(restored):
    _receipt("chroma")
    _receipt("neo4j")
    _, _, verify = restored
    verify()


@pytest.mark.parametrize("stale", ["vector", "chunk", "graph"])
def test_stale_copy_blocks_activation_and_keeps_prior_root(restored, tmp_path, stale):
    _receipt("chroma")
    _receipt("neo4j")
    collection, reader, verify = restored

    def vector_lookup(*, ids=None, where=None, **kwargs):
        if stale == "vector" and ids == ["withdrawn"]:
            return {"ids": ["withdrawn"], "metadatas": [None]}
        if stale == "chunk" and where == {"vector_parent_id": {"$eq": "withdrawn"}}:
            return {
                "ids": ["withdrawn:chunk:1"],
                "metadatas": [{"vector_parent_id": "withdrawn"}],
            }
        return {"ids": [], "metadatas": []}

    collection.get.side_effect = vector_lookup
    if stale == "graph":
        reader.run.side_effect = lambda query, uid: [
            {"remaining": int(uid == "withdrawn")}
        ]

    def verify_before_activation(_root, _manifest):
        verify()
        return {"status": "pass"}

    coordinator = _coordinator()
    coordinator.cross_store_verifier = verify_before_activation
    archive = coordinator.create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    active = tmp_path / "active"
    active.mkdir()
    sentinel = active / "prior.txt"
    sentinel.write_text("keep")
    with pytest.raises(CoordinatedBackupError, match="restore_deleted_knowledge_"):
        coordinator.restore_to_clean_root(
            archive["artifact_path"], active, recovery_secret=RECOVERY_SECRET
        )
    assert sentinel.read_text() == "keep"
    assert list(active.iterdir()) == [sentinel]


@pytest.mark.parametrize(
    "page", [None, {}, {"ids": None}, {"ids": [], "metadatas": [{}]}]
)
def test_chroma_must_prove_absence(restored, page):
    _receipt("chroma")
    _receipt("neo4j")
    collection, _, verify = restored
    collection.get.return_value = page
    with pytest.raises(
        CoordinatedBackupError, match="restore_deleted_knowledge_vector"
    ):
        verify()


@pytest.mark.parametrize(
    "rows", [[], [{}], [{"remaining": False}], [{"remaining": 0}] * 2]
)
def test_graph_must_prove_absence(restored, rows):
    _receipt("chroma")
    _receipt("neo4j")
    _, reader, verify = restored
    reader.run.return_value = rows
    with pytest.raises(CoordinatedBackupError, match="restore_deleted_knowledge_graph"):
        verify()


@pytest.mark.parametrize(
    "case", ["missing", "different_revision", "unexpected_store", "live_node"]
)
def test_restore_rejects_inconsistent_deletion_receipts(restored, case):
    _receipt("chroma")
    if case != "missing":
        _receipt(
            "neo4j",
            "delete:older" if case == "different_revision" else "delete:fixture",
        )
    if case == "unexpected_store":
        _receipt("minio")
    if case == "live_node":
        db.session.add(KnowledgeGraphNode(uid="withdrawn", content="still present"))
        db.session.commit()
    _, _, verify = restored
    with pytest.raises(
        CoordinatedBackupError, match="restore_deleted_knowledge_receipt"
    ):
        verify()
