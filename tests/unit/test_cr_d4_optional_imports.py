"""CR-D4. Optional adapters must resolve and fail within their declared boundary."""

from __future__ import annotations

import importlib
import logging
import sys
from unittest.mock import AsyncMock, Mock

import pytest


def test_octopus_uses_live_rows_or_static_links(monkeypatch, caplog):
    from core.coordinate_system import CrosswalkTraversal

    storage = importlib.import_module("backend.storage")
    graph = Mock()
    graph.cached_run_query.return_value = [
        {"props": {"code": "88", "sector_code": "75"}}
    ]
    monkeypatch.setattr(storage, "get_graph_store", lambda: graph)
    traversal = CrosswalkTraversal()
    assert traversal._get_octopus_connections(1) == [{"pillar": "88", "sector": "75"}]
    monkeypatch.setitem(sys.modules, "backend.storage", None)
    with caplog.at_level(logging.DEBUG):
        assert traversal._get_octopus_connections(1) == [
            {"pillar": "32", "sector": "54"},
            {"pillar": "33", "sector": "61"},
        ]
    assert "Neo4j octopus traversal unavailable" in caplog.text
    graph.cached_run_query.assert_called_once()


@pytest.mark.asyncio
async def test_mcp_sampling_missing_backend_is_a_typed_error(monkeypatch, tmp_path):
    from core.mcp.mcp_client import MCPClient
    from core.mcp.mcp_protocol import MCPError, MCPErrorCode

    sampling = importlib.import_module("backend.mcp_server.sampling")
    service = Mock()
    service.create_message = AsyncMock(return_value={"content": "local"})
    monkeypatch.setattr(sampling, "sampling_service", service)
    client = MCPClient(journal_dir=tmp_path)
    assert await client._handle_sampling_create_message({"id": 1}) == {
        "content": "local"
    }
    monkeypatch.setitem(sys.modules, "backend.mcp_server.sampling", None)
    with pytest.raises(MCPError) as error:
        await client._handle_sampling_create_message({"id": 2})
    assert error.value.code == MCPErrorCode.INTERNAL_ERROR
    assert error.value.data == {"reason": "MCP_SAMPLING_FAILED"}
    assert isinstance(error.value.__cause__, ImportError)
    service.create_message.assert_awaited_once_with({"id": 1})


def test_graph_links_do_not_invent_missing_neighbors(monkeypatch, caplog):
    from core.orchestration.layer2_knowledge import Layer2KnowledgeEngine

    storage = importlib.import_module("backend.storage")
    graph = Mock()
    graph.search.return_value = [{"uid": "a"}]
    graph.neighborhood.return_value = {
        "nodes": [{"uid": "a"}, {"uid": "b", "title": "neighbor"}]
    }
    monkeypatch.setattr(storage, "get_uskd_memory_graph", lambda: graph)
    engine = Layer2KnowledgeEngine()
    links = engine._find_live_graph_links("energy", [])
    assert len(links) == 1 and links[0]["concepts"] == ["neighbor"]
    monkeypatch.setitem(sys.modules, "backend.storage", None)
    with caplog.at_level(logging.DEBUG):
        assert engine._find_live_graph_links("energy", []) == []
    assert "Live USKD graph links unavailable" in caplog.text
    graph.search.assert_called_once_with("energy", limit=3)


def test_archived_initializer_never_depends_on_graph_result(monkeypatch):
    from archive.core_simulation.agentic.simulation_graph import initialize_node

    module = importlib.import_module("backend.storage.graph_store")
    graph = Mock()
    monkeypatch.setattr(module, "get_graph_store", graph)
    request = {"query": "offline"}
    first = initialize_node(request)
    graph.assert_called_once_with()
    assert first["next_node"] == "reasoning"
    monkeypatch.setitem(sys.modules, "backend.storage.graph_store", None)
    assert initialize_node(request) == first
    graph.assert_called_once_with()


def test_frost_checkpoint_and_rollback_do_not_claim_missing_restore(
    monkeypatch, caplog
):
    from core.system.frost_service import FROSTService

    module = importlib.import_module("backend.memory")
    memory = Mock()
    memory.restore.return_value = True
    monkeypatch.setattr(module, "get_unified_memory_service", lambda: memory)
    monkeypatch.setenv(
        "FROST_SNAPSHOT_HMAC_SECRET", "synthetic-local-frost-test-key-only"
    )
    service = FROSTService(persist_objects=False)
    service._checkpoint_memory_graph("alpha")
    assert service.rollback_memory_branch("alpha") is True
    monkeypatch.setitem(sys.modules, "backend.memory", None)
    with caplog.at_level(logging.DEBUG):
        service._checkpoint_memory_graph("missing")
        assert service.rollback_memory_branch("missing") is False
    assert "FROST memory checkpoint skipped" in caplog.text
    assert "FROST memory rollback skipped" in caplog.text
    memory.checkpoint.assert_called_once_with("frost_branch:alpha")
    memory.restore.assert_called_once_with("frost_branch:alpha")


