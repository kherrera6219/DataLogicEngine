"""UkgDatabaseManager works against the real ukg_* tables (not test doubles)."""

from unittest.mock import MagicMock

from backend.ukg_db import UkgDatabaseManager


def _manager():
    cache = MagicMock()
    cache.get.return_value = None
    return UkgDatabaseManager(tenant_id="tenant-a", cache_client=cache)


def test_nodes_keep_original_id_and_level_in_attributes(app):
    with app.app_context():
        manager = _manager()
        created = manager.create_node(
            {
                "uid": "node-a",
                "node_type": "concept",
                "label": "Tax",
                "axis_number": 1,
                "original_id": "legacy-7",
                "level": 2,
                "attributes": {"source": "seed"},
            }
        )
        assert created is not None
        assert created["original_id"] == "legacy-7"
        assert created["level"] == 2
        assert created["attributes"] == {
            "source": "seed",
            "original_id": "legacy-7",
            "level": 2,
        }

        updated = manager.update_node("node-a", {"level": 3})
        assert updated is not None
        assert updated["attributes"]["level"] == 3
        assert updated["attributes"]["original_id"] == "legacy-7"


def test_edges_link_nodes_and_traverse_with_current_columns(app):
    with app.app_context():
        manager = _manager()
        for uid in ("src", "dst"):
            assert manager.create_node(
                {"uid": uid, "node_type": "concept", "label": uid, "axis_number": 1}
            )

        edge = manager.create_edge(
            {
                "uid": "edge-1",
                "edge_type": "cites",
                "source_uid": "src",
                "target_uid": "dst",
                "label": "cites",
            }
        )
        assert edge is not None
        assert edge["attributes"] == {"label": "cites"}

        outgoing = manager.get_outgoing_edges("src")
        incoming = manager.get_incoming_edges("dst")
        assert [(item["target_uid"], item["label"]) for item in outgoing] == [
            ("dst", "cites")
        ]
        assert [item["source_uid"] for item in incoming] == ["src"]
        assert manager.get_edges_by_type("cites")[0]["source_uid"] == "src"

        neighbors = manager.get_neighbors("src", direction="outgoing")
        assert {node["uid"] for node in neighbors["nodes"]} == {"src", "dst"}

        assert (
            manager.update_edge("edge-1", {"label": "supports"})["attributes"]["label"]
            == "supports"
        )


def test_knowledge_algorithms_store_schemas_in_config_schema(app):
    with app.app_context():
        manager = _manager()
        created = manager.create_knowledge_algorithm(
            {
                "ka_id": "KA-900",
                "name": "Test algorithm",
                "version": "1.0.0",
                "input_schema": {"type": "object"},
                "output_schema": {"type": "array"},
            }
        )
        assert created is not None
        fetched = manager.get_knowledge_algorithm("KA-900")
        assert fetched is not None
        assert fetched["input_schema"] == {"type": "object"}
        assert fetched["output_schema"] == {"type": "array"}


def test_node_repository_creates_nodes_on_the_current_schema(app):
    from backend.repositories.node_repository import NodeRepository

    with app.app_context():
        created = NodeRepository(tenant_id="tenant-a").create(
            {
                "uid": "repo-node",
                "node_type": "concept",
                "label": "Repo",
                "axis_number": 1,
                "level": 4,
            }
        )
        assert created is not None
        assert created["level"] == 4
        assert created["original_id"] is None
