"""G18. Trace replay is unavailable until a real linked execution exists."""

import asyncio
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest

from backend.llm_gateway.gateway import LLMGateway
from extensions import db
from models import TraceRun, User


@pytest.fixture
def original_run(app, authenticated_client, monkeypatch):
    def no_dispatch(*args, **kwargs):
        pytest.fail("A trace replay attempt dispatched a provider request")

    monkeypatch.setattr(LLMGateway, "execute", no_dispatch)
    monkeypatch.setattr(LLMGateway, "process", no_dispatch)
    run_id = uuid4()
    with app.app_context():
        owner = User.query.filter_by(username="testuser").one()
        db.session.add(
            TraceRun(
                run_id=run_id,
                user_id=owner.id,
                status="pass",
                input_message="Original request",
                final_answer="Saved decision",
            )
        )
        db.session.commit()
        before = {row.run_id: row.to_dict() for row in TraceRun.query.all()}
    yield str(run_id)
    with app.app_context():
        db.session.remove()
        assert {row.run_id: row.to_dict() for row in TraceRun.query.all()} == before


def _url(run_id):
    return f"/api/v1/trace/runs/{run_id}/replay"


@pytest.mark.parametrize("options", [{}, {"same_seed": False, "from_stage": "review"}])
def test_trace_replay_refuses_instead_of_claiming_a_new_run(
    authenticated_client, original_run, options
):
    response = authenticated_client.post(_url(original_run), json=options)
    assert response.status_code == 501
    body = response.get_json()
    assert body["status"] == "unavailable"
    assert body["run_id"] == original_run
    assert body["error"]["code"] == "TRACE_REPLAY_UNAVAILABLE"
    assert body["error"]["retryable"] is False
    assert "no new run" in body["error"]["message"].lower()
    assert "new_run_id" not in body
    bundle = authenticated_client.get(f"/api/v1/trace/runs/{original_run}/bundle")
    assert bundle.status_code == 200
    assert bundle.get_json()["run"]["final_answer"] == "Saved decision"


def test_trace_replay_preserves_authentication(client):
    assert client.post(_url(uuid4()), json={}).status_code == 401


def test_trace_replay_preserves_permissions_and_lookup(
    authenticated_client, original_run, monkeypatch
):
    for missing in (uuid4(), "invalid"):
        assert authenticated_client.post(_url(missing), json={}).status_code == 404
    monkeypatch.setattr("backend.tracing.api.user_has_permission", lambda _: False)
    assert authenticated_client.post(_url(original_run), json={}).status_code == 403


@pytest.mark.parametrize("asynchronous", [False, True], ids=["sync", "async"])
def test_sdk_surfaces_replay_unavailable_once(
    original_run, app, monkeypatch, asynchronous
):
    # Route the SDK's real request through an authenticated, in-process Flask client.
    monkeypatch.syspath_prepend(
        str(Path(__file__).resolve().parents[2] / "sdk" / "UKG_Python_SDK")
    )
    from ukg_sdk import api_client
    from ukg_sdk.exceptions import ServerError

    from tests.conftest import seed_login_session

    # Do not retain Flask contexts from an asyncio task in a sync fixture.
    authenticated_client = app.test_client()
    seed_login_session(authenticated_client, app, email="test@example.com")
    calls = []

    def dispatch(request):
        calls.append((request.method, request.url.path, json.loads(request.content)))
        result = authenticated_client.post(request.url.path, json=calls[-1][2])
        return httpx.Response(result.status_code, json=result.get_json())

    transport = httpx.MockTransport(dispatch)
    monkeypatch.setattr(
        api_client, "sync_client", lambda *a, **kw: httpx.Client(transport=transport)
    )
    monkeypatch.setattr(
        api_client,
        "async_client",
        lambda *a, **kw: httpx.AsyncClient(transport=transport),
    )
    options = {"same_seed": False, "from_stage": "review"}

    async def replay_async():
        async with api_client.UKGAsyncClient() as sdk:
            await sdk.runs.replay(original_run, **options)

    with pytest.raises(ServerError) as error:
        if asynchronous:
            asyncio.run(replay_async())
        else:
            with api_client.UKGClient() as sdk:
                sdk.runs.replay(original_run, **options)
    assert error.value.status_code == 501
    assert "no new run" in error.value.message.lower()
    assert error.value.code == "TRACE_REPLAY_UNAVAILABLE"
    assert error.value.detail["error"]["retryable"] is False
    assert calls == [("POST", _url(original_run), options)]


