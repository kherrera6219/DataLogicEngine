from types import SimpleNamespace

import pytest

from backend.storage.vector_store import ChromaDBBackend, VectorStore


class Collection:
    def __init__(self):
        self.rows = {
            "old": {"vector_parent_id": "parent"},
            "keep": {"vector_parent_id": "other"},
        }
        self.drop_write = False

    def delete(self, *, where):
        parent = where["vector_parent_id"]["$eq"]
        self.rows = {
            key: meta
            for key, meta in self.rows.items()
            if meta["vector_parent_id"] != parent
        }

    def upsert(self, *, ids, documents, embeddings, metadatas):
        if not self.drop_write:
            self.rows.update(zip(ids, metadatas, strict=True))

    def get(self, *, ids=None, where=None, limit=None, include):
        if ids is not None:
            return {"ids": [key for key in ids if key in self.rows]}
        parent = where["vector_parent_id"]["$eq"]
        return {
            "ids": [
                key
                for key, meta in self.rows.items()
                if meta["vector_parent_id"] == parent
            ][:limit]
        }


def _backend(monkeypatch):
    collection = Collection()
    backend = ChromaDBBackend()
    backend._client = object()
    monkeypatch.setattr(
        "backend.storage.vector_store.safe_get_collection", lambda *a, **k: collection
    )
    monkeypatch.setattr(backend, "_get_collection", lambda name: collection)
    return backend, collection


def test_replacement_and_deletion_preserve_other_families(monkeypatch):
    backend, collection = _backend(monkeypatch)
    result = backend.replace_embeddings(
        "knowledge_nodes",
        "parent",
        ids=["new"],
        texts=["synthetic"],
        embeddings=[[1.0, 0.0]],
        metadata=[{"vector_parent_id": "parent"}],
    )
    assert result == ["new"]
    assert set(collection.rows) == {"keep", "new"}
    backend.delete_parent_embeddings("knowledge_nodes", "parent")
    assert set(collection.rows) == {"keep"}


def test_unacknowledged_replacement_and_unsupported_backend_fail_explicitly(
    monkeypatch,
):
    backend, collection = _backend(monkeypatch)
    collection.drop_write = True
    with pytest.raises(RuntimeError, match="vector_family_write_unverified"):
        backend.replace_embeddings(
            "knowledge_nodes",
            "parent",
            ids=["new"],
            texts=["synthetic"],
            embeddings=[[1.0, 0.0]],
            metadata=[{"vector_parent_id": "parent"}],
        )
    with pytest.raises(RuntimeError, match="unsupported"):
        VectorStore(backend=SimpleNamespace()).delete_parent_embeddings(
            "knowledge_nodes", "parent"
        )


def test_metadata_mismatch_is_rejected_before_deleting_existing_vectors(monkeypatch):
    backend, collection = _backend(monkeypatch)
    with pytest.raises(RuntimeError, match="vector_family_input_invalid"):
        backend.replace_embeddings(
            "knowledge_nodes",
            "parent",
            ids=["new"],
            texts=["synthetic"],
            embeddings=[[1.0, 0.0]],
            metadata=[{"vector_parent_id": "other"}],
        )
    assert set(collection.rows) == {"old", "keep"}


def test_cosine_collection_creation_and_metric_mismatch_rejected():
    from backend.storage.chroma_security import (
        ChromaCollectionSecurityError,
        safe_get_collection,
        safe_get_or_create_collection,
    )

    recorded = []

    class CosineClient:
        def __init__(self, space):
            self.space = space

        def get_or_create_collection(self, **kwargs):
            recorded.append(kwargs)
            return SimpleNamespace(
                name=kwargs["name"],
                metadata=kwargs.get("metadata") or {},
                _model=SimpleNamespace(
                    configuration_json={"hnsw": {"space": self.space}},
                    serialized_schema=None,
                ),
            )

        def get_collection(self, **kwargs):
            return SimpleNamespace(
                name=kwargs["name"],
                metadata={},
                _model=SimpleNamespace(
                    configuration_json={"hnsw": {"space": self.space}},
                    serialized_schema=None,
                ),
            )

    safe_get_or_create_collection(CosineClient("cosine"), name="docs_v2_minilm_cosine")
    assert recorded[0]["configuration"] == {"hnsw": {"space": "cosine"}}
    assert recorded[0]["embedding_function"] is None

    with pytest.raises(ChromaCollectionSecurityError, match="distance_metric_mismatch"):
        safe_get_collection(CosineClient("l2"), name="docs_v2_minilm_cosine")


def test_search_pushes_principal_filter_pre_topk_and_fails_closed():
    from backend.storage.chroma_security import ChromaCollectionSecurityError
    from backend.storage.vector_store import PrincipalScopeError

    captured = []

    class QueryCollection:
        def __init__(self, space="cosine"):
            self.name = "documents_v2_minilm_cosine"
            self.metadata = {"dle_distance_metric": space}
            self._model = SimpleNamespace(
                configuration_json={"hnsw": {"space": space}},
                serialized_schema=None,
            )

        def query(self, **kwargs):
            captured.append(kwargs)
            return {
                "ids": [["doc-1"]],
                "distances": [[0.25]],
                "documents": [["approved text"]],
                "metadatas": [[{"user_id": "u1", "tenant_id": "t1"}]],
            }

    class Client:
        def __init__(self, space="cosine"):
            self.col = QueryCollection(space)

        def get_or_create_collection(self, **kwargs):
            return self.col

    backend = ChromaDBBackend(require_principal_scope=True)
    backend._client = Client("cosine")

    with pytest.raises(PrincipalScopeError, match="principal_scope_required"):
        backend.search("documents_v2_minilm_cosine", [0.6, 0.8], k=3)
    assert captured == []

    results = backend.search(
        "documents_v2_minilm_cosine",
        [0.6, 0.8],
        k=3,
        filters={"doc_type": "policy"},
        principal_scope={"user_id": "u1", "tenant_id": "t1"},
    )
    assert captured[0]["where"] == {
        "$and": [
            {"doc_type": "policy"},
            {"user_id": {"$eq": "u1"}},
            {"tenant_id": {"$eq": "t1"}},
        ]
    }
    assert results[0].score == pytest.approx(0.75)

    mismatch_backend = ChromaDBBackend()
    mismatch_backend._client = Client("l2")
    with pytest.raises(ChromaCollectionSecurityError, match="distance_metric_mismatch"):
        mismatch_backend.search("documents_v2_minilm_cosine", [0.6, 0.8], k=3)
