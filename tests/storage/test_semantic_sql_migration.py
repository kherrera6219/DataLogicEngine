"""Batch coordinator tests without touching a real or customer database."""

from contextlib import contextmanager, nullcontext
from pathlib import Path
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
from uuid import UUID

import pytest

from backend.services.local_sentence_embedding import LocalSentenceEmbedding
from backend.services.rag_service import RAGService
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
        return SimpleNamespace(
            get_isolation_level=lambda: "READ COMMITTED",
            scalar=lambda _sql, params: str(params["ms"]),
        )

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


class FakeProvider(LocalSentenceEmbedding):
    def __init__(self):
        self.expected_weights_sha256 = "1" * 64
        self.expected_manifest_sha256 = "2" * 64
        self.dimensions = 2

    def chunk_spans(self, *_args, **_kwargs):
        return [("hello", 0, 5)]

    def __call__(self, _text):
        return [0.6, 0.8]


class Candidate:
    def __init__(self):
        self.id = "disposable-candidate"
        self.rows = {}

    def count(self):
        return len(self.rows)

    def get(self, *, include, ids=None, where=None, offset=0, limit=None):
        selected = list(self.rows)
        if ids is not None:
            selected = [mid for mid in selected if mid in ids]
        if where is not None:
            parent = where["vector_parent_id"]["$eq"]
            selected = [
                mid
                for mid in selected
                if self.rows[mid]["metadatas"]["vector_parent_id"] == parent
            ]
        selected = selected[offset:][:limit]
        return {
            "ids": selected,
            **{k: [self.rows[mid][k] for mid in selected] for k in include},
        }

    def delete(self, *, where):
        for mid in self.get(where=where, include=[])["ids"]:
            del self.rows[mid]

    def upsert(self, *, ids, **columns):
        for i, mid in enumerate(ids):
            self.rows[mid] = {k: values[i] for k, values in columns.items()}


@pytest.fixture
def setup(monkeypatch, tmp_path):
    ids = [UUID(int=1), UUID(int=2), UUID(int=3)]
    monkeypatch.setattr(migration, "Session", lambda _engine: FakeSession(ids))
    monkeypatch.setattr(migration, "_require_staging_prerequisites", lambda: None)
    monkeypatch.setattr(migration, "_require_managed_runtime", lambda *_: None)
    monkeypatch.setattr(migration, "chat_index_guard", lambda _root: nullcontext())
    provider = FakeProvider()
    profile = SimpleNamespace(
        record_metadata={},
        dimensions=2,
        profile_id="profile",
        weights_sha256=provider.expected_weights_sha256,
        manifest_sha256=provider.expected_manifest_sha256,
    )
    target = ProfiledChromaBackend(None, profile)
    candidate = Candidate()
    monkeypatch.setattr(target, "_get_collection", lambda *_: candidate)
    rag = RAGService(
        vector_store=target,
        embedding_provider=provider,
        embedding_revision="revision",
        embedding_dimensions=2,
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


@pytest.mark.parametrize("options", [{}, {"resume": True}])
def test_staging_is_disabled_before_inspecting_any_runtime_or_service(options):
    class Untouchable:
        def __getattribute__(self, _name):
            raise AssertionError("disabled staging accessed a runtime or service")

    target = Untouchable()
    with pytest.raises(migration.SemanticMigrationError, match="staging_disabled"):
        migration.stage_semantic_sql_batch(
            engine=target, runtime=target, rag=target, kind="chat", **options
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
    candidate = rag._get_vector_store()._get_collection("chat_history")

    def source(*args):
        return {**_chat_source(*args), "text": "changed" if candidate.rows else "hello"}

    monkeypatch.setattr(migration, "_source", source)
    with pytest.raises(
        migration.SemanticMigrationError, match="semantic_source_changed"
    ):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat", limit=1
        )
    assert len(candidate.rows) == 1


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

    def write(_store, _logical, family):
        assert active
        message_id, text = family.parent_id, family.chunks[0]
        locks[-1].append(message_id)
        writes.append(message_id)
        destination[message_id] = text
        if len(writes) == 1:
            cancel.set()
        return len(family.ids)

    class CursorSession(FakeSession):
        def filter(self, clause):
            self.ids = [item for item in self.ids if item > clause.right.value]
            return self

    monkeypatch.setattr(migration, "Session", lambda _engine: CursorSession(ids))
    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "_source", _chat_source)
    monkeypatch.setattr(rag, "_write_local_family", write)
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

    def write(_store, _logical, family):
        writes.append(family.parent_id)
        return len(family.ids)

    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(migration, "_source", source)
    monkeypatch.setattr(rag, "_write_local_family", write)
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

    def write(_store, _logical, family):
        writes.append(True)
        if phase == "write":
            rag._get_vector_store().profile.profile_id = "replacement"
        return len(family.ids)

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
    monkeypatch.setattr(rag, "_write_local_family", write)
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


