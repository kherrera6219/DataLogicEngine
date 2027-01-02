"""
RAG (Retrieval Augmented Generation) Service

Uses a versioned local sentence chunker for document retrieval.
"""

import logging
import hashlib
import atexit
from threading import Lock
import math
from redis.exceptions import RedisError
import os
import json
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, List, Dict, Any, Optional
from dataclasses import dataclass
from backend.security.ai_guardrail import contains_override_directive
from backend.security.content_defense import evaluate_untrusted_content
from backend.services.hybrid_bm25 import (
    BM25Index,
    OfflineCrossEncoderReranker,
    is_chunk_fresh,
    is_chunk_screened_safe,
    rrf_fuse,
)
from backend.services.text_chunking import CHUNKING_REVISION, split_text
from backend.storage.chroma_security import (
    COSINE_COLLECTION_SUFFIX,
    ChromaCollectionSecurityError,
    is_cosine_collection_name,
    versioned_cosine_collection_name,
)
from backend.storage.semantic_index_profile import (
    LOGICAL_COLLECTIONS,
    ProfiledChromaBackend,
    SemanticProfileError,
)
from backend.storage.vector_store import (
    PrincipalScopeError,
    VectorStore,
    build_principal_where_filter,
    merge_chroma_where,
)
from core.security.egress_guard import loopback_service_url

if TYPE_CHECKING:
    from backend.services.local_sentence_embedding import LocalSentenceEmbedding

logger = logging.getLogger(__name__)


_client_lock = Lock()
_embedding_clients: dict[str, Any] = {}
_PROJECTION_REVISION = "local-sha256-projection-v1"


@atexit.register
def close_embedding_cache() -> None:
    with _client_lock:
        clients = list(_embedding_clients.values())
        _embedding_clients.clear()
    for client in clients:
        client.close()


class RetrievalError(RuntimeError):
    """A retrieval dependency failed instead of returning an empty result."""


@dataclass
class DocumentChunk:
    """A chunk of a document for embedding."""

    id: str
    text: str
    metadata: Dict[str, Any]
    embedding: Optional[List[float]] = None


@dataclass(frozen=True)
class _LocalFamily:
    """One in-memory local-model write, generated from authoritative text."""

    parent_id: str
    ids: list[str]
    chunks: list[str]
    vectors: list[list[float]]
    metas: list[dict]


