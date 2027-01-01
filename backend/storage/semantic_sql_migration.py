"""Bounded, inactive semantic staging from managed PostgreSQL authority.

Staging is disabled until deletion reaches inactive collections, the Chroma
endpoint is bound to the managed runtime, lock-held work is bounded, and orphan
reconciliation and coordinated cutover have been qualified. This module never
changes routing or legacy collections.
"""

from __future__ import annotations

from hashlib import sha256
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile
from uuid import UUID

from sqlalchemy.orm import Session

from backend.storage.chat_index_coordination import chat_index_guard
from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.knowledge_ownership import ownership_ids
from backend.storage.semantic_family_verification import verify_semantic_family
from backend.storage.semantic_index_profile import ProfiledChromaBackend


class SemanticMigrationError(RuntimeError):
    """Migration cannot safely stage or verify a source record."""


def _require_staging_prerequisites():
    """Refuse all staging until the missing lifecycle protections exist."""
    raise SemanticMigrationError("semantic_migration_staging_disabled")


def _require_managed_runtime(engine, runtime, store):
    from flask import current_app, has_app_context
    from extensions import db

    if (
        not has_app_context()
        or current_app.extensions.get("dle_runtime") is not runtime
        or db.engine is not engine
    ):
        raise SemanticMigrationError("semantic_migration_authority_invalid")
    manager = current_app.extensions.get("dle_data_plane_manager")
    ledger = current_app.extensions.get("dle_migration_ledger")
    if (
        manager is None
        or not isinstance(ledger, dict)
        or ledger.get("status") != "ready"
    ):
        raise SemanticMigrationError("semantic_migration_destination_unavailable")
    settings = manager.connection_settings()
    # Validate the injected client directly. A lazy client getter could issue a
    # heartbeat to an unverified destination while checking its identity.
    client = store._client
    if (
        not isinstance(settings, dict)
        or type(client) is not ChromaHttpClient
        or not client.matches_managed_destination(
            settings.get("chroma_host"), settings.get("chroma_port")
        )
    ):
        raise SemanticMigrationError("semantic_migration_destination_invalid")
    return client, settings["chroma_host"], settings["chroma_port"]


def _installation_key(runtime):
    identity = runtime.ownership.identity
    value = identity.installation_id if identity is not None else runtime.instance_id
    if not value:
        raise SemanticMigrationError("semantic_migration_identity_missing")
    return str(value)


def _identity_tombstoned(session, key, kind, value):
    from models import DataDeletionTombstone

    digest = hmac.new(
        key.encode("utf-8"), f"{kind}:{value}".encode("utf-8"), hashlib.sha256
    ).hexdigest()
    return (
        session.query(DataDeletionTombstone.deletion_id)
        .filter_by(subject_type=kind, subject_digest=digest)
        .first()
        is not None
    )


