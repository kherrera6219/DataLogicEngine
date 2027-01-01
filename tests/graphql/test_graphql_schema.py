"""GraphQL schema hardening, auth, limits, resolver, and redaction tests (UP-4.2)."""

from __future__ import annotations

from types import SimpleNamespace
import uuid

from sqlalchemy.exc import OperationalError

from backend import graphql_schema
from extensions import db
from models import (
    KnowledgeGraphEdge,
    KnowledgeGraphNode,
    PillarLevel,
    SimulationSession,
    TraceRun,
    User,
)


def _owner_user_id(app) -> int:
    with app.app_context():
        return int(User.query.filter_by(username="testuser").one().id)


def _create_other_user_id(app, username: str = "other-gql-user") -> int:
    with app.app_context():
        existing = User.query.filter_by(username=username).first()
        if existing is not None:
            return int(existing.id)
        user = User()
        user.username = username
        user._email = f"{username}@example.com"
        user.password_hash = "not-used"
        user.active = True
        db.session.add(user)
        db.session.commit()
        return int(user.id)


def test_graphql_requires_authentication_http_and_resolver_level(client):
    assert client.get("/graphql").status_code == 401
    assert client.post("/graphql", json={"query": "{ nodeCount }"}).status_code == 401

    direct = graphql_schema.schema.execute("{ nodeCount edges { uid } me { id } }")
    assert direct.errors
    assert all(
        (err.extensions or {}).get("code") == "GRAPHQL_AUTH_REQUIRED"
        for err in direct.errors
    )


def test_graphql_rejects_non_dict_json_and_invalid_variables(authenticated_client):
    non_dict = authenticated_client.post("/graphql", json=["not-a-dict"])
    assert non_dict.status_code == 400
    assert non_dict.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_REQUEST"

    bad_query = authenticated_client.post("/graphql", json={"query": 123})
    assert bad_query.status_code == 400
    assert bad_query.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_QUERY"

    bad_vars = authenticated_client.post(
        "/graphql", json={"query": "{ nodeCount }", "variables": ["bad"]}
    )
    assert bad_vars.status_code == 400
    assert bad_vars.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_VARIABLES"


def test_graphql_depth_complexity_and_introspection_caps(
    app, authenticated_client, monkeypatch
):
    monkeypatch.setitem(app.config, "GRAPHQL_ALLOW_INTROSPECTION", False)
    intro = authenticated_client.post(
        "/graphql", json={"query": "{ __schema { queryType { name } } }"}
    )
    assert intro.status_code == 400
    assert intro.get_json()["errors"][0]["code"] == "GRAPHQL_INTROSPECTION_DISABLED"

    monkeypatch.setitem(app.config, "GRAPHQL_MAX_DEPTH", 2)
    deep = authenticated_client.post(
        "/graphql", json={"query": "{ nodes { uid name } }"}
    )
    assert deep.status_code == 200  # depth == 2 allowed
    too_deep = authenticated_client.post(
        "/graphql", json={"query": "{ a { b { c } } }"}
    )
    assert too_deep.status_code == 400
    assert too_deep.get_json()["errors"][0]["code"] == "GRAPHQL_DEPTH_EXCEEDED"

    monkeypatch.setitem(app.config, "GRAPHQL_MAX_FIELDS", 2)
    too_complex = authenticated_client.post(
        "/graphql", json={"query": "{ nodeCount edgeCount simulationCount }"}
    )
    assert too_complex.status_code == 400
    assert too_complex.get_json()["errors"][0]["code"] == "GRAPHQL_COMPLEXITY_EXCEEDED"


