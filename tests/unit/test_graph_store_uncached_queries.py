"""Uncached GraphStore reads must call run_query with only its own arguments."""

from unittest.mock import MagicMock

from backend.storage.graph_store import GraphStore


def _store():
    store = GraphStore()
    store.run_query = MagicMock(
        return_value=[{"relationship_type": "CITES", "neighbor_uid": "n2"}]
    )
    store.cached_run_query = MagicMock(return_value=[])
    return store


def test_uncached_coordinate_lookup_runs_the_plain_query():
    store = _store()
    assert (
        store.find_coordinate_nodes(text="tax", cached=False)
        == store.run_query.return_value
    )
    store.run_query.assert_called_once()
    assert store.run_query.call_args.kwargs == {}
    store.cached_run_query.assert_not_called()


def test_uncached_subgraph_runs_the_plain_query():
    store = _store()
    store.get_subgraph("n1", cached=False)
    store.run_query.assert_called_once()
    assert store.run_query.call_args.kwargs == {}


def test_uncached_relationships_run_the_plain_query():
    store = _store()
    rows = store.get_knowledge_relationships("n1", cached=False)
    assert rows[0]["relationship_type"] == "CITES"
    assert store.run_query.call_args.kwargs == {}


def test_cached_reads_still_use_the_cache():
    store = _store()
    store.get_subgraph("n1")
    store.cached_run_query.assert_called_once()
    assert store.cached_run_query.call_args.kwargs == {
        "cache_key_prefix": "subgraph",
        "timeout": 300,
    }
    store.run_query.assert_not_called()