def _source(session, kind, record_id, deletion_key):
    """Read the current canonical row and fail on ambiguity or deletion."""
    from models import (
        ChatMessage,
        ChatSession,
        IngestionChunk,
        IngestionFile,
        IngestionJob,
        KnowledgeGraphNode,
    )

    if kind == "chat":
        row = (
            session.query(ChatMessage, ChatSession)
            .join(ChatSession, ChatMessage.session_id == ChatSession.id)
            .filter(ChatMessage.id == record_id)
            .populate_existing()
            .one_or_none()
        )
        if row is None:
            raise SemanticMigrationError("semantic_source_missing")
        message, owner = row
        if (
            message.role not in {"user", "assistant"}
            or not message.content.strip()
            or owner.user_id is None
        ):
            raise SemanticMigrationError("semantic_chat_source_invalid")
        if _identity_tombstoned(session, deletion_key, "user", owner.user_id):
            raise SemanticMigrationError("semantic_source_owner_deleted")
        return {
            "kind": kind,
            "id": str(message.id),
            "text": message.content,
            "session_id": str(owner.id),
            "user_id": str(owner.user_id),
            "role": message.role,
        }
    rows = (
        session.query(IngestionChunk, IngestionFile, IngestionJob, KnowledgeGraphNode)
        .join(IngestionFile, IngestionChunk.file_id == IngestionFile.id)
        .join(IngestionJob, IngestionChunk.job_id == IngestionJob.id)
        .join(KnowledgeGraphNode, KnowledgeGraphNode.uid == IngestionChunk.node_uid)
        .filter(IngestionChunk.id == record_id)
        .populate_existing()
        .all()
    )
    if len(rows) != 1:
        raise SemanticMigrationError("semantic_source_missing_or_ambiguous")
    chunk, source_file, job, node = rows[0]
    metadata = node.node_metadata
    if isinstance(metadata, str):
        metadata = json.loads(metadata)
    if not isinstance(metadata, dict):
        raise SemanticMigrationError("semantic_source_metadata_invalid")
    defense = source_file.defense_result
    if isinstance(defense, str):
        defense = json.loads(defense)
    owners, tenants = ownership_ids(
        {"node_metadata": metadata, "tenant_id": node.tenant_id}
    )
    expected_owners = {str(job.user_id)} if job.user_id is not None else set()
    expected_tenants = {str(job.tenant_id)} if job.tenant_id else set()
    if (
        owners != expected_owners
        or tenants != expected_tenants
        or job.status != "completed"
        or source_file.job_id != chunk.job_id
        or not isinstance(node.uid, str)
        or not node.uid.startswith("ki_")
        or source_file.status not in {"ready", "duplicate"}
        or source_file.object_status != "ready"
        or source_file.normalized_object_status != "ready"
        or chunk.materialization_state != "ready"
        or not isinstance(defense, dict)
        or defense.get("policy_version") != "content-defense.v1"
        or defense.get("safe_for_retrieval") is not True
        or metadata.get("source_revision") != chunk.source_revision
        or not isinstance(node.content, str)
        or not node.content.strip()
        or sha256(node.content.encode("utf-8")).hexdigest() != chunk.chunk_sha256
    ):
        raise SemanticMigrationError("semantic_knowledge_source_ineligible")
    for identity_kind, values in (("user", owners), ("tenant", tenants)):
        for identity in values:
            if _identity_tombstoned(session, deletion_key, identity_kind, identity):
                raise SemanticMigrationError("semantic_source_owner_deleted")
    return {
        "kind": kind,
        "id": node.uid,
        "text": node.content,
        "node_type": node.node_type,
        "metadata": {
            **metadata,
            "node_id": node.node_id,
            "title": node.title or node.label,
            "user_id": job.user_id,
            "tenant_id": job.tenant_id,
            "source_revision": chunk.source_revision,
            "chunk_index": chunk.chunk_index,
            "chunk_count": chunk.chunk_count,
        },
    }


class _BatchCheckpoint:
    """Progress only. A saved UUID cannot establish whole-index parity."""

    def __init__(self, runtime_root, kind, binding):
        if kind not in ("chat", "knowledge"):
            raise SemanticMigrationError("semantic_migration_configuration_invalid")
        root = Path(runtime_root).resolve(strict=True)
        self.path = root / "migrations" / f"semantic-{kind}.checkpoint"
        self.binding = json.dumps(
            ["semantic-batch-v1", kind, *binding], separators=(",", ":")
        ).encode()

    def _encode(self, cursor: UUID) -> bytes:
        # Detect accidental damage or reuse against a different destination.
        # Only the cursor and checksum go on disk, never the source or settings.
        return cursor.bytes + sha256(self.binding + cursor.bytes).digest()

    def read(self) -> UUID | None:
        if (
            not self.path.parent.is_dir()
            or self.path.resolve() != self.path
            or self.path.is_symlink()
        ):
            raise SemanticMigrationError("semantic_checkpoint_path_invalid")
        try:
            with self.path.open("rb") as stream:
                raw = stream.read(49)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise SemanticMigrationError("semantic_checkpoint_unreadable") from exc
        if len(raw) != 48:
            raise SemanticMigrationError("semantic_checkpoint_invalid")
        cursor = UUID(bytes=raw[:16])
        if raw != self._encode(cursor):
            raise SemanticMigrationError("semantic_checkpoint_mismatch")
        return cursor

    def publish(self, previous: UUID | None, cursor: UUID) -> None:
        """Caller holds chat_index_guard across comparison and replacement."""
        if self.read() != previous or (previous is not None and cursor <= previous):
            raise SemanticMigrationError("semantic_checkpoint_changed")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".semantic-", delete=False
            ) as stream:
                temporary = Path(stream.name)
                stream.write(self._encode(cursor))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except OSError as exc:
            raise SemanticMigrationError("semantic_checkpoint_write_failed") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


