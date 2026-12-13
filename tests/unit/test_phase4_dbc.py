from types import SimpleNamespace

from backend.services.rag_service import RAGService
from backend.storage.vector_store import (
    SearchResult,
    VectorStore,
    get_collection_counts,
)
from backend.truth_engine.truth_core.emergence_controller import (
    EmergenceDetectionController,
)
from backend.truth_engine.truth_core.engine import TruthCoreEngine
from backend.truth_engine.truth_core.meta_reasoning_controller import (
    MetaReasoningController,
)
from backend.truth_engine.truth_gate.l8_schemas import L8Input
from backend.truth_engine.truth_gate.trust_validation_gateway import (
    TrustValidationGateway,
)
from scripts.index_knowledge_nodes import index_nodes


class RecordingStore:
    def __init__(self):
        self.add_calls = []
        self.search_calls = []

    def add_embeddings(self, **kwargs):
        self.add_calls.append(kwargs)
        return kwargs["ids"]

    def search(self, **kwargs):
        self.search_calls.append(kwargs)
        return [
            SearchResult(
                id="node-1",
                score=0.91,
                text="healthcare compliance evidence",
                metadata={"node_id": "KG-1", "node_type": "regulation"},
            )
        ]


def test_rag_uses_knowledge_nodes_collection_and_scalar_metadata():
    store = RecordingStore()
    service = RAGService(
        vector_store=store, embedding_provider=lambda _text: [0.1, 0.2]
    )

    assert service.ingest_knowledge_node(
        "node-1",
        "healthcare compliance",
        "regulation",
        {
            "axis": 10,
            "nested": {"source": "unit"},
            "source_path": "policy.md",
            "chunk_index": 0,
            "chunk_count": 1,
        },
    )
    assert store.add_calls[0]["collection"] == "knowledge_nodes"
    assert store.add_calls[0]["metadata"][0]["nested"] == '{"source": "unit"}'

    results = service.search_knowledge("healthcare compliance")
    assert results[0]["metadata"]["node_id"] == "KG-1"
    assert results[0]["citation"]["source_title"] == "KG-1"
    assert store.search_calls[0]["collection"] == "knowledge_nodes"


def test_cross_session_recall_filters_owner_and_active_session_before_limit():
    class FilteredStore(RecordingStore):
        def search(self, **kwargs):
            self.search_calls.append(kwargs)
            assert kwargs["filters"] == {
                "$and": [
                    {"user_id": {"$eq": "owner-1"}},
                    {"session_id": {"$ne": "active"}},
                ]
            }
            assert kwargs["k"] == 1
            return [
                SearchResult(
                    id="old",
                    score=0.9,
                    text="older context",
                    metadata={"session_id": "old", "user_id": "owner-1"},
                )
            ]

    store = FilteredStore()
    service = RAGService(vector_store=store, embedding_provider=lambda _text: [0.1])
    matches = service.search_user_chat_history(
        "owner-1", "context", k=1, exclude_session_id="active"
    )
    assert [item["id"] for item in matches] == ["old"]
    assert store.search_calls[0]["collection"] == "chat_history"


def test_rag_context_includes_ingested_citation_metadata():
    store = RecordingStore()
    service = RAGService(
        vector_store=store, embedding_provider=lambda _text: [0.1, 0.2]
    )
    store.search = lambda **_kwargs: [
        SearchResult(
            id="ki-1",
            score=0.91,
            text="local corpus evidence",
            metadata={
                "source": "local_file_ingestion",
                "source_path": "C:/corpus/policy.md",
                "file_name": "policy.md",
                "chunk_index": 1,
                "chunk_count": 3,
                "content_hash": "abc",
                "chunk_hash": "def",
            },
        )
    ]

    context = service.get_context_for_query("policy", include_sources=True)
    result = service.search_knowledge("policy")[0]

    assert "[Source: policy.md chunk 2/3]" in context
    assert result["citation"]["content_hash"] == "abc"
    assert result["citation"]["locator"]["chunk_index"] == 1


def test_index_knowledge_nodes_indexes_sql_node_like_objects():
    store = RecordingStore()
    service = RAGService(vector_store=store, embedding_provider=lambda _text: [0.1])
    nodes = [
        SimpleNamespace(
            id=1,
            uid="uid-1",
            node_id="KG-1",
            node_type="regulation",
            axis_number=10,
            tenant_id=None,
            title="HIPAA",
            label="HIPAA Rule",
            description="Healthcare privacy compliance",
            content="Protected health information controls",
        ),
        SimpleNamespace(
            id=2,
            uid=None,
            node_id=None,
            node_type=None,
            axis_number=None,
            tenant_id=None,
            title=None,
            label=None,
            description=None,
            content=None,
        ),
    ]

    result = index_nodes(nodes, rag_service=service)

    assert result.to_dict() == {"scanned": 2, "indexed": 1, "skipped": 1}
    assert store.add_calls[0]["ids"] == ["uid-1"]
    assert store.add_calls[0]["metadata"][0]["source"] == "ukg_knowledge_nodes"


def test_collection_counts_reads_required_collection_stats(monkeypatch):
    class Backend:
        def list_collection_stats(self):
            return {
                "knowledge_nodes": {"count": 7},
                "persona_profiles": {"count": 2},
                "citation_cache": {"total_count": 3},
                "audit_evidence": {},
            }

    import backend.storage.vector_store as vector_store_module

    monkeypatch.setattr(
        vector_store_module, "get_vector_store", lambda: VectorStore(backend=Backend())
    )

    assert get_collection_counts() == {
        "knowledge_nodes": 7,
        "persona_profiles": 2,
        "citation_cache": 3,
        "audit_evidence": 0,
    }


def test_truthcore_deep_research_uses_rag_evidence(monkeypatch):
    class FakeRag:
        def search_knowledge(self, query, k=8):
            return [{"id": "n1", "text": query, "metadata": {"node_id": "KG-1"}}]

    import backend.services.rag_service as rag_module

    monkeypatch.setattr(rag_module, "get_rag_service", lambda: FakeRag())
    engine = TruthCoreEngine()

    result = engine._execute_refinement_step(
        "deep_research", "healthcare compliance", {}
    )

    assert result["ka_id"] == "RAG-KNOWLEDGE-NODES"
    assert result["output"]["source_node_ids"] == ["KG-1"]


def test_l8_and_l9_search_dbc_collections(monkeypatch):
    calls = []

    class FakeRag:
        def search_collection(self, collection, query, k=5, filters=None):
            calls.append((collection, query, k, filters))
            return [
                {"id": "hit", "score": 0.9, "text": "prior evidence", "metadata": {}}
            ]

    import backend.services.rag_service as rag_module

    monkeypatch.setattr(rag_module, "get_rag_service", lambda: FakeRag())

    citation_hits = TrustValidationGateway._search_citation_cache(
        L8Input(
            simulation_id="s1", query_text="claim", claims=[{"text": "claim detail"}]
        )
    )
    audit_hits = MetaReasoningController._search_audit_evidence("original", "solution")

    assert citation_hits
    assert audit_hits
    assert calls[0][0] == RAGService.COLLECTION_CITATION_CACHE
    assert calls[1][0] == RAGService.COLLECTION_AUDIT_EVIDENCE


def test_l10_lane_b_cannot_bypass_the_authoritative_effect_owner():
    """The retained safety controller is proposal-only after CP19-E."""
    assert not hasattr(
        EmergenceDetectionController,
        "_index_lane_b_trace",
    )
    assert not hasattr(
        EmergenceDetectionController,
        "_build_lane_b_knowledge_node",
    )
