"""R-3. Quiescent deletion drill in a private, ephemeral Chroma database only."""

import socket
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.storage.retention import DeletionSubject
from backend.storage.semantic_index_profile import (
    LOGICAL_COLLECTIONS,
    ProfiledChromaBackend,
    SemanticIndexProfile,
    SemanticProfileError,
)
from backend.storage.semantic_retention_verification import (
    SemanticRetentionError,
    _fixture_reader,
    _metadata_rows,
    verify_inactive_semantic_retention,
)
from tests.storage import test_semantic_retention_verification as synthetic


templates = synthetic.stores
SURVIVORS = {"chat_history": synthetic.OTHER_MESSAGE, "knowledge_nodes": "ki_other"}


def _create(client, name, metadata, rows):
    # Use the application's vector-only configuration. The high-level Python
    # create helper adds a legacy embedding function even when passed None.
    client._server.bindings.create_collection(
        name,
        '{"hnsw":{"space":"cosine"}}',
        None,
        metadata,
        False,
        client.tenant,
        client.database,
    )
    collection = client.get_collection(name, embedding_function=None)
    if rows:
        collection.add(
            ids=list(rows),
            embeddings=[[1.0] + [0.0] * 383 for _ in rows],
            metadatas=list(rows.values()),
        )
    return collection


@pytest.fixture
def drill(monkeypatch, templates):
    def blocked(*_args, **_kwargs):
        pytest.fail("unexpected socket during disposable profile drill")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket.socket, "sendto", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    import chromadb
    from chromadb.config import Settings

    client = chromadb.EphemeralClient(
        settings=Settings(anonymized_telemetry=False, allow_reset=True)
    )
    database = f"fixture-{uuid4().hex}"
    try:
        client._admin_client.create_database(database)
        try:
            client.set_database(database)
            assert client.count_collections() == 0
            old_rows = templates[0]._get_collection("chat_history").rows
            old = _create(
                client, "chat_history", {"dle_disposable_test_data": True}, old_rows
            )
            pinned, expected, originals = {old.name: old.id}, set(), {}
            for template in templates:
                profile = template.profile
                expected.add(profile.profile_id)
                for logical in LOGICAL_COLLECTIONS:
                    name = profile.collection_name(logical)
                    rows = (
                        template._get_collection(logical).rows
                        if logical in SURVIVORS
                        else {}
                    )
                    metadata = {
                        **profile.collection_metadata,
                        "dle_disposable_test_data": True,
                    }
                    pinned[name] = _create(client, name, metadata, rows).id
                    originals[name] = rows
            yield SimpleNamespace(
                client=client,
                database=database,
                expected=expected,
                pinned=pinned,
                protected={old.name},
                originals=originals,
            )
            assert dict(_metadata_rows(old)) == old_rows
        finally:
            client._admin_client.delete_database(database)
    finally:
        client.close()


def _discover(drill):
    """Reconstruct profiles from the catalog and compare to independent setup evidence."""
    client = drill.client
    if client.get_settings().is_persistent or client.database != drill.database:
        raise SemanticRetentionError("fixture destination changed")
    count = client.count_collections()
    if not 0 < count <= 32:
        raise SemanticRetentionError("invalid catalog size")
    catalog, profiles = {}, {}
    for offset in range(0, count + 1, 4):
        page = client.list_collections(limit=4, offset=offset)
        if len(page) != min(4, count - offset):
            raise SemanticRetentionError("incomplete catalog")
        for item in page:
            if item.name in catalog or item.id in catalog.values():
                raise SemanticRetentionError("duplicate collection")
            catalog[item.name] = item.id
            if item.name in drill.protected:
                continue
            meta = item.metadata or {}
            if meta.get("dle_disposable_test_data") is not True:
                raise SemanticRetentionError("disposable marker required")
            profile = SemanticIndexProfile(
                weights_sha256=meta.get("dle_embedding_weights"),
                manifest_sha256=meta.get("dle_embedding_manifest"),
                dimensions=meta.get("dle_embedding_dimensions"),
                min_relevance_score=meta.get("dle_min_relevance"),
                chunking_revision=meta.get("dle_chunking_revision"),
            )
            logical = item.name.removeprefix(f"dle_sem_{profile.profile_id[:16]}_")
            profile.validate_collection(logical, item)
            profiles[profile.profile_id] = profile
    names = {
        profile.collection_name(logical)
        for profile in profiles.values()
        for logical in LOGICAL_COLLECTIONS
    }
    if (
        not profiles
        or profiles.keys() != drill.expected
        or names != catalog.keys() - drill.protected
        or catalog != drill.pinned
        or client.count_collections() != count
    ):
        raise SemanticRetentionError("profile inventory changed")
    return [ProfiledChromaBackend(client, profiles[key]) for key in sorted(profiles)]


