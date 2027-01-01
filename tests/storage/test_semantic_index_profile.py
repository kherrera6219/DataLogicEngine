"""Semantic stores must bind namespace, metric, model and write provenance."""

from dataclasses import replace
from hashlib import sha256
from types import SimpleNamespace

import pytest

from backend.services.local_sentence_embedding import (
    LocalSentenceEmbedding,
    model_manifest_sha256,
)
from backend.services.rag_service import RAGService, RetrievalError
from backend.storage.semantic_index_profile import (
    SemanticIndexProfile,
    SemanticProfileError,
    ProfiledChromaBackend,
    provision_profile_collections,
)
from backend.storage.vector_store import ChromaDBBackend, VectorStore


def _profile():
    return SemanticIndexProfile(weights_sha256="0" * 64, manifest_sha256="1" * 64)


class Collection:
    def __init__(self, name, metadata, metric="cosine"):
        self.name = name
        self.id = name
        self.metadata = metadata
        self._model = SimpleNamespace(
            configuration_json={"hnsw": {"space": metric}}, serialized_schema=None
        )
        self.mutations = []
        self.rows = {}

    def upsert(self, *, ids, documents, embeddings, metadatas):
        for key, text, meta in zip(ids, documents, metadatas, strict=True):
            self.rows[key] = (text, meta)

    def _matching(self, where):
        if not where:
            return list(self.rows)
        ((field, value),) = where.items()
        if isinstance(value, dict):
            value = value["$eq"]
        return [key for key, (_, meta) in self.rows.items() if meta.get(field) == value]

    def delete(self, **kwargs):
        self.mutations.append(kwargs)
        for key in self._matching(kwargs["where"]):
            del self.rows[key]

    def get(self, ids=None, where=None, **kwargs):
        keys = (
            self._matching(where) if ids is None else [k for k in ids if k in self.rows]
        )
        return {"ids": keys}

    def query(self, *, where, n_results, **kwargs):
        keys = self._matching(where)[:n_results]
        return {
            "ids": [keys],
            "documents": [[self.rows[k][0] for k in keys]],
            "metadatas": [[self.rows[k][1] for k in keys]],
            "distances": [[0.0] * len(keys)],
        }


class Client:
    def __init__(self):
        self.collections = {"documents": Collection("documents", {})}
        self.opened = []

    def list_collections(self, limit=None, offset=0):
        return list(self.collections.values())[offset : offset + limit]

    def create_collection(self, name, metadata, configuration, embedding_function=None):
        assert configuration == {"hnsw": {"space": "cosine"}}
        assert embedding_function is None
        assert name not in self.collections
        self.collections[name] = Collection(name, metadata)
        return self.collections[name]

    def get_collection(self, name, embedding_function=None):
        self.opened.append(name)
        assert embedding_function is None
        return self.collections[name]


def test_profiles_are_versioned_and_provisioning_preserves_legacy_collections():
    profile = _profile()
    client = Client()
    provision_profile_collections(client, profile)
    assert "documents" in client.collections
    assert profile.collection_name("documents") != "documents"
    assert replace(profile, weights_sha256="2" * 64).collection_name(
        "documents"
    ) != profile.collection_name("documents")
    assert len(client.collections) == 8  # legacy "documents" + 7 profiled
    provision_profile_collections(client, profile)
    assert len(client.collections) == 8  # legacy "documents" + 7 profiled


@pytest.mark.parametrize("tamper", ["model", "metric"])
def test_wrong_model_or_metric_is_rejected_before_any_deletion(tamper):
    profile = _profile()
    client = Client()
    provision_profile_collections(client, profile)
    collection = client.collections[profile.collection_name("knowledge_nodes")]
    if tamper == "model":
        collection.metadata["dle_embedding_manifest"] = "f" * 64
    else:
        collection._model.configuration_json["hnsw"]["space"] = "l2"
    backend = ProfiledChromaBackend(client, profile)
    with pytest.raises(SemanticProfileError):
        backend.delete_parent_embeddings("knowledge_nodes", "parent")
    assert collection.mutations == []


def test_unknown_collection_and_unproven_vector_writes_fail_closed():
    profile = _profile()
    client = Client()
    provision_profile_collections(client, profile)
    backend = ProfiledChromaBackend(client, profile)
    with pytest.raises(SemanticProfileError):
        backend._get_collection("arbitrary_collection")
    with pytest.raises(SemanticProfileError):
        backend.replace_embeddings(
            "knowledge_nodes",
            "parent",
            ids=["parent"],
            texts=["source"],
            embeddings=[[1.0] + [0.0] * 383],
            metadata=[{"vector_parent_id": "parent"}],
        )
    assert all(collection.mutations == [] for collection in client.collections.values())