@pytest.fixture
def resumable(setup, monkeypatch):
    ids, rag, runtime, engine, verified = setup
    root = runtime.runtime_root / "migrations"
    root.mkdir()
    collection = Candidate()
    destination = [object(), "127.0.0.1", 18000]
    writes = []

    class OrderedSession(FakeSession):
        def filter(self, clause):
            self.ids = [item for item in self.ids if item > clause.right.value]
            return self

    def write(_store, _logical, family):
        writes.append(family.parent_id)
        return len(family.ids)

    monkeypatch.setattr(migration, "Session", lambda _engine: OrderedSession(ids))
    monkeypatch.setattr(migration, "_source", _chat_source)
    monkeypatch.setattr(
        migration, "_require_managed_runtime", lambda *_: tuple(destination)
    )
    monkeypatch.setattr(
        rag._get_vector_store(), "_get_collection", lambda *_: collection
    )
    monkeypatch.setattr(rag, "_write_local_family", write)
    return SimpleNamespace(
        options=dict(
            engine=engine, runtime=runtime, rag=rag, kind="chat", limit=1, resume=True
        ),
        path=root / "semantic-chat.checkpoint",
        collection=collection,
        destination=destination,
        writes=writes,
        verified=verified,
        ids=list(map(str, ids)),
    )


def test_resume_revalidates_last_family_and_advances_only_on_success(resumable):
    ctx = resumable
    stage = migration.stage_semantic_sql_batch
    first = stage(**ctx.options)
    assert first["cursor"] == ctx.ids[0]
    raw = ctx.path.read_bytes()
    assert len(raw) == 48
    assert all(
        token not in raw for token in (b"hello", b"revision", b"disposable-candidate")
    )
    # A restarted process has a new HTTP client to the same managed collection.
    ctx.destination[0] = object()
    second = stage(**ctx.options)
    assert second["cursor"] == ctx.ids[1]
    assert ctx.writes == ctx.ids[:2]
    assert [item["parent_id"] for item in ctx.verified] == [ctx.ids[0], *ctx.ids[:2]]
    assert stage(**ctx.options)["has_more"] is False
    final = ctx.path.read_bytes()
    assert stage(**ctx.options)["processed"] == 0
    assert ctx.writes == ctx.ids and ctx.path.read_bytes() == final


@pytest.mark.parametrize(
    "change", ["profile", "origin", "collection", "installation", "revision", "kind"]
)
def test_resume_refuses_foreign_progress_before_staging(resumable, change):
    ctx = resumable
    migration.stage_semantic_sql_batch(**ctx.options)
    rag = ctx.options["rag"]
    if change == "profile":
        rag._get_vector_store().profile.profile_id = "other-profile"
    elif change == "origin":
        ctx.destination[2] += 1
    elif change == "collection":
        ctx.collection.id = "replacement"
    elif change == "installation":
        ctx.options["runtime"].instance_id = "replacement"
    elif change == "revision":
        rag.embedding_revision = "other-model"
    else:
        ctx.options["kind"] = "knowledge"
        ctx.path.with_name("semantic-knowledge.checkpoint").write_bytes(
            ctx.path.read_bytes()
        )
    with pytest.raises(migration.SemanticMigrationError, match="checkpoint_mismatch"):
        migration.stage_semantic_sql_batch(**ctx.options)
    assert ctx.writes == ctx.ids[:1]


@pytest.mark.parametrize("damage", ["short", "extra", "changed"])
def test_damaged_checkpoint_does_not_restart_from_zero(resumable, damage):
    ctx = resumable
    migration.stage_semantic_sql_batch(**ctx.options)
    original = ctx.path.read_bytes()
    damaged = {
        "short": original[:-1],
        "extra": original + b"x",
        "changed": b"x" + original[1:],
    }[damage]
    ctx.path.write_bytes(damaged)
    with pytest.raises(migration.SemanticMigrationError, match="checkpoint_"):
        migration.stage_semantic_sql_batch(**ctx.options)
    assert ctx.writes == ctx.ids[:1] and ctx.path.read_bytes() == damaged