def test_graphql_nodes_filters_use_real_orm_columns_and_all_five_fields_work(
    app, authenticated_client
):
    owner_id = _owner_user_id(app)
    other_id = _create_other_user_id(app)
    run_id_owned = uuid.uuid4()
    run_id_null_score = uuid.uuid4()
    run_id_other = uuid.uuid4()
    run_id_owned_str = str(run_id_owned)
    run_id_null_score_str = str(run_id_null_score)
    run_id_other_str = str(run_id_other)
    sim_id_owned = str(uuid.uuid4())
    sim_id_other = str(uuid.uuid4())

    with app.app_context():
        p1 = PillarLevel(uid="p-7", pillar_id="P7", name="Governance Pillar")
        p2 = PillarLevel(uid="p-8", pillar_id="P8", name="Policy Pillar")
        db.session.add_all([p1, p2])
        db.session.flush()
        p1_id_str = str(p1.id)
        n1 = KnowledgeGraphNode(
            node_id="n-alpha",
            label="Alpha Governance",
            description="Primary alpha node",
            node_type="concept",
            pillar_level_id=p1.id,
            data={"axis_1": "A1", "axis_2": "A2"},
            node_metadata={"source": "test"},
        )
        n2 = KnowledgeGraphNode(
            node_id="n-beta",
            label="Beta Policy",
            description="Secondary beta node",
            node_type="concept",
            pillar_level_id=p2.id,
        )
        edge = KnowledgeGraphEdge(
            edge_id="e-1",
            source_node_id="n-alpha",
            target_node_id="n-beta",
            edge_type="RELATES_TO",
            weight=0.75,
        )
        s1 = SimulationSession(
            session_id=sim_id_owned,
            name="Owned Sim",
            status="active",
            user_id=owner_id,
        )
        s2 = SimulationSession(
            session_id=sim_id_other,
            name="Other Sim",
            status="active",
            user_id=other_id,
        )
        t1 = TraceRun(
            run_id=run_id_owned,
            user_id=owner_id,
            status="completed",
            input_message="Check score",
            confidence=0.88,
            entropy=0.12,
        )
        t2 = TraceRun(
            run_id=run_id_null_score,
            user_id=owner_id,
            status="completed",
            input_message="Unmeasured score",
            confidence=None,
            entropy=None,
        )
        t3 = TraceRun(
            run_id=run_id_other,
            user_id=other_id,
            status="completed",
            input_message="Other user trace",
            confidence=0.42,
        )
        db.session.add_all([n1, n2, edge, s1, s2, t1, t2, t3])
        db.session.commit()

    query = """
    query($pillar: String!, $simId: String!, $runId: String!, $nullRunId: String!) {
      nodes(pillar: $pillar, search: "Alpha", limit: 10) {
        uid
        name
        pillarId
        metadata
        axis1
        axis2
      }
      node(uid: "n-alpha") { uid name pillarId }
      edges(sourceId: "n-alpha", limit: 10) {
        uid
        sourceId
        targetId
        relationshipType
        weight
      }
      simulationCount
      simulations(limit: 10) { uid name userId }
      simulation(uid: $simId) { uid name }
      traces(limit: 10) {
        runId
        status
        governanceScore
        confidence
        entropy
      }
      trace(runId: $runId) {
        runId
        governanceScore
        confidence
      }
      nullTrace: trace(runId: $nullRunId) {
        runId
        governanceScore
        confidence
      }
    }
    """
    resp = authenticated_client.post(
        "/graphql",
        json={
            "query": query,
            "variables": {
                "pillar": p1_id_str,
                "simId": sim_id_owned,
                "runId": run_id_owned_str,
                "nullRunId": run_id_null_score_str,
            },
        },
    )
    assert resp.status_code == 200
    payload = resp.get_json()
    assert "errors" not in payload
    data = payload["data"]

    assert len(data["nodes"]) == 1
    assert data["nodes"][0]["uid"] == "n-alpha"
    assert data["nodes"][0]["pillarId"] == p1_id_str
    assert data["nodes"][0]["axis1"] == "A1"
    assert data["node"]["pillarId"] == p1_id_str

    assert len(data["edges"]) == 1
    assert data["edges"][0]["relationshipType"] == "RELATES_TO"
    assert data["edges"][0]["weight"] == 0.75

    # Ownership scoping enforced on simulations and traces.
    assert data["simulationCount"] == 1
    assert [s["uid"] for s in data["simulations"]] == [sim_id_owned]
    assert data["simulation"]["uid"] == sim_id_owned

    trace_ids = {t["runId"] for t in data["traces"]}
    assert trace_ids == {run_id_owned_str, run_id_null_score_str}
    assert run_id_other_str not in trace_ids

    assert data["trace"]["governanceScore"] == 0.88
    assert data["trace"]["confidence"] == 0.88
    assert data["nullTrace"]["governanceScore"] is None
    assert data["nullTrace"]["confidence"] is None

    # Other user's simulation and trace are invisible.
    scoped_resp = authenticated_client.post(
        "/graphql",
        json={
            "query": "query($s: String!, $r: String!) { simulation(uid: $s) { uid } trace(runId: $r) { runId } }",
            "variables": {"s": sim_id_other, "r": run_id_other_str},
        },
    )
    assert scoped_resp.status_code == 200
    assert scoped_resp.get_json()["data"] == {"simulation": None, "trace": None}


