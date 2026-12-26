"""CR-F1 graph controls use the same authored passage for every execution."""

import pytest

from backend.evaluation import load_golden_corpus
from tests.governed_execution import test_phase9_retrieval_authority as authority
from . import execution
from .scoring import evaluate


@pytest.fixture
def graph_case():
    return next(
        row for row in load_golden_corpus()["cases"] if row["id"] == "graph-001"
    )


def test_graph_projection_reaches_the_model_and_matches_the_cited_source(graph_case):
    observed = execution.execute_case(graph_case)
    assert not evaluate(graph_case, observed)["failed_checks"]
    assert observed["source_provenance"][0]["origin"] == "graph-path-1"
    assert observed["graph"]["lookups"] == ["ki_graph-path-1"]
    assert observed["graph"]["prompt_edges"][0]["neighbor_title"] == "Key rotation"
    observed["graph"]["prompt_edges"] = []
    assert evaluate(graph_case, observed)["failed_checks"] == ["graph_relationships"]


@pytest.mark.parametrize(
    "override",
    [None, {"neighbor_uid": "ki_unrelated"}, {"relationship_type": "RELATED_TO"}],
)
def test_text_or_unrelated_edge_cannot_prove_dependency(
    graph_case, monkeypatch, override
):
    uid = "ki_graph-path-1"
    edge = execution._GRAPH_NEIGHBORS[uid][0]
    edges = [] if override is None else [{**edge, **override}]
    monkeypatch.setitem(execution._GRAPH_NEIGHBORS, uid, edges)
    observed = execution.execute_case(graph_case)
    assert observed["graph"]["lookups"] == [uid]
    assert observed["graph"]["prompt_edges"] == edges
    assert observed["graph_context_status"] == (
        "no_selected_relationships" if not edges else "relationships_included"
    )
    assert evaluate(graph_case, observed)["failed_checks"] == ["graph_relationships"]


def test_unverified_ingestion_cannot_trigger_graph_lookup(graph_case, monkeypatch):
    original = authority._authority

    def mismatched_revision(*args, **kwargs):
        job, file, chunk, item = original(*args, **kwargs)
        item["metadata"]["source_revision"] = "obsolete"
        return job, file, chunk, item

    monkeypatch.setattr(authority, "_authority", mismatched_revision)
    observed = execution.execute_case(graph_case)
    assert not observed["selected_source_ids"]
    assert not observed["graph"]["lookups"]
    assert not observed["graph"]["prompt_edges"]
    assert "graph_relationships" in evaluate(graph_case, observed)["failed_checks"]
