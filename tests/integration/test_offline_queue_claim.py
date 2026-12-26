"""G18. Only the owner of a durable claim can settle a desktop retry."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from backend.desktop import offline_queue as queue
from backend.llm_gateway.gateway import LLMGateway


REPLAY = "/api/v1/gateway/offline-queue/replay"
REQUEST = {
    "request_id": "interrupted-retry",
    "messages": [{"role": "user", "content": "Private offline prompt"}],
}


@pytest.fixture
def account(authenticated_client):
    with authenticated_client.session_transaction() as session:
        return int(session["_user_id"])


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "queue.json"
    monkeypatch.setenv("DATALOGIC_OFFLINE_QUEUE_PATH", str(path))
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", uuid4().hex)
    return path


def test_dispatched_item_is_not_eligible_after_interruption(
    account, authenticated_client, store, monkeypatch
):
    calls = []
    item = queue.enqueue_chat_request(REQUEST, owner_id=account)

    async def interrupt(self, request):
        calls.append(
            (request.request_id, json.loads(store.read_text())["items"][0]["status"])
        )
        raise RuntimeError("interrupted after send")

    monkeypatch.setattr(LLMGateway, "process", interrupt)
    assert authenticated_client.post(REPLAY, json={}).status_code == 500
    assert calls == [(REQUEST["request_id"], "review_required")]
    assert queue.enqueue_chat_request(REQUEST, owner_id=account)["id"] == item["id"]
    again = authenticated_client.post(REPLAY, json={})
    assert again.get_json()["data"]["replayed"] == 0
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure", ["timeout", "network", "provider_outage", "no_response"]
)
def test_uncertain_delivery_stays_held(
    account, authenticated_client, store, monkeypatch, failure
):
    calls = []
    queue.enqueue_chat_request(REQUEST, owner_id=account)

    async def timeout(self, request):
        calls.append(request.request_id)
        if failure == "no_response":
            return None
        return SimpleNamespace(
            ok=False,
            error="timeout",
            run_id=None,
            provider_used="test",
            model_used="test",
            failure={"details": {"provider_failure": {"class": failure}}},
        )

    monkeypatch.setattr(LLMGateway, "process", timeout)
    data = authenticated_client.post(REPLAY, json={}).get_json()["data"]
    assert data["results"][0]["status"] == "review_required"
    assert data["queue"]["counts"] == {"review_required": 1}
    assert data["queue"]["items"][0]["attempts"] == 1
    assert (
        authenticated_client.post(REPLAY, json={}).get_json()["data"]["replayed"] == 0
    )
    assert calls == [REQUEST["request_id"]]


def test_process_exit_and_stale_snapshot_cannot_repeat_effect(
    account, store, authenticated_client
):
    item = queue.enqueue_chat_request(REQUEST, owner_id=account)
    receipt = store.with_name("sent.txt")
    # Simulate process death at the boundary just after the external effect.
    program = """
import os, sys
from backend.desktop.offline_queue import claim_item
item = claim_item(sys.argv[1], 0, owner_id=int(sys.argv[3]))
if item is None:
    sys.exit(0)
with open(sys.argv[2], "a", encoding="utf8") as handle:
    print(item["payload"]["request_id"], file=handle, flush=True)
    os.fsync(handle.fileno())
