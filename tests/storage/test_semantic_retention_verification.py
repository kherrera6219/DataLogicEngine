"""R-3 postconditions on synthetic in-memory collections only."""

from types import SimpleNamespace
from uuid import UUID

import pytest

from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.retention import DeletionSubject
from backend.storage.semantic_index_profile import (
    ProfiledChromaBackend,
    SemanticIndexProfile,
)
from backend.storage.semantic_retention_verification import (
    SemanticRetentionError,
    verify_inactive_semantic_retention as verify,
)

SESSION, OTHER_SESSION, MESSAGE, OTHER_MESSAGE = [str(UUID(int=n)) for n in range(1, 5)]
NODE = "ki_expired"


class Collection:
    def __init__(self, profile, logical):
        self.name = profile.collection_name(logical)
        self.metadata = {
            **profile.collection_metadata,
            "dle_disposable_test_data": True,
        }
        self._model = SimpleNamespace(configuration_json={"hnsw": {"space": "cosine"}})
        self.rows = {}

    def count(self):
        return len(self.rows)

    def get(self, *, include, ids=None, offset=0, limit=500, where=None):
        assert include in ([], ["metadatas"])
        if where:
            ((key, condition),) = where.items()
            ids = [
                k for k, row in self.rows.items() if row.get(key) == condition["$eq"]
            ]
        keys = (list(self.rows) if ids is None else ids)[offset : offset + limit]
        return {
            "ids": keys,
            "metadatas": [self.rows[k] for k in keys] if include else [],
        }

    def delete(self, *, where):
        for item in self.get(where=where, include=[])["ids"]:
            del self.rows[item]


@pytest.fixture
def stores():
    collections = {}
    client = SimpleNamespace(
        get_collection=lambda name, embedding_function: collections[name]
    )
    backends = []
    for marker in ("a", "b"):
        profile = SemanticIndexProfile(marker * 64, "1" * 64)
        chat = Collection(profile, "chat_history")
        knowledge = Collection(profile, "knowledge_nodes")
        for collection in (chat, knowledge):
            collections[collection.name] = collection
        for suffix in ("", ":chunk:1"):
            chat.rows[MESSAGE + suffix] = {
                **profile.record_metadata,
                "vector_parent_id": MESSAGE,
                "user_id": "1",
                "session_id": SESSION,
            }
            knowledge.rows[NODE + suffix] = {
                **profile.record_metadata,
                "vector_parent_id": NODE,
                "permissions": '{"owner_user_id": 1}',
                "tenant_id": "shared",
            }
        chat.rows[OTHER_MESSAGE] = {
            **profile.record_metadata,
            "vector_parent_id": OTHER_MESSAGE,
            "user_id": "2",
            "session_id": OTHER_SESSION,
        }
        knowledge.rows["ki_other"] = {
            **profile.record_metadata,
            "vector_parent_id": "ki_other",
            "user_id": "2",
            "tenant_id": "shared",
        }
        backends.append(ProfiledChromaBackend(client, profile))
    return backends


def test_retention_must_reach_every_profile_and_preserve_other_principals(stores):
    for store in stores:
        store.delete_chat_session(SESSION)
        store.delete_parent_embeddings("knowledge_nodes", NODE)
        if store is stores[0]:
            with pytest.raises(SemanticRetentionError, match="remnant"):
                verify(stores, session_ids=[SESSION])
            with pytest.raises(SemanticRetentionError, match="remnant"):
                verify(stores, knowledge_uids=[NODE])
    assert (
        verify(
            stores,
            subject=DeletionSubject("user", "1", "shared"),
            session_ids=[SESSION],
            message_ids=[MESSAGE],
            knowledge_uids=[NODE],
        )
        == 4
    )
    with pytest.raises(SemanticRetentionError, match="remnant"):
        verify(stores, subject=DeletionSubject("tenant", "shared"))
    for store in stores:
        assert set(store._get_collection("chat_history").rows) == {OTHER_MESSAGE}
        assert set(store._get_collection("knowledge_nodes").rows) == {"ki_other"}


