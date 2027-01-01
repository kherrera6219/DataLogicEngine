"""Behavioral coverage for the in-process memory and graph simulation contracts."""

import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from core.memory.structured_memory_manager import StructuredMemoryManager
from core.orchestration.memory_manager import (
    MemoryEntry,
    MemoryManager,
    MemoryStream,
    WorkingMemory,
)
from archive.core_simulation.memory_simulation import (
    MemorySimulationEngine,
    create_sample_simulation,
)


def test_memory_entry_stream_and_working_memory_round_trip():
    timestamp = datetime.now(UTC) - timedelta(minutes=5)
    entry = MemoryEntry(
        "entry-1",
        "Architecture policy evidence",
        "insight",
        "auditor",
        {"scope": "release"},
        timestamp,
    )
    entry.access()
    entry.update_salience(2.0)
    assert entry.salience == 1.0
    entry.update_salience(-1.0)
    assert entry.salience == 0.0
    entry.update_salience(0.75)

    restored_entry = MemoryEntry.from_dict(entry.to_dict())
    assert restored_entry.entry_id == "entry-1"
    assert restored_entry.access_count == 1
    assert restored_entry.salience == 0.75

    stream = MemoryStream("stream-1", "Release", "topic", {"owner": "qa"})
    assert stream.get_entry("missing") is None
    assert stream.add_entry(restored_entry) is True
    assert stream.get_entry("entry-1") is restored_entry
    assert stream.find_entries("architecture evidence") == [restored_entry]
    assert stream.find_entries("unmatched") == []
    assert stream.get_recent_entries(1) == [restored_entry]

    restored_stream = MemoryStream.from_dict(stream.to_dict())
    assert restored_stream.stream_id == "stream-1"
    assert restored_stream.entries["entry-1"].content == "Architecture policy evidence"

    working = WorkingMemory(capacity=2)
    assert working.add("one") is True
    working.add("two")
    working.add("three")
    assert [item["content"] for item in working.get_recent()] == ["two", "three"]
    assert [item["content"] for item in working.get_recent(1)] == ["three"]
    assert working.clear() is True
    assert working.get_recent() == []


def test_memory_manager_persistence_search_conversation_and_context(tmp_path):
    storage_path = tmp_path / "memory" / "memory.json"
    manager = MemoryManager(str(storage_path))

    assert set(manager.streams) >= {
        "general",
        "knowledge_expert",
        "sector_expert",
        "regulatory_expert",
        "compliance_expert",
    }
    assert manager.add_memory("missing", "fact", "test", "missing") is None

    custom_id = manager.create_memory_stream("Custom", "topic", "custom", {"a": 1})
    assert custom_id == "custom"
    assert manager.create_memory_stream("Duplicate", "topic", "custom") == "custom"
    assert manager.get_memory_stream("custom").metadata == {"a": 1}

    memory_id = manager.add_memory(
        "Release architecture evidence is complete",
        "fact",
        "auditor",
        "custom",
        {"qualified": True},
    )
    assert memory_id
    assert (
        manager.find_memories("architecture evidence", ["missing", "custom"])["custom"][
            0
        ].entry_id
        == memory_id
    )
    assert manager.find_memories("not-present", ["custom"]) == {}

    insight_ids = manager.extract_insights(
        "Release policy question",
        "unused response",
        {
            "knowledge": "Architecture evidence response",
            "sector": "Operational sector response",
            "unknown": "This stream is intentionally absent",
        },
    )
    assert len(insight_ids) == 3

    assert manager.get_conversation_memories("new") == []
    assert manager.create_conversation_memory("conv-1", {"title": "Coverage"}) is True
    assert manager.create_conversation_memory("conv-1") is True
    conversation_entry = manager.add_conversation_memory(
        "conv-1", "user", "Architecture coverage question", {"turn": 1}
    )
    assert conversation_entry
    assert manager.add_conversation_memory(
        "conv-2", "assistant", "Created automatically"
    )
    assert manager.get_conversation_memories("conv-1", 1)[0]["source"] == "user"

    context = manager.generate_memory_context("architecture evidence", "conv-1")
    assert "custom" not in context["memories"]
    assert "knowledge_expert" in context["memories"]
    assert context["working_memory"]
    assert manager.get_working_memory(1)
    assert manager.clear_working_memory() is True

    assert manager.save_memories() is True
    saved = json.loads(storage_path.read_text(encoding="utf-8"))
    assert "custom" in saved["streams"]
    reloaded = MemoryManager(str(storage_path))
    assert (
        reloaded.get_memory_stream("custom")
        .entries[memory_id]
        .content.startswith("Release")
    )


