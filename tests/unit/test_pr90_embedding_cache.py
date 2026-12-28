"""PER-03. Exercise projection cache identity and concurrent local reads."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest

from backend.services import rag_service as rag
from tests.unit.test_phase5_dbr import FakeRedis


@pytest.fixture
def cache(monkeypatch):
    monkeypatch.setenv("USE_REDIS", "true")
    monkeypatch.setattr(rag, "_embedding_clients", {})
    monkeypatch.setattr(
        "backend.storage.runtime_endpoints.runtime_redis_url",
        lambda: "redis://127.0.0.1:6379/0",
    )
    client = Mock(wraps=FakeRedis())
    client.close = Mock()
    factory = Mock(return_value=client)
    monkeypatch.setattr("redis.Redis.from_url", factory)
    try:
        yield factory, client
    finally:
        rag.close_embedding_cache()


def test_revision_or_dimension_change_recomputes_once(cache, monkeypatch):
    _, client = cache
    text = "synthetic input"
    for revision, size in [
        ("synthetic-first", 4),
        ("synthetic-next", 4),
        ("synthetic-next", 8),
    ]:
        monkeypatch.setenv("DLE_EMBEDDING_REVISION", revision)
        service = rag.RAGService(embedding_dimensions=size)
        compute = Mock(wraps=service._deterministic_embedding)
        monkeypatch.setattr(service, "_deterministic_embedding", compute)
        expected = service._default_embedding(text)
        assert len(expected) == size
        assert service._default_embedding(text) == expected
        compute.assert_called_once_with(text)
    original = rag.RAGService(
        embedding_revision="synthetic-first", embedding_dimensions=4
    )
    assert original._default_embedding(text) == original._deterministic_embedding(text)
    assert client.hget.call_count == 7
    assert client.hset.call_count == 3
    keys = {entry.args[0] for entry in client.hset.call_args_list}
    assert len(keys) == 3
    assert all(text not in key and "synthetic" not in key for key in keys)
    assert {entry.args for entry in client.expire.call_args_list} == {
        (key, 3600) for key in keys
    }


def test_parallel_hits_and_misses_share_one_bounded_client(cache):
    factory, client = cache
    service = rag.RAGService(embedding_dimensions=8)
    start = Barrier(8, timeout=10)
    texts = [f"fixture-{i}" for i in range(8)]

    def lookup(text):
        start.wait()
        return service._default_embedding(text)

    with ThreadPoolExecutor(max_workers=8) as pool:
        for batch in (texts, texts[:4] + ["new-" + text for text in texts[4:]]):
            results = list(pool.map(lookup, batch))
            assert results == [service._deterministic_embedding(text) for text in batch]

    factory.assert_called_once()
    assert factory.call_args.kwargs["max_connections"] == 8
    assert client.hget.call_count == 16
    assert client.hset.call_count == 12
    client.ping.assert_not_called()
    rag.close_embedding_cache()
    client.close.assert_called_once_with()
