"""Local coordinate mapping, ranking and recall on synthetic data."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from core.nlp.coordinate_mapper import create_coordinate_mapper, create_query_pipeline
from core.persona.quad.mathematical_framework.memory_graph import (
    KnowledgePoint,
    StructuredMemoryGraph,
)
from core.persona.quad.mathematical_framework.weights import (
    DynamicWeightFunctions,
    KnowledgeSpaceMapper,
)


def test_local_query_mapping_is_stable_cached_and_never_requires_a_provider():
    mapper = create_coordinate_mapper()
    query = "WHEN is the site opening date and what is the deadline?"
    report = mapper.map_query(query, use_ai=True)
    assert report["mapping_method"] == "keyword"
    assert (
        set(report["coordinates"])
        == set(range(1, 18))
        == set(mapper.get_axis_definitions())
    )
    assert report["coordinates"][1] == 1.0
    assert "deadline" in report["axis_values"][1]["value"]
    assert 0 < report["confidence"] <= 0.7
    assert mapper.map_query(query, use_ai=False) == report
    empty = mapper.map_query("")
    assert empty["confidence"] == 0 and not empty["axis_values"]
    assert all(score == 0 for score in empty["coordinates"].values())
    assert mapper.get_stats() == {"queries_mapped": 2, "cache_hits": 1, "ai_calls": 0}


def test_query_pipeline_passes_local_mapping_and_preserves_partial_state(monkeypatch):
    from core.orchestration import master_workflow

    class Workflow:
        def __init__(self, config):
            self.config = config

        def execute(self, query, context):
            return {"query": query, "context": context, "mode": self.config["mode"]}

    monkeypatch.setattr(master_workflow, "MasterWorkflowOrchestrator", Workflow)
    query = "Where is the location of the facility?"
    pipeline = create_query_pipeline({"mode": "fixture"})
    result = pipeline.process_query(query, {"run": 2})
    assert result["query"] == query and result["mode"] == "fixture"
    context = result["context"]
    assert context["run"] == 2 and context["coordinates"][2] == 1.0
    assert context["mapping_confidence"] > 0
    assert result["pipeline_processing_time_ms"] >= 0
    pipeline.orchestrator = None
    partial = pipeline.process_query(query)
    assert partial["status"] == "partial"
    assert partial["mapping"]["coordinates"] == context["coordinates"]


def test_persona_history_is_an_immutable_snapshot_and_learning_stays_bounded():
    weights = DynamicWeightFunctions({"learning_rate": 1.0})
    before = weights.compute_all_weights({"sector_relevance": 0.5})
    assert sum(before.values()) == pytest.approx(1.0)
    assert before["sector"] < before["knowledge"]
    weights.update_weights({"knowledge": -10, "sector": 10, "unrelated": 3})
    assert (
        weights.base_weights["knowledge"] == 0.1
        and weights.base_weights["sector"] == 2.0
    )
    assert "unrelated" not in weights.base_weights
    before["sector"] = 100
    assert weights.get_serializable_weight_history()[0]["weights"]["sector"] < 1
    now = datetime.now(UTC)

    def urgency(days):
        return weights.gamma(
            {"compliance_deadline": now + timedelta(days=days, hours=12)}, t=0
        )

    assert urgency(5) > urgency(60) > urgency(100)


def test_ranked_mapping_excludes_zero_and_orthogonal_points_and_keeps_metadata():
    mapper = KnowledgeSpaceMapper(relevance_threshold=0.5)
    exact = KnowledgePoint(pillar=1)
    nearby = KnowledgePoint(pillar=1, sector=1)
    query = exact.to_vector()
    mapper.add_knowledge_point(nearby, {"id": 2})
    mapper.add_knowledge_point(KnowledgePoint(sector=1))
    mapper.add_knowledge_point(KnowledgePoint())
    mapper.add_knowledge_point(exact, {"id": 1})
    results = mapper.map_query(query)
    assert [row[2]["id"] for row in results] == [1, 2]
    assert results[0][1] == pytest.approx(1)
    assert mapper.map_query(np.zeros_like(query)) == []
    assert mapper.map_query(query, t=100) == []
    assert (
        mapper.similarity(query, query, {"pillar_match": True, "sector_match": True})
        > 1
    )
    assert mapper.pillar_selection(query)[0] == 1
    assert mapper.cross_dimensional_mapping(
        exact, nearby
    ) < mapper.cross_dimensional_mapping(exact, exact)
    assert mapper.cross_dimensional_mapping(exact, exact, np.zeros(16)) == 0


def test_structured_recall_counts_only_eligible_memory_and_decays_with_age():
    graph = StructuredMemoryGraph(memory_threshold=0.6)
    query = np.array([1.0, 0.0])
    missing = graph.memory_consolidation({"content": "pending"})
    graph.memory_consolidation({"embedding": np.zeros(2)})
    empty, hits = graph.structured_recall(query)
    assert hits == [] and not empty.any()
    record = graph.memory_consolidation({"embedding": query}, missing)
    assert record.vertex_id == missing.vertex_id
    current, fresh = graph.structured_recall(query, t=0)
    older, aged = graph.structured_recall(query, t=60)
    assert fresh == aged == [record]
    assert 0 < older[0] < current[0]
    assert record.access_count == 2
    graph.memory_consolidation(
        {"content": "updated", "embedding": np.array([0.0, 1.0])}, record
    )
    assert record.content == "updated"
    np.testing.assert_allclose(record.embedding, [0.5, 0.5])
    assert len(graph.vertices) == 2