def test_memory_manager_load_and_save_fail_closed(tmp_path):
    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text("not json", encoding="utf-8")
    manager = MemoryManager(str(invalid_path))
    assert "general" in manager.streams

    with patch("builtins.open", side_effect=OSError("blocked")):
        assert manager.save_memories() is False


def test_memory_simulation_complete_lifecycle_and_graph_queries():
    engine = create_sample_simulation()

    assert engine.stop_simulation()["status"] == "error"
    assert engine.run_simulation_step()["status"] == "error"
    assert engine.get_simulation_results()["status"] == "error"

    started = engine.start_simulation({"seed_activations": {"PL01": 0.8}})
    assert started["graph_stats"]["pillar_count"] == 3
    step = engine.run_simulation_step()
    assert step["status"] == "success"
    assert step["results"]["pillar_activations"]["PL01"] > 0.8
    assert step["results"]["sector_activities"]["GOV"]["influence"] > 0
    assert step["results"]["domain_activities"]["FEDGOV"]["specialization"] > 0

    results = engine.get_simulation_results()
    assert results["steps_completed"] == 1
    stopped = engine.stop_simulation()
    assert stopped["status"] == "success"
    assert stopped["simulation_id"] == started["simulation_id"]

    exported = engine.export_graph("json")
    assert exported["status"] == "success"
    assert exported["graph"]["metadata"]["node_count"] == engine.graph.number_of_nodes()
    assert engine.export_graph("yaml")["status"] == "error"
    assert engine.export_graph("gexf")["status"] in {"success", "error"}

    path = engine.get_path_between("FEDGOV", "GOV")
    assert path["status"] == "success"
    assert path["path_length"] >= 2
    assert engine.get_path_between("missing", "GOV")["status"] == "error"

    engine.graph.add_node("isolated-a", type="test", name="A")
    engine.graph.add_node("isolated-b", type="test", name="B")
    assert engine.get_path_between("isolated-a", "isolated-b")["status"] == "no_path"

    search = engine.search_graph(
        {"node_type": "sector", "axis": 2, "name_contains": "tech"}
    )
    assert search["count"] == 1
    assert search["nodes"][0]["id"] == "TECH"
    assert engine.search_graph({"node_type": "unknown"})["count"] == 0


def test_memory_simulation_validation_and_empty_branches():
    engine = MemorySimulationEngine()
    assert (
        engine.load_pillar_levels([{}, {"pillar_id": "P", "name": "P"}])["pillar_count"]
        == 1
    )
    assert (
        engine.load_sectors(
            [
                {},
                {"sector_code": "S", "name": "Parent"},
                {"sector_code": "C", "name": "Child", "parent_sector_code": "S"},
            ]
        )["sector_count"]
        == 2
    )
    assert (
        engine.load_domains(
            [
                {},
                {"domain_code": "D", "name": "Parent", "sector_code": "S"},
                {"domain_code": "DC", "name": "Child", "parent_domain_code": "D"},
            ]
        )["domain_count"]
        == 2
    )

    pillar_connections = [
        {},
        {"pillar_id": "missing", "sector_id": "S"},
        {"pillar_id": "P", "sector_id": "S", "weight": 0.5},
    ]
    domain_connections = [
        {},
        {"domain_id": "missing", "pillar_id": "P"},
        {"domain_id": "D", "pillar_id": "P", "weight": 0.5},
    ]
    assert (
        engine.connect_pillars_to_sectors(pillar_connections)["connection_count"] == 1
    )
    assert (
        engine.connect_domains_to_pillars(domain_connections)["connection_count"] == 1
    )

    engine.start_simulation({"seed_activations": {"P": -1}})
    assert engine.run_simulation_step()["results"]["pillar_activations"]["P"] >= 0


def test_structured_memory_manager_uses_utc_aware_timestamps():
    manager = StructuredMemoryManager()
    future_naive = (datetime.now(UTC) + timedelta(hours=1)).replace(tzinfo=None)
    future_aware = datetime.now(UTC) + timedelta(hours=2)

    entry_naive = manager.store_memory(
        "context", {"note": "naive"}, key="k-naive", expiration=future_naive
    )
    entry_aware = manager.store_memory(
        "context", {"note": "aware"}, key="k-aware", expiration=future_aware
    )

    assert entry_naive is not None and entry_aware is not None
    ts_naive = datetime.fromisoformat(entry_naive["timestamp"])
    exp_naive = datetime.fromisoformat(entry_naive["expiration"])
    ts_aware = datetime.fromisoformat(entry_aware["timestamp"])
    exp_aware = datetime.fromisoformat(entry_aware["expiration"])
    assert ts_naive.utcoffset() == timedelta(0)
    assert exp_naive.utcoffset() == timedelta(0)
    assert ts_aware.utcoffset() == timedelta(0)
    assert exp_aware.utcoffset() == timedelta(0)

    assert manager.get_memory(entry_naive["uid"]) is not None
    assert manager.get_memory_by_key("k-aware") is not None