def test_mislabeled_child_survives_selector_deletion_but_not_independent_id_check(
    stores,
):
    chat = stores[1]._get_collection("chat_history")
    orphan = MESSAGE + ":chunk:1"
    chat.rows[orphan] = chat.rows[OTHER_MESSAGE].copy()
    for store in stores:
        store.delete_chat_session(SESSION)
    with pytest.raises(SemanticRetentionError, match="remnant"):
        verify(stores, session_ids=[SESSION], message_ids=[MESSAGE])
    assert orphan in chat.rows


def test_nested_ownership_and_conflicts_cannot_look_clear(stores):
    for store in stores:
        store.delete_chat_session(SESSION)
    with pytest.raises(SemanticRetentionError, match="remnant"):
        verify(stores, subject=DeletionSubject("user", "1"))
    nodes = stores[0]._get_collection("knowledge_nodes")
    nodes.rows[NODE]["user_id"] = "2"
    with pytest.raises(SemanticRetentionError, match="ownership"):
        verify(stores, subject=DeletionSubject("user", "1"))
    assert len(nodes.rows) == 3


@pytest.mark.parametrize(
    "field", ["dle_disposable_test_data", "dle_embedding_manifest"]
)
def test_preflight_every_profile_before_reading_rows(stores, field):
    stores[1]._get_collection("knowledge_nodes").metadata[field] = False
    stores[0]._get_collection("chat_history").count = lambda: pytest.fail(
        "unexpected read"
    )
    with pytest.raises(SemanticRetentionError):
        verify(stores, session_ids=[SESSION])


def test_marker_revocation_stops_before_the_next_read(stores):
    chat = stores[0]._get_collection("chat_history")
    original = chat.get

    def revoke(**kwargs):
        assert not kwargs["include"]
        chat.metadata.pop("dle_disposable_test_data")
        return original(**kwargs)

    chat.get = revoke
    with pytest.raises(SemanticRetentionError, match="disposable_test_data_required"):
        verify(stores, subject=DeletionSubject("user", "absent"))


@pytest.mark.parametrize("damage", ["short", "substitution", "failure"])
def test_incomplete_or_changed_inventory_never_certifies_an_absence(stores, damage):
    chat = stores[1]._get_collection("chat_history")
    original = chat.get

    def altered(**kwargs):
        page = original(**kwargs)
        if kwargs["include"]:
            if damage == "short":
                page["metadatas"].pop()
            elif damage == "substitution":
                chat.rows["replacement"] = chat.rows.pop(MESSAGE)
            else:
                raise RuntimeError("sensitive fixture identifier")
        return page

    chat.get = altered
    with pytest.raises(SemanticRetentionError) as failure:
        verify(stores, subject=DeletionSubject("user", "absent"))
    assert "sensitive" not in str(failure.value)


def test_empty_or_ambiguous_scope_does_not_report_success(stores):
    with pytest.raises(SemanticRetentionError):
        verify([], session_ids=[SESSION])
    with pytest.raises(SemanticRetentionError):
        verify(stores)
    with pytest.raises(SemanticRetentionError):
        verify([stores[0], stores[0]], session_ids=[SESSION])
    with pytest.raises(SemanticRetentionError):
        verify(stores, knowledge_uids=[NODE + ":chunk:1"])


@pytest.mark.parametrize(
    "field", ["dle_embedding_manifest", "vector_parent_id", "session_id", "user_id"]
)
def test_questionable_survivors_are_never_removed_or_certified(stores, field):
    chat = stores[0]._get_collection("chat_history")
    chat.rows[MESSAGE][field] = None
    with pytest.raises(SemanticRetentionError):
        verify(stores, knowledge_uids=["ki_absent"])
    assert MESSAGE in chat.rows


def test_rejects_lazy_or_managed_clients_before_connection(stores, monkeypatch):
    for client in (None, object.__new__(ChromaHttpClient)):
        monkeypatch.setattr(stores[0], "_client", client)
        monkeypatch.setattr(
            stores[0],
            "_get_collection",
            lambda *_: pytest.fail("unexpected connection"),
        )
        with pytest.raises(SemanticRetentionError, match="profiles_invalid"):
            verify(stores, session_ids=[SESSION])
