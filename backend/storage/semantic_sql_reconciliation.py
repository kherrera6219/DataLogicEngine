"""Read-only R-3 parity checks for quiescent, disposable fixtures only.

The caller supplies an in-memory SQL authority, a local model and an already
opened fixture collection. Nothing here obtains a runtime, stages data, changes
routing or establishes parity during concurrent writes.
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from backend.services.local_sentence_embedding import LocalSentenceEmbedding
from backend.services.rag_service import RAGService
from backend.storage.chroma_http import ChromaCollection
from backend.storage.knowledge_ownership import ownership_ids
from backend.storage.semantic_family_verification import (
    _CheckedCollectionReads,
    _bounded_inventory_count,
    _verify_family,
    verify_semantic_inventory,
)
from backend.storage.semantic_index_profile import SemanticIndexProfile
from backend.storage.semantic_sql_migration import SemanticMigrationError, _source


_MAX_SOURCES = 100
_MAX_SOURCE_CHARS = 65_536
_MAX_FAMILY_SPANS = 100
_MAX_VECTORS = 1_000


def _authority_ids(session, entity, limit):
    ids = [
        row[0] for row in session.query(entity.id).order_by(entity.id).limit(limit + 1)
    ]
    if len(ids) > limit:
        raise SemanticMigrationError("semantic_reconciliation_source_limit")
    if not ids:
        raise SemanticMigrationError("semantic_reconciliation_no_sources")
    return ids


def _metadata(source):
    if source["kind"] == "chat":
        return {key: source[key] for key in ("session_id", "user_id", "role")}
    metadata = source["metadata"]
    owners, tenants = ownership_ids(metadata)
    user, tenant = metadata["user_id"], metadata["tenant_id"]
    if (
        not (owners or tenants)
        or owners != ({str(user)} if user is not None else set())
        or tenants != ({str(tenant)} if tenant else set())
    ):
        raise SemanticMigrationError("semantic_reconciliation_owner_invalid")
    return RAGService._metadata_for_chroma(
        {**metadata, "node_type": source["node_type"]}
    )


def _source_spans(provider, text):
    spans = provider.chunk_spans(text, max_tokens=512)
    if not isinstance(spans, list) or not 1 <= len(spans) <= _MAX_FAMILY_SPANS:
        raise SemanticMigrationError("semantic_reconciliation_span_limit")
    # A provider can trim whitespace or overlap chunks, but cannot omit evidence.
    covered = 0
    for span in spans:
        if not isinstance(span, (tuple, list)) or len(span) != 3:
            raise SemanticMigrationError("semantic_reconciliation_span_invalid")
        chunk, start, end = span
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(text)
            or end <= covered
            or chunk != text[start:end]
            or text[covered:start].strip()
        ):
            raise SemanticMigrationError("semantic_reconciliation_span_invalid")
        covered = end
    if text[covered:].strip():
        raise SemanticMigrationError("semantic_reconciliation_span_invalid")
    return spans


def reconcile_semantic_sql_fixture(
    *,
    engine,
    collection,
    profile,
    provider,
    kind,
    deletion_key,
    limit=_MAX_SOURCES,
    cancel_event=None,
):
    """Check the complete selected kind or fail. A limit never selects a prefix."""
    from models import ChatMessage, IngestionChunk

    if (
        engine.dialect.name != "sqlite"
        or engine.url.database not in (None, "", ":memory:")
        or engine.url.query
        or isinstance(collection, ChromaCollection)
        or not isinstance(profile, SemanticIndexProfile)
        or not isinstance(provider, LocalSentenceEmbedding)
        or kind not in ("knowledge", "chat")
        or not isinstance(deletion_key, str)
        or not deletion_key.strip()
        or type(limit) is not int
        or not 1 <= limit <= _MAX_SOURCES
    ):
        raise SemanticMigrationError("semantic_reconciliation_configuration_invalid")
    entity = ChatMessage if kind == "chat" else IngestionChunk
    logical = (
        RAGService.COLLECTION_CHAT_HISTORY
        if kind == "chat"
        else RAGService.COLLECTION_KNOWLEDGE
    )
    profile_id = profile.profile_id
    collection_id = collection.id
    revision = f"local-minilm:{profile.manifest_sha256}:{profile.chunking_revision}"

    def check_binding():
        if cancel_event is not None and cancel_event.is_set():
            raise SemanticMigrationError("semantic_reconciliation_cancelled")
        metadata = getattr(collection, "metadata", None)
        if (
            not isinstance(metadata, dict)
            or metadata.get("dle_disposable_test_data") is not True
        ):
            raise SemanticMigrationError("semantic_disposable_test_data_required")
        if (
            not collection_id
            or collection.id != collection_id
            or profile.profile_id != profile_id
            or provider.expected_weights_sha256 != profile.weights_sha256
            or provider.expected_manifest_sha256 != profile.manifest_sha256
            or provider.dimensions != profile.dimensions
        ):
            raise SemanticMigrationError("semantic_reconciliation_binding_invalid")
        profile.validate_collection(logical, collection)

    reader = _CheckedCollectionReads(collection, check_binding)
    check_binding()
    sources = []
    families = []
    total = 0
    with Session(engine, autoflush=False) as session:
        ids = _authority_ids(session, entity, limit)
        for record_id in ids:
            check_binding()
            source = _source(session, kind, record_id, deletion_key)
            if len(source["id"]) > 255 or len(source["text"]) > _MAX_SOURCE_CHARS:
                raise SemanticMigrationError("semantic_reconciliation_source_limit")
            metadata = _metadata(source)
            spans = _source_spans(provider, source["text"])
            total += len(spans)
            if total > _MAX_VECTORS:
                raise SemanticMigrationError("semantic_reconciliation_vector_limit")
            families.append((source["id"], len(spans)))
            sources.append((source, spans, metadata))

    # The two complete ID scans bracket all family reads. Each intervening
    # lookup must match its exact IDs, rows, owner, provenance and embeddings.
    def check_inventory():
        if _bounded_inventory_count(reader) > _MAX_VECTORS:
            raise SemanticMigrationError("semantic_reconciliation_vector_limit")
        return verify_semantic_inventory(reader, families=families)

    size = check_inventory()
    for source, spans, metadata in sources:
        vectors = []
        for text, _, _ in spans:
            check_binding()
            vectors.append(provider(text))
        _verify_family(
            reader,
            parent_id=source["id"],
            source_text=source["text"],
            spans=spans,
            expected_metadata={
                **metadata,
                **profile.record_metadata,
                "embedding_revision": revision,
            },
            dimensions=profile.dimensions,
            expected_vectors=vectors,
            verified_inventory_size=size,
        )
    check_inventory()
    with Session(engine, autoflush=False) as session:
        if _authority_ids(session, entity, limit) != ids:
            raise SemanticMigrationError("semantic_reconciliation_source_changed")
        for record_id, (source, _, _) in zip(ids, sources, strict=True):
            check_binding()
            if _source(session, kind, record_id, deletion_key) != source:
                raise SemanticMigrationError("semantic_reconciliation_source_changed")
    check_binding()
    return {
        "status": "fixture_verified_not_activated",
        "kind": kind,
        "sources": len(ids),
        "vectors": size,
        "profile_id": profile_id,
    }