def test_graphql_confidence_field_is_deprecated_in_favor_of_governance_score():
    trace_fields = graphql_schema.TraceRunType._meta.fields
    assert "governance_score" in trace_fields
    assert "confidence" in trace_fields
    assert trace_fields["confidence"].deprecation_reason
    assert "governance_score" in trace_fields["confidence"].deprecation_reason


def test_graphql_invalid_arguments_and_db_errors_fail_explicitly_without_leaks(
    authenticated_client, monkeypatch
):
    bad_pillar = authenticated_client.post(
        "/graphql", json={"query": '{ nodes(pillar: "not-an-int") { uid } }'}
    )
    assert bad_pillar.status_code == 200
    assert bad_pillar.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_ARGUMENT"

    bad_limit = authenticated_client.post(
        "/graphql", json={"query": "{ edges(limit: 999) { uid } }"}
    )
    assert bad_limit.status_code == 200
    assert bad_limit.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_ARGUMENT"

    sentinel = "UP42_SECRET_DB_INTERNAL_SENTINEL"

    def boom_query(*_args, **_kwargs):
        raise OperationalError(sentinel, None, RuntimeError(sentinel))

    monkeypatch.setattr(db.session, "query", boom_query)
    db_resp = authenticated_client.post("/graphql", json={"query": "{ nodeCount }"})
    assert db_resp.status_code == 200
    raw = db_resp.get_data(as_text=True)
    assert sentinel not in raw
    err = db_resp.get_json()["errors"][0]
    assert err["code"] == "GRAPHQL_DATABASE_ERROR"
    assert db_resp.get_json()["data"]["nodeCount"] is None


def test_graphql_mutation_validation_and_error_redaction(
    authenticated_client, monkeypatch
):
    empty_name = authenticated_client.post(
        "/graphql",
        json={"query": 'mutation { createSimulation(name: "   ") { success error } }'},
    )
    assert empty_name.status_code == 200
    assert empty_name.get_json()["errors"][0]["code"] == "GRAPHQL_INVALID_ARGUMENT"

    sentinel = "UP42_MUTATION_SECRET_SENTINEL"

    def boom_commit():
        raise OperationalError(sentinel, None, RuntimeError(sentinel))

    monkeypatch.setattr(db.session, "commit", boom_commit)
    failed = authenticated_client.post(
        "/graphql",
        json={
            "query": 'mutation { createSimulation(name: "Safe Sim") { success error } }'
        },
    )
    assert failed.status_code == 200
    assert sentinel not in failed.get_data(as_text=True)
    payload = failed.get_json()["data"]["createSimulation"]
    assert payload["success"] is False
    assert payload["error"] == "Simulation could not be created"


def test_graphql_unexpected_runtime_error_is_redacted(
    authenticated_client, monkeypatch
):
    sentinel = "UP42_UNEXPECTED_RUNTIME_SENTINEL"
    monkeypatch.setattr(
        graphql_schema.schema,
        "execute",
        lambda *_args, **_kwargs: SimpleNamespace(
            data=None,
            errors=[RuntimeError(sentinel)],
        ),
    )
    resp = authenticated_client.post("/graphql", json={"query": "{ nodeCount }"})
    assert resp.status_code == 200
    assert sentinel not in resp.get_data(as_text=True)
    assert resp.get_json()["errors"][0] == {
        "code": "GRAPHQL_EXECUTION_FAILED",
        "message": "GraphQL execution failed",
    }
