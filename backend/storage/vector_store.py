"""
Vector Store for DataLogicEngine.

Provides unified interface for vector/embedding storage with support for:
- Local supervised ChromaDB Rust service through a restricted HTTP client
- Cloud: Pinecone, Qdrant, Weaviate
"""

import logging
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field
from abc import ABC, abstractmethod

from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.chroma_security import (
    safe_get_collection,
    safe_get_or_create_collection,
)
from core.security.egress_guard import EgressDenied

logger = logging.getLogger(__name__)


class VectorSearchError(RuntimeError):
    """A vector query failed rather than successfully returning no matches."""


class VectorDeleteError(RuntimeError):
    """A vector deletion failed or could not be verified."""


class VectorWriteError(RuntimeError):
    """A vector replacement failed or could not be verified."""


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
    ):
        self.persist_directory = persist_directory
        self.host = host
        self.port = port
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

    def _get_collection(self, name: str):
        """Get or create a collection."""
        if name not in self._collections:
            self._collections[name] = safe_get_or_create_collection(
                self.client,
                name=name,
            )
        return self._collections[name]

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
        except Exception:
            logger.error("Failed to add embeddings")
            return []

    def search(
        self,
        collection: str,
        query_embedding: List[float],
        k: int = 10,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[SearchResult]:
        """Search for similar vectors in ChromaDB."""
        try:
            coll = self._get_collection(collection)

            results = coll.query(
                query_embeddings=[query_embedding],
                n_results=k,
                where=filters,
                include=["documents", "metadatas", "distances"],
            )

            search_results = []
            if results and results["ids"] and results["ids"][0]:
                for i, id_ in enumerate(results["ids"][0]):
                    search_results.append(
                        SearchResult(
                            id=id_,
                            score=1.0
                            - (
                                results["distances"][0][i]
                                if results["distances"]
                                else 0
                            ),
                            text=results["documents"][0][i]
                            if results["documents"]
                            else None,
                            metadata=results["metadatas"][0][i]
                            if results["metadatas"]
                            else {},
                        )
                    )

            return search_results
        except Exception as exc:
            logger.error("Vector search failed")
            raise VectorSearchError("vector_search_unavailable") from exc

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete vectors from ChromaDB."""
        try:
            coll = self._get_collection(collection)
            coll.delete(ids=ids)
            return True
        except Exception:
            logger.error("Failed to delete vectors")
            return False

    def delete_chat_session(self, session_id: str) -> None:
        """Delete and verify all chat vectors for one globally unique session."""
        if not isinstance(session_id, str) or not session_id or len(session_id) > 128:
            raise VectorDeleteError("chat_index_session_invalid")
        try:
            collection = safe_get_collection(self.client, name="chat_history")
            selector = {"session_id": {"$eq": session_id}}
            collection.delete(where=selector)
            remaining = collection.get(where=selector, limit=1, include=["metadatas"])
            if not isinstance(remaining, dict) or remaining.get("ids") != []:
                raise VectorDeleteError("chat_index_deletion_unverified")
        except VectorDeleteError:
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
        except Exception:
            logger.error("Failed to get collection stats")
            return {"name": collection, "count": 0, "error": "vector_store_unavailable"}

    def list_collection_stats(self) -> Dict[str, Dict[str, Any]]:
        """Get statistics for the required ChromaDB collections."""
        return {name: self.get_collection_stats(name) for name in REQUIRED_COLLECTIONS}

    def create_collection(self, collection: str, dimension: int = 1536) -> bool:
        """Create a new collection in ChromaDB."""
        try:
            safe_get_or_create_collection(self.client, name=collection)
            return True
        except Exception:
            logger.error("Failed to create collection")
            return False

    def delete_collection(self, collection: str) -> bool:
        """Delete a collection from ChromaDB."""
        try:
            self.client.delete_collection(name=collection)
            if collection in self._collections:
                del self._collections[collection]
            return True
        except Exception:
            logger.error("Failed to delete collection")
            return False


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
            for i, (id_, emb) in enumerate(zip(ids, embeddings)):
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
        except Exception as e:
            logger.error(f"Pinecone upsert failed: {e}")
            return []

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
        except Exception as e:
            logger.error(f"Pinecone search failed: {e}")
            return []

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete from Pinecone."""
        try:
            prefixed_ids = [f"{collection}_{id_}" for id_ in ids]
            self.index.delete(ids=prefixed_ids)
            return True
        except EgressDenied:
            raise
        except Exception as e:
            logger.error(f"Pinecone delete failed: {e}")
            return False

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
        except Exception as e:
            logger.error(f"Failed to get Pinecone stats: {e}")
            return {"name": collection, "count": 0, "error": str(e)}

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
        except Exception as e:
            logger.error(f"Failed to delete collection: {e}")
            return False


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
    ) -> List[SearchResult]:
        """Search for similar vectors."""
        return self._backend.search(collection, query_embedding, k, filters)

    def delete(self, collection: str, ids: List[str]) -> bool:
        """Delete vectors by ID."""
        return self._backend.delete(collection, ids)

    def delete_chat_session(self, session_id: str) -> None:
        """Delete only when the selected backend supports verified cleanup."""
        delete_session = getattr(self._backend, "delete_chat_session", None)
        if not callable(delete_session):
            raise VectorDeleteError("chat_index_deletion_unsupported")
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
        except Exception:
            try:
                from flask import current_app, has_app_context

                if has_app_context() and (
                    current_app.config.get("DLE_PRODUCTION_MODE")
                    or current_app.config.get("DLE_DATA_PLANE_DRIVER") == "podman"
                ):
                    raise
            except ImportError:
                pass


def get_collection_counts() -> Dict[str, int]:
    """Return document counts for required vector collections."""
    stats = get_vector_store().list_collection_stats()
    return {
        name: int((data or {}).get("count", (data or {}).get("total_count", 0)) or 0)
        for name, data in stats.items()
    }