def test_replay_message_does_not_expose_exception_details():
    from backend.utils.error_normalization import normalize_public_error_message

    message = "Trace replay is unavailable. No new run was started."
    assert normalize_public_error_message(message, "Hidden") == message
    assert (
        normalize_public_error_message(message + " private details", "Hidden")
        == "Hidden"
    )
    assert (
        normalize_public_error_message(message, "Hidden", safe_fragments=()) == "Hidden"
    )
    assert normalize_public_error_message("trace replay error", "Hidden") == "Hidden"


@pytest.mark.parametrize(
    "decision", ["completed", "abstained", "length_limited", "provider_incomplete"]
)
def test_offline_queue_retry_remains_separate_from_saved_trace_replay(
    authenticated_client, tmp_path, monkeypatch, decision
):
    from types import SimpleNamespace

    from backend.desktop.offline_queue import enqueue_chat_request, list_queue

    path = tmp_path / "offline_queue.json"
    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(path))
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    with authenticated_client.session_transaction() as session:
        owner_id = int(session["_user_id"])
    offline = "/api/v1/gateway/offline-queue/replay"
    calls = []

    async def simulated_gateway(self, request):
        calls.append((request.source, request.request_id))
        run_id = str(uuid4())
        # Simulate an answer but persist the trace before returning its ID.
        with patch(
            "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture"
        ):
            assert await self._create_trace_run(
                {
                    "contract_version": "governed.v1",
                    "ok": True,
                    "status": decision,
                    "completion": {"disposition": decision}
                    if decision in {"length_limited", "provider_incomplete"}
                    else None,
                    "answer": "Recovered answer",
                    "trace": [],
                    "usage": {},
                    "metadata": {},
                },
                request.messages[0]["content"],
                run_id,
                str(request.user_id),
                None,
                "fixture",
            )
        return SimpleNamespace(
            ok=True,
            content="Recovered answer",
            run_id=run_id,
            model_used="fixture",
            provider_used="test",
        )

    monkeypatch.setattr(LLMGateway, "process", simulated_gateway)
    item = enqueue_chat_request(
        {
            "request_id": "pending-one",
            "messages": [{"role": "user", "content": "Retry me"}],
        },
        reason="network",
        owner_id=owner_id,
    )
    first = authenticated_client.post(offline, json={})
    assert first.status_code == 200
    (result,) = first.get_json()["data"]["results"]
    assert result["id"] == item["id"]
    assert result["status"] == "completed"
    saved = authenticated_client.get(result["audit_trail"]["complete_trace_url"])
    assert saved.status_code == 200
    run = saved.get_json()["run"]
    assert run["run_id"] == result["run_id"]
    assert run["final_answer"] == "Recovered answer"
    assert run["status"] == decision

    before = path.read_bytes()
    assert authenticated_client.post(_url(run["run_id"]), json={}).status_code == 501
    assert path.read_bytes() == before
    second = authenticated_client.post(offline, json={})
    assert second.status_code == 200
    assert second.get_json()["data"]["replayed"] == 0
    (row,) = list_queue(owner_id=owner_id)["items"]
    assert row["status"] == "completed"
    assert row["response"]["run_id"] == run["run_id"]
    assert calls == [("offline_replay", "pending-one")]


