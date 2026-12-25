"""G18. Trace replay is unavailable until a real linked execution exists."""

import asyncio
import json
from pathlib import Path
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
