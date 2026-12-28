"""Backward-compatible status traversal and simultaneous owner admission."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import UUID

import pytest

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


def test_run_list_requires_opt_in_to_return_cursor(authenticated_client):
    def get(**params):
        response = authenticated_client.get(URL, query_string=params)
        assert response.status_code == 200
        return response.get_json()

    assert get() == get(limit=10) == get(include_cursor="false") == {"jobs": []}
    last_page = {"jobs": [], "next_cursor": None}
    assert get(include_cursor="true") == get(status="queued") == last_page
    assert get(include_cursor="false", status="queued") == last_page
    invalid = authenticated_client.get(URL, query_string={"include_cursor": "maybe"})
    assert invalid.status_code == 400
    assert invalid.get_json()["code"] == "INVALID_INCLUDE_CURSOR"


@pytest.mark.parametrize("mixed_times", [False, True], ids=["tied", "mixed"])
def test_cursor_preserves_original_jobs_during_insertions(app, mixed_times):
    owner = create_test_user(username="reader", email="reader@example.org")
    other = create_test_user(username="other", email="other@example.org")
    start = datetime(2026, 1, 1, 12, 0, 0, 123456)

    def job_id(n):
        # SQLite gives a UUID column numeric affinity. Keep synthetic v4
        # identifiers in their textual form even for small sequence numbers.
        return UUID(f"fedcba98-7654-4321-abcd-{n:012x}")

    def job(n, created, user=owner):
        return GatewayAsyncRun(
            id=job_id(n),
            user_id=user,
            request_id=f"request-{n}",
            idempotency_key=f"fixture-run-{n}",
            request_sha256="a" * 64,
            status="completed",
            virtual_model="dle-standard",
            request_encryption="fixture",
            request_ciphertext="unused",
            created_at=created,
            expires_at=start + timedelta(days=1),
        )

    # Build the expected order independently of the server's cursor.
    rows = [
        job(n, start - timedelta(seconds=n % 7 if mixed_times else 0))
        for n in range(1, 224)
    ]
    expected = [
        str(row.id)
        for row in sorted(rows, key=lambda row: (row.created_at, row.id), reverse=True)
    ]
    db.session.add_all([*rows, job(600, start, other)])
    db.session.commit()
    db.session.remove()
    reader = authenticate_client_session(app.test_client(), owner)

    def read(**params):
        # Each HTTP request gets a fresh login context and SQL transaction.
        with app.app_context():
            response = reader.get(URL, query_string=params)
            assert response.status_code == 200
            return response.get_json()

    def ids(page):
        return [item["job_id"] for item in page["jobs"]]

    legacy = read(limit=200)
    assert set(legacy) == {"jobs"}
    assert ids(legacy) == expected[:200]
    assert set(read()) == {"jobs"}
    page = read(limit=29, include_cursor="true")
    assert set(page) == {"jobs", "next_cursor"}
    seen = ids(page)
    assert seen == expected[:29]
    overlap = Barrier(2, timeout=10)

    def insert_at_front():
        with app.app_context():
            db.session.add_all(
                [job(401, start), job(402, start + timedelta(seconds=1))]
            )
            overlap.wait()
            db.session.commit()

    # A second session inserts both a tie and a newer job while the reader
    # continues. Neither belongs behind the first page's boundary.
    with ThreadPoolExecutor(max_workers=1) as pool:
        writer = pool.submit(insert_at_front)
        overlap.wait()
        page = read(limit=29, cursor=page["next_cursor"])
        writer.result(timeout=10)
    seen.extend(ids(page))
    while page["next_cursor"] is not None:
        page = read(limit=29, cursor=page["next_cursor"])
        assert set(page) == {"jobs", "next_cursor"}
        assert page["jobs"]
        seen.extend(ids(page))
        assert len(seen) <= len(expected)
    assert seen == expected
    assert ids(read(limit=2)) == [str(job_id(402)), str(job_id(401))]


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
