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


@pytest.mark.parametrize("decision", ["completed", "abstained"])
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
        if receipt in {"unowned", "unfinished", "mismatched", "stale", "failed"}:
            from uuid import UUID

            db.session.add(
                TraceRun(
                    run_id=UUID(run_id),
                    user_id=None if receipt == "unowned" else request.user_id,
                    completed_at=None if receipt == "unfinished" else datetime.now(UTC),
                    created_at=datetime.now(UTC) - timedelta(days=1)
                    if receipt == "stale"
                    else datetime.now(UTC),
                    input_message="Retry once",
                    final_answer="Other"
                    if receipt == "mismatched"
                    else "Recovered answer",
                    status={"unfinished": "running", "failed": "internal_failure"}.get(
                        receipt, "completed"
                    ),
                )
            )
            db.session.commit()
        return SimpleNamespace(
            ok=True,
            content="Recovered answer",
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