os._exit(17)
"""

    def run():
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                program,
                item["id"],
                str(receipt),
                str(account),
            ],
            cwd=Path(__file__).resolve().parents[2],
            timeout=60,
            capture_output=True,
        )
        assert result.returncode in {0, 17}, result.stderr
        return result.returncode

    with ThreadPoolExecutor(max_workers=2) as pool:
        pending = [pool.submit(run) for _ in range(2)]
        assert sorted(f.result() for f in pending) == [0, 17]
    assert run() == 0
    assert receipt.read_text().splitlines() == [REQUEST["request_id"]]
    assert (
        authenticated_client.post(REPLAY, json={}).get_json()["data"]["replayed"] == 0
    )
    (held,) = queue.list_queue(owner_id=account)["items"]
    assert held["status"] == "review_required"
    assert held["attempts"] == 1
    assert "payload" not in held
    assert "Private offline prompt" not in store.read_text()
    assert "Private offline prompt" not in json.dumps(held)


def test_simultaneous_workers_claim_once_and_preserve_other_updates(account, store):
    item = queue.enqueue_chat_request(REQUEST, owner_id=account)
    barrier = threading.Barrier(8)

    def worker(worker_id):
        barrier.wait(timeout=10)
        queue.enqueue_chat_request(
            {**REQUEST, "request_id": f"other-{worker_id}"}, owner_id=account
        )
        return queue.claim_item(item["id"], 0, owner_id=account)

    with ThreadPoolExecutor(max_workers=8) as pool:
        claimed = [
            result for result in pool.map(worker, range(8)) if result is not None
        ]
    assert len(claimed) == 1
    assert queue.list_queue(owner_id=account)["counts"] == {
        "pending": 8,
        "review_required": 1,
    }
    with pytest.raises(RuntimeError, match="claim"):
        queue.mark_item(item["id"], "completed", owner_id=account, expected_attempt=2)
    queue.mark_item(item["id"], "completed", owner_id=account, expected_attempt=1)
    assert queue.claim_item(item["id"], 0, owner_id=account) is None
    with pytest.raises(RuntimeError, match="claim"):
        queue.mark_item(item["id"], "failed", owner_id=account, expected_attempt=1)
    assert queue.list_queue(owner_id=account)["counts"] == {
        "pending": 8,
        "completed": 1,
    }
    assert queue.enqueue_chat_request(REQUEST, owner_id=account)["id"] == item["id"]


def test_failed_claim_write_prevents_dispatch(
    account, authenticated_client, store, monkeypatch
):
    queue.enqueue_chat_request(REQUEST, owner_id=account)
    before = store.read_bytes()

    def fail_write(*args):
        raise OSError("unavailable")

    async def forbidden(*args):
        pytest.fail("dispatched without persisting a claim")

    monkeypatch.setattr(queue, "_write_items", fail_write)
    monkeypatch.setattr(LLMGateway, "process", forbidden)
    assert authenticated_client.post(REPLAY, json={}).status_code == 500
    assert store.read_bytes() == before


@pytest.mark.parametrize(
    "invalid", ["{", "{}", '{"schema_version":"offline-queue.v2","items":[1]}']
)
def test_corrupt_queue_cannot_be_silently_replaced(account, store, invalid):
    store.write_text(invalid)
    with pytest.raises(ValueError):
        queue.enqueue_chat_request(REQUEST, owner_id=account)
    assert store.read_text() == invalid


def test_other_account_cannot_see_claim_replay_or_delete(store, app, monkeypatch):
    from tests.conftest import seed_login_session
    from backend.llm_gateway import api

    monkeypatch.setattr(api, "get_offline_queue_enabled", lambda: True)
    url = "/api/v1/gateway/offline-queue"
    # Separate request contexts prevent Flask-Login from reusing a
    # preserved test-client context when the active account changes.
    authenticated_client = app.test_client()
    seed_login_session(authenticated_client, app, username="first-local-account")
    other = app.test_client()
    seed_login_session(other, app, username="second-local-account")
    with authenticated_client.session_transaction() as session:
        owner = int(session["_user_id"])
    with other.session_transaction() as session:
        other_id = int(session["_user_id"])
    assert owner != other_id
    payload = {"payload": REQUEST, "failure_class": "network", "owner_id": other_id}
    with app.app_context():
        first = authenticated_client.post(url, json=payload)
        assert first.status_code == 202
        saved = first.get_json()["data"]["queue_item"]
        assert "owner_id" not in saved
        assert json.loads(store.read_text())["items"][0]["owner_id"] == owner
    with app.app_context():
        assert other.get(url).get_json()["data"]["items"] == []

        async def forbidden(*args):
            pytest.fail("another account dispatched a request")

        monkeypatch.setattr(LLMGateway, "process", forbidden)
        assert other.post(REPLAY, json={}).get_json()["data"]["replayed"] == 0
        assert other.delete(f"{url}/{saved['id']}").status_code == 404
        assert queue.claim_item(saved["id"], 0, owner_id=other_id) is None
        second = other.post(url, json=payload).get_json()["data"]["queue_item"]
        assert second["id"] != saved["id"]
        assert json.loads(store.read_text())["items"][1]["owner_id"] == other_id
        assert other.delete(f"{url}/{second['id']}").status_code == 200
    with app.app_context():
        assert authenticated_client.get(url).get_json()["data"]["items"] == [saved]
        assert authenticated_client.delete(f"{url}/{saved['id']}").status_code == 200


def test_old_queue_has_no_implicit_first_owner(
    store, authenticated_client, monkeypatch
):
    item = queue.enqueue_chat_request(REQUEST)
    legacy = json.loads(store.read_text())
    raw = legacy["items"][0]
    raw.pop("owner_id", None)
    raw["encryption"], raw["payload_ciphertext"], raw["payload_bytes"] = (
        queue._encrypt_payload(REQUEST)
    )
    store.write_text(json.dumps(legacy))

    async def forbidden(*args):
        pytest.fail("legacy data was attributed to the current account")

    monkeypatch.setattr(LLMGateway, "process", forbidden)
    assert (
        authenticated_client.post(REPLAY, json={}).get_json()["data"]["replayed"] == 0
    )
    assert (
        authenticated_client.delete(
            f"/api/v1/gateway/offline-queue/{item['id']}"
        ).status_code
        == 404
    )
    (record,) = json.loads(store.read_text())["items"]
    assert record["status"] == "review_required"
    assert record["payload_ciphertext"] == raw["payload_ciphertext"]
    assert record.get("owner_id") is None


def test_edited_owner_tag_cannot_redirect_an_encrypted_request(store):
    item = queue.enqueue_chat_request(REQUEST, owner_id=10)
    document = json.loads(store.read_text())
    document["items"][0]["owner_id"] = 20
    store.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="owner"):
        queue.claim_item(item["id"], 0, owner_id=20)


def test_cancelled_dispatch_cannot_be_resubmitted(
    store, account, authenticated_client, monkeypatch
):
    import asyncio

    calls = []
    queue.enqueue_chat_request(REQUEST, owner_id=account)

    async def cancel(self, request):
        calls.append(request.request_id)
        raise asyncio.CancelledError

    monkeypatch.setattr(LLMGateway, "process", cancel)
    with pytest.raises(asyncio.CancelledError):
        authenticated_client.post(REPLAY, json={})
    result = authenticated_client.post(REPLAY, json={}).get_json()["data"]
    assert result["replayed"] == 0
    assert result["queue"]["counts"] == {"review_required": 1}
    assert calls == [REQUEST["request_id"]]


def test_persisted_answer_survives_queue_settlement_failure_without_resend(
    store, account, authenticated_client, monkeypatch
):
    from datetime import UTC, datetime

    from extensions import db
    from models import TraceRun

    calls = []
    run_id = uuid4()
    queued = queue.enqueue_chat_request(REQUEST, owner_id=account)
    persist = queue._write_items

    def fail_only_on_completion(items):
        if items[0]["status"] == "completed":
            raise OSError("storage unavailable after provider completion")
        persist(items)

    async def answer(self, request):
        calls.append(request.request_id)
        db.session.add(
            TraceRun(
                run_id=run_id,
                user_id=account,
                completed_at=datetime.now(UTC),
                input_message=request.messages[0]["content"],
                final_answer="Stored result",
                status="completed",
            )
        )
        db.session.commit()
        return SimpleNamespace(
            ok=True,
            content="Stored result",
            run_id=str(run_id),
            provider_used="fixture",
            model_used="fixture",
        )

    monkeypatch.setattr(queue, "_write_items", fail_only_on_completion)
    monkeypatch.setattr(LLMGateway, "process", answer)
    assert authenticated_client.post(REPLAY, json={}).status_code == 500
    monkeypatch.setattr(queue, "_write_items", persist)
    assert queue.enqueue_chat_request(REQUEST, owner_id=account)["id"] == queued["id"]
    result = authenticated_client.post(REPLAY, json={}).get_json()["data"]
    assert result["replayed"] == 0
    assert result["queue"]["counts"] == {"review_required": 1}
    trace = authenticated_client.get(f"/api/v1/trace/runs/{run_id}/bundle")
    assert trace.status_code == 200
    assert trace.get_json()["run"]["final_answer"] == "Stored result"
    assert calls == [REQUEST["request_id"]]
