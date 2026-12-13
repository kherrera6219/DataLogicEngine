"""The compliance standards registry runs on the local graph store.

Before this, ``app.config['AXIS_SYSTEM']`` was never set, so the standards
API answered 503 in every build. Now the app factory installs an axis system
backed by ``ukg_nodes``/``ukg_edges``, and the registry starts with the public
NIST catalogues.
"""

from __future__ import annotations

import pytest

from backend.axis_graph_store import AxisGraphManager, AxisGraphStore
from backend.axis_runtime import LazyAxisSystem
from backend.compliance_catalogues import (
    CSF_2_0,
    SP_800_53_R5,
    seed_public_compliance_catalogues,
)

EXPECTED_STANDARDS = (
    1 + 2 + 6 + 22 + 20
)  # mega, frameworks, CSF functions + categories, 800-53 families


@pytest.fixture
def store(app):
    return AxisGraphStore()


def test_store_round_trips_nodes_properties_and_edges(store):
    parent = store.add_node(
        {
            "uid": "p",
            "node_type": "thing",
            "label": "Parent",
            "colour": "red",
            "axis_number": 7,
        }
    )
    child = store.add_node(
        {"uid": "c", "id": "child-id", "node_type": "thing", "label": "Child"}
    )
    edge = store.add_edge(
        {"source_id": "p", "target_id": "c", "edge_type": "has_part", "why": "test"}
    )

    assert (
        parent["id"] == "p" and parent["colour"] == "red" and parent["axis_number"] == 7
    )
    assert store.get_node("c")["id"] == "child-id"
    assert store.get_node_by_id("child-id")["uid"] == "c"
    assert store.get_node("missing") is None
    assert [
        n["uid"]
        for n in store.get_nodes_by_properties({"node_type": "thing", "colour": "red"})
    ] == ["p"]
    assert (
        edge["source_id"] == "p" and edge["target_id"] == "c" and edge["why"] == "test"
    )
    assert [e["uid"] for e in store.get_outgoing_edges("p", ["has_part"])] == [
        edge["uid"]
    ]
    assert store.get_outgoing_edges("p", ["other"]) == []
    assert [e["source_id"] for e in store.get_incoming_edges("c")] == ["p"]
    assert len(store.get_edges_between("p", "c", ["has_part"])) == 1
    assert child["label"] == "Child"


def test_store_fails_loudly_instead_of_returning_nothing(store):
    with pytest.raises(ValueError):
        store.add_node({"label": "no type"})
    store.add_node({"uid": "only", "node_type": "thing", "label": "Only"})
    with pytest.raises(LookupError):
        store.add_edge({"source_id": "only", "target_id": "ghost", "edge_type": "x"})


def test_graph_manager_wraps_writes_in_status_envelopes(store):
    manager = AxisGraphManager(store)
    assert (
        manager.add_node({"uid": "n", "node_type": "t", "label": "N"})["status"]
        == "success"
    )


def test_nist_catalogues_seed_once(store):
    assert seed_public_compliance_catalogues(store) == EXPECTED_STANDARDS
    assert seed_public_compliance_catalogues(store) == 0
    categories = store.get_nodes_by_properties(
        {"node_type": "compliance_standard", "standard_level": "small"}
    )
    assert sorted(n["code"] for n in categories) == sorted(
        code for _f, _n, cats in CSF_2_0["functions"] for code, _name in cats
    )
    families = store.get_nodes_by_properties(
        {
            "node_type": "compliance_standard",
            "standard_level": "medium",
            "standard_type": "nist",
        }
    )
    assert {n["code"] for n in families} >= {
        code for code, _name in SP_800_53_R5["families"]
    }


def test_app_factory_installs_the_axis_system(app):
    assert isinstance(app.config["AXIS_SYSTEM"], LazyAxisSystem)
    assert isinstance(app.config["DB_MANAGER"], AxisGraphStore)
    assert 7 in app.config["AXIS_SYSTEM"].axis_managers


def test_standards_api_returns_the_seeded_nist_hierarchy(app, authenticated_client):
    app.extensions.pop("dle_compliance_catalogues_seeded", None)

    response = authenticated_client.get("/api/v1/compliance/standards")

    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    assert body["status"] == "success"
    nist = body["hierarchy"]["nist"]
    frameworks = {entry["standard"]["id"] for entry in nist["large_standards"].values()}
    assert frameworks == {CSF_2_0["id"], SP_800_53_R5["id"]}
    csf = nist["large_standards"][CSF_2_0["id"]]
    assert len(csf["medium_standards"]) == 6
    assert (
        sum(len(f["small_standards"]) for f in csf["medium_standards"].values()) == 22
    )

    detail = authenticated_client.get(f"/api/v1/compliance/standards/{CSF_2_0['id']}")
    assert detail.status_code == 200, detail.get_data(as_text=True)


@pytest.mark.parametrize(
    "path",
    ["/api/v1/regulatory/frameworks", "/api/methods", "/api/v1/compliance/standards"],
)
def test_axis_backed_apis_no_longer_answer_503(authenticated_client, path):
    response = authenticated_client.get(path)
    assert response.status_code == 200, response.get_data(as_text=True)