def test_approved_retry_preserves_the_timeout_and_reopens_one_answer(
    app, authenticated_client, tmp_path, monkeypatch
):
    from types import SimpleNamespace
    from uuid import UUID

    from backend.governed_execution.knowledge_lifecycle import (
        KnowledgeLifecycleCoordinator,
    )
    from backend.memory.unified_memory_service import UnifiedMemoryService
    from models import ChatSession, LLMProviderUsage
    from tests.governed_execution.test_orchestrator import _orchestrator
    from tests.governed_execution.test_stage2_ingestion import _Provider
    from tests.governed_execution.test_trusted_request_retry import _retention_evidence

    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(tmp_path / "queue.json"))
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    monkeypatch.setattr(
        "backend.llm_gateway.api.get_offline_queue_enabled", lambda: True
    )
    monkeypatch.setattr(
        "backend.services.rag_service.get_rag_service",
        lambda: SimpleNamespace(store_chat_message=lambda *args, **kwargs: True),
    )
    with authenticated_client.session_transaction() as session:
        owner_id = int(session["_user_id"])
    session_id = uuid4()
    request_id = uuid4()
    with app.app_context():
        db.session.add(ChatSession(id=session_id, user_id=owner_id, mode="chat"))
        db.session.commit()

    question = "How long must logs be retained?"
    answer = "Logs must be retained for 30 days [S1][S2]."

    class Provider(_Provider):
        async def _direct_llm_call(self, *args, **kwargs):
            if not self.provider_calls:
                self.provider_calls += 1
                return {"ok": False, "error": "request timeout", "retryable": True}
            return await super()._direct_llm_call(*args, **kwargs)

    provider = Provider(answer)

    def build_orchestrator(gateway):
        # Use the actual chat, trace and budget stores for both executions.
        provider._save_chat_message = gateway._save_chat_message
        provider._create_trace_run = gateway._create_trace_run
        provider._record_usage = gateway._record_usage
        provider.usage_ledger = gateway.usage_ledger
        engine = _orchestrator(provider)
        engine.knowledge_lifecycle = KnowledgeLifecycleCoordinator(
            ka_controller=engine.layer_stages.ka_controller,
            memory_service=UnifiedMemoryService(
                storage_path=tmp_path / "memory.json", strict=True
            ),
        )
        return engine

    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.GovernedExecutionOrchestrator",
        build_orchestrator,
    )
    monkeypatch.setattr(
        "backend.governed_execution.orchestrator.retrieve_evidence", _retention_evidence
    )
    replay_url = "/api/v1/gateway/offline-queue/replay"
    with patch("backend.dataset_exporter.runtime_capture.maybe_stage_training_capture"):
        queued = authenticated_client.post(
            "/api/v1/gateway/chat",
            json={
                "request_id": str(request_id),
                "session_id": str(session_id),
                "messages": [{"role": "user", "content": question}],
                "max_tokens": 1024,
                "constraints": {"max_refinement_cycles": 0, "use_graph_context": False},
            },
        )
        assert queued.status_code == 202, queued.get_json()
        assert queued.get_json()["run_id"] == str(request_id)
        assert queued.get_json()["queued"]
        with app.app_context():
            original = db.session.get(TraceRun, request_id).to_dict()
        retry = authenticated_client.post(replay_url, json={})
        assert retry.status_code == 200
        (result,) = retry.get_json()["data"]["results"]
        assert result["status"] == "completed", result
        retry_id = UUID(result["run_id"])
        (item,) = retry.get_json()["data"]["queue"]["items"]
        assert item["id"] == queued.get_json()["queue_item"]["id"]
        assert item["idempotency_key"] == str(request_id)
        assert item["response"]["run_id"] == str(retry_id)
        assert retry_id != request_id
        assert answer not in retry.get_data(as_text=True)
        again = authenticated_client.post(replay_url, json={})
        assert again.get_json()["data"]["replayed"] == 0
    assert provider.provider_calls == 2
    with app.app_context():
        db.session.remove()
        assert db.session.get(TraceRun, request_id).to_dict() == original
        attempts = LLMProviderUsage.query.filter_by(session_id=str(session_id)).all()
        assert len(attempts) == 2
        assert {row.run_id: row.status for row in attempts} == {
            request_id: "failed",
            retry_id: "completed",
        }
        assert len({row.idempotency_key for row in attempts}) == 1
    trace = authenticated_client.get(result["audit_trail"]["complete_trace_url"])
    assert trace.get_json()["run"]["final_answer"] == answer
    saved = authenticated_client.get(f"/api/v1/trace/runs/{retry_id}").get_json()
    assert saved["run_id"] == str(retry_id)
    assert saved["session_id"] == str(session_id)
    assert saved["status"] == "completed"
    assert saved["final_answer"] == answer
    history = authenticated_client.get(
        f"/api/v1/gateway/sessions/{session_id}/messages"
    )
    assert [
        (row["role"], row["content"], row["run_id"])
        for row in history.get_json()["messages"]
    ] == [("user", question, str(request_id)), ("assistant", answer, str(retry_id))]