def test_structured_memory_manager_fail_closed_on_malformed_expiration():
    manager = StructuredMemoryManager()
    bad_values = [
        ("bad-iso", "not-a-timestamp"),
        ("empty-str", ""),
        ("wrong-type", 12345),
        ("bool-val", False),
    ]
    uids = {}
    for label, bad_exp in bad_values:
        uid = f"MEM_BAD_{label}"
        uids[label] = uid
        manager.memory_cache[uid] = {
            "uid": uid,
            "memory_type": "context",
            "key": f"key-{label}",
            "content": {"label": label},
            "expiration": bad_exp,
        }

    # Malformed expires_at alias must also fail closed.
    alias_uid = "MEM_BAD_expires_at"
    manager.memory_cache[alias_uid] = {
        "uid": alias_uid,
        "memory_type": "context",
        "key": "key-expires-at",
        "content": {"label": "expires-at"},
        "expires_at": "invalid-date",
    }

    assert manager.get_memory(uids["bad-iso"]) is None
    assert uids["bad-iso"] not in manager.memory_cache
    assert manager.get_memory_by_key("key-empty-str") is None
    assert uids["empty-str"] not in manager.memory_cache
    assert manager.find_memories({"memory_type": "context"}) == []
    assert alias_uid not in manager.memory_cache
    assert manager.memory_cache == {}


def test_structured_memory_manager_handles_naive_and_aware_expiry_comparisons():
    manager = StructuredMemoryManager()
    past_utc = datetime.now(UTC) - timedelta(minutes=5)
    future_utc = datetime.now(UTC) + timedelta(minutes=5)

    manager.memory_cache["past-naive"] = {
        "uid": "past-naive",
        "memory_type": "context",
        "content": {"k": "v"},
        "expiration": past_utc.replace(tzinfo=None).isoformat(),
    }
    manager.memory_cache["past-z"] = {
        "uid": "past-z",
        "memory_type": "context",
        "content": {"k": "v"},
        "expiration": past_utc.isoformat().replace("+00:00", "Z"),
    }
    manager.memory_cache["future-naive"] = {
        "uid": "future-naive",
        "memory_type": "context",
        "content": {"k": "v"},
        "expiration": future_utc.replace(tzinfo=None).isoformat(),
    }
    manager.memory_cache["future-dt-naive"] = {
        "uid": "future-dt-naive",
        "memory_type": "context",
        "content": {"k": "v"},
        "expiration": future_utc.replace(tzinfo=None),
    }
    manager.memory_cache["bad-clear"] = {
        "uid": "bad-clear",
        "memory_type": "context",
        "content": {"k": "v"},
        "expires_at": "corrupt",
    }

    cleared = manager.clear_expired_memories()
    assert cleared == 3
    assert set(manager.memory_cache) == {"future-naive", "future-dt-naive"}
    assert len(manager.find_by_content({"k": "v"})) == 2


def test_structured_memory_manager_db_path_fail_closed_and_utc_clear():
    recorded = {}

    class FakeDB:
        def get_memory_entry_by_uid(self, uid):
            return {
                "uid": uid,
                "memory_type": "context",
                "content": {"ok": False},
                "expiration": "not-a-date",
            }

        def find_memory_entries(self, filters, limit=100, offset=0):
            return [
                {
                    "uid": "db-bad",
                    "memory_type": "context",
                    "key": "k-bad",
                    "content": {"ok": False},
                    "expiration": "still-bad",
                },
                {
                    "uid": "db-ok",
                    "memory_type": "context",
                    "key": "k-ok",
                    "content": {"ok": True},
                    "expiration": (
                        datetime.now(UTC) + timedelta(minutes=10)
                    ).isoformat(),
                },
            ]

        def clear_expired_memories(self, now):
            recorded["now"] = now
            return 1

    manager = StructuredMemoryManager()
    manager.set_db_manager(FakeDB())

    assert manager.get_memory("db-bad") is None
    assert manager.get_memory_by_key("k-bad") is None
    found = manager.find_memories({"memory_type": "context"})
    assert [m["uid"] for m in found] == ["db-ok"]
    assert manager.clear_expired_memories() == 1
    assert recorded["now"].utcoffset() == timedelta(0)