def _verify_source_family(rag, store, collection, source, revision):
    if source["kind"] == "chat":
        expected = {key: source[key] for key in ("session_id", "user_id", "role")}
    else:
        expected = rag._metadata_for_chroma(
            {**source["metadata"], "node_type": source["node_type"]}
        )
    expected.update(store.profile.record_metadata)
    expected["embedding_revision"] = revision
    spans = rag._embedding_provider.chunk_spans(source["text"], max_tokens=512)
    verify_semantic_family(
        collection,
        parent_id=source["id"],
        source_text=source["text"],
        spans=spans,
        expected_metadata=expected,
        dimensions=store.profile.dimensions,
        expected_vectors=[rag._embedding_provider(text) for text, _, _ in spans],
    )


def stage_semantic_sql_batch(
    *,
    engine,
    runtime,
    rag,
    kind,
    cursor=None,
    limit=25,
    cancel_event=None,
    resume=False,
):
    """Stage one bounded, retryable batch; return the last committed cursor.

    A failed batch returns no cursor: retry the previous one, replacing each
    family idempotently. Cursor is an opaque SQL UUID, not evidence of parity.
    Cancellation is cooperative. A completed write is verified before yielding
    the mutation lock, even if cancellation arrives during the write.
    With resume=True the managed ledger directory owns the cursor. Reverify
    the last committed family before selecting any later SQL rows.
    """
    _require_staging_prerequisites()

    def check_cancelled():
        if cancel_event is not None and cancel_event.is_set():
            raise SemanticMigrationError("semantic_migration_cancelled")

    check_cancelled()
    from models import ChatMessage, IngestionChunk

    if (
        engine.dialect.name != "postgresql"
        or kind not in {"chat", "knowledge"}
        or not isinstance(limit, int)
        or isinstance(limit, bool)
        or not 1 <= limit <= 100
        or not isinstance(resume, bool)
        or (resume and cursor is not None)
        or not rag._uses_local_model()
    ):
        raise SemanticMigrationError("semantic_migration_configuration_invalid")
    store = rag._get_vector_store()
    if not isinstance(store, ProfiledChromaBackend):
        raise SemanticMigrationError("semantic_migration_configuration_invalid")
    destination = _require_managed_runtime(engine, runtime, store)
    profile_id = store.profile.profile_id
    revision = rag.embedding_revision
    deletion_key = _installation_key(runtime)
    try:
        after = UUID(cursor) if cursor is not None else None
    except (TypeError, ValueError, AttributeError) as exc:
        raise SemanticMigrationError("semantic_migration_cursor_invalid") from exc
    entity = ChatMessage if kind == "chat" else IngestionChunk
    logical = (
        rag.COLLECTION_CHAT_HISTORY if kind == "chat" else rag.COLLECTION_KNOWLEDGE
    )
    checkpoint = None
    collection_id = None

    def check_binding(*, for_verification=False):
        if (
            rag._get_vector_store() is not store
            or store.profile.profile_id != profile_id
            or rag.embedding_revision != revision
            or _installation_key(runtime) != deletion_key
            or _require_managed_runtime(engine, runtime, store) != destination
        ):
            raise SemanticMigrationError("semantic_migration_destination_changed")
        if checkpoint is not None or for_verification:
            collection = store._get_collection(logical)
            if checkpoint is not None and collection.id != collection_id:
                raise SemanticMigrationError("semantic_migration_destination_changed")
            return collection

    if resume:
        with chat_index_guard(runtime.runtime_root):
            check_cancelled()
            check_binding()
            collection_id = store._get_collection(logical).id
            if not isinstance(collection_id, str) or not collection_id:
                raise SemanticMigrationError("semantic_migration_destination_invalid")
            _, host, port = destination
            checkpoint = _BatchCheckpoint(
                runtime.runtime_root,
                kind,
                (
                    deletion_key,
                    profile_id,
                    revision,
                    logical,
                    host,
                    port,
                    collection_id,
                ),
            )
            after = checkpoint.read()
            if after is not None:
                with Session(engine) as session:
                    if session.connection().get_isolation_level() != "READ COMMITTED":
                        raise SemanticMigrationError(
                            "semantic_migration_isolation_invalid"
                        )
                    anchor = _source(session, kind, after, deletion_key)
                    check_cancelled()
                    collection = check_binding(for_verification=True)
                    _verify_source_family(rag, store, collection, anchor, revision)
                    session.expire_all()
                    if _source(session, kind, after, deletion_key) != anchor:
                        raise SemanticMigrationError("semantic_source_changed")
                    check_binding()
                cursor = str(after)

    # Select candidate IDs only. Re-read authority inside a separate critical
    # section for each family so retention and live writers can run between them.
    check_cancelled()
    with Session(engine) as session:
        if session.connection().get_isolation_level() != "READ COMMITTED":
            raise SemanticMigrationError("semantic_migration_isolation_invalid")
        query = session.query(entity.id).order_by(entity.id)
        if after is not None:
            query = query.filter(entity.id > after)
        ids = [row[0] for row in query.limit(limit + 1).all()]
    has_more = len(ids) > limit
    ids = ids[:limit]
    for record_id in ids:
        check_cancelled()
        with chat_index_guard(runtime.runtime_root):
            check_cancelled()
            check_binding()
            if checkpoint is not None and checkpoint.read() != after:
                raise SemanticMigrationError("semantic_checkpoint_changed")
            with Session(engine) as session:
                if session.connection().get_isolation_level() != "READ COMMITTED":
                    raise SemanticMigrationError("semantic_migration_isolation_invalid")
                before = _source(session, kind, record_id, deletion_key)
                check_binding()
                check_cancelled()
                if kind == "chat":
                    acknowledged = rag.store_chat_message(
                        before["session_id"],
                        before["id"],
                        before["role"],
                        before["text"],
                        user_id=before["user_id"],
                    )
                else:
                    acknowledged = rag.ingest_knowledge_node(
                        before["id"],
                        before["text"],
                        before["node_type"],
                        before["metadata"],
                    )
                if not acknowledged:
                    raise SemanticMigrationError("semantic_staging_unacknowledged")
                collection = check_binding(for_verification=True)
                _verify_source_family(rag, store, collection, before, revision)
                session.expire_all()
                if _source(session, kind, record_id, deletion_key) != before:
                    raise SemanticMigrationError("semantic_source_changed")
                check_binding()
            if checkpoint is not None and record_id == ids[-1]:
                # Keep the final family's lock until its checkpoint is visible.
                check_cancelled()
                checkpoint.publish(after, record_id)
    if checkpoint is None:
        check_binding()
        check_cancelled()
    elif not ids:
        with chat_index_guard(runtime.runtime_root):
            check_binding()
            check_cancelled()
            if checkpoint.read() != after:
                raise SemanticMigrationError("semantic_checkpoint_changed")
    return {
        "status": "staged_not_activated",
        "kind": kind,
        "processed": len(ids),
        "cursor": str(ids[-1]) if ids else cursor,
        "has_more": has_more,
        "profile_id": profile_id,
    }
