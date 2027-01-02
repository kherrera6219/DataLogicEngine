"""R-3. Exercise the real local writer and SQL authority on disposable inputs."""

from copy import deepcopy
import hashlib
import hmac
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import event

import models
from backend.services.rag_service import RAGService
from backend.storage import semantic_family_verification
from backend.storage.chroma_http import ChromaCollection
from backend.storage.semantic_family_verification import SemanticFamilyVerificationError
from backend.storage.semantic_index_profile import (
    SemanticIndexProfile,
    SemanticProfileError,
)
from backend.storage.semantic_sql_migration import SemanticMigrationError
from backend.storage.semantic_sql_reconciliation import reconcile_semantic_sql_fixture
from tests.storage import test_semantic_index_profile as profiles
from tests.storage import test_semantic_sql_sources as sql


authority = sql.authority
provider = profiles.local_model


class Candidate:
    """Only the two read operations are exposed to the verifier."""

    def __init__(self, profile, logical):
        self.id = str(uuid4())
        self.name = profile.collection_name(logical)
        self.metadata = {
            **profile.collection_metadata,
            "dle_disposable_test_data": True,
        }
        self._model = SimpleNamespace(configuration_json={"hnsw": {"space": "cosine"}})
        self.rows = {}
        self.groups = {}
        self.scans = 0
        self.lookups = 0

    def count(self):
        return len(self.rows)

    def get(self, *, include, limit, offset=0, where=None):
        if where is None:
            assert include == []
            self.scans += 1
            return {"ids": list(self.rows)[offset : offset + limit]}
        self.lookups += 1
        parent = where["vector_parent_id"]["$eq"]
        ids = self.groups[parent][:limit]
        return {
            "ids": ids,
            **{key: [self.rows[mid][key] for mid in ids] for key in include},
        }


@pytest.fixture
def fixture(authority, provider):
    profile = SemanticIndexProfile(
        provider.expected_weights_sha256, provider.expected_manifest_sha256
    )
    engine = authority.get_bind()
    models.User.__table__.create(engine)
    models.ChatSession.__table__.create(engine)
    models.ChatMessage.__table__.create(engine)

    def build(kind="knowledge", count=2):
        logical = "knowledge_nodes" if kind == "knowledge" else "chat_history"
        candidate = Candidate(profile, logical)

        def capture(_collection, parent, *, ids, texts, embeddings, metadata):
            candidate.groups[parent] = ids
            for mid, text, vector, meta in zip(
                ids, texts, embeddings, metadata, strict=True
            ):
                candidate.rows[mid] = {
                    "documents": text,
                    "embeddings": vector,
                    "metadatas": meta,
                }
            return ids

        writer = RAGService(
            vector_store=SimpleNamespace(replace_embeddings=capture),
            embedding_provider=provider,
        )
        if kind == "knowledge":
            assert writer.ingest_knowledge_node(
                "ki_1",
                "evidence",
                "document",
                {
                    "node_id": "n",
                    "user_id": 7,
                    "tenant_id": "tenant",
                    "source_revision": "rev",
                    "chunk_index": 0,
                    "chunk_count": 1,
                },
            )
        else:
            if count:
                authority.execute(
                    models.User.__table__.insert(),
                    [
                        {
                            "id": i + 1,
                            "username": f"synthetic-{i}",
                            "email": f"test-{i}",
                        }
                        for i in range(count)
                    ],
                )
            for i in range(count):
                sid, mid, owner = uuid4(), uuid4(), i + 1
                text = (
                    f"Question {i} with an overlapping span across two model windows."
                )
                authority.add(models.ChatSession(id=sid, user_id=owner))
                authority.add(
                    models.ChatMessage(
                        id=mid, session_id=sid, role="user", content=text
                    )
                )
                assert writer.store_chat_message(
                    str(sid), str(mid), "user", text, user_id=str(owner)
                )
            authority.commit()
        return dict(
            engine=engine,
            collection=candidate,
            profile=profile,
            provider=provider,
            kind=kind,
            deletion_key="fixture",
        )

    return build


