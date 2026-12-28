"""UX-03. Exercise cancellation after two turns have reached provider doubles."""

import asyncio

import pytest

from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import GovernedMode
from tests.governed_execution.test_orchestrator import (
    _orchestrator,
    _request,
    _SlowGateway,
)


@pytest.mark.asyncio
async def test_after_dispatch_cancel_only_selected_turn(app, monkeypatch):
    from tests.conftest import seed_login_session

    # Separate requests run in different thread contexts. Do not carry a
    # preserved Flask request context from one call to the next.
    authenticated_client = app.test_client()
    seed_login_session(
        authenticated_client, app, username="testuser", email="test@example.com"
    )

    monkeypatch.setattr(orchestrator, "retrieve_evidence", lambda *a, **kw: ([], []))
    providers = [_SlowGateway(), _SlowGateway()]
    ids = ["review-one-turn", "review-next-turn"]

    async def cancel(i):
        def send():
            with app.app_context():
                return authenticated_client.post(
                    f"/api/v1/gateway/requests/{ids[i]}/cancel"
                )

        return await asyncio.to_thread(send)

    turns = [
        asyncio.create_task(
            _orchestrator(gw).execute(
                _request(mode=GovernedMode.STANDARD, request_id=key)
            )
        )
        for gw, key in zip(providers, ids, strict=True)
    ]
    try:
        for gw in providers:
            await asyncio.wait_for(gw.provider_started.wait(), timeout=10)
        for i in (0, 1):
            reply = await cancel(i)
            assert reply.status_code == 202, (reply.status_code, reply.get_json())
            assert reply.get_json()["data"] == {
                "code": "CANCELLATION_REQUESTED",
                "request_id": ids[i],
                "cancelled": True,
            }
            # A timeout must never cancel the task on behalf of the route.
            result = await asyncio.wait_for(asyncio.shield(turns[i]), timeout=3)
            assert result.failure.code == "REQUEST_CANCELLED"
            assert providers[i].persisted[-1]["failure"]["kind"] == "cancelled"
            assert providers[i].provider_calls == 1
            inactive = await cancel(i)
            assert inactive.status_code == 404
            assert inactive.get_json()["code"] == "REQUEST_NOT_ACTIVE"
            if i == 0:
                assert not turns[1].done()
    finally:
        for turn in turns:
            turn.cancel()
        await asyncio.gather(*turns, return_exceptions=True)
