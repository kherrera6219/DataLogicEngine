"""Bounded, inactive semantic staging from managed PostgreSQL authority.

Staging is disabled until deletion reaches inactive collections, the Chroma
endpoint is bound to the managed runtime, lock-held work is bounded, and orphan
reconciliation and coordinated cutover have been qualified. This module never
changes routing or legacy collections.
"""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import hashlib
import hmac
import json
import os
from pathlib import Path
import tempfile
from time import monotonic
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.storage.chat_index_coordination import chat_index_guard
from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.knowledge_ownership import ownership_ids
from backend.storage.semantic_family_verification import verify_semantic_family
from backend.storage.semantic_index_profile import ProfiledChromaBackend
from backend.storage.vector_store import VectorWriteError


# Conservative ceilings for the disabled prototype, not a service SLA.
_MAX_SOURCE_CHARS = 65_536
_MAX_METADATA_BYTES = 65_536
_MAX_FAMILY_SPANS = 100
_MAX_INVENTORY = 1_000
_BATCH_SECONDS = 120
_FAMILY_SECONDS = 30
_GUARD_SECONDS = 2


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
        .limit(2)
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

    def publish(
        self, previous: UUID | None, cursor: UUID, *, before_replace=None
    ) -> None:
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
            if before_replace is not None:
                before_replace()
            os.replace(temporary, self.path)
        except OSError as exc:
            raise SemanticMigrationError("semantic_checkpoint_write_failed") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


class _Budget:
    """Bound SQL statements on the server. Model, HTTP and OS calls are cooperative."""

    def __init__(self, cancel_event):
        self.cancel_event = cancel_event
        self.batch_end = monotonic() + _BATCH_SECONDS
        self.deadline = self.batch_end

    def check_time(self):
        if monotonic() >= self.deadline:
            raise SemanticMigrationError("semantic_migration_deadline_exceeded")

    def check(self):
        self.check_time()
        if self.cancel_event is not None and self.cancel_event.is_set():
            raise SemanticMigrationError("semantic_migration_cancelled")

    def start_family(self):
        self.deadline = min(self.batch_end, monotonic() + _FAMILY_SECONDS)
        self.check()

    def bound_sql(self, session):
        """Limit SQL execution and lock waits for this transaction only."""
        self.check()
        connection = session.connection()
        if connection.get_isolation_level() != "READ COMMITTED":
            raise SemanticMigrationError("semantic_migration_isolation_invalid")
        remaining_ms = int(1000 * min(_GUARD_SECONDS, self.deadline - monotonic()))
        # Zero disables PostgreSQL statement_timeout. Never extend a shorter
        # timeout already in effect or leave settings behind on pooled sessions.
        if remaining_ms < 1:
            raise SemanticMigrationError("semantic_migration_deadline_exceeded")
        applied = connection.scalar(
            text(
                "SELECT set_config('statement_timeout', "
                "CAST(LEAST(NULLIF(CAST(setting AS bigint), 0), :ms) AS text), true) "
                "FROM pg_catalog.pg_settings "
                "WHERE name = 'statement_timeout' AND unit = 'ms'"
            ),
            {"ms": remaining_ms},
        )
        if not applied:
            raise SemanticMigrationError("semantic_migration_timeout_unavailable")
        self.check()

    @contextmanager
    def guard(self, root):
        self.check()
        with chat_index_guard(root):
            previous = self.deadline
            self.deadline = min(previous, monotonic() + _GUARD_SECONDS)
            try:
                self.check()
                yield
            finally:
                self.deadline = previous


def _snapshot(source):
    """Keep a type-sensitive comparison independent of mutable ORM metadata."""
    if len(source["id"]) > 255 or len(source["text"]) > _MAX_SOURCE_CHARS:
        raise SemanticMigrationError("semantic_migration_source_limit")
    metadata = source.get("metadata", {})
    if len(json.dumps(metadata, allow_nan=False).encode()) > _MAX_METADATA_BYTES:
        raise SemanticMigrationError("semantic_migration_metadata_limit")
    return json.dumps(source, sort_keys=True, allow_nan=False)


