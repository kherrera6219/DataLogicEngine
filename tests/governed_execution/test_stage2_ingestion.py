"""CP19-D/E/H. Raw documents through local ingestion, retrieval and memory."""

import asyncio
from collections import Counter
from hashlib import sha256
from math import hypot
from types import SimpleNamespace

import pytest
from flask import Flask

from backend.governed_execution.contracts import GovernedMode, GovernedRequest
from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.governed_execution.retrieval import retrieve_evidence
from backend.ingestion import LocalKnowledgeIngestionService
from backend.ingestion.reconciliation import IngestionCorpusReconciler
from backend.memory.unified_memory_service import UnifiedMemoryService
from backend.services.rag_service import RAGService
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationDispatcher,
)
from backend.storage.object_store import LocalFileBackend
from backend.storage.vector_store import SearchResult
from extensions import db
from models import IngestionChunk, IngestionFile, KnowledgeGraphNode
from tests.conftest import create_test_user
from tests.governed_execution.test_orchestrator import _Gateway, _orchestrator


class _LocalIndex:
    """Offline test adapter for graph writes and cosine search of ingested rows."""

    def __init__(self):
        self.nodes = {}
        self.rows = {}

    @staticmethod
    def connect():
        return True

    def merge_knowledge_node(self, properties):
        self.nodes[properties["uid"]] = properties
        return True

    def delete_knowledge_node(self, uid):
        self.nodes.pop(uid)
        return True

    def delete(self, collection, ids):
        for uid in ids:
            self.rows.pop((collection, uid))
        return True

    @staticmethod
    def embed(text):
        counts = Counter(text.lower().split())
        norm = hypot(*counts.values())
        return {word: count / norm for word, count in counts.items()}

    def add_embeddings(self, *, collection, ids, texts, embeddings, metadata):
        for uid, text, embedding, meta in zip(
            ids, texts, embeddings, metadata, strict=True
        ):
            self.rows[collection, uid] = (text, embedding, meta)
        return ids

    def search(self, *, collection, query_embedding, k, filters=None):
        results = []
        for (bucket, uid), (text, embedding, meta) in self.rows.items():
            if bucket != collection:
                continue
            if any(meta.get(key) != value for key, value in (filters or {}).items()):
                continue
            score = sum(
                value * embedding.get(key, 0) for key, value in query_embedding.items()
            )
            results.append(SearchResult(id=uid, text=text, score=score, metadata=meta))
        return sorted(results, key=lambda row: row.score, reverse=True)[:k]


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(tmp_path / 'authority.db').as_posix()}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    app.extensions["dle_runtime"] = SimpleNamespace(
        runtime_root=tmp_path,
        ownership=SimpleNamespace(identity=None),
        instance_id="local-test",
    )
    index = _LocalIndex()
    rag = RAGService(vector_store=index, embedding_provider=index.embed)
    objects = LocalFileBackend(str(tmp_path / "objects"))
    monkeypatch.setattr("backend.storage.get_object_store", lambda: objects)
    monkeypatch.setattr("backend.storage.get_graph_store", lambda: index)
    monkeypatch.setattr("backend.services.rag_service.get_rag_service", lambda: rag)
    monkeypatch.setenv("DATALOGIC_INGESTION_MANIFEST_DIR", str(tmp_path / "manifests"))
    monkeypatch.setenv(
        "DATALOGIC_INGESTION_ARTIFACT_SPOOL_ROOT", str(tmp_path / "spool")
    )
    with app.app_context():
        db.create_all()
        try:
            owner = create_test_user()
            yield rag, owner, index
        finally:
            db.session.remove()
            db.engine.dispose()


class _Provider(_Gateway):
    def __init__(self, answer):
        super().__init__()
        self.answer = answer

    async def _direct_llm_call(self, *args, **kwargs):
        response = await super()._direct_llm_call(*args, **kwargs)
        response["answer"] = self.answer
        return response


