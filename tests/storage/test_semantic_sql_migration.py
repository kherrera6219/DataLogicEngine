"""Batch coordinator tests without touching a real or customer database."""

from contextlib import contextmanager, nullcontext
from threading import Event
from types import SimpleNamespace
from uuid import UUID

import pytest

from backend.storage import semantic_sql_migration as migration
from backend.storage.chroma_http import ChromaHttpClient
from backend.storage.semantic_index_profile import ProfiledChromaBackend


class FakeSession:
    def __init__(self, ids):
        self.ids = ids

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def connection(self):
        return SimpleNamespace(get_isolation_level=lambda: "READ COMMITTED")

    def query(self, *_args):
        return self

    def order_by(self, *_args):
        return self

    def filter(self, *_args):
        return self

    def limit(self, count):
        return SimpleNamespace(all=lambda: [(item,) for item in self.ids[:count]])

    def expire_all(self):
        pass


class FakeProvider:
    def chunk_spans(self, *_args, **_kwargs):
        return [("hello", 0, 5)]

    def __call__(self, _text):
        return [0.6, 0.8]


@pytest.fixture
def setup(monkeypatch, tmp_path):
    ids = [UUID(int=1), UUID(int=2), UUID(int=3)]
    monkeypatch.setattr(migration, "Session", lambda _engine: FakeSession(ids))
    monkeypatch.setattr(migration, "_require_staging_prerequisites", lambda: None)
    monkeypatch.setattr(migration, "_require_managed_runtime", lambda *_: None)
    monkeypatch.setattr(migration, "chat_index_guard", lambda _root: nullcontext())
    target = object.__new__(ProfiledChromaBackend)
    target.profile = SimpleNamespace(
        record_metadata={}, dimensions=2, profile_id="profile"
    )
    monkeypatch.setattr(ProfiledChromaBackend, "_get_collection", lambda *_: object())
    provider = FakeProvider()
    rag = SimpleNamespace(
        _uses_local_model=lambda: True,
        _get_vector_store=lambda: target,
        _embedding_provider=provider,
        COLLECTION_CHAT_HISTORY="chat_history",
        COLLECTION_KNOWLEDGE="knowledge_nodes",
        embedding_revision="revision",
        store_chat_message=lambda *_args, **_kwargs: True,
    )
    runtime = SimpleNamespace(
        runtime_root=tmp_path,
        instance_id="id",
        ownership=SimpleNamespace(identity=None),
    )
    engine = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    calls = []
    monkeypatch.setattr(
        migration, "verify_semantic_family", lambda *_a, **kw: calls.append(kw)
    )
    return ids, rag, runtime, engine, calls


def test_staging_is_disabled_before_inspecting_any_runtime_or_service():
    class Untouchable:
        def __getattribute__(self, _name):
            raise AssertionError("disabled staging accessed a runtime or service")

    target = Untouchable()
    with pytest.raises(migration.SemanticMigrationError, match="staging_disabled"):
        migration.stage_semantic_sql_batch(
            engine=target, runtime=target, rag=target, kind="chat"
        )


def test_bounded_batch_requires_profile_and_returns_cursor(setup, monkeypatch):
    ids, rag, runtime, engine, calls = setup
    monkeypatch.setattr(
        migration,
        "_source",
        lambda _s, _k, item, _key: {
            "kind": "chat",
            "id": str(item),
            "text": "hello",
            "session_id": "s",
            "user_id": "owner",
            "role": "user",
        },
    )
    result = migration.stage_semantic_sql_batch(
        engine=engine, runtime=runtime, rag=rag, kind="chat", limit=2
    )
    assert result == {
        "status": "staged_not_activated",
        "kind": "chat",
        "processed": 2,
        "cursor": str(ids[1]),
        "has_more": True,
        "profile_id": "profile",
    }
    assert [call["parent_id"] for call in calls] == [str(ids[0]), str(ids[1])]


