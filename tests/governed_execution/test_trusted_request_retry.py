"""CP19-H. Retry complete external requests across a durable memory boundary."""

from datetime import UTC, datetime

import pytest

from backend.governed_execution.contracts import EvidenceRecord, SourceRecord
from backend.governed_execution.knowledge_lifecycle import KnowledgeLifecycleCoordinator
from backend.memory.unified_memory_service import UnifiedMemoryService
from extensions import db
from models import ExternalAPIKey, GatewayIdempotencyRecord
from tests.governed_execution.test_orchestrator import _orchestrator
from tests.governed_execution.test_stage2_ingestion import _Provider


def _retention_evidence(request, *args, **kwargs):
    records = []
    passages = (
        "Logs must be retained for 30 days.",
        "Operations staff must retain logs for 30 days.",
    )
    for index, passage in enumerate(passages, 1):
        source_id = f"policy-{index}"
        title = f"Retention standard {index}"
        records.append(
            EvidenceRecord(
                source_id=source_id,
                citation_label=f"S{index}",
                text=passage,
                title=title,
                source=SourceRecord(
                    source_id=source_id,
                    source_type="vector",
                    origin=f"fixture:{source_id}",
                    title=title,
                    author_publisher=f"Publisher {index}",
                    captured_at=datetime.now(UTC).isoformat(),
                    permissions={"read": True, "owner_user_id": request.user_id},
                    embedding_revision="fixture-v1",
                ),
                locator={"revision": "r1", "start": 0, "end": len(passage)},
                metadata={"source_quality_score": 0.99, "freshness_max_age_days": 2},
                score=0.99,
            )
        )
    return records, []


@pytest.mark.parametrize("trace_ok", [True, False], ids=["published", "withdrawn"])
def test_gateway_retry_reopens_original_decision_without_repeating_effects(
    app, authenticated_client, tmp_path, monkeypatch, trace_ok
):
    key = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={"name": "memory-retry", "scopes": ["chat"]},
    )
    assert key.status_code == 201
    principal = key.get_json()
    path = tmp_path / "memory.json"
    answer = "Logs must be retained for 30 days [S1][S2]."
    staged = []

    def reopen():
        return UnifiedMemoryService(storage_path=path, strict=True)

    class Provider(_Provider):
        async def _create_trace_run(self, payload, *args):
            reader = reopen()
            staged.append(
                (
                    payload["trace_id"],
                    payload["ok"],
                    len(reader.graph.vertices),
                    reader.review(),
                )
            )
            return trace_ok

    provider = Provider(answer)

    def build_orchestrator(gateway):
        # Keep the real gateway, orchestrator and write checks. Supply only
        # controlled reasoning fixtures and a disposable local memory graph.
        engine = _orchestrator(provider)
        engine.knowledge_lifecycle = KnowledgeLifecycleCoordinator(
            ka_controller=engine.layer_stages.ka_controller,
            memory_service=reopen(),
        )
        return engine

    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.GovernedExecutionOrchestrator",
        build_orchestrator,
    )
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence", _retention_evidence
    )

    def post(request_id, prompt="Assess the evidence"):
        # A fresh client sends only the external credential, without the admin cookie.
        return app.test_client().post(
            "/api/v1/gateway/chat",
            headers={"Authorization": f"Bearer {principal['api_key']}"},
            json={
                "request_id": request_id,
                "idempotency_key": "trusted-memory-retry",
                "messages": [{"role": "user", "content": prompt}],
                "session_id": "retention-review",
                "mode": "enhanced",
                "constraints": {"max_refinement_cycles": 0, "use_graph_context": False},
            },
        )

    first = post("original-request")
    assert first.status_code == (200 if trace_ok else 500), first.get_json()
    assert "Idempotent-Replay" not in first.headers
    body = first.get_json()
    if trace_ok:
        assert body["data"]["response"] == answer
        run_id = body["data"]["run_id"]
    else:
        assert body["failure"]["code"] == "TRACE_PERSISTENCE_FAILURE"
        assert answer not in first.get_data(as_text=True)
        run_id = body["run_id"]

    assert staged == [(run_id, True, 1, [])]
    assert provider.provider_calls == 1
    before = path.read_bytes()
    db.session.remove()
    replay = post("replacement-request")
    assert replay.status_code == first.status_code
    assert replay.headers["Idempotent-Replay"] == "true"
    assert replay.get_json() == body
    conflict = post("changed-request", "A different question")
    assert conflict.status_code == 409
    assert conflict.get_json()["code"] == "IDEMPOTENCY_CONFLICT"
    assert provider.provider_calls == 1
    assert len(staged) == 1
    assert path.read_bytes() == before

    db.session.remove()
    receipt = GatewayIdempotencyRecord.query.one()
    assert receipt.state == ("completed" if trace_ok else "failed")
    assert receipt.request_id == "original-request"
    assert receipt.run_id == run_id
    assert str(receipt.api_key_id) == principal["id"]
    reader = reopen()
    assert len(reader.graph.vertices) == int(trace_ok)
    if trace_ok:
        (vertex,) = reader.graph.vertices.values()
        assert vertex.content == answer
        owner = db.session.get(ExternalAPIKey, receipt.api_key_id).user_id
        assert vertex.metadata["owner_user_id"] == owner
        assert vertex.metadata["principal_id"] == principal["id"]
        assert set(vertex.metadata["source_ids"]) == {"policy-1", "policy-2"}
        assert vertex.metadata["source_run_id"] == run_id
        assert vertex.metadata["validation_state"] == "validated"
        assert [row["vertex_id"] for row in reader.review()] == [vertex.vertex_id]
        scope = {"session_id": "new-session", "owner_user_id": owner}
        assert reader.recall(
            answer, context={**scope, "principal_id": principal["id"]}
        ) == [vertex]
        assert reader.recall(answer, context={**scope, "principal_id": "other"}) == []
    else:
        assert reader.review(include_working=True) == []