def test_missing_checkpoint_anchor_stops_before_later_writes(resumable, monkeypatch):
    ctx = resumable
    migration.stage_semantic_sql_batch(**ctx.options)
    original = ctx.path.read_bytes()

    def source(session, kind, item, key):
        if str(item) == ctx.ids[0]:
            raise migration.SemanticMigrationError("semantic_source_missing")
        return _chat_source(session, kind, item, key)

    monkeypatch.setattr(migration, "_source", source)
    with pytest.raises(migration.SemanticMigrationError, match="source_missing"):
        migration.stage_semantic_sql_batch(**ctx.options)
    assert ctx.writes == ctx.ids[:1] and ctx.path.read_bytes() == original


def test_interrupted_replace_leaves_old_checkpoint_and_retries_same_family(
    resumable, monkeypatch
):
    ctx = resumable
    migration.stage_semantic_sql_batch(**ctx.options)
    original = ctx.path.read_bytes()

    def fail(*_args):
        raise OSError("synthetic interruption")

    with monkeypatch.context() as patch:
        patch.setattr(migration.os, "replace", fail)
        with pytest.raises(
            migration.SemanticMigrationError, match="checkpoint_write_failed"
        ):
            migration.stage_semantic_sql_batch(**ctx.options)
    assert ctx.path.read_bytes() == original
    assert list(ctx.path.parent.iterdir()) == [ctx.path]
    assert migration.stage_semantic_sql_batch(**ctx.options)["cursor"] == ctx.ids[1]
    assert ctx.writes == [*ctx.ids[:2], ctx.ids[1]]


def test_cancel_during_verification_leaves_prior_progress(resumable, monkeypatch):
    ctx = resumable
    migration.stage_semantic_sql_batch(**ctx.options)
    original = ctx.path.read_bytes()
    cancel = Event()

    def verified(_collection, *, parent_id, **_kwargs):
        if parent_id == ctx.ids[1]:
            cancel.set()

    monkeypatch.setattr(migration, "verify_semantic_family", verified)
    with pytest.raises(migration.SemanticMigrationError, match="cancelled"):
        migration.stage_semantic_sql_batch(**ctx.options, cancel_event=cancel)
    assert ctx.writes == ctx.ids[:2] and ctx.path.read_bytes() == original


def test_slow_coordinator_cannot_overwrite_concurrent_checkpoint(
    resumable, monkeypatch
):
    ctx = resumable
    stage = migration.stage_semantic_sql_batch
    stage(**ctx.options)
    original_guard = migration.chat_index_guard
    calls = 0

    @contextmanager
    def interleaved(root):
        nonlocal calls
        calls += 1
        if calls == 3:
            # Another coordinator advances after our first family.
            with monkeypatch.context() as patch:
                patch.setattr(migration, "chat_index_guard", original_guard)
                assert stage(**{**ctx.options, "limit": 2})["cursor"] == ctx.ids[2]
        with original_guard(root):
            yield

    monkeypatch.setattr(migration, "chat_index_guard", interleaved)
    with pytest.raises(migration.SemanticMigrationError, match="checkpoint_changed"):
        stage(**{**ctx.options, "limit": 2})
    assert stage(**ctx.options)["processed"] == 0


def test_checkpointed_mode_rejects_caller_cursor(resumable):
    ctx = resumable
    with pytest.raises(migration.SemanticMigrationError, match="configuration_invalid"):
        migration.stage_semantic_sql_batch(**ctx.options, cursor=ctx.ids[1])
    assert not ctx.path.exists() and not ctx.writes