def _preflight(drill):
    stores = _discover(drill)
    # Every collection must contain the original fixture or its exact
    # post-deletion survivors. A corrupted selector must not erase another user.
    for store in stores:
        for logical in LOGICAL_COLLECTIONS:
            item = store._get_collection(logical)
            if item.id != drill.pinned[item.name]:
                raise SemanticRetentionError("collection replaced")
            rows = dict(_metadata_rows(_fixture_reader(item, logical, store.profile)))
            original = drill.originals[item.name]
            survivor = SURVIVORS.get(logical)
            if rows != original and rows != (
                {survivor: original[survivor]} if survivor else {}
            ):
                raise SemanticRetentionError("unexpected ownership or membership")
    return stores


def _verify(stores):
    return verify_inactive_semantic_retention(
        stores,
        subject=DeletionSubject("user", "1", "shared"),
        session_ids=[synthetic.SESSION],
        message_ids=[synthetic.MESSAGE],
        knowledge_uids=[synthetic.NODE],
    )


def _propagate(drill, after_first=None):
    for index, store in enumerate(_preflight(drill)):
        store.delete_chat_session(synthetic.SESSION)
        _preflight(drill)
        store.delete_parent_embeddings("knowledge_nodes", synthetic.NODE)
        if index == 0 and after_first:
            after_first()
        _preflight(drill)
    return _verify(_discover(drill))


def _assert_survivors(drill):
    for store in _preflight(drill):
        for logical, survivor in SURVIVORS.items():
            item = store._get_collection(logical)
            assert dict(_metadata_rows(item)) == {
                survivor: drill.originals[item.name][survivor]
            }


def test_interrupted_propagation_retries_without_losing_other_owners(drill):
    def interrupt():
        raise InterruptedError

    with pytest.raises(InterruptedError):
        _propagate(drill, interrupt)
    first, second = _discover(drill)
    assert _verify([first]) == 2
    with pytest.raises(SemanticRetentionError, match="remnant"):
        _verify([first, second])
    assert _propagate(drill) == 4
    _assert_survivors(drill)


def test_knowledge_failure_after_chat_delete_replays_the_partial_profile(
    drill, monkeypatch
):
    def unavailable(*_args):
        raise InterruptedError("synthetic knowledge interruption")

    with monkeypatch.context() as patch:
        patch.setattr(ProfiledChromaBackend, "delete_parent_embeddings", unavailable)
        with pytest.raises(InterruptedError, match="knowledge interruption"):
            _propagate(drill)
    first, second = _discover(drill)
    assert first._get_collection("chat_history").count() == 1
    assert first._get_collection("knowledge_nodes").count() == 3
    assert second._get_collection("chat_history").count() == 3
    with pytest.raises(SemanticRetentionError, match="remnant"):
        _verify([first])
    assert _propagate(drill) == 4
    assert _propagate(drill) == 4
    _assert_survivors(drill)


@pytest.mark.parametrize(
    "fault",
    ["unlisted", "unexpected", "incomplete", "truncated", "hash", "marker", "owner"],
)
def test_invalid_roster_or_metadata_stops_before_any_delete(drill, fault, monkeypatch):
    first, second = _discover(drill)
    item = second._get_collection("documents")
    if fault == "unlisted":
        drill.expected.remove(second.profile.profile_id)
    elif fault == "unexpected":
        extra = SemanticIndexProfile("c" * 64, "1" * 64)
        _create(
            drill.client,
            extra.collection_name("chat_history"),
            {**extra.collection_metadata, "dle_disposable_test_data": True},
            {},
        )
    elif fault == "incomplete":
        drill.client.delete_collection(item.name)
    elif fault == "truncated":
        list_page = drill.client.list_collections
        monkeypatch.setattr(
            drill.client, "list_collections", lambda **kw: list_page(**kw)[:-1]
        )
    elif fault == "hash":
        item.modify(metadata={**item.metadata, "dle_semantic_profile": "f" * 64})
    elif fault == "marker":
        item.modify(metadata={**item.metadata, "dle_disposable_test_data": 1})
    else:
        second._get_collection("chat_history").update(
            ids=[synthetic.OTHER_MESSAGE], metadatas=[{"session_id": synthetic.SESSION}]
        )
    with pytest.raises((SemanticRetentionError, SemanticProfileError)):
        _propagate(drill)
    for logical in SURVIVORS:
        assert first._get_collection(logical).count() == 3


@pytest.mark.parametrize("fault", ["removed", "swapped", "revoked"])
def test_change_between_profiles_stops_before_next_profile(drill, fault):
    _, second = _discover(drill)
    item = second._get_collection("documents")

    def change():
        if fault == "revoked":
            item.modify(metadata={**item.metadata, "dle_disposable_test_data": False})
        else:
            drill.client.delete_collection(item.name)
            if fault == "swapped":
                _create(drill.client, item.name, item.metadata, {})

    with pytest.raises(SemanticRetentionError):
        _propagate(drill, change)
    for logical in SURVIVORS:
        assert second._get_collection(logical).count() == 3