def test_wrong_vector_dimensions_and_unapproved_collection_deletion_are_rejected():
    profile = _profile()
    client = Client()
    provision_profile_collections(client, profile)
    backend = ProfiledChromaBackend(client, profile)
    with pytest.raises(SemanticProfileError):
        backend.search("documents", [1.0, 0.0])
    with pytest.raises(SemanticProfileError):
        backend.delete_collection("documents")
    assert "documents" in client.collections


class CharacterTokenizer:
    def num_special_tokens_to_add(self, pair=False):
        return 0

    def __call__(self, text, **kwargs):
        return {
            "input_ids": list(map(ord, text)),
            "offset_mapping": [(i, i + 1) for i in range(len(text))],
        }


@pytest.fixture
def local_model(tmp_path):
    (tmp_path / "model.safetensors").write_bytes(b"synthetic")
    return LocalSentenceEmbedding(
        tmp_path,
        expected_weights_sha256=sha256(b"synthetic").hexdigest(),
        expected_manifest_sha256=model_manifest_sha256(tmp_path),
        loader=lambda *a, **kw: SimpleNamespace(
            max_seq_length=32,
            tokenizer=CharacterTokenizer(),
            encode=lambda text, **kwargs: [1.0] + [0.0] * 383,
        ),
    )


@pytest.fixture(params=["direct", "wrapped"])
def profiled_rag(request, local_model):
    profile = SemanticIndexProfile(
        local_model.expected_weights_sha256, local_model.expected_manifest_sha256
    )
    client = Client()
    for logical in ("chat_history", "knowledge_nodes"):
        for name in (logical, f"{logical}_v2_minilm_cosine"):
            client.collections[name] = Collection(name, {})
    provision_profile_collections(client, profile)
    backend = ProfiledChromaBackend(client, profile)
    store = VectorStore(backend=backend) if request.param == "wrapped" else backend
    service = RAGService(vector_store=store, embedding_provider=local_model)
    return service, client, profile


def test_profiled_rag_uses_only_bound_collections_and_verifies_deletion(
    profiled_rag, monkeypatch
):
    service, client, profile = profiled_rag
    chat = client.collections[profile.collection_name("chat_history")]
    knowledge = client.collections[profile.collection_name("knowledge_nodes")]
    session = "3019fdde-81c4-431f-8650-4527875cca6e"
    assert service.store_chat_message(session, "msg", "user", "chat text")
    assert service.ingest_knowledge_node("node", "node text", "fact")
    assert set(chat.rows) == {"msg"}
    assert set(knowledge.rows) == {"node"}
    assert [r["text"] for r in service.search_chat_history(session, "chat")] == [
        "chat text"
    ]
    assert [r["text"] for r in service.search_knowledge("node")] == ["node text"]

    # A storage acknowledgement without actual deletion must not count as success.
    with monkeypatch.context() as patch:
        patch.setattr(chat, "delete", lambda **kwargs: None)
        patch.setattr(knowledge, "delete", lambda **kwargs: None)
        with pytest.raises(RetrievalError):
            service.delete_chat_session(session)
        assert service.delete_knowledge_node("node") is False

    service.delete_chat_session(session)
    assert service.delete_knowledge_node("node")
    assert not chat.rows and not knowledge.rows
    assert set(client.opened) == {chat.name, knowledge.name}


@pytest.mark.parametrize(
    ("field", "stale"),
    [
        ("expected_manifest_sha256", "f" * 64),
        ("expected_weights_sha256", "e" * 64),
        ("dimensions", 128),
    ],
    ids=["manifest", "weights", "dimensions"],
)
def test_profiled_rag_rechecks_model_before_storage(
    profiled_rag, local_model, field, stale
):
    service, client, _ = profiled_rag
    assert service.resolve_collection_name("knowledge_nodes") == "knowledge_nodes"
    setattr(local_model, field, stale)
    with pytest.raises(SemanticProfileError):
        service.delete_knowledge_node("node")
    assert not client.opened


@pytest.mark.parametrize("mismatch", ["missing_provider", "service_dimensions"])
def test_profiled_rag_rejects_invalid_service_before_storage(profiled_rag, mismatch):
    service, client, _ = profiled_rag
    if mismatch == "missing_provider":
        service.set_embedding_provider(None)
    else:
        service.embedding_dimensions = 128
    with pytest.raises(SemanticProfileError):
        service.store_chat_message("session", "msg", "user", "chat text")
    assert not client.opened


def test_profiled_rag_rejects_explicit_physical_names(profiled_rag):
    service, client, profile = profiled_rag
    for name in (
        "chat_history_v2_minilm_cosine",
        profile.collection_name("chat_history"),
    ):
        with pytest.raises(SemanticProfileError):
            service.resolve_collection_name(name)
    assert not client.opened


def test_unprofiled_local_rag_still_resolves_versioned_collections(local_model):
    service = RAGService(
        vector_store=VectorStore(backend=ChromaDBBackend()),
        embedding_provider=local_model,
    )
    assert (
        service.resolve_collection_name("chat_history")
        == "chat_history_v2_minilm_cosine"
    )