@pytest.mark.parametrize("boundary", ["before", "after"])
def test_process_exit_during_checkpoint_releases_lock_and_preserves_cursor(
    tmp_path, boundary
):
    (tmp_path / "migrations").mkdir()
    child = """
import os
from pathlib import Path
import sys
from uuid import UUID
from backend.storage import semantic_sql_migration as migration

root = Path(sys.argv[1])
checkpoint = migration._BatchCheckpoint(root, "chat", ("synthetic",))
replace = os.replace
def stop(source, dest):
    if sys.argv[2] == "after":
        replace(source, dest)
    os._exit(37)

with migration.chat_index_guard(root):
    checkpoint.publish(None, UUID(int=1))
    migration.os.replace = stop
    checkpoint.publish(UUID(int=1), UUID(int=2))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", child, str(tmp_path), boundary],
        cwd=Path(__file__).resolve().parents[2],
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 37, result.stderr
    with migration.chat_index_guard(tmp_path, timeout_seconds=2):
        checkpoint = migration._BatchCheckpoint(tmp_path, "chat", ("synthetic",))
        previous = UUID(int=1 if boundary == "before" else 2)
        assert checkpoint.read() == previous
        checkpoint.publish(previous, UUID(int=3))
        assert checkpoint.read() == UUID(int=3)


def test_empty_cursor_cannot_silently_restart_batch(setup):
    _, rag, runtime, engine, calls = setup
    with pytest.raises(migration.SemanticMigrationError, match="cursor_invalid"):
        migration.stage_semantic_sql_batch(
            engine=engine, runtime=runtime, rag=rag, kind="chat", cursor=""
        )
    assert not calls


@pytest.fixture
def checked(resumable, monkeypatch):
    """Exercise the real writer and verifier against an in-memory candidate."""
    from backend.storage.semantic_family_verification import verify_semantic_family

    rag = resumable.options["rag"]
    monkeypatch.setattr(rag, "_write_local_family", RAGService._write_local_family)
    monkeypatch.setattr(migration, "verify_semantic_family", verify_semantic_family)
    return resumable


@pytest.mark.parametrize("kind", ["chat", "knowledge"])
def test_all_model_work_outside_lock_and_real_writes_serialized(
    checked, monkeypatch, kind
):
    active = False
    calls = []
    writes = []
    upsert = checked.collection.upsert

    @contextmanager
    def guard(_root):
        nonlocal active
        assert not active
        active = True
        try:
            yield
        finally:
            active = False

    def source(*args):
        if kind == "chat":
            return _chat_source(*args)
        return {
            "kind": kind,
            "id": f"ki_{args[2]}",
            "text": "hello",
            "node_type": "document",
            "metadata": {
                "user_id": 7,
                "tenant_id": "team",
                "chunk_index": 4,
                "chunk_count": 5,
            },
        }

    def spans(_provider, _text, *, max_tokens):
        assert not active
        return [("he", 0, 2), ("llo", 2, 5)]

    def embed(_provider, text):
        assert not active
        calls.append(text)
        return [0.6, 0.8]

    def write(**kwargs):
        assert active
        writes.append(kwargs["ids"])
        upsert(**kwargs)

    monkeypatch.setattr(migration, "_source", source)
    monkeypatch.setattr(migration, "chat_index_guard", guard)
    monkeypatch.setattr(FakeProvider, "chunk_spans", spans)
    monkeypatch.setattr(FakeProvider, "__call__", embed)
    monkeypatch.setattr(checked.collection, "upsert", write)
    options = {**checked.options, "kind": kind}
    for cursor in checked.ids[:2]:
        assert migration.stage_semantic_sql_batch(**options)["cursor"] == cursor
    assert not active
    assert (
        calls == ["he", "llo"] * 6
    )  # Two writes and a resume anchor, each recomputed.
    parents = [("" if kind == "chat" else "ki_") + mid for mid in checked.ids[:2]]
    assert writes == [[mid, mid + ":chunk:1"] for mid in parents]
    child = checked.collection.rows[parents[0] + ":chunk:1"]["metadatas"]
    assert child["chunk_index"] == (1 if kind == "chat" else 4)
    assert child["user_id"] == ("u" if kind == "chat" else 7)


@pytest.mark.parametrize(
    "fault",
    ["source_limit", "metadata_limit", "span_limit", "span_invalid", "inventory_limit"],
)
def test_per_family_limits_fail_before_any_mutation(checked, monkeypatch, fault):
    def source(*args):
        row = _chat_source(*args)
        if fault == "source_limit":
            row["text"] = "x" * 65_537
        if fault == "metadata_limit":
            row["metadata"] = {"note": "x" * 65_537}
        return row

    if fault.startswith("span"):
        spans = [("hello", 0, 5)] * 101 if fault == "span_limit" else [("ello", 1, 5)]
        monkeypatch.setattr(FakeProvider, "chunk_spans", lambda *_a, **_kw: spans)
    if fault == "inventory_limit":
        monkeypatch.setattr(checked.collection, "count", lambda: 1_000)
    monkeypatch.setattr(migration, "_source", source)
    with pytest.raises(migration.SemanticMigrationError, match=fault):
        migration.stage_semantic_sql_batch(**checked.options)
    assert not checked.collection.rows and not checked.path.exists()


@pytest.mark.parametrize("fault", ["source", "tombstone", "provider", "candidate"])
def test_plan_cannot_outlive_its_authority_or_destination(checked, monkeypatch, fault):
    @contextmanager
    def guard(_root):
        if fault == "source":
            monkeypatch.setattr(
                migration,
                "_source",
                lambda *a: {**_chat_source(*a), "user_id": "different"},
            )
        elif fault == "tombstone":

            def deleted(*_args):
                raise migration.SemanticMigrationError("semantic_source_owner_deleted")

            monkeypatch.setattr(migration, "_source", deleted)
        elif fault == "provider":
            checked.options["rag"]._embedding_provider = FakeProvider()
        else:
            checked.collection.id = "replacement"
        yield

    monkeypatch.setattr(migration, "chat_index_guard", guard)
    with pytest.raises(migration.SemanticMigrationError, match="changed|owner_deleted"):
        migration.stage_semantic_sql_batch(**checked.options)
    assert not checked.collection.rows and not checked.path.exists()


@pytest.mark.parametrize("fault", ["extra", "boolean", "missing"])
def test_metadata_drift_stops_publication_and_unsafe_retry(checked, monkeypatch, fault):
    target = checked.collection
    upsert = target.upsert

    def corrupt(**kwargs):
        upsert(**kwargs)
        metadata = target.rows[checked.ids[0]]["metadatas"]
        if fault == "extra":
            metadata["owner_user_id"] = "another"
        elif fault == "boolean":
            metadata["vector_chunk_index"] = False  # Equal to 0 but not the same type.
        else:
            metadata.pop("role")

    monkeypatch.setattr(target, "upsert", corrupt)
    with pytest.raises(migration.SemanticMigrationError, match="metadata_mismatch"):
        migration.stage_semantic_sql_batch(**checked.options)
    monkeypatch.setattr(target, "delete", lambda **_: pytest.fail("unsafe delete"))
    with pytest.raises(migration.SemanticMigrationError, match="metadata_mismatch"):
        migration.stage_semantic_sql_batch(**checked.options)
    assert not checked.path.exists()


def test_inconsistent_model_results_never_replace_a_family(checked, monkeypatch):
    vectors = iter([[0.6, 0.8], [0.8, 0.6]])
    monkeypatch.setattr(FakeProvider, "__call__", lambda *_args: next(vectors))
    with pytest.raises(migration.SemanticMigrationError, match="embedding_changed"):
        migration.stage_semantic_sql_batch(**checked.options)
    assert not checked.collection.rows and not checked.path.exists()


@pytest.mark.parametrize("phase", ["plan", "write", "fsync", "cancel"])
def test_uncertain_work_never_advances_prior_checkpoint(checked, monkeypatch, phase):
    stage = migration.stage_semantic_sql_batch
    stage(**checked.options)
    original = checked.path.read_bytes()
    clock = [0.0]
    cancel = Event()
    monkeypatch.setattr(migration, "monotonic", lambda: clock[0])
    if phase == "plan":

        def slow_model(*_args):
            clock[0] += 31
            return [0.6, 0.8]

        monkeypatch.setattr(FakeProvider, "__call__", slow_model)
    elif phase == "write":
        upsert = checked.collection.upsert

        def slow_write(**kwargs):
            upsert(**kwargs)
            clock[0] += 3

        monkeypatch.setattr(checked.collection, "upsert", slow_write)
    else:
        fsync = migration.os.fsync

        def before_replace(fd):
            fsync(fd)
            if phase == "cancel":
                cancel.set()
            else:
                clock[0] += 3

        monkeypatch.setattr(migration.os, "fsync", before_replace)
    reason = "cancelled" if phase == "cancel" else "deadline_exceeded"
    with pytest.raises(migration.SemanticMigrationError, match=reason):
        stage(**checked.options, cancel_event=cancel)
    assert checked.path.read_bytes() == original
    assert list(checked.path.parent.iterdir()) == [checked.path]
    assert len(checked.collection.rows) == (1 if phase == "plan" else 2)
