"""
Vector Store for DataLogicEngine.

Provides unified interface for vector/embedding storage with support for:
- Local supervised ChromaDB Rust service through a restricted HTTP client
- Cloud: Pinecone, Qdrant, Weaviate
"""

import inspect
import logging
import math
from typing import List, Dict, Any, Optional, cast
from dataclasses import dataclass, field
from abc import ABC, abstractmethod

from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.chroma_security import (
    COSINE_HNSW_CONFIGURATION,
    ChromaCollectionSecurityError,
    extract_collection_space,
    is_cosine_collection_name,
    safe_get_collection,
    safe_get_or_create_collection,
    validate_collection_configuration,
)
from core.security.egress_guard import EgressDenied

logger = logging.getLogger(__name__)


class VectorSearchError(RuntimeError):
    """A vector query failed rather than successfully returning no matches."""


class VectorDeleteError(RuntimeError):
    """A vector deletion failed or could not be verified."""


class VectorWriteError(RuntimeError):
    """A vector replacement failed or could not be verified."""


class VectorStatsError(RuntimeError):
    """Collection statistics could not be retrieved."""


class PrincipalScopeError(ValueError):
    """A principal-scoped vector query lacked valid principal scope filters."""


_PRINCIPAL_FILTER_KEYS = ("user_id", "tenant_id", "principal_id")


def _extract_filter_keys(where: Optional[Dict[str, Any]]) -> set[str]:
    if not isinstance(where, dict):
        return set()
    keys: set[str] = set()
    for key, value in where.items():
        if key in {"$and", "$or"} and isinstance(value, list):
            for nested in value:
                if isinstance(nested, dict):
                    keys.update(_extract_filter_keys(nested))
        elif not str(key).startswith("$"):
            if value is not None and value != "":
                keys.add(str(key))
    return keys