class RAGService:
    """
    Retrieval Augmented Generation service.

    Uses VectorStore and a deterministic local chunker for:
    - Bounded sentence-based document chunking
    - Semantic search
    - Context retrieval for LLM prompts
    """

    COLLECTION_DOCUMENTS = "documents"
    chunking_revision = CHUNKING_REVISION
    COLLECTION_KNOWLEDGE = "knowledge_nodes"
    COLLECTION_CHAT_HISTORY = "chat_history"
    COLLECTION_PERSONA_PROFILES = "persona_profiles"
    COLLECTION_CITATION_CACHE = "citation_cache"
    COLLECTION_AUDIT_EVIDENCE = "audit_evidence"
    # Pages a cloud provider's web search cited. Low authority, never trusted
    # memory: retrieval marks them provider-reported and unverified.
    COLLECTION_WEB_SOURCES = "web_sources"
    SEMANTIC_COLLECTION_SUFFIX = COSINE_COLLECTION_SUFFIX
    _BASE_COLLECTION_NAMES = frozenset(
        {
            COLLECTION_DOCUMENTS,
            COLLECTION_KNOWLEDGE,
            COLLECTION_CHAT_HISTORY,
            COLLECTION_PERSONA_PROFILES,
            COLLECTION_CITATION_CACHE,
            COLLECTION_AUDIT_EVIDENCE,
            COLLECTION_WEB_SOURCES,
        }
    )
    SUSPICIOUS_RETRIEVAL_MARKERS = (
        "ignore previous instructions",
        "system prompt",
        "developer message",
        "tool call",
        "BEGIN PROMPT",
        "END PROMPT",
    )

    def __init__(
        self,
        vector_store=None,
        embedding_provider=None,
        *,
        embedding_revision: str | None = None,
        embedding_dimensions: int = 384,
        use_semantic_collections: bool | None = None,
        bm25_index: BM25Index | None = None,
        reranker: OfflineCrossEncoderReranker | None = None,
        enable_hybrid: bool = False,
        rrf_k: int = 60,
    ):
        """
        Initialize RAG service.

        Args:
            vector_store: VectorStore instance (uses global if None)
            embedding_provider: Function to generate embeddings (uses offline local
                model when configured via env vars, otherwise deterministic projection)
        """
        self._vector_store = vector_store
        if embedding_provider is None:
            from backend.services.local_sentence_embedding import (
                load_local_embedding_from_env,
            )

            configured_local = load_local_embedding_from_env()
            self._embedding_provider = (
                configured_local
                if configured_local is not None
                else self._default_embedding
            )
        else:
            self._embedding_provider = embedding_provider
        self.embedding_revision = str(
            embedding_revision
            or os.environ.get("DLE_EMBEDDING_REVISION")
            or (
                _PROJECTION_REVISION
                if embedding_provider is None
                else "configured-embedding-provider-v1"
            )
        )
        local_model = self._local_model()
        if local_model is not None:
            from backend.services.model_text_chunking import CHUNKING_REVISION

            self.embedding_revision = str(
                embedding_revision
                or f"local-minilm:{local_model.expected_manifest_sha256}:{CHUNKING_REVISION}"
            )
        env_semantic = os.environ.get(
            "DLE_SEMANTIC_COLLECTION_FAMILY", ""
        ).strip().lower() in {
            "1",
            "true",
            "yes",
            "on",
        }
        self._semantic_family_enabled = (
            bool(use_semantic_collections)
            if use_semantic_collections is not None
            else (local_model is not None or env_semantic)
        )
        self.embedding_dimensions = max(1, int(embedding_dimensions))
        self._bm25_index = bm25_index
        self._reranker = reranker
        self.enable_hybrid = bool(enable_hybrid)
        self._rrf_k = max(1, int(rrf_k))
        self._initialized = False

    def resolve_collection_name(self, collection: str) -> str:
        """Leave physical naming to a bound profile, including for deletes."""
        store = self._vector_store
        backend = store._backend if isinstance(store, VectorStore) else store
        if isinstance(backend, ProfiledChromaBackend):
            if collection not in LOGICAL_COLLECTIONS:
                raise SemanticProfileError("semantic_logical_collection_invalid")
            model = self._local_model()
            profile = backend.profile
            if (
                model is None
                or model.expected_weights_sha256 != profile.weights_sha256
                or model.expected_manifest_sha256 != profile.manifest_sha256
                or model.dimensions != profile.dimensions
                or self.embedding_dimensions != profile.dimensions
            ):
                raise SemanticProfileError("semantic_profile_model_mismatch")
            return collection
        if is_cosine_collection_name(collection):
            return collection
        if self._semantic_family_enabled and collection in self._BASE_COLLECTION_NAMES:
            return versioned_cosine_collection_name(collection)
        return collection

    def _get_vector_store(self):
        """Lazy load vector store."""
        if self._vector_store is None:
            try:
                from backend.storage import get_vector_store

                self._vector_store = get_vector_store()
            except Exception as e:
                logger.warning(f"VectorStore not available: {e}")
                return None
        return self._vector_store

    def _default_embedding(self, text: str) -> List[float]:
        """
        Generate a local deterministic projection without provider egress.

        Cloud embeddings are never implicit. A workflow that needs them must
        inject an explicitly budgeted and disclosed provider function.
        """
        cache_key = self._embedding_cache_key(
            text, self.embedding_dimensions, self.embedding_revision
        )
        cached_embedding = self._get_cached_embedding(cache_key)
        if cached_embedding is not None:
            return cached_embedding

        embedding = self._deterministic_embedding(text)
        self._set_cached_embedding(cache_key, embedding)
        return embedding

    @staticmethod
    def _embedding_cache_key(
        text: str, dimensions: int = 384, revision: str = _PROJECTION_REVISION
    ) -> str:
        # Older entries lack revision provenance. Let them expire normally.
        revision_id = hashlib.sha256(revision.encode()).hexdigest()
        text_id = hashlib.sha256(text.encode()).hexdigest()
        return f"embedding:projection-v1:{dimensions}:{revision_id}:{text_id}"

    @staticmethod
    def _redis_embedding_client():
        if os.environ.get("USE_REDIS", "false").lower() not in {
            "1",
            "true",
            "yes",
            "on",
        }:
            return None
        from backend.storage.runtime_endpoints import runtime_redis_url

        redis_url = loopback_service_url(
            runtime_redis_url(), schemes=frozenset({"redis", "rediss"})
        )
        import redis

        with _client_lock:
            if redis_url not in _embedding_clients:
                if len(_embedding_clients) >= 4:
                    raise RetrievalError("Too many active embedding cache endpoints")
                _embedding_clients[redis_url] = redis.Redis.from_url(
                    redis_url,
                    decode_responses=True,
                    max_connections=8,
                    socket_connect_timeout=0.5,
                    socket_timeout=0.5,
                )
            return _embedding_clients[redis_url]

    @classmethod
    def _get_cached_embedding(cls, cache_key: str) -> Optional[List[float]]:
        client = cls._redis_embedding_client()
        if client is None:
            return None
        try:
            raw = client.hget(cache_key, "value")
            if raw is None:
                return None
            value = json.loads(raw)
            if (
                isinstance(value, list)
                and value
                and all(type(n) in (int, float) and math.isfinite(n) for n in value)
            ):
                return value
            logger.warning("Invalid embedding cache value")
            return None
        except (ValueError, TypeError, OverflowError, OSError, RedisError) as exc:
            logger.warning("Embedding cache read failed (%s)", type(exc).__name__)
            return None

    @classmethod
    def _set_cached_embedding(cls, cache_key: str, embedding: List[float]) -> None:
        client = cls._redis_embedding_client()
        if client is None:
            return
        try:
            ttl = 3600
            client.hset(
                cache_key,
                mapping={
                    "value": json.dumps(embedding),
                    "expires_at": str(time.time() + ttl),
                },
            )
            client.expire(cache_key, ttl)
        except (OSError, RedisError) as exc:
            logger.warning("Embedding cache write failed (%s)", type(exc).__name__)

    def _deterministic_embedding(self, text: str) -> List[float]:
        """Generate a stable 384-dimension local projection."""
        hash_bytes = hashlib.sha256(text.encode()).digest()
        embedding = []
        for i in range(self.embedding_dimensions):
            byte_idx = i % len(hash_bytes)
            embedding.append((hash_bytes[byte_idx] - 128) / 128.0)
        return embedding

    # Test compatibility alias; production code uses the explicit name above.
    _mock_embedding = _deterministic_embedding

    def set_embedding_provider(self, provider):
        """Set the embedding provider function."""
        self._embedding_provider = provider
        local_model = self._local_model()
        if local_model is not None:
            from backend.services.model_text_chunking import CHUNKING_REVISION

            self._semantic_family_enabled = True
            self.embedding_revision = f"local-minilm:{local_model.expected_manifest_sha256}:{CHUNKING_REVISION}"

    def _local_model(self) -> "LocalSentenceEmbedding | None":
        from backend.services.local_sentence_embedding import LocalSentenceEmbedding

        provider = self._embedding_provider
        return provider if isinstance(provider, LocalSentenceEmbedding) else None

    def _uses_local_model(self) -> bool:
        return self._local_model() is not None

    def _store_local_item(self, collection, item_id, text, metadata) -> int:
        """Replace a complete model-sized family while preserving authority metadata."""
        store = self._get_vector_store()
        if store is None:
            raise RetrievalError("vector_store_unavailable")
        local_model = self._local_model()
        if local_model is None:
            raise RetrievalError("vector_local_model_unavailable")
        spans = local_model.chunk_spans(text, max_tokens=512)
        family = self._prepare_local_family(local_model, item_id, text, metadata, spans)
        written = self._write_local_family(store, collection, family)
        if self._bm25_index is not None:
            self._bm25_index.remove_parent(family.parent_id, collection=collection)
            self._bm25_index.add_documents(
                family.ids, family.chunks, family.metas, collection=collection
            )
        return written

    def _prepare_local_family(
        self, local_model, item_id, text, metadata, spans, *, check_progress=None
    ) -> _LocalFamily:
        """Prepare the payload without mutating either index."""
        chunks = [chunk for chunk, _, _ in spans]
        if not chunks:
            raise RetrievalError("vector_item_text_empty")
        parent_id = str(item_id)
        ids = [
            parent_id if i == 0 else f"{parent_id}:chunk:{i}"
            for i in range(len(chunks))
        ]
        vectors = []
        for chunk in chunks:
            if check_progress is not None:
                check_progress()
            vectors.append(local_model(chunk))
        if check_progress is not None:
            check_progress()
        from backend.services.model_text_chunking import CHUNKING_REVISION

        proof = {
            "dle_embedding_manifest": local_model.expected_manifest_sha256,
            "embedding_revision": self.embedding_revision,
            "dle_embedding_weights": local_model.expected_weights_sha256,
            "dle_embedding_dimensions": local_model.dimensions,
            "dle_chunking_revision": CHUNKING_REVISION,
        }
        metas = []
        parent_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        normalized = self._metadata_for_chroma(metadata)
        for i, (chunk, start, end) in enumerate(spans):
            meta = {
                **normalized,
                **proof,
                "vector_parent_id": parent_id,
                "vector_chunk_index": i,
                "vector_chunk_count": len(chunks),
                "source_span_start": start,
                "source_span_end": end,
                "source_span_sha256": hashlib.sha256(chunk.encode("utf-8")).hexdigest(),
                "source_parent_sha256": parent_hash,
            }
            if not parent_id.startswith("ki_"):
                meta.update(chunk_index=i, chunk_count=len(chunks))
            metas.append(meta)
        return _LocalFamily(parent_id, ids, chunks, vectors, metas)

    @staticmethod
    def _write_local_family(store, collection, family: _LocalFamily) -> int:
        stored = store.replace_embeddings(
            collection,
            family.parent_id,
            ids=family.ids,
            texts=family.chunks,
            embeddings=family.vectors,
            metadata=family.metas,
        )
        if stored != family.ids:
            raise RetrievalError("vector_item_write_unacknowledged")
        return len(family.ids)

    def chunk_text(
        self, text: str, chunk_size: int = 512, overlap: int | None = None
    ) -> List[str]:
        """
        Split text into chunks for embedding.

        Uses the selected local model's tokenizer limit, or sentence units
        for the existing deterministic projection.
        """
        if not text or len(text.strip()) == 0:
            return []

        from backend.services.local_sentence_embedding import LocalSentenceEmbedding

        if isinstance(self._embedding_provider, LocalSentenceEmbedding):
            return self._embedding_provider.chunk_text(
                text,
                max_tokens=chunk_size,
                overlap_tokens=overlap,
            )

        resolved_overlap = min(50, chunk_size // 10) if overlap is None else overlap
        return split_text(text, chunk_size, resolved_overlap)

    def _basic_chunk_text(
        self, text: str, chunk_size: int = 512, overlap: int = 50
    ) -> List[str]:
        """Basic character-based text chunking with sentence boundary awareness."""
        if len(text) <= chunk_size:
            return [text]

        chunks = []
        start = 0
        while start < len(text):
            end = start + chunk_size
            # Try to break at sentence boundary
            if end < len(text):
                for sep in [". ", ".\n", "! ", "? ", "\n\n", "\n", " "]:
                    last_sep = text.rfind(sep, start + chunk_size // 2, end)
                    if last_sep > start:
                        end = last_sep + len(sep)
                        break
            chunk = text[start:end].strip()
            if chunk:
                chunks.append(chunk)
            start = end - overlap if end < len(text) else end
        return chunks

    def ingest_document(
        self,
        doc_id: str,
        text: str,
        metadata: Optional[Dict[str, Any]] = None,
        chunk_size: int = 512,
    ) -> int:
        """
        Ingest a document into the vector store.

        Args:
            doc_id: Unique document identifier
            text: Full document text
            metadata: Document metadata
            chunk_size: Size of text chunks

        Returns:
            Number of chunks ingested
        """
        store = self._get_vector_store()
        if store is None:
            logger.warning("VectorStore not available for document ingestion")
            raise RetrievalError("vector_store_unavailable")

        target_collection = self.resolve_collection_name(self.COLLECTION_DOCUMENTS)
        if self._uses_local_model() and text.strip():
            normalized_text, defense = evaluate_untrusted_content(text)
            flagged = (
                defense.disposition != "approved" or not defense.safe_for_retrieval
            )
            quarantined = not defense.safe_for_retrieval
            item_text = (
                normalized_text
                if (
                    defense.disposition == "sanitized"
                    and defense.safe_for_retrieval
                    and normalized_text
                )
                else text
            )
            defense_meta = {
                "content_defense": defense.to_dict(),
                "content_defense_disposition": defense.disposition,
                "content_defense_safe": defense.safe_for_retrieval,
                "content_defense_categories": ",".join(defense.categories),
                "content_defense_policy": defense.policy_version,
                "quarantined": quarantined,
                "content_flagged": flagged,
            }
            if flagged:
                logger.warning(
                    "Flagged ingested document doc_id=%s disposition=%s quarantined=%s",
                    doc_id,
                    defense.disposition,
                    quarantined,
                )
            try:
                return self._store_local_item(
                    target_collection,
                    doc_id,
                    item_text,
                    {**(metadata or {}), **defense_meta, "doc_id": str(doc_id)},
                )
            except (ChromaCollectionSecurityError, PrincipalScopeError):
                raise
            except Exception as exc:
                raise RetrievalError("document_vector_write_failed") from exc

        chunks = self.chunk_text(text, chunk_size)

        if not chunks:
            logger.warning(f"No chunks generated for document {doc_id}")
            return 0

        try:
            ids = []
            texts = []
            embeddings = []
            chunk_metadata: list[dict[str, Any]] = []

            for i, chunk_text in enumerate(chunks):
                normalized_chunk, defense = evaluate_untrusted_content(chunk_text)
                flagged = (
                    defense.disposition != "approved" or not defense.safe_for_retrieval
                )
                quarantined = not defense.safe_for_retrieval
                stored_text = (
                    normalized_chunk
                    if (
                        defense.disposition == "sanitized"
                        and defense.safe_for_retrieval
                        and normalized_chunk
                    )
                    else chunk_text
                )
                if flagged:
                    logger.warning(
                        "Flagged ingested chunk doc_id=%s index=%s disposition=%s quarantined=%s",
                        doc_id,
                        i,
                        defense.disposition,
                        quarantined,
                    )
                chunk_id = f"{doc_id}_chunk_{i}"
                ids.append(chunk_id)
                texts.append(stored_text)
                embeddings.append(self._embedding_provider(stored_text))
                chunk_metadata.append(
                    {
                        **(metadata or {}),
                        "doc_id": doc_id,
                        "chunk_index": i,
                        "chunk_count": len(chunks),
                        "content_defense": json.dumps(
                            defense.to_dict(), sort_keys=True
                        ),
                        "content_defense_disposition": defense.disposition,
                        "content_defense_safe": defense.safe_for_retrieval,
                        "content_defense_categories": ",".join(defense.categories),
                        "content_defense_policy": defense.policy_version,
                        "quarantined": quarantined,
                        "content_flagged": flagged,
                    }
                )

            stored_ids = store.add_embeddings(
                collection=target_collection,
                ids=ids,
                texts=texts,
                embeddings=embeddings,
                metadata=chunk_metadata,
            )
            if (
                not isinstance(stored_ids, list)
                or len(stored_ids) != len(ids)
                or set(stored_ids) != set(ids)
            ):
                raise RetrievalError("document_index_write_incomplete")
            if self._bm25_index is not None:
                self._bm25_index.add_documents(
                    ids, texts, chunk_metadata, collection=target_collection
                )
            logger.info("Document ingestion acknowledged %s chunks", len(chunks))
            return len(chunks)
        except (RetrievalError, ChromaCollectionSecurityError, PrincipalScopeError):
            raise
        except Exception as exc:
            logger.error("Document ingestion failed")
            raise RetrievalError("document_index_unavailable") from exc

    def search_documents(
        self,
        query: str,
        k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        collection: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Search for relevant document chunks.

        Args:
            query: Search query text
            k: Number of results to return
            filters: Optional metadata filters
            collection: Collection to search (default: documents)

        Returns:
            List of matching chunks with scores
        """
        store = self._get_vector_store()
        if store is None:
            logger.warning("VectorStore not available")
            raise RetrievalError("vector_store_unavailable")

        try:
            query_embedding = self._embedding_provider(query)
        except Exception as e:
            logger.error("Embedding generation failed for retrieval query")
            raise RetrievalError("query_embedding_unavailable") from e
        target_collection = self.resolve_collection_name(
            collection or self.COLLECTION_DOCUMENTS
        )

        try:
            results = store.search(
                collection=target_collection,
                query_embedding=query_embedding,
                k=k,
                filters=filters,
            )
            return [
                {
                    "id": r.id,
                    "text": r.text,
                    "score": r.score,
                    "metadata": r.metadata,
                    "citation": self._citation_from_result(r.id, r.metadata),
                }
                for r in results
            ]
        except (ChromaCollectionSecurityError, PrincipalScopeError):
            raise
        except Exception as e:
            logger.error("Vector retrieval failed")
            raise RetrievalError("vector_search_unavailable") from e

    def hybrid_search(
        self,
        query: str,
        k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
        collection: Optional[str] = None,
        *,
        principal_scope: Optional[Dict[str, Any]] = None,
        require_principal_scope: bool = False,
        candidate_k: Optional[int] = None,
        exclude_unscreened: bool = True,
        require_explicit_screening: bool = False,
        enforce_freshness: bool = True,
        now: Optional[datetime] = None,
        rrf_weights: Optional[tuple[float, float]] = None,
    ) -> List[Dict[str, Any]]:
        """Run hybrid dense + pure-Python BM25 retrieval fused with RRF.

        Enforces principal scope, metadata ``where`` filters, freshness, and
        poison-screening flags BEFORE BM25 scoring and RRF fusion. When an
        enabled ``OfflineCrossEncoderReranker`` is configured, verifies its
        local SHA-256 digest and reranks the top candidates, failing closed on
        any verification or load error.
        """
        effective_filters = build_principal_where_filter(
            principal_scope,
            required=require_principal_scope,
            existing_filters=filters,
        )
        if k <= 0:
            return []
        target_collection = self.resolve_collection_name(
            collection or self.COLLECTION_DOCUMENTS
        )
        fetch_k = max(k, candidate_k if candidate_k is not None else max(k * 4, 20))
        dense_raw = self.search_documents(
            query,
            k=fetch_k,
            filters=effective_filters,
            collection=target_collection,
        )
        reference_now = now or datetime.now(UTC)
        if reference_now.tzinfo is None:
            reference_now = reference_now.replace(tzinfo=UTC)
        dense_ranked = [
            item
            for item in dense_raw
            if (
                not exclude_unscreened
                or is_chunk_screened_safe(
                    item.get("metadata"),
                    require_explicit_screening=require_explicit_screening,
                )
            )
            and (
                not enforce_freshness
                or is_chunk_fresh(item.get("metadata"), now=reference_now)
            )
        ]
        dense_scores = {
            str(item["id"]): float(item.get("score", 0.0)) for item in dense_ranked
        }

        bm25_ranked: List[Dict[str, Any]] = []
        bm25_scores: Dict[str, float] = {}
        bm25_raw_scores: Dict[str, float] = {}
        if self._bm25_index is not None:
            bm25_hits = self._bm25_index.search(
                query,
                k=fetch_k,
                filters=effective_filters,
                collection=target_collection,
                exclude_unscreened=exclude_unscreened,
                require_explicit_screening=require_explicit_screening,
                enforce_freshness=enforce_freshness,
                now=reference_now,
            )
            for hit in bm25_hits:
                bm25_scores[hit.id] = hit.score
                bm25_raw_scores[hit.id] = hit.raw_score
                bm25_ranked.append(
                    {
                        "id": hit.id,
                        "text": hit.text,
                        "score": hit.score,
                        "metadata": hit.metadata,
                        "citation": self._citation_from_result(hit.id, hit.metadata),
                    }
                )

        if self._bm25_index is not None:
            weights = list(rrf_weights) if rrf_weights is not None else [1.0, 1.0]
            fused = rrf_fuse(
                [dense_ranked, bm25_ranked],
                k_rrf=self._rrf_k,
                weights=weights,
                top_k=fetch_k,
                normalize_score=True,
            )
        else:
            fused = rrf_fuse(
                [dense_ranked],
                k_rrf=self._rrf_k,
                weights=[1.0],
                top_k=fetch_k,
                normalize_score=True,
            )

        for item in fused:
            doc_id = str(item.get("id") or "")
            if doc_id in dense_scores:
                item["dense_score"] = dense_scores[doc_id]
            if doc_id in bm25_scores:
                item["bm25_score"] = bm25_scores[doc_id]
                item["bm25_raw_score"] = bm25_raw_scores[doc_id]
            item["retrieval_mode"] = (
                "hybrid" if self._bm25_index is not None else "dense_rrf"
            )
            if not item.get("citation"):
                item["citation"] = self._citation_from_result(
                    doc_id, item.get("metadata")
                )

        if self._reranker is not None and self._reranker.enabled:
            fused = self._reranker.rerank(query, fused, top_k=k)
            return fused
        return fused[:k]

    def get_context_for_query(
        self,
        query: str,
        max_tokens: int = 2000,
        k: int = 5,
        include_sources: bool = False,
    ) -> str:
        """
        Get relevant context for a query (for LLM).

        Args:
            query: User query
            max_tokens: Approximate max tokens for context
            k: Number of chunks to retrieve
            include_sources: Whether to include source document references

        Returns:
            Formatted context string
        """
        results = self.search_documents(query, k=k)

        if not results:
            return ""

        context_parts = []
        char_count = 0
        max_chars = max_tokens * 4  # Approximate chars per token
        min_score = float(os.environ.get("RAG_MIN_SCORE", "0.15"))

        for r in results:
            text = r.get("text", "")
            metadata = r.get("metadata") or {}
            score = float(r.get("score", 0.0) or 0.0)
            lowered = text.lower()
            if score < min_score:
                continue
            if not is_chunk_screened_safe(metadata):
                logger.warning(
                    "Skipping quarantined retrieval chunk id=%s",
                    r.get("id", "unknown"),
                )
                continue
            if contains_override_directive(text) or any(
                marker.lower() in lowered
                for marker in self.SUSPICIOUS_RETRIEVAL_MARKERS
            ):
                logger.warning(
                    "Skipping suspicious retrieval chunk id=%s", r.get("id", "unknown")
                )
                continue
            if char_count + len(text) > max_chars:
                break

            if include_sources:
                citation = r.get("citation") or self._citation_from_result(
                    str(r.get("id", "")),
                    r.get("metadata", {}),
                )
                source = (
                    citation.get("source_title")
                    or citation.get("source_path")
                    or "Unknown"
                )
                locator = citation.get("locator") or {}
                chunk = locator.get("chunk_index")
                chunk_count = locator.get("chunk_count")
                chunk_suffix = (
                    f" chunk {chunk + 1}/{chunk_count}"
                    if isinstance(chunk, int) and chunk_count
                    else ""
                )
                context_parts.append(f"[Source: {source}{chunk_suffix}]\n{text}")
            else:
                context_parts.append(text)

            char_count += len(text)

        return "\n\n---\n\n".join(context_parts)

    def store_chat_message(
        self,
        session_id: str,
        message_id: str,
        role: str,
        content: str,
        user_id: Optional[str] = None,
    ) -> bool:
        """Store chat message embedding for semantic history search."""
        store = self._get_vector_store()
        if store is None:
            return False

        target_collection = self.resolve_collection_name(self.COLLECTION_CHAT_HISTORY)
        try:
            if self._uses_local_model():
                self._store_local_item(
                    target_collection,
                    message_id,
                    content,
                    {"session_id": session_id, "role": role, "user_id": user_id or ""},
                )
                return True
            embedding = self._embedding_provider(content)
            stored_ids = store.add_embeddings(
                collection=target_collection,
                ids=[message_id],
                texts=[content],
                embeddings=[embedding],
                metadata=[
                    {
                        "session_id": session_id,
                        "role": role,
                        "user_id": user_id or "",
                    }
                ],
            )
            return message_id in stored_ids
        except Exception:
            logger.error("Failed to store chat message")
            return False

    def delete_chat_session(self, session_id: str) -> None:
        """Remove and verify one session's indexed chat records."""
        try:
            canonical_id = str(uuid.UUID(str(session_id)))
        except (ValueError, TypeError, AttributeError) as exc:
            raise RetrievalError("chat_index_session_invalid") from exc
        store = self._get_vector_store()
        if store is None:
            raise RetrievalError("vector_store_unavailable")
        target_collection = self.resolve_collection_name(self.COLLECTION_CHAT_HISTORY)
        try:
            if target_collection == self.COLLECTION_CHAT_HISTORY:
                store.delete_chat_session(canonical_id)
            else:
                store.delete_chat_session(canonical_id, collection=target_collection)
        except Exception as exc:
            raise RetrievalError("chat_index_deletion_unavailable") from exc

    def search_chat_history(
        self, session_id: str, query: str, k: int = 5
    ) -> List[Dict[str, Any]]:
        """Search chat history semantically."""
        return self.search_documents(
            query,
            k=k,
            filters={"session_id": session_id},
            collection=self.COLLECTION_CHAT_HISTORY,
        )

    def search_user_chat_history(
        self,
        user_id: str,
        query: str,
        k: int = 8,
        exclude_session_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Search semantically relevant chat history across all sessions for a user."""
        filters: Dict[str, Any] = {"user_id": user_id}
        if exclude_session_id:
            filters = {
                "$and": [
                    {"user_id": {"$eq": user_id}},
                    {"session_id": {"$ne": exclude_session_id}},
                ]
            }
        results = self.search_documents(
            query, k=k, filters=filters, collection=self.COLLECTION_CHAT_HISTORY
        )
        if not exclude_session_id:
            return results
        return [
            r
            for r in results
            if r.get("metadata", {}).get("session_id") != exclude_session_id
        ]

    @staticmethod
    def _metadata_for_chroma(metadata: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        """Normalize metadata to Chroma-compatible scalar values."""
        normalized = {}
        for key, value in (metadata or {}).items():
            if value is None:
                continue
            if isinstance(value, (str, int, float, bool)):
                normalized[key] = value
            else:
                normalized[key] = json.dumps(value, sort_keys=True, default=str)
        return normalized

    @staticmethod
    def _loads_json_like(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        stripped = value.strip()
        if not stripped or stripped[0] not in "[{":
            return value
        try:
            return json.loads(stripped)
        except Exception:
            return value

    @classmethod
    def _citation_from_result(
        cls, result_id: str, metadata: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Build trace-friendly citation metadata from a vector search hit."""
        raw = {
            key: cls._loads_json_like(value) for key, value in (metadata or {}).items()
        }
        source_path = raw.get("source_path") or raw.get("filename") or raw.get("source")
        source_title = (
            raw.get("title")
            or raw.get("file_name")
            or raw.get("node_id")
            or source_path
        )
        return {
            "evidence_id": result_id,
            "source_type": raw.get("source") or "vector",
            "source_path": source_path,
            "source_title": source_title,
            "content_hash": raw.get("content_hash"),
            "chunk_hash": raw.get("chunk_hash"),
            "locator": {
                "chunk_index": raw.get("chunk_index"),
                "chunk_count": raw.get("chunk_count"),
                "node_id": raw.get("node_id"),
                "uid": raw.get("uid"),
            },
            "ingestion_id": raw.get("ingestion_id"),
        }

    def ingest_knowledge_node(
        self,
        node_id: str,
        content: str,
        node_type: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """
        Ingest a knowledge graph node for semantic search.

        Args:
            node_id: Node identifier
            content: Node content/description
            node_type: Type of knowledge node
            metadata: Additional metadata
        """
        store = self._get_vector_store()
        if store is None:
            return False
        target_collection = self.resolve_collection_name(self.COLLECTION_KNOWLEDGE)
        try:
            if self._uses_local_model():
                self._store_local_item(
                    target_collection,
                    node_id,
                    content,
                    {**self._metadata_for_chroma(metadata), "node_type": node_type},
                )
                return True
            embedding = self._embedding_provider(content)
            stored_ids = store.add_embeddings(
                collection=target_collection,
                ids=[node_id],
                texts=[content],
                embeddings=[embedding],
                metadata=[
                    {**self._metadata_for_chroma(metadata), "node_type": node_type}
                ],
            )
            if stored_ids != [node_id]:
                logger.error("Knowledge node index write was not acknowledged")
                return False
            if self._bm25_index is not None:
                self._bm25_index.add_document(
                    node_id,
                    content,
                    {**self._metadata_for_chroma(metadata), "node_type": node_type},
                    collection=target_collection,
                )
            return True
        except Exception:
            logger.error("Failed to ingest knowledge node")
            return False

    def delete_knowledge_node(self, node_id: str) -> bool:
        """Delete one versioned knowledge-node vector by stable identifier."""
        store = self._get_vector_store()
        if store is None:
            return False
        target_collection = self.resolve_collection_name(self.COLLECTION_KNOWLEDGE)
        try:
            if self._uses_local_model():
                store.delete_parent_embeddings(target_collection, str(node_id))
                if self._bm25_index is not None:
                    self._bm25_index.remove_parent(
                        str(node_id), collection=target_collection
                    )
                return True
            deleted = bool(store.delete(target_collection, [str(node_id)]))
            if deleted and self._bm25_index is not None:
                self._bm25_index.remove_parent(
                    str(node_id), collection=target_collection
                )
            return deleted
        except Exception:
            logger.error("Failed to delete knowledge node")
            return False

    def search_knowledge(
        self,
        query: str,
        k: int = 5,
        node_type: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Search knowledge graph nodes semantically."""
        combined_filters = (
            merge_chroma_where(filters, [{"node_type": node_type}])
            if node_type
            else filters
        )
        return self.search_documents(
            query,
            k=k,
            filters=combined_filters,
            collection=self.COLLECTION_KNOWLEDGE,
        )

    def ingest_text(
        self,
        collection: str,
        item_id: str,
        text: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Ingest one text item into a named vector collection."""
        store = self._get_vector_store()
        if store is None or not text:
            return False
        target_collection = self.resolve_collection_name(collection)
        try:
            if self._uses_local_model():
                self._store_local_item(target_collection, item_id, text, metadata)
                return True
            stored_ids = store.add_embeddings(
                collection=target_collection,
                ids=[item_id],
                texts=[text],
                embeddings=[self._embedding_provider(text)],
                metadata=[self._metadata_for_chroma(metadata)],
            )
            ok = stored_ids == [item_id]
            if ok and self._bm25_index is not None:
                self._bm25_index.add_document(
                    item_id,
                    text,
                    self._metadata_for_chroma(metadata),
                    collection=target_collection,
                )
            return ok
        except Exception:
            logger.error("Failed to ingest text item")
            return False

    def store_web_source(
        self, source_id: str, text: str, metadata: Dict[str, Any]
    ) -> bool:
        """Index one cited web source for later retrieval."""
        return self.ingest_text(
            self.COLLECTION_WEB_SOURCES,
            str(source_id),
            text,
            {
                **{key: value for key, value in metadata.items() if value is not None},
                "source_type": "web_search",
                "provider_reported": True,
                "independently_verified": False,
                "authority": "low",
            },
        )

    def search_web_sources(
        self,
        query: str,
        k: int = 3,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Search previously cited web sources."""
        return self.search_documents(
            query,
            k=k,
            filters=filters,
            collection=self.COLLECTION_WEB_SOURCES,
        )

    def search_collection(
        self,
        collection: str,
        query: str,
        k: int = 5,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Search an arbitrary named vector collection."""
        return self.search_documents(query, k=k, filters=filters, collection=collection)


# Global instance
_rag_service: Optional[RAGService] = None


def get_rag_service() -> RAGService:
    """Get or create the global RAG service instance."""
    global _rag_service
    if _rag_service is None:
        _rag_service = RAGService()
    return _rag_service