@pytest.mark.parametrize("kind", ["chat", "knowledge"])
def test_exact_fixture_parity_only_reads_and_scans_inventory_twice(fixture, kind):
    args = fixture(kind, count=20)
    candidate = args["collection"]
    before = deepcopy(candidate.rows)
    queries = []

    def observe(_connection, _cursor, sql_text, *_):
        queries.append(sql_text.split()[0].upper())

    event.listen(args["engine"], "before_cursor_execute", observe)
    try:
        result = reconcile_semantic_sql_fixture(**args)
    finally:
        event.remove(args["engine"], "before_cursor_execute", observe)
    assert set(queries) == {"SELECT"}
    assert candidate.rows == before
    assert result == {
        "status": "fixture_verified_not_activated",
        "kind": kind,
        "sources": 20 if kind == "chat" else 1,
        "vectors": len(before),
        "profile_id": args["profile"].profile_id,
    }
    if kind == "chat":
        assert len(before) > 20
    assert candidate.scans == 2 and candidate.lookups == result["sources"]


@pytest.mark.parametrize(
    "fault", ["owner", "alias", "tenant", "text", "span", "vector", "revision", "swap"]
)
def test_replaced_or_cross_owner_candidate_fails(fixture, fault):
    args = fixture()
    candidate = args["collection"]
    row = candidate.rows["ki_1"]
    meta = row["metadatas"]
    if fault == "owner":
        meta["user_id"] = 8
    elif fault == "alias":
        meta["permissions"] = '{"user_id":8}'
    elif fault == "tenant":
        meta["tenant_id"] = "foreign"
    elif fault == "text":
        row["documents"] = "substitution"
    elif fault == "span":
        meta["source_span_end"] -= 1
    elif fault == "vector":
        row["embeddings"] = [0.0, 1.0] + [0.0] * 382
    elif fault == "revision":
        meta["embedding_revision"] = "other"
    else:
        candidate.rows["ki_replacement"] = candidate.rows.pop("ki_1")
    with pytest.raises(SemanticFamilyVerificationError):
        reconcile_semantic_sql_fixture(**args)


@pytest.mark.parametrize("fault", ["missing", "retired", "user", "tenant", "defense"])
def test_incomplete_deleted_or_ineligible_authority_fails_before_inventory(
    fixture, authority, fault
):
    args = fixture()
    if fault == "missing":
        authority.delete(authority.get(sql.Node, 1))
    elif fault == "retired":
        authority.get(sql.Job, 1).status = "cancelled"
    elif fault == "defense":
        authority.get(sql.File, 1).defense_result = {"safe_for_retrieval": False}
    else:
        subject = b"user:7" if fault == "user" else b"tenant:tenant"
        digest = hmac.new(b"fixture", subject, hashlib.sha256).hexdigest()
        authority.add(
            sql.Tombstone(deletion_id=1, subject_type=fault, subject_digest=digest)
        )
    authority.commit()
    with pytest.raises(SemanticMigrationError, match="semantic_.*source"):
        reconcile_semantic_sql_fixture(**args)
    assert args["collection"].scans == 0


@pytest.mark.parametrize("fault", ["model", "metric", "name", "profile"])
def test_profile_and_provider_are_bound_before_inventory(fixture, fault):
    args = fixture()
    candidate = args["collection"]
    if fault == "model":
        args["provider"].expected_manifest_sha256 = "e" * 64
    elif fault == "metric":
        candidate._model.configuration_json["hnsw"]["space"] = "l2"
    elif fault == "name":
        candidate.name = "knowledge_nodes"
    else:
        candidate.metadata["dle_semantic_profile"] = "other"
    with pytest.raises((SemanticMigrationError, SemanticProfileError)):
        reconcile_semantic_sql_fixture(**args)
    assert candidate.scans == 0


@pytest.mark.parametrize(
    "fault", ["sql", "source_id", "inventory", "collection", "cancel"]
)
def test_authority_and_destination_drift_fail_closed(fixture, authority, fault):
    args = fixture()
    candidate = args["collection"]
    original = candidate.get
    cancelled = Event()

    def change(**kwargs):
        page = original(**kwargs)
        if kwargs.get("where"):
            if fault == "sql":
                authority.get(sql.Node, 1).title = "replaced"
                authority.commit()
            elif fault == "source_id":
                authority.get(sql.Chunk, 1).id = 2
                authority.commit()
            elif fault == "inventory":
                candidate.rows["ki_other"] = candidate.rows.pop("ki_1")
            elif fault == "collection":
                candidate.id = "different"
            else:
                cancelled.set()
        return page

    candidate.get = change
    with pytest.raises((SemanticFamilyVerificationError, SemanticMigrationError)):
        reconcile_semantic_sql_fixture(**args, cancel_event=cancelled)