def merge_chroma_where(
    base_filters: Optional[Dict[str, Any]],
    extra_clauses: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Combine Chroma ``where`` predicates with ``$and`` for pre-top-k filtering."""
    clauses: List[Dict[str, Any]] = []
    if base_filters:
        if (
            isinstance(base_filters, dict)
            and "$and" in base_filters
            and len(base_filters) == 1
            and isinstance(base_filters["$and"], list)
        ):
            clauses.extend(
                item for item in base_filters["$and"] if isinstance(item, dict) and item
            )
        else:
            clauses.append(base_filters)
    for clause in extra_clauses:
        if isinstance(clause, dict) and clause:
            clauses.append(clause)
    if not clauses:
        return None
    if len(clauses) == 1:
        return clauses[0]
    return {"$and": clauses}


def build_principal_where_filter(
    principal_scope: Optional[Dict[str, Any]],
    *,
    required: bool = False,
    existing_filters: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Build a Chroma ``where`` filter from principal scope metadata.

    Fails closed with ``PrincipalScopeError`` when ``required=True`` and no
    valid principal identifier is present in either ``principal_scope`` or
    ``existing_filters``.
    """
    clauses: List[Dict[str, Any]] = []
    if principal_scope is not None:
        if not isinstance(principal_scope, dict):
            raise PrincipalScopeError("principal_scope_invalid")
        for key in _PRINCIPAL_FILTER_KEYS:
            value = principal_scope.get(key)
            if value is None:
                continue
            if isinstance(value, bool):
                raise PrincipalScopeError("principal_scope_invalid")
            if isinstance(value, str):
                cleaned = value.strip()
                if not cleaned:
                    continue
                clauses.append({key: {"$eq": cleaned}})
            elif isinstance(value, (int, float)):
                normalized_value: Any = str(value) if key == "user_id" else value
                clauses.append({key: {"$eq": normalized_value}})
            else:
                raise PrincipalScopeError("principal_scope_invalid")
    if required and not clauses:
        present = _extract_filter_keys(existing_filters)
        if not (present & set(_PRINCIPAL_FILTER_KEYS)):
            raise PrincipalScopeError("principal_scope_required")
    return merge_chroma_where(existing_filters, clauses)


@dataclass
class SearchResult:
    """Result from vector search."""

    id: str
    score: float
    text: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None


class VectorBackend(ABC):
    """Abstract base class for vector storage backends."""

    @abstractmethod
    def add_embeddings(
        self,
        collection: str,
        ids: List[str],
        texts: List[str],
        embeddings: List[List[float]],
        metadata: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Add embeddings to the store."""
        pass

    @abstractmethod
    def search(
        self,
        collection: str,
        query_embedding: List[float],
        k: int = 10,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[SearchResult]:
        """Search for similar vectors."""
        pass

    @abstractmethod
    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete vectors by ID."""
        pass

    @abstractmethod
    def get_collection_stats(self, collection: str) -> Dict[str, Any]:
        """Get statistics about a collection."""
        pass

    @abstractmethod
    def list_collection_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for all required collections."""
        pass

    @abstractmethod
    def create_collection(self, collection: str, dimension: int = 1536) -> bool:
        """Create a new collection."""
        pass

    @abstractmethod
    def delete_collection(self, collection: str) -> bool:
        """Delete a collection."""
        pass


class ChromaDBBackend(VectorBackend):
    """Vector backend for the supervised app-owned Chroma Rust service."""

    def __init__(
        self,
        persist_directory: str = "./databases/chroma",
        *,
        host: Optional[str] = None,
        port: Optional[int] = None,
        distance_metric: Optional[str] = None,
        require_principal_scope: bool = False,
    ):
        self.persist_directory = persist_directory
        self.host = host
        self.port = port
        self.distance_metric = (
            str(distance_metric).strip().lower() if distance_metric else None
        )
        self.require_principal_scope = bool(require_principal_scope)
        self._client = None
        self._collections: Dict[str, Any] = {}

    @property
    def client(self):
        """Lazily connect through the restricted vector-only HTTP contract."""
        if self._client is None:
            if self.port is None:
                raise RuntimeError("supervisor_owned_chroma_service_required")
            self._client = ChromaHttpClient(
                host=self.host or "127.0.0.1",
                port=self.port,
            )
            self._client.heartbeat()
            logger.info("Connected to supervisor-owned ChromaDB Rust service")
        return self._client

    def _expected_space_for(self, name: str) -> Optional[str]:
        if is_cosine_collection_name(name):
            return "cosine"
        return self.distance_metric

    def _get_collection(self, name: str):
        """Get or create a collection with explicit distance-metric validation."""
        expected_space = self._expected_space_for(name)
        if name not in self._collections:
            if expected_space == "cosine":
                self._collections[name] = safe_get_or_create_collection(
                    self.client,
                    name=name,
                    metadata={"dle_distance_metric": "cosine"},
                    configuration=COSINE_HNSW_CONFIGURATION,
                )
            else:
                self._collections[name] = safe_get_or_create_collection(
                    self.client,
                    name=name,
                )
        collection = self._collections[name]
        return validate_collection_configuration(
            collection, expected_space=expected_space
        )

    def add_embeddings(
        self,
        collection: str,
        ids: List[str],
        texts: List[str],
        embeddings: List[List[float]],
        metadata: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Add embeddings to ChromaDB."""
        try:
            coll = self._get_collection(collection)
            write = getattr(coll, "upsert", coll.add)
            write(
                ids=ids,
                documents=texts,
                embeddings=embeddings,
                metadatas=metadata or [{}] * len(ids),
            )
            logger.debug(f"Added {len(ids)} embeddings to collection {collection}")
            return ids
        except ChromaCollectionSecurityError:
            raise
        except Exception as exc:
            logger.error("Failed to add embeddings")
            raise VectorWriteError("vector_add_unavailable") from exc

    def search(
        self,
        collection: str,
        query_embedding: List[float],
        k: int = 10,
        filters: Optional[Dict[str, Any]] = None,
        *,
        principal_scope: Optional[Dict[str, Any]] = None,
        require_principal_scope: Optional[bool] = None,
    ) -> List[SearchResult]:
        """Search for similar vectors in ChromaDB with pre-top-k principal filtering."""
        must_scope = (
            self.require_principal_scope
            if require_principal_scope is None
            else bool(require_principal_scope)
        )
        where_clause = build_principal_where_filter(
            principal_scope,
            required=must_scope,
            existing_filters=filters,
        )
        try:
            coll = self._get_collection(collection)
            expected_space = self._expected_space_for(collection)
            actual_space = extract_collection_space(coll)
            if expected_space is not None and actual_space is not None:
                validate_collection_configuration(coll, expected_space=expected_space)

            results = coll.query(
                query_embeddings=[query_embedding],
                n_results=k,
                where=where_clause,
                include=["documents", "metadatas", "distances"],
            )

            search_results = []
            use_cosine = expected_space == "cosine" or actual_space == "cosine"
            if results and results["ids"] and results["ids"][0]:
                distances = (
                    results["distances"][0] if results.get("distances") else None
                )
                documents = (
                    results["documents"][0] if results.get("documents") else None
                )
                metadatas = (
                    results["metadatas"][0] if results.get("metadatas") else None
                )
                for i, id_ in enumerate(results["ids"][0]):
                    raw_distance = distances[i] if distances else 0.0
                    if isinstance(raw_distance, bool) or not isinstance(
                        raw_distance, (int, float)
                    ):
                        raise VectorSearchError("vector_distance_invalid")
                    distance = float(raw_distance)
                    if not math.isfinite(distance):
                        raise VectorSearchError("vector_distance_invalid")
                    score = (
                        max(0.0, min(1.0, 1.0 - distance))
                        if use_cosine
                        else 1.0 - distance
                    )
                    search_results.append(
                        SearchResult(
                            id=id_,
                            score=score,
                            text=documents[i] if documents else None,
                            metadata=metadatas[i] if metadatas else {},
                        )
                    )

            return search_results
        except (ChromaCollectionSecurityError, PrincipalScopeError, VectorSearchError):
            raise
        except Exception as exc:
            logger.error("Vector search failed")
            raise VectorSearchError("vector_search_unavailable") from exc

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete vectors from ChromaDB."""
        try:
            coll = self._get_collection(collection)
            coll.delete(ids=ids)
            return True
        except ChromaCollectionSecurityError:
            raise
        except Exception as exc:
            logger.error("Failed to delete vectors")
            raise VectorDeleteError("vector_delete_unavailable") from exc

    def delete_chat_session(
        self, session_id: str, *, collection: str = "chat_history"
    ) -> None:
        """Delete and verify all chat vectors for one globally unique session."""
        if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
            raise VectorDeleteError("chat_index_session_invalid")
        try:
            target = safe_get_collection(
                self.client,
                name=collection,
                expected_space=self._expected_space_for(collection),
            )
            selector = {"session_id": {"$eq": session_id}}
            target.delete(where=selector)
            remaining = target.get(where=selector, limit=1, include=["metadatas"])
            if not isinstance(remaining, dict) or remaining.get("ids") != []:
                raise VectorDeleteError("chat_index_deletion_unverified")
        except (ChromaCollectionSecurityError, VectorDeleteError):
            raise
        except Exception as exc:
            raise VectorDeleteError("chat_index_deletion_unavailable") from exc

    @staticmethod
    def _delete_parent(collection, parent_id):
        selector = {"vector_parent_id": {"$eq": parent_id}}
        collection.delete(where=selector)
        remaining = collection.get(where=selector, limit=1, include=["metadatas"])
        if not isinstance(remaining, dict) or remaining.get("ids") != []:
            raise VectorDeleteError("vector_family_deletion_unverified")

    def delete_parent_embeddings(self, collection: str, parent_id: str) -> None:
        if not isinstance(parent_id, str) or not parent_id or len(parent_id) > 255:
            raise VectorDeleteError("vector_family_parent_invalid")
        try:
            self._delete_parent(
                safe_get_collection(self.client, name=collection), parent_id
            )
        except VectorDeleteError:
            raise
        except Exception as exc:
            raise VectorDeleteError("vector_family_deletion_unavailable") from exc

    def replace_embeddings(
        self, collection: str, parent_id: str, *, ids, texts, embeddings, metadata
    ):
        """Replace a parent family; partial failure is an explicit retryable error."""
        import json
        import math

        if (
            not isinstance(parent_id, str)
            or not parent_id
            or len(parent_id) > 255
            or not isinstance(ids, list)
            or not ids
            or any(
                not isinstance(value, str) or not value or len(value) > 512
                for value in ids
            )
            or len(set(ids)) != len(ids)
            or any(
                not isinstance(values, list) or len(values) != len(ids)
                for values in (texts, embeddings, metadata)
            )
            or any(not isinstance(text, str) or not text.strip() for text in texts)
            or any(
                not isinstance(meta, dict) or meta.get("vector_parent_id") != parent_id
                for meta in metadata
            )
            or any(not isinstance(vector, list) or not vector for vector in embeddings)
        ):
            raise VectorWriteError("vector_family_input_invalid")
        dimension = len(embeddings[0])
        if any(
            len(vector) != dimension
            or any(
                isinstance(value, bool)
                or not isinstance(value, (float, int))
                or not math.isfinite(value)
                for value in vector
            )
            for vector in embeddings
        ):
            raise VectorWriteError("vector_family_input_invalid")
        try:
            json.dumps(metadata, allow_nan=False)
        except (ValueError, TypeError) as exc:
            raise VectorWriteError("vector_family_input_invalid") from exc
        try:
            target = self._get_collection(collection)
            self._delete_parent(target, parent_id)
            for start in range(0, len(ids), 500):
                end = start + 500
                batch_ids = ids[start:end]
                target.upsert(
                    ids=batch_ids,
                    documents=texts[start:end],
                    embeddings=embeddings[start:end],
                    metadatas=metadata[start:end],
                )
                result = target.get(ids=batch_ids, include=["metadatas"])
                if (
                    not isinstance(result, dict)
                    or not isinstance(result.get("ids"), list)
                    or len(result["ids"]) != len(batch_ids)
                    or set(result["ids"]) != set(batch_ids)
                ):
                    raise VectorWriteError("vector_family_write_unverified")
            return ids
        except VectorWriteError:
            raise
        except Exception as exc:
            raise VectorWriteError("vector_family_write_unavailable") from exc

    def get_collection_stats(self, collection: str) -> Dict[str, Any]:
        """Get collection statistics from ChromaDB."""
        try:
            coll = self._get_collection(collection)
            return {"name": collection, "count": coll.count(), "backend": "chromadb"}
        except ChromaCollectionSecurityError:
            raise
        except Exception as exc:
            logger.error("Failed to get collection stats")
            raise VectorStatsError("vector_store_unavailable") from exc

    def list_collection_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for the required ChromaDB collections."""
        return {name: self.get_collection_stats(name) for name in REQUIRED_COLLECTIONS}

    def create_collection(
        self,
        collection: str,
        dimension: int = 1536,
        *,
        configuration: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Create a new collection in ChromaDB."""
        try:
            resolved_config = configuration
            if (
                resolved_config is None
                and self._expected_space_for(collection) == "cosine"
            ):
                resolved_config = COSINE_HNSW_CONFIGURATION
            safe_get_or_create_collection(
                self.client,
                name=collection,
                configuration=resolved_config,
            )
            return True
        except ChromaCollectionSecurityError:
            raise
        except Exception as exc:
            logger.error("Failed to create collection")
            raise VectorWriteError("vector_collection_create_unavailable") from exc

    def delete_collection(self, collection: str) -> bool:
        """Delete a collection from ChromaDB."""
        try:
            self.client.delete_collection(name=collection)
            if collection in self._collections:
                del self._collections[collection]
            return True
        except Exception as exc:
            logger.error("Failed to delete collection")
            raise VectorDeleteError("vector_collection_delete_unavailable") from exc


class PineconeBackend(VectorBackend):
    """Pinecone backend for cloud vector storage."""

    def __init__(self, api_key: str, environment: str, index_name: str = "datalogic"):
        self.api_key = api_key
        self.environment = environment
        self.index_name = index_name
        self._index = None

    @property
    def index(self):
        """Lazy initialization of Pinecone index."""
        if self._index is None:
            raise EgressDenied(
                "External vector storage is blocked by the egress policy"
            )
        return self._index

    def add_embeddings(
        self,
        collection: str,
        ids: List[str],
        texts: List[str],
        embeddings: List[List[float]],
        metadata: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Add embeddings to Pinecone."""
        try:
            vectors = []
            for i, (id_, emb) in enumerate(zip(ids, embeddings, strict=True)):
                meta = (metadata[i] if metadata else {}).copy()
                meta["text"] = texts[i]
                meta["collection"] = collection
                vectors.append(
                    {"id": f"{collection}_{id_}", "values": emb, "metadata": meta}
                )

            self.index.upsert(vectors=vectors)
            return ids
        except EgressDenied:
            raise
        except Exception as exc:
            logger.error(f"Pinecone upsert failed: {exc}")
            raise VectorWriteError("vector_add_unavailable") from exc

    def search(
        self,
        collection: str,
        query_embedding: List[float],
        k: int = 10,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[SearchResult]:
        """Search Pinecone index."""
        try:
            filter_dict = filters.copy() if filters else {}
            filter_dict["collection"] = collection

            results = self.index.query(
                vector=query_embedding,
                top_k=k,
                filter=filter_dict,
                include_metadata=True,
            )

            return [
                SearchResult(
                    id=match["id"].replace(f"{collection}_", ""),
                    score=match["score"],
                    text=match.get("metadata", {}).get("text"),
                    metadata={
                        k: v
                        for k, v in match.get("metadata", {}).items()
                        if k not in ["text", "collection"]
                    },
                )
                for match in results.get("matches", [])
            ]
        except EgressDenied:
            raise
        except Exception as exc:
            logger.error(f"Pinecone search failed: {exc}")
            raise VectorSearchError("vector_search_unavailable") from exc

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete from Pinecone."""
        try:
            prefixed_ids = [f"{collection}_{id_}" for id_ in ids]
            self.index.delete(ids=prefixed_ids)
            return True
        except EgressDenied:
            raise
        except Exception as exc:
            logger.error(f"Pinecone delete failed: {exc}")
            raise VectorDeleteError("vector_delete_unavailable") from exc

    def get_collection_stats(self, collection: str) -> Dict[str, Any]:
        """Get Pinecone index stats."""
        try:
            stats = self.index.describe_index_stats()
            return {
                "name": collection,
                "total_count": stats.get("total_vector_count", 0),
                "backend": "pinecone",
            }
        except EgressDenied:
            raise
        except Exception as exc:
            logger.error(f"Failed to get Pinecone stats: {exc}")
            raise VectorStatsError("vector_store_unavailable") from exc

    def list_collection_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for the required logical collections."""
        return {name: self.get_collection_stats(name) for name in REQUIRED_COLLECTIONS}

    def create_collection(self, collection: str, dimension: int = 1536) -> bool:
        """Collections are virtual in Pinecone (using metadata filtering)."""
        return True

    def delete_collection(self, collection: str) -> bool:
        """Delete all vectors in a collection."""
        try:
            self.index.delete(filter={"collection": collection})
            return True
        except EgressDenied:
            raise
        except Exception as exc:
            logger.error(f"Failed to delete collection: {exc}")
            raise VectorDeleteError("vector_collection_delete_unavailable") from exc


class VectorStore:
    """
    Unified vector store interface.

    Runtime selection is intentionally fixed to the app-owned ChromaDB Rust service.
    A Windows VM deployment uses the same internal storage model as desktop.
    """

    def __init__(self, backend: Optional[VectorBackend] = None):
        if backend:
            self._backend = backend
        else:
            self._backend = self._create_backend()

    def _create_backend(self) -> VectorBackend:
        """Create appropriate backend based on configuration.

        Desktop / product path is app-owned Chroma only. Cloud vector backends
        (Pinecone class remains in-module for non-desktop experiments) are not
        selected here — Phase 4 storage purity.
        """
        from backend.storage.connection_manager import get_connection_manager
        import os

        forced = (os.environ.get("DLE_VECTOR_BACKEND") or "").strip().lower()
        desktop = os.environ.get("IS_DESKTOP_APP", "false").lower() == "true"
        if forced in {"pinecone", "qdrant", "weaviate"} and (
            desktop or os.environ.get("FLASK_ENV", "").lower() == "production"
        ):
            raise RuntimeError(f"vector_backend_forbidden_on_desktop_profile:{forced}")

        config = get_connection_manager().config.vector

        logger.info("Using app-owned ChromaDB Rust service")
        port = getattr(config, "port", None)
        return ChromaDBBackend(
            persist_directory=config.local_path,
            host=getattr(config, "host", None) if port is not None else None,
            port=port,
        )

    def add_embeddings(
        self,
        collection: str,
        ids: List[str],
        texts: List[str],
        embeddings: List[List[float]],
        metadata: Optional[List[Dict[str, Any]]] = None,
    ) -> List[str]:
        """Add embeddings to the store."""
        return self._backend.add_embeddings(
            collection, ids, texts, embeddings, metadata
        )

    def search(
        self,
        collection: str,
        query_embedding: List[float],
        k: int = 10,
        filters: Optional[Dict[str, Any]] = None,
        *,
        principal_scope: Optional[Dict[str, Any]] = None,
        require_principal_scope: Optional[bool] = None,
    ) -> List[SearchResult]:
        """Search for similar vectors with optional pre-top-k principal scoping."""
        if principal_scope is None and require_principal_scope is None:
            return self._backend.search(collection, query_embedding, k, filters)
        signature = inspect.signature(self._backend.search)
        accepts_scope = "principal_scope" in signature.parameters or any(
            param.kind is inspect.Parameter.VAR_KEYWORD
            for param in signature.parameters.values()
        )
        if accepts_scope:
            scoped_search = cast(Any, self._backend.search)
            return scoped_search(
                collection,
                query_embedding,
                k,
                filters,
                principal_scope=principal_scope,
                require_principal_scope=require_principal_scope,
            )
        merged_filters = build_principal_where_filter(
            principal_scope,
            required=bool(require_principal_scope),
            existing_filters=filters,
        )
        return self._backend.search(collection, query_embedding, k, merged_filters)

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete vectors by ID."""
        return self._backend.delete(collection, ids)

    def delete_chat_session(
        self, session_id: str, *, collection: str = "chat_history"
    ) -> None:
        """Delete only when the selected backend supports verified cleanup."""
        delete_session = getattr(self._backend, "delete_chat_session", None)
        if not callable(delete_session):
            raise VectorDeleteError("chat_index_deletion_unsupported")
        if collection == "chat_history":
            delete_session(session_id)
            return
        signature = inspect.signature(delete_session)
        if "collection" in signature.parameters or any(
            param.kind is inspect.Parameter.VAR_KEYWORD
            for param in signature.parameters.values()
        ):
            delete_session(session_id, collection=collection)
            return
        delete_session(session_id)

    def replace_embeddings(
        self, collection, parent_id, *, ids, texts, embeddings, metadata
    ):
        replace = getattr(self._backend, "replace_embeddings", None)
        if not callable(replace):
            raise VectorWriteError("vector_family_replacement_unsupported")
        return replace(
            collection,
            parent_id,
            ids=ids,
            texts=texts,
            embeddings=embeddings,
            metadata=metadata,
        )

    def delete_parent_embeddings(self, collection, parent_id) -> None:
        delete = getattr(self._backend, "delete_parent_embeddings", None)
        if not callable(delete):
            raise VectorDeleteError("vector_family_deletion_unsupported")
        delete(collection, parent_id)

    def get_collection_stats(self, collection: str) -> Dict[str, Any]:
        """Get collection statistics."""
        return self._backend.get_collection_stats(collection)

    def list_collection_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for all required collections."""
        return self._backend.list_collection_stats()

    def create_collection(self, collection: str, dimension: int = 1536) -> bool:
        """Create a new collection."""
        return self._backend.create_collection(collection, dimension)

    def delete_collection(self, collection: str) -> bool:
        """Delete a collection."""
        return self._backend.delete_collection(collection)


REQUIRED_COLLECTIONS = [
    "knowledge_nodes",
    "persona_profiles",
    "citation_cache",
    "audit_evidence",
    "web_sources",
]

# Singleton instance
_vector_store: Optional[VectorStore] = None


def get_vector_store() -> VectorStore:
    """Return a vector store owned by the active application instance."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            store = current_app.extensions.get("dle_vector_store")
            if store is None:
                store = VectorStore()
                current_app.extensions["dle_vector_store"] = store
            return store
    except ImportError:
        pass

    global _vector_store
    if _vector_store is None:
        _vector_store = VectorStore()
    return _vector_store


def initialize_collections() -> None:
    """Ensure all required spec-defined collections exist. Idempotent."""
    store = get_vector_store()
    for name in REQUIRED_COLLECTIONS:
        try:
            store.create_collection(name)
        except Exception as exc:
            try:
                from flask import current_app, has_app_context

                if has_app_context() and (
                    current_app.config.get("DLE_PRODUCTION_MODE")
                    or current_app.config.get("DLE_DATA_PLANE_DRIVER") == "podman"
                ):
                    raise
            except ImportError:
                pass
            logger.warning(
                "Collection initialization failed for %s: %s",
                name,
                type(exc).__name__,
            )


def get_collection_counts() -> Dict[str, int]:
    """Return document counts for required vector collections."""
    stats = get_vector_store().list_collection_stats()
    return {
        name: int((data or {}).get("count", (data or {}).get("total_count", 0)) or 0)
        for name, data in stats.items()
    }