@pytest.mark.parametrize(
    "conflict",
    [
        "wrong_owner",
        "missing_session",
        "running",
        "completed",
        "abstained",
        "length_limited",
        "provider_incomplete",
    ],
)
def test_offline_retry_holds_conflicting_original_before_dispatch(
    app, authenticated_client, tmp_path, monkeypatch, conflict
):
    from backend.desktop.offline_queue import enqueue_chat_request

    async def no_dispatch(*args, **kwargs):
        pytest.fail("A conflicting retry reached the provider gateway")

    monkeypatch.setattr(LLMGateway, "process", no_dispatch)
    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(tmp_path / "queue.json"))
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    with authenticated_client.session_transaction() as session:
        owner_id = int(session["_user_id"])
    request_id = uuid4()
    payload = {
        "request_id": str(request_id),
        "messages": [{"role": "user", "content": "Retry once"}],
    }
    if conflict == "missing_session":
        payload["session_id"] = str(uuid4())
    else:
        with app.app_context():
            db.session.add(
                TraceRun(
                    run_id=request_id,
                    user_id=None if conflict == "wrong_owner" else owner_id,
                    status="timeout" if conflict == "wrong_owner" else conflict,
                    input_message="Retry once",
                )
            )
            db.session.commit()
    enqueue_chat_request(payload, reason="network", owner_id=owner_id)
    offline = "/api/v1/gateway/offline-queue/replay"
    response = authenticated_client.post(offline, json={})
    assert response.status_code == 200
    (result,) = response.get_json()["data"]["results"]
    assert result["status"] == "review_required"
    assert not result.get("audit_trail")
    assert (
        authenticated_client.post(offline, json={}).get_json()["data"]["replayed"] == 0
    )


@pytest.mark.parametrize(
    "receipt",
    [
        "missing",
        "unknown",
        "malformed",
        "unowned",
        "unfinished",
        "mismatched",
        "stale",
        "failed",
        "blank",
        "unrelated_session",
        "original",
    ],
)
def test_offline_retry_cannot_complete_without_saved_run(
    authenticated_client, tmp_path, monkeypatch, receipt
):
    from types import SimpleNamespace

    from backend.desktop.offline_queue import enqueue_chat_request, list_queue

    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(tmp_path / "queue.json"))
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    with authenticated_client.session_transaction() as session:
        owner_id = int(session["_user_id"])
    offline = "/api/v1/gateway/offline-queue/replay"
    calls = []

    async def missing_trace(self, request):
        calls.append(request.request_id)
        from datetime import UTC, datetime, timedelta

        run_id = {"missing": None, "malformed": "not-a-run"}.get(receipt, str(uuid4()))
        content = " \n " if receipt == "blank" else "Recovered answer"
        if receipt == "original":
            run_id = str(request.original_trace_id)
        if receipt not in {"missing", "malformed", "unknown"}:
            from uuid import UUID

            db.session.add(
                TraceRun(
                    run_id=UUID(run_id),
                    user_id=None if receipt == "unowned" else request.user_id,
                    session_id=uuid4() if receipt == "unrelated_session" else None,
                    completed_at=None if receipt == "unfinished" else datetime.now(UTC),
                    created_at=datetime.now(UTC) - timedelta(days=1)
                    if receipt == "stale"
                    else datetime.now(UTC),
                    input_message="Retry once",
                    final_answer="Other" if receipt == "mismatched" else content,
                    status={"unfinished": "running", "failed": "internal_failure"}.get(
                        receipt, "completed"
                    ),
                )
            )
            db.session.commit()
        return SimpleNamespace(
            ok=True,
            content=content,
            run_id=run_id,
            model_used="fixture",
            provider_used="test",
        )

    monkeypatch.setattr(LLMGateway, "process", missing_trace)
    item = enqueue_chat_request(
        {
            "request_id": "unknown-result",
            "messages": [{"role": "user", "content": "Retry once"}],
        },
        reason="network",
        owner_id=owner_id,
    )
    first = authenticated_client.post(offline, json={})
    assert first.status_code == 200
    (result,) = first.get_json()["data"]["results"]
    assert result["id"] == item["id"]
    assert result["status"] == "failed"
    assert result["error"]
    assert not result.get("audit_trail")
    (stored,) = list_queue(owner_id=owner_id)["items"]
    assert stored["status"] == "failed"
    assert stored["last_error"] == result["error"]
    second = authenticated_client.post(offline, json={})
    assert second.status_code == 200
    assert second.get_json()["data"]["replayed"] == 0
    assert calls == ["unknown-result"]