@pytest.mark.parametrize("limit", [True, 0, 1, 101])
def test_no_partial_verification_at_source_limit(fixture, limit):
    args = fixture("chat", count=2)
    with pytest.raises(SemanticMigrationError):
        reconcile_semantic_sql_fixture(**args, limit=limit)
    assert args["collection"].scans == 0


def test_absent_sql_and_candidate_data_are_not_verification(fixture):
    args = fixture("chat", count=0)
    with pytest.raises(SemanticMigrationError, match="no_sources"):
        reconcile_semantic_sql_fixture(**args)


def test_disposable_check_rejects_file_authority_and_managed_http_before_io(fixture):
    args = fixture()
    persistent = SimpleNamespace(
        dialect=args["engine"].dialect,
        url=args["engine"].url.set(database="not-in-memory.db"),
    )
    with pytest.raises(SemanticMigrationError, match="configuration_invalid"):
        reconcile_semantic_sql_fixture(**{**args, "engine": persistent})
    http = object.__new__(ChromaCollection)
    with pytest.raises(SemanticMigrationError, match="configuration_invalid"):
        reconcile_semantic_sql_fixture(**{**args, "collection": http})
    assert args["collection"].scans == 0


@pytest.mark.parametrize("marker", [None, False, 1, "true"])
def test_requires_explicit_disposable_marker_before_any_collection_read(
    fixture, marker
):
    args = fixture()
    candidate = args["collection"]
    if marker is None:
        del candidate.metadata["dle_disposable_test_data"]
    else:
        candidate.metadata["dle_disposable_test_data"] = marker
    candidate.count = lambda: pytest.fail("counted a non-disposable collection")
    with pytest.raises(SemanticMigrationError, match="disposable_test_data_required"):
        reconcile_semantic_sql_fixture(**args)
    assert candidate.scans == candidate.lookups == 0


def test_removing_disposable_marker_blocks_next_inventory_page(fixture, monkeypatch):
    args = fixture("chat")
    candidate = args["collection"]
    monkeypatch.setattr(semantic_family_verification, "_INVENTORY_PAGE_SIZE", 1)
    original = candidate.get

    def remove_marker(**kwargs):
        page = original(**kwargs)
        candidate.metadata.pop("dle_disposable_test_data", None)
        return page

    candidate.get = remove_marker
    with pytest.raises(SemanticMigrationError, match="disposable_test_data_required"):
        reconcile_semantic_sql_fixture(**args)
    assert candidate.scans == 1
    assert candidate.lookups == 0


def test_unexpected_family_ownership_and_position_are_rejected(fixture):
    args = fixture("chat")
    candidate = args["collection"]
    first, second = candidate.groups
    row = candidate.rows[candidate.groups[first][1]]
    original = row["metadatas"].copy()
    for key in ("session_id", "user_id", "chunk_index"):
        row["metadatas"] = {**original, key: candidate.rows[second]["metadatas"][key]}
        with pytest.raises(SemanticFamilyVerificationError, match="content_mismatch"):
            reconcile_semantic_sql_fixture(**args)


@pytest.mark.parametrize("fault", ["large", "spans", "omitted", "vectors"])
def test_excessive_or_incomplete_inputs_stop_before_inventory(
    fixture, authority, fault
):
    args = fixture()
    if fault == "large":
        text = "x" * 65_537
        authority.get(sql.Node, 1).content = text
        authority.get(sql.Chunk, 1).chunk_sha256 = hashlib.sha256(
            text.encode()
        ).hexdigest()
        authority.commit()
    elif fault == "spans":
        args["provider"].chunk_spans = lambda *_a, **_kw: [("evidence", 0, 8)] * 101
    elif fault == "omitted":
        args["provider"].chunk_spans = lambda *_a, **_kw: [("evid", 0, 4)]
    else:
        args["collection"].count = lambda: 1001
    with pytest.raises(SemanticMigrationError, match="limit|span_invalid"):
        reconcile_semantic_sql_fixture(**args)
    assert args["collection"].scans == 0