def _prepare_family(rag, store, provider, source, revision, budget):
    """Compute both write and verification vectors before acquiring the lock."""
    if source["kind"] == "chat":
        metadata = {key: source[key] for key in ("session_id", "user_id", "role")}
    else:
        raw = source["metadata"]
        owners, tenants = ownership_ids(raw)
        user, tenant = raw["user_id"], raw["tenant_id"]
        if (
            not (owners or tenants)
            or owners != ({str(user)} if user is not None else set())
            or tenants != ({str(tenant)} if tenant else set())
        ):
            raise SemanticMigrationError("semantic_migration_owner_invalid")
        metadata = rag._metadata_for_chroma({**raw, "node_type": source["node_type"]})
    text = source["text"]
    budget.check()
    spans = provider.chunk_spans(text, max_tokens=512)
    if not isinstance(spans, list) or not 1 <= len(spans) <= _MAX_FAMILY_SPANS:
        raise SemanticMigrationError("semantic_migration_span_limit")
    covered = 0
    for span in spans:
        if not isinstance(span, (list, tuple)) or len(span) != 3:
            raise SemanticMigrationError("semantic_migration_span_invalid")
        chunk, start, end = span
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(text)
            or end <= covered
            or chunk != text[start:end]
            or text[covered:start].strip()
        ):
            raise SemanticMigrationError("semantic_migration_span_invalid")
        covered = end
    if text[covered:].strip():
        raise SemanticMigrationError("semantic_migration_span_invalid")
    family = rag._prepare_local_family(
        provider, source["id"], text, metadata, spans, check_progress=budget.check
    )
    store._validate_write(family.vectors, family.metas)
    vectors = []
    for chunk, _, _ in spans:
        budget.check()
        vectors.append(provider(chunk))
    budget.check()
    store._validate_vectors(vectors)
    if any(
        abs(value - reference) > 1e-5
        for vector, recomputed in zip(family.vectors, vectors, strict=True)
        for value, reference in zip(vector, recomputed, strict=True)
    ):
        raise SemanticMigrationError("semantic_migration_embedding_changed")
    expected = {
        "parent_id": source["id"],
        "source_text": text,
        "spans": spans,
        "expected_metadata": {
            **metadata,
            **store.profile.record_metadata,
            "embedding_revision": revision,
        },
        "dimensions": store.profile.dimensions,
        "expected_vectors": vectors,
    }
    return family, expected


class _FamilyCollection:
    """Use a single pinned collection, bounding inventory and checking every row."""

    def __init__(self, target, family, budget):
        self.target = target
        self.budget = budget
        self.expected = {
            mid: meta.copy() for mid, meta in zip(family.ids, family.metas, strict=True)
        }

    def count(self):
        self.budget.check_time()
        count = self.target.count()
        self.budget.check_time()
        if type(count) is not int or not 0 <= count <= _MAX_INVENTORY:
            raise SemanticMigrationError("semantic_migration_inventory_limit")
        return count

    def get(self, **kwargs):
        self.budget.check_time()
        result = self.target.get(**kwargs)
        self.budget.check_time()
        if "metadatas" in kwargs["include"]:
            ids = result.get("ids") if isinstance(result, dict) else None
            metas = result.get("metadatas") if isinstance(result, dict) else None
            if (
                not isinstance(ids, list)
                or not isinstance(metas, list)
                or len(ids) != len(metas)
                or any(not isinstance(mid, str) for mid in ids)
                or len(set(ids)) != len(ids)
            ):
                raise SemanticMigrationError("semantic_migration_rows_invalid")
            for mid, meta in zip(ids, metas, strict=True):
                wanted = self.expected.get(mid)
                if (
                    wanted is None
                    or wanted != meta
                    or any(type(meta[k]) is not type(v) for k, v in wanted.items())
                ):
                    raise SemanticMigrationError("semantic_migration_metadata_mismatch")
        return result

    def preflight(self, family):
        # A selector could otherwise delete an unrelated row, or an upsert
        # could overwrite an ID that belongs to another family. Allow a retry
        # only for an exact subset of this source's prepared records.
        count = self.count()
        selected = self.get(
            where={"vector_parent_id": {"$eq": family.parent_id}},
            include=["metadatas"],
            limit=len(family.ids) + 1,
        )["ids"]
        existing = self.get(ids=family.ids, include=["metadatas"])["ids"]
        if set(existing) != set(selected) or len(existing) > count:
            raise SemanticMigrationError("semantic_migration_membership_invalid")
        if count - len(existing) + len(family.ids) > _MAX_INVENTORY:
            raise SemanticMigrationError("semantic_migration_inventory_limit")

    def delete(self, **kwargs):
        self.budget.check()
        self.target.delete(**kwargs)

    def upsert(self, **kwargs):
        self.budget.check()
        self.target.upsert(**kwargs)