def _run_ingested_pair(corpus, tmp_path, days, policy):
    rag, owner, index = corpus
    docs = tmp_path / "docs"
    docs.mkdir()
    documents = {
        "policy.txt": "Logs must be retained for 30 days.",
        "operations.txt": "Operations staff must retain logs for 30 days.",
    }
    for name, statement in documents.items():
        (docs / name).write_text(statement, encoding="utf-8")
    ingestion = LocalKnowledgeIngestionService(
        rag_service=rag, staging_root=tmp_path / "staging"
    )
    # Only source policy is supplied at ingestion. Retrieval must derive identity,
    # revision, ownership, content hashes and judgment inputs from the corpus.
    job = ingestion.ingest_path(
        docs,
        user_id=owner,
        tenant_id="local",
        metadata={"source_quality_score": 0.99, "freshness_max_age_days": 30}
        if policy
        else None,
    )
    delivery = CrossStoreMaterializationDispatcher(db.session).run_once()
    report = IngestionCorpusReconciler().scan(job_id=job.ingestion_id)
    assert delivery["failed"] == 0
    assert delivery["succeeded"] == 4
    assert report["consistent_jobs"] == 1
    assert report["jobs"][0]["status"] == "completed"
    assert len(index.nodes) == len(index.rows) == 2
    chunks = {chunk.node_uid: chunk for chunk in IngestionChunk.query.all()}
    assert len(chunks) == 2
    files = {row.id: row for row in IngestionFile.query.all()}
    assert {row.relative_path for row in files.values()} == set(documents)
    assert all(
        row.object_status == row.normalized_object_status == "ready"
        for row in files.values()
    )
    path = tmp_path / "memory.json"
    memory = UnifiedMemoryService(storage_path=path, strict=True)
    answer = f"Logs must be retained for {days} days [S1][S2]."
    gateway = _Provider(answer)
    orchestrator = _orchestrator(gateway)
    orchestrator.rag_service = rag
    orchestrator.knowledge_lifecycle = KnowledgeLifecycleCoordinator(
        ka_controller=orchestrator.layer_stages.ka_controller,
        memory_service=memory,
    )
    request = GovernedRequest(
        messages=[
            {"role": "user", "content": "For how many days must logs be retained?"}
        ],
        mode=GovernedMode.ENHANCED,
        source="test",
        session_id="local-session",
        user_id=owner,
        principal_id="desktop-1",
        metadata={"tenant_id": "local"},
        constraints={"max_refinement_cycles": 0, "use_graph_context": False},
    )
    result = asyncio.run(orchestrator.execute(request))
    assert gateway.provider_calls == 1
    assert len(gateway.persisted) == 1
    assert gateway.persisted[0]["trace_id"] == result.trace_id
    assert gateway.persisted[0]["answer"] == result.answer
    assert {item.source_id for item in result.evidence} == set(chunks)
    for item in result.evidence:
        chunk = chunks[item.source_id]
        row = files[chunk.file_id]
        original = documents[row.relative_path]
        assert item.text == original
        assert (
            item.content_hash
            == chunk.chunk_sha256
            == sha256(original.encode()).hexdigest()
        )
        assert item.metadata["source_revision"] == chunk.source_revision
        assert item.metadata["document_uid"] == row.document_uid
        assert item.source.permissions == {"owner_user_id": owner, "tenant_id": "local"}
        assert item.source.origin == row.relative_path
    return result, memory, path, answer, ingestion, docs