def test_drift_after_write_rejects_batch_without_cursor(setup, monkeypatch):
    _ids, rag, runtime, engine, _calls = setup
    states = iter(
        [
            {
                "kind": "chat",
                "id": "p",
                "text": "hello",
                "session_id": "s",
                "user_id": "u",
                "role": "user",
            },
            {
                "kind": "chat",
                "id": "p",
                "text": "changed",
                "session_id": "s",
                "user_id": "u",
                "role": "user",
            },
        ]
    )
    monkeypatch.setattr(migration, "_source", lambda *_args: next(states))
    with pytest.raises(
        migration.SemanticMigrationError, match="semantic_source_changed"
    ):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat", limit=1
        )


def test_rejects_sqlite_and_invalid_bounds(setup):
    _ids, rag, runtime, _engine, _calls = setup
    with pytest.raises(migration.SemanticMigrationError, match="configuration_invalid"):
        migration.stage_semantic_sql_batch(
            engine=SimpleNamespace(dialect=SimpleNamespace(name="sqlite")),
            runtime=runtime,
            rag=rag,
            kind="chat",
        )
    with pytest.raises(migration.SemanticMigrationError, match="configuration_invalid"):
        migration.stage_semantic_sql_batch(
            engine=SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
            runtime=runtime,
            rag=rag,
            kind="chat",
            limit=0,
        )


def test_managed_destination_is_checked_before_any_client_io(monkeypatch):
    from flask import Flask
    from extensions import db

    app = Flask(__name__)
    engine, runtime = object(), object()
    settings = {"chroma_host": "127.0.0.1", "chroma_port": 18000}
    monkeypatch.setattr(type(db), "engine", property(lambda _self: engine))
    app.extensions.update(
        dle_runtime=runtime,
        dle_data_plane_manager=SimpleNamespace(connection_settings=lambda: settings),
        dle_migration_ledger={"status": "ready"},
    )
    monkeypatch.setattr(
        ChromaHttpClient, "_request", lambda *_a, **_k: pytest.fail("unexpected I/O")
    )
    with app.app_context(), ChromaHttpClient(host="127.0.0.1", port=18000) as client:
        store = SimpleNamespace(_client=client)
        migration._require_managed_runtime(engine, runtime, store)
        for key, value in [
            ("chroma_port", 18001),
            ("chroma_port", True),
            ("chroma_host", "127.0.0.2"),
            ("chroma_host", None),
        ]:
            with monkeypatch.context() as patch:
                patch.setitem(settings, key, value)
                with pytest.raises(
                    migration.SemanticMigrationError, match="destination_invalid"
                ):
                    migration._require_managed_runtime(engine, runtime, store)
        for name in ("database", "tenant"):
            with monkeypatch.context() as patch:
                patch.setattr(client, name, "other")
                with pytest.raises(
                    migration.SemanticMigrationError, match="destination_invalid"
                ):
                    migration._require_managed_runtime(engine, runtime, store)
        with pytest.raises(
            migration.SemanticMigrationError, match="destination_invalid"
        ):
            migration._require_managed_runtime(
                engine, runtime, SimpleNamespace(_client=None)
            )
        app.extensions["dle_migration_ledger"] = {"status": "pending"}
        with pytest.raises(
            migration.SemanticMigrationError, match="destination_unavailable"
        ):
            migration._require_managed_runtime(engine, runtime, store)


def _chat_source(_session, _kind, item, _key):
    return {
        "kind": "chat",
        "id": str(item),
        "text": "hello",
        "session_id": "s",
        "user_id": "u",
        "role": "user",
    }


def test_cancelled_batch_replays_from_previous_cursor_with_one_family_per_lock(
    setup, monkeypatch
):
    ids, rag, runtime, engine, verified = setup
    cancel = Event()
    writes = []
    destination = {}
    locks = []
    active = False

    @contextmanager
    def guard(_root):
        nonlocal active
        assert not active
        active = True
        locks.append([])
        try:
            yield
        finally:
            active = False

    def write(_session, message_id, _role, text, **kwargs):
        assert active
        locks[-1].append(message_id)
        writes.append(message_id)
        destination[message_id] = text
        if len(writes) == 1:
            cancel.set()
        return True

    class CursorSession(FakeSession):
        def filter(self, clause):
            self.ids = [item for item in self.ids if item > clause.right.value]
            return self

    monkeypatch.setattr(migration, "Session", lambda _engine: CursorSession(ids))
    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "_source", _chat_source)
    monkeypatch.setattr(rag, "store_chat_message", write)
    options = dict(
        engine=engine,
        runtime=runtime,
        rag=rag,
        kind="chat",
        cursor=str(ids[0]),
        cancel_event=cancel,
    )
    with pytest.raises(migration.SemanticMigrationError, match="cancelled"):
        migration.stage_semantic_sql_batch(**options)
    assert not active
    assert writes == [str(ids[1])]
    assert [item["parent_id"] for item in verified] == writes
    cancel.clear()
    result = migration.stage_semantic_sql_batch(**options)
    assert result["cursor"] == str(ids[2]) and result["has_more"] is False
    assert writes == [str(ids[1]), str(ids[1]), str(ids[2])]
    assert locks == [[item] for item in writes]
    assert destination == {str(item): "hello" for item in ids[1:]}
    assert [item["parent_id"] for item in verified] == writes
    assert not active