class _PinnedStore(ProfiledChromaBackend):
    """Run the normal profiled replacement against the already checked UUID."""

    def __init__(self, profile, logical, collection):
        super().__init__(None, profile)
        self.logical = logical
        self.collection = collection

    def _get_collection(self, name):
        if name != self.logical:
            raise SemanticMigrationError("semantic_migration_destination_changed")
        return self.collection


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
    """Stage one retryable batch. The opaque SQL UUID does not establish parity.

    Checkpoints are published only after rechecking the final family. Model
    work happens outside the lock. Reads proving membership and all mutations
    stay serialized. Cancellation after a write still allows its verification
    within the remaining time budget, but never publishes progress.
    """
    _require_staging_prerequisites()
    budget = _Budget(cancel_event)
    budget.check()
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
        or rag._bm25_index is not None
    ):
        raise SemanticMigrationError("semantic_migration_configuration_invalid")
    store = rag._get_vector_store()
    if not isinstance(store, ProfiledChromaBackend):
        raise SemanticMigrationError("semantic_migration_configuration_invalid")
    destination = _require_managed_runtime(engine, runtime, store)
    profile_id = store.profile.profile_id
    provider = rag._embedding_provider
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
    rag.resolve_collection_name(logical)
    collection_id = store._get_collection(logical).id
    if not isinstance(collection_id, str) or not collection_id:
        raise SemanticMigrationError("semantic_migration_destination_invalid")

    def check_binding():
        budget.check_time()
        if (
            rag._get_vector_store() is not store
            or rag._embedding_provider is not provider
            or rag._bm25_index is not None
            or store.profile.profile_id != profile_id
            or rag.embedding_revision != revision
            or _installation_key(runtime) != deletion_key
            or _require_managed_runtime(engine, runtime, store) != destination
            or rag.resolve_collection_name(logical) != logical
        ):
            raise SemanticMigrationError("semantic_migration_destination_changed")
        collection = store._get_collection(logical)
        budget.check_time()
        if collection.id != collection_id:
            raise SemanticMigrationError("semantic_migration_destination_changed")
        if checkpoint is not None and checkpoint.read() != after:
            raise SemanticMigrationError("semantic_checkpoint_changed")
        return collection

    def read_source(record_id):
        budget.check_time()
        with Session(engine) as session:
            budget.bound_sql(session)
            source = _source(session, kind, record_id, deletion_key)
        budget.check_time()
        return source

    def process(record_id, *, anchor=False, publish=False):
        budget.start_family()
        check_binding()
        source = read_source(record_id)
        snapshot = _snapshot(source)
        family, expected = _prepare_family(
            rag, store, provider, source, revision, budget
        )

        def recheck():
            if _snapshot(read_source(record_id)) != snapshot:
                raise SemanticMigrationError("semantic_source_changed")
            collection = check_binding()
            budget.check()
            return collection

        with budget.guard(runtime.runtime_root):
            target = _FamilyCollection(recheck(), family, budget)
            if not anchor:
                target.preflight(family)
                recheck()
                pinned = _PinnedStore(store.profile, logical, target)
                try:
                    written = rag._write_local_family(pinned, logical, family)
                except VectorWriteError as exc:
                    if isinstance(exc.__cause__, SemanticMigrationError):
                        raise exc.__cause__ from None
                    raise
                if type(written) is not int or written != len(family.ids):
                    raise SemanticMigrationError("semantic_staging_unacknowledged")
                check_binding()
            # Inventory scans must stay serialized to detect orphaned siblings.
            verify_semantic_family(target, **expected)
            recheck()
            if publish:
                checkpoint.publish(after, record_id, before_replace=recheck)

    if resume:
        _, host, port = destination
        checkpoint = _BatchCheckpoint(
            runtime.runtime_root,
            kind,
            (deletion_key, profile_id, revision, logical, host, port, collection_id),
        )
        # Atomic read is provisional. Compare again under every mutation lock.
        after = checkpoint.read()
        if after is not None:
            process(after, anchor=True)
            cursor = str(after)

    budget.check()
    with Session(engine) as session:
        budget.bound_sql(session)
        query = session.query(entity.id).order_by(entity.id)
        if after is not None:
            query = query.filter(entity.id > after)
        ids = [row[0] for row in query.limit(limit + 1).all()]
    budget.check()
    has_more = len(ids) > limit
    ids = ids[:limit]
    for record_id in ids:
        process(record_id, publish=checkpoint is not None and record_id == ids[-1])
    if checkpoint is None:
        check_binding()
        budget.check()
    elif not ids:
        with budget.guard(runtime.runtime_root):
            check_binding()
            budget.check()
    return {
        "status": "staged_not_activated",
        "kind": kind,
        "processed": len(ids),
        "cursor": str(ids[-1]) if ids else cursor,
        "has_more": has_more,
        "profile_id": profile_id,
    }