def test_persona_cache_round_trip_and_unavailable_cache(monkeypatch, caplog):
    from core.persona.quad.models import PersonaProfile
    from core.system.persona_construction_service import PersonaConstructionService

    module = importlib.import_module("backend.services.rag_service")
    cache = Mock()
    monkeypatch.setattr(module, "get_rag_service", lambda: cache)
    service = PersonaConstructionService()
    profile = PersonaProfile("p-1", 8, "knowledge", "Example")
    service._store_cached_persona("k", profile, 8, "8.1")
    cache.ingest_text.assert_called_once()
    cache.search_collection.return_value = [
        {"text": cache.ingest_text.call_args.args[2]}
    ]
    restored = service._load_cached_persona("k")
    assert restored.persona_id == "p-1" and restored.name == "Example"
    monkeypatch.setitem(sys.modules, "backend.services.rag_service", None)
    with caplog.at_level(logging.DEBUG):
        service._store_cached_persona("k", profile, 8, "8.1")
        assert service._load_cached_persona("k") is None
    assert "Persona profile cache read skipped" in caplog.text
    assert "Persona profile cache write skipped" in caplog.text
    cache.ingest_text.assert_called_once()
    cache.search_collection.assert_called_once()


def test_persona_seed_rejects_invalid_or_missing_dsqp(monkeypatch, caplog):
    from core.persona.quad.models import PersonaProfile
    from core.system.persona_construction_service import PersonaConstructionService

    module = importlib.import_module("backend.dsqp")
    chain, validator = Mock(), Mock()
    validator.validate.return_value = {"valid": False}
    monkeypatch.setattr(module, "DSQPChain", lambda: chain)
    monkeypatch.setattr(module, "DSQPValidator", lambda: validator)
    service = PersonaConstructionService()
    profile = PersonaProfile("p-1", 8, "knowledge", "Example")
    params = (profile, 8, "8.1", {}, {"dsqp_mode": True})
    assert service._seed_components_with_dsqp(*params) is False
    assert profile.metadata["dsqp_validation"] == {"valid": False}
    validator.validate.assert_called_once_with(chain.construct.return_value)
    monkeypatch.setitem(sys.modules, "backend.dsqp", None)
    with caplog.at_level(logging.DEBUG):
        assert service._seed_components_with_dsqp(*params) is False
    assert "DSQP persona construction skipped" in caplog.text
    assert "dsqp_enabled" not in profile.metadata
    chain.construct.assert_called_once()


def test_scanner_requires_real_import_comments_and_existing_test_names(tmp_path):
    from scripts.find_core_backend_inversions import inspect_file

    tests = tmp_path / "tests/unit"
    tests.mkdir(parents=True)
    case = tests / "test_optional.py"
    case.write_text("async def test_real():\n    assert True\n", encoding="utf-8")
    marker = "# inversion" + ":ok"
    good = f"{marker} (see tests/unit/test_optional.py::test_real) CR-D4"
    source = tmp_path / "core/module.py"
    source.parent.mkdir()
    source.write_text(
        f"example = 'import backend.fake {good}'\n"
        "from backend.alpha import (\n"
        "    name,\n"
        f")  {good}\n"
        f"import backend.beta  {marker}\n"
        "import backend.gamma\n"
        "import backendish\n"
        f"import backend.delta  {good.replace('test_real', 'test_missing')}\n"
        f"import backend.invalid  {good.replace('unit/', '../')}\n"
        f"{good}\n",
        encoding="utf-8",
    )
    findings = inspect_file(source, tmp_path)
    assert [(item.line, item.status) for item in findings] == [
        (2, "referenced"),
        (5, "invalid"),
        (6, "unmarked"),
        (8, "invalid"),
        (9, "invalid"),
        (10, "orphan"),
    ]
    assert findings[0].reference == "tests/unit/test_optional.py::test_real"
    case.unlink()
    assert inspect_file(source, tmp_path)[0].status == "invalid"


def test_checked_in_optional_import_annotations_have_test_references():
    from pathlib import Path

    from scripts.find_core_backend_inversions import scan

    findings = scan(Path(__file__).resolve().parents[2])
    annotated = [item for item in findings if item.status != "unmarked"]
    assert annotated
    assert all(item.status == "referenced" for item in annotated), annotated
