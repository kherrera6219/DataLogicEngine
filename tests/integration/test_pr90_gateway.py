"""Backward-compatible status traversal and simultaneous owner admission."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Barrier
from unittest.mock import patch

from extensions import db
from models import GatewayAsyncRun
from tests.conftest import authenticate_client_session, create_test_user


URL = "/api/v1/gateway/runs"


def _payload(key):
    return {
        "idempotency_key": "fixture-job-key-" + str(key),
        "virtual_model": "dle-standard",
        "messages": [{"role": "user", "content": "synthetic"}],
    }


def test_status_cursor_has_no_missing_or_repeated_jobs(authenticated_client):
    with patch("backend.llm_gateway.api.get_gateway_job_runner"):
        created = {
            authenticated_client.post(URL, json=_payload(i)).get_json()["job_id"]
            for i in range(5)
        }
    GatewayAsyncRun.query.update({"created_at": datetime.now(UTC)})
    db.session.commit()
    params = {"limit": 2, "status": "queued"}
    seen = []
    for size in (2, 2, 1):
        data = authenticated_client.get(URL, query_string=params).get_json()
        assert len(data["jobs"]) == size
        seen.extend(item["job_id"] for item in data["jobs"])
        params["cursor"] = data["next_cursor"]
    assert params["cursor"] is None
    assert set(seen) == created and len(seen) == 5
    for key in ("cursor", "status"):
        response = authenticated_client.get(URL, query_string={key: "invalid"})
        assert (
            response.status_code == 400
            and response.get_json()["code"] == "INVALID_" + key.upper()
        )


def test_simultaneous_admission_and_replay(app, monkeypatch):
    owner = create_test_user(
        username="reserve", email="reserve@example.org", password="TestLogin9845$#"
    )
    monkeypatch.setitem(app.config, "DLE_GATEWAY_JOB_QUEUE_LIMIT", 1)
    barrier = Barrier(2)

    def submit(key):
        with app.test_client() as client:
            authenticate_client_session(client, owner)
            barrier.wait(timeout=10)
            reply = client.post(URL, json=_payload(key))
            return reply.status_code, reply.get_json().get("job_id")

    with (
        patch("backend.llm_gateway.api.get_gateway_job_runner") as runner,
        ThreadPoolExecutor(max_workers=2) as pool,
    ):
        first, second = pool.map(submit, [1, 1])
        assert first[0] == 202 and first == second
        assert sorted(item[0] for item in pool.map(submit, [1, 2])) == [202, 429]
        runner.return_value.submit.assert_called_once()
    assert GatewayAsyncRun.query.count() == 1


def test_unauthenticated_request_carries_machine_code(client):
    reply = client.get(URL)
    assert reply.status_code == 401
    assert reply.get_json()["code"] == "AUTHENTICATION_REQUIRED"