def test_delete_between_families_stops_staging_without_writing_deleted_source(
    setup, monkeypatch
):
    ids, rag, runtime, engine, verified = setup
    deleted = set()

    @contextmanager
    def guard(_root):
        yield
        deleted.add(ids[1])

    def source(session, kind, item, key):
        if item in deleted:
            raise migration.SemanticMigrationError("semantic_source_missing")
        return _chat_source(session, kind, item, key)

    writes = []

    def write(_session, message_id, *_args, **_kwargs):
        writes.append(message_id)
        return True

    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "_source", source)
    monkeypatch.setattr(rag, "store_chat_message", write)
    with pytest.raises(migration.SemanticMigrationError, match="source_missing"):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat"
        )
    assert writes == [str(ids[0])]
    assert [item["parent_id"] for item in verified] == writes


def test_changed_profile_cannot_receive_the_rest_of_a_batch(setup, monkeypatch):
    ids, rag, runtime, engine, verified = setup

    @contextmanager
    def guard(_root):
        yield
        rag._get_vector_store().profile.profile_id = "different"

    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "_source", _chat_source)
    with pytest.raises(migration.SemanticMigrationError, match="destination_changed"):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat"
        )
    assert [item["parent_id"] for item in verified] == [str(ids[0])]


@pytest.mark.parametrize("phase", ["source", "write", "verify", "release"])
def test_final_family_cannot_acknowledge_destination_drift(setup, monkeypatch, phase):
    _ids, rag, runtime, engine, _verified = setup
    endpoint = [object(), "127.0.0.1", 18000]
    writes = []

    def source(*args):
        if phase == "source":
            runtime.instance_id = "replacement"
        return _chat_source(*args)

    def write(*_args, **_kwargs):
        writes.append(True)
        if phase == "write":
            rag._get_vector_store().profile.profile_id = "replacement"
        return True

    def verify(*_args, **_kwargs):
        if phase == "verify":
            endpoint[0] = object()

    @contextmanager
    def guard(_root):
        yield
        if phase == "release":
            endpoint[2] = 18001

    monkeypatch.setattr(
        migration, "_require_managed_runtime", lambda *_: tuple(endpoint)
    )
    monkeypatch.setattr(migration, "_source", source)
    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "verify_semantic_family", verify)
    monkeypatch.setattr(rag, "store_chat_message", write)
    with pytest.raises(migration.SemanticMigrationError, match="destination_changed"):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat", limit=1
        )
    assert writes == ([] if phase == "source" else [True])


def test_cancel_before_start_and_during_final_verification(setup, monkeypatch):
    _ids, rag, runtime, engine, _verified = setup
    cancel = Event()
    cancel.set()
    with pytest.raises(migration.SemanticMigrationError, match="cancelled"):
        migration.stage_semantic_sql_batch(
            engine=None, runtime=None, rag=None, kind="chat", cancel_event=cancel
        )
    cancel.clear()
    monkeypatch.setattr(migration, "_source", _chat_source)
    monkeypatch.setattr(
        migration, "verify_semantic_family", lambda *_a, **_kw: cancel.set()
    )
    with pytest.raises(migration.SemanticMigrationError, match="cancelled"):
        migration.stage_semantic_sql_batch(
            engine=engine,
            runtime=runtime,
            rag=rag,
            kind="chat",
            limit=1,
            cancel_event=cancel,
        )