@pytest.mark.parametrize("days,policy", [(30, False), (30, True), (90, True)])
def test_ingested_pair(corpus, tmp_path, days, policy):
    _, owner, _ = corpus
    result, memory, path, answer, _, _ = _run_ingested_pair(
        corpus, tmp_path, days, policy
    )
    chunks = {item.source_id for item in result.evidence}
    assert len(result.claims) == 1
    claim = result.claims[0]
    assert {link.source_id for link in claim.evidence_links} == set(chunks)
    reopened = UnifiedMemoryService(storage_path=path, strict=True)
    assert result.ok
    if days == 90:
        assert result.status == "abstained"
        assert result.convergence.action == "abstain"
        assert "90 days" not in result.answer
        assert claim.status == "contradicted"
    else:
        assert result.status == "completed"
        assert result.answer == answer
        assert claim.status == "supported"
        assert all(link.relationship == "supports" for link in claim.evidence_links)
    if not policy:
        assert result.confidence is None
    if days == 30 and policy:
        assert result.metadata["memory_lifecycle"]["applied"] is True
        assert len(memory.graph.vertices) == len(reopened.graph.vertices) == 1
        record = next(iter(reopened.graph.vertices.values()))
        assert record.content == answer
        assert set(record.metadata["source_ids"]) == set(chunks)
        assert record.metadata["validation_state"] == "validated"
        assert record.metadata["source_run_id"] == result.trace_id
        scope = {
            "session_id": "new-session",
            "principal_id": "desktop-1",
            "tenant_id": "local",
        }
        assert reopened.recall(answer, context={**scope, "owner_user_id": owner}) == [
            record
        ]
        assert (
            reopened.recall(answer, context={**scope, "owner_user_id": owner + 1}) == []
        )
    else:
        assert not memory.graph.vertices
        assert not reopened.graph.vertices
        assert not path.with_suffix(".json.bak").exists()


@pytest.mark.parametrize(
    "reason", ["memory_source_retired", "memory_source_unverifiable"]
)
def test_recheck_ingested_memory_without_rewriting_history(corpus, tmp_path, reason):
    rag, owner, _ = corpus
    result, memory, path, answer, ingestion, docs = _run_ingested_pair(
        corpus, tmp_path, days=30, policy=True
    )
    old = next(item for item in result.evidence if item.source.origin == "policy.txt")
    vertex = next(iter(memory.graph.vertices.values()))
    assert old.source_id in vertex.metadata["source_ids"]
    history = path.read_bytes()
    request = GovernedRequest(
        messages=[{"role": "user", "content": answer}],
        session_id="owner-restart",
        user_id=owner,
        principal_id="desktop-1",
        metadata={"tenant_id": "local"},
        constraints={"use_graph_context": False},
    )
    memory_id = f"memory_{vertex.vertex_id}"

    def retrieve():
        evidence, warnings = retrieve_evidence(
            request,
            answer,
            rag_service=rag,
            memory_service=UnifiedMemoryService(storage_path=path, strict=True),
        )
        assert path.read_bytes() == history
        return {item.source_id: item.text for item in evidence}, warnings

    original, warnings = retrieve()
    assert not warnings
    assert original[memory_id] == answer
    assert original[old.source_id] == old.text

    if reason == "memory_source_retired":
        replacement = "Logs must be retained for 45 days."
        (docs / "policy.txt").write_text(replacement, encoding="utf-8")
        job = ingestion.ingest_path(docs, user_id=owner, tenant_id="local")
    else:
        # A live vector is not sufficient when its SQL source disagrees.
        node = KnowledgeGraphNode.query.filter_by(uid=old.source_id).one()
        node.content = "This passage no longer matches its revision."
        db.session.commit()

    def assert_rejected():
        evidence, warnings = retrieve()
        assert memory_id not in evidence
        assert f"memory_source_rejected:{memory_id}:{reason}" in warnings
        decision = next(
            row
            for row in request.metadata["_retrieval_decisions"]
            if row["source_id"] == memory_id
        )
        assert decision["disposition"] == "rejected"
        assert decision["reason"] == reason
        return evidence

    current = assert_rejected()
    if reason == "memory_source_retired":
        assert old.source_id not in current
        assert CrossStoreMaterializationDispatcher(db.session).run_once()["failed"] == 0
        assert (
            IngestionCorpusReconciler().scan(job_id=job.ingestion_id)["consistent_jobs"]
            == 1
        )
        reindexed = assert_rejected()
        assert old.source_id not in reindexed
        assert replacement in reindexed.values()
