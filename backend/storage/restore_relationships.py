"""Verify restored SQL authority against isolated, already-imported stores."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal
from uuid import UUID

from backend.storage.chat_index_recovery import source_revision
from backend.storage.chroma_security import safe_get_collection
from backend.storage.coordinated_backup import CoordinatedBackupError
from backend.storage.knowledge_ownership import ownership_ids
from backend.storage.object_store import object_sha256
from backend.storage.outbox import canonical_payload_sha256


def _verify_object(store, bucket, key, digest):
    if not bucket or not key or not digest or not store.exists(bucket, key):
        raise CoordinatedBackupError("restore_object_reference_missing")
    if object_sha256(store, bucket, key) != digest:
        raise CoordinatedBackupError("restore_object_digest_mismatch")


def _verify_vector(client, collection, uid, content):
    page = safe_get_collection(client, name=collection).get(
        ids=[uid], include=["documents", "metadatas"]
    )
    if page.get("ids") != [uid] or page.get("documents") != [content]:
        raise CoordinatedBackupError("restore_vector_reference_mismatch")
    metadata = page.get("metadatas") or []
    if len(metadata) != 1 or not isinstance(metadata[0], dict):
        raise CoordinatedBackupError("restore_vector_metadata_missing")
    return metadata[0]


def _verify_deleted_knowledge(session, state, chroma, graph):
    """A SQL deletion receipt does not prove the restored copies are absent."""
    from models import CrossStoreMaterializationState

    peer = {"chroma": "neo4j", "neo4j": "chroma"}.get(state.destination)
    if not peer or not state.source_revision.removeprefix("delete:").strip():
        raise CoordinatedBackupError("restore_deleted_knowledge_receipt_invalid")
    other = (
        session.query(CrossStoreMaterializationState)
        .filter_by(
            entity_type=state.entity_type,
            entity_id=state.entity_id,
            destination=peer,
            state="succeeded",
            source_revision=state.source_revision,
            observed_revision=state.source_revision,
        )
        .one_or_none()
    )
    if other is None:
        raise CoordinatedBackupError("restore_deleted_knowledge_receipt_mismatch")

    if state.destination == "chroma":
        collection = safe_get_collection(chroma, name="knowledge_nodes")
        # Legacy vectors can lack parent metadata. Check both the UID itself
        # and the indexed family of chunks belonging to a local-model vector.
        for selector in (
            {"ids": [state.entity_id]},
            {"where": {"vector_parent_id": {"$eq": state.entity_id}}},
        ):
            page = collection.get(**selector, limit=1, include=["metadatas"])
            if (
                not isinstance(page, dict)
                or page.get("ids") != []
                or page.get("metadatas") != []
            ):
                raise CoordinatedBackupError(
                    "restore_deleted_knowledge_vector_unverified"
                )
    else:
        with graph.session() as reader:
            rows = list(
                reader.run(
                    "MATCH (n:KnowledgeNode {uid:$uid}) RETURN count(n) AS remaining",
                    uid=state.entity_id,
                )
            )
        if (
            len(rows) != 1
            or not isinstance(rows[0], Mapping)
            or type(rows[0].get("remaining")) is not int
            or rows[0]["remaining"] != 0
        ):
            raise CoordinatedBackupError("restore_deleted_knowledge_graph_unverified")


def _verify_knowledge(session, state, chroma, graph):
    from models import KnowledgeGraphNode

    node = (
        session.query(KnowledgeGraphNode).filter_by(uid=state.entity_id).one_or_none()
    )
    if state.source_revision.startswith("delete:"):
        if node is not None:
            raise CoordinatedBackupError("restore_deleted_knowledge_receipt_conflict")
        _verify_deleted_knowledge(session, state, chroma, graph)
        return
    if node is None:
        raise CoordinatedBackupError("restore_knowledge_authority_missing")
    if state.destination == "chroma":
        metadata = _verify_vector(chroma, "knowledge_nodes", node.uid, node.content)
    elif state.destination == "neo4j":
        with graph.session() as reader:
            rows = list(
                reader.run(
                    "MATCH (n:KnowledgeNode {uid:$uid}) RETURN properties(n) AS props LIMIT 2",
                    uid=node.uid,
                )
            )
        if len(rows) != 1 or rows[0]["props"].get("content") != node.content:
            raise CoordinatedBackupError("restore_graph_reference_mismatch")
        metadata = rows[0]["props"]
    else:
        raise CoordinatedBackupError("restore_knowledge_destination_invalid")
    if metadata.get("source_revision") != state.source_revision:
        raise CoordinatedBackupError("restore_knowledge_revision_mismatch")
    expected = ownership_ids(
        {"node_metadata": node.node_metadata, "tenant_id": node.tenant_id}
    )
    if ownership_ids(metadata) != expected or any(
        len(values) > 1 for values in expected
    ):
        raise CoordinatedBackupError("restore_knowledge_owner_mismatch")


def verify_portable_events(pending, *, operation: Literal["backup", "restore"]) -> int:
    """Check undelivered work without executing it or reading host-local files."""
    count = 0
    for event in pending.yield_per(100):
        if event.status != "pending" or event.payload.get("body_path"):
            raise CoordinatedBackupError(
                f"{operation}_outstanding_work_needs_reconciliation"
            )
        if canonical_payload_sha256(event.payload) != event.payload_sha256:
            raise CoordinatedBackupError(f"{operation}_pending_payload_mismatch")
        count += 1
    return count


def verify_restored_relationships(
    session, *, store, chroma, graph, outstanding: int
) -> None:
    """Reject stale relationships before activation. Never run pending work here."""
    from models import (
        ChatMessage,
        ChatSession,
        CrossStoreMaterializationState,
        CrossStoreOutboxEvent,
        GatewayAsyncRun,
        IngestionFile,
    )

    pending = session.query(CrossStoreOutboxEvent).filter(
        CrossStoreOutboxEvent.status != "succeeded"
    )
    if pending.count() != outstanding:
        raise CoordinatedBackupError("restore_outstanding_work_mismatch")
    verify_portable_events(pending, operation="restore")
    for job in (
        session.query(GatewayAsyncRun)
        .filter_by(response_storage="minio_ciphertext")
        .yield_per(100)
    ):
        if (
            job.response_object_bucket != "gateway-results"
            or job.response_object_key != f"jobs/{job.id}/result.enc"
        ):
            raise CoordinatedBackupError("restore_job_result_reference_mismatch")
        work = pending.filter_by(
            entity_type="gateway_async_run_result",
            entity_id=str(job.id),
            destination="minio",
        ).one_or_none()
        if work is not None:
            reference = (
                work.payload.get("bucket"),
                work.payload.get("key"),
                work.payload.get("body_sha256"),
            )
            if reference != (
                job.response_object_bucket,
                job.response_object_key,
                job.response_sha256,
            ):
                raise CoordinatedBackupError("restore_pending_result_mismatch")
        else:
            _verify_object(
                store,
                job.response_object_bucket,
                job.response_object_key,
                job.response_sha256,
            )
    for file in (
        session.query(IngestionFile)
        .filter(IngestionFile.status != "deleted")
        .yield_per(100)
    ):
        if file.object_status == "ready":
            _verify_object(
                store, file.object_bucket, file.object_key, file.object_sha256
            )
        if file.normalized_object_status == "ready":
            _verify_object(
                store,
                file.normalized_object_bucket,
                file.normalized_object_key,
                file.normalized_object_sha256,
            )
    states = session.query(CrossStoreMaterializationState).filter_by(state="succeeded")
    for state in states.yield_per(100):
        if state.source_revision != state.observed_revision:
            raise CoordinatedBackupError("restore_materialization_revision_mismatch")
        if state.entity_type == "knowledge_graph_node":
            _verify_knowledge(session, state, chroma, graph)
        elif state.entity_type == "chat_message":
            message = session.get(ChatMessage, UUID(state.entity_id))
            chat = session.get(ChatSession, message.session_id) if message else None
            if not chat or source_revision(message, chat) != state.source_revision:
                raise CoordinatedBackupError("restore_chat_revision_mismatch")
            metadata = _verify_vector(
                chroma, "chat_history", str(message.id), message.content
            )
            if (
                metadata.get("session_id"),
                str(metadata.get("user_id")),
                metadata.get("role"),
            ) != (str(chat.id), str(chat.user_id), message.role):
                raise CoordinatedBackupError("restore_chat_owner_mismatch")
