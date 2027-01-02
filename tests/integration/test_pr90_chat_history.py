"""PR90 CON-06 and PER-02, using only the disposable SQLite app fixture."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from math import ceil
from threading import Event, current_thread
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event

from backend.llm_gateway.api import _desktop_session_messages
from backend.llm_gateway.gateway import LLMGateway
from backend.retention_service import DataRetentionService, RetentionCategory
from backend.storage import chat_index_coordination as coordination
from extensions import db
from models import ChatMessage, ChatSession, CrossStoreOutboxEvent, TraceRun
from tests.conftest import create_test_user, seed_login_session


def test_slow_cleanup_yields_to_another_owner_between_sessions(app, monkeypatch):
    owner = create_test_user()
    other = create_test_user(username="other", email="other@example.com")
    first, second, live = uuid4(), uuid4(), uuid4()
    now = datetime.now(UTC)
    for sid, user, days in [(first, owner, 100), (second, owner, 99), (live, other, 1)]:
        stale_at = now - timedelta(days=days)
        db.session.add(
            ChatSession(id=sid, user_id=user, created_at=stale_at, updated_at=stale_at)
        )
    db.session.commit()
    service = DataRetentionService()
    service.set_policy(RetentionCategory.SESSIONS, 90, archive_before_delete=False)

    foreground = current_thread()
    deleting, stale_ready, live_done = Event(), Event(), Event()
    guard = coordination.chat_index_guard
    calls = []

    def delete(sid):
        calls.append(("delete", sid))
        if sid == str(first):
            deleting.set()
            assert stale_ready.wait(20)

    def store(sid, mid, role, text, *, user_id):
        calls.append(("write", sid, mid, role, text, user_id))
        return True

    def scheduled_guard(root, **kwargs):
        # Pause the second cleanup acquisition, leaving the real lock intact.
        if current_thread() is foreground and not stale_ready.is_set():
            with pytest.raises(coordination.ChatIndexLockError, match="unavailable"):
                with guard(root, timeout_seconds=0):
                    pytest.fail("cleanup released the lock during deletion")
            stale_ready.set()
        elif current_thread() is not foreground and deleting.is_set():
            assert live_done.wait(20)
        return guard(root, **kwargs)

    index = SimpleNamespace(delete_chat_session=delete, store_chat_message=store)
    monkeypatch.setattr("backend.services.rag_service.get_rag_service", lambda: index)
    monkeypatch.setattr(coordination, "chat_index_guard", scheduled_guard)

    def cleanup():
        with app.app_context():
            return service.cleanup_sessions()

    def save(sid, user, text):
        gateway = LLMGateway(db_session=db.session)
        return asyncio.run(gateway._save_chat_message(str(sid), user, "user", text))

    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(cleanup)
        try:
            assert deleting.wait(20)
            stale = save(first, owner, "stale")
            denied = save(live, owner, "wrong owner")
            saved = save(live, other, "retained")
        finally:
            stale_ready.set()
            live_done.set()
        result = job.result(timeout=20)

    assert result["status"] == "success" and result["deleted_count"] == 2
    assert stale.message_id and stale.rag_status == "failed"
    assert not denied.ok and denied.code == "CHAT_SESSION_NOT_FOUND"
    assert saved.ok and saved.rag_status == "synced"
    assert calls == [
        ("delete", str(first)),
        ("write", str(live), saved.message_id, "user", "retained", str(other)),
        ("delete", str(second)),
    ]
    db.session.remove()
    with guard(app.extensions["dle_runtime"].runtime_root, timeout_seconds=0):
        session = ChatSession.query.one()
        assert (session.id, session.user_id) == (live, other)
        message = ChatMessage.query.one()
        assert (message.session_id, message.content) == (live, "retained")
        receipt = CrossStoreOutboxEvent.query.filter_by(
            entity_type="chat_message"
        ).one()
        assert (receipt.entity_id, receipt.status) == (saved.message_id, "succeeded")


@pytest.mark.parametrize("pairs", [50, 500, 5000])
def test_history_batches_trace_queries_and_orders_ties(app, client, pairs):
    owner = seed_login_session(client, app)
    other = create_test_user(username="other", email="other@example.com")
    sid = uuid4()
    db.session.add(ChatSession(id=sid, user_id=owner))
    db.session.flush()

    def uid(n):
        # Keep SQLite's numeric affinity from coercing small synthetic IDs.
        return UUID(f"fedcba98-7654-4321-abcd-{n:012x}")

    # Each question/answer shares a timestamp. Insert in reverse order and
    # decrease the IDs across pairs so sorting by either column alone fails.
    db.session.execute(
        ChatMessage.__table__.insert(),
        [
            {
                "id": uid(2 * (pairs - i // 2) + i % 2),
                "session_id": sid,
                "role": "assistant" if i % 2 else "user",
                "content": f"turn {i}",
                "created_at": datetime(2026, 1, 1, tzinfo=UTC)
                + timedelta(seconds=i // 2),
                "run_id": uid(i // 2 + 1),
            }
            for i in reversed(range(2 * pairs))
        ],
    )
    db.session.execute(
        TraceRun.__table__.insert(),
        [
            {
                "run_id": uid(i + 1),
                "user_id": other if i == 0 else owner,
                "session_id": sid,
                "model_name": f"model-{i}",
                "data_snapshot": {"provider_used": f"provider-{i}"},
            }
            for i in range(pairs)
        ],
    )
    db.session.commit()
    sizes = []

    def observe(_connection, _cursor, sql, params, _context, _many):
        if "from trace_runs" in " ".join(sql.lower().split()):
            sizes.append(len(params))

    engine = db.engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        response = client.get(f"/api/v1/gateway/sessions/{sid}/messages")
    finally:
        event.remove(engine, "before_cursor_execute", observe)
    assert response.status_code == 200
    assert set(response.get_json()) == {"messages"}
    messages = response.get_json()["messages"]
    assert len(messages) == 2 * pairs
    assert 0 < len(sizes) <= ceil(pairs / 400)
    assert max(sizes) <= 402  # 400 run IDs and the owner/session predicates.
    prompt = {"role": "user", "content": "next turn"}
    continuation = _desktop_session_messages(
        [prompt], session_id=str(sid), user_id=owner
    )
    assert continuation == [
        {"role": message["role"], "content": message["content"]}
        for message in messages[-40:]
    ] + [prompt]
    assert _desktop_session_messages([prompt], session_id=str(sid), user_id=other) == [
        prompt
    ]
    for i, message in enumerate(messages):
        assert message["content"] == f"turn {i}"
        if i % 2 and i > 1:
            assert message["model_used"] == f"model-{i // 2}"
            assert message["provider_used"] == f"provider-{i // 2}"
        else:
            # No trace fields on user messages or the foreign owner's run.
            assert "model_used" not in message and "provider_used" not in message


def test_history_pages_preserve_ties_and_retries_across_appends(app):
    # Each page has its own app context and transaction, sharing only the cookie.
    client = app.test_client()
    owner = seed_login_session(client, app)
    sid = uuid4()
    url = f"/api/v1/gateway/sessions/{sid}/messages"
    db.session.add(ChatSession(id=sid, user_id=owner))
    db.session.flush()
    start = datetime(2026, 1, 1, 12, 0, 0, 123456)
    # IDs increase within each timestamp but decrease between groups.
    ids = [
        UUID(f"fedcba98-7654-4321-abcd-{500 - 5 * (i // 5) + i % 5:012x}")
        for i in range(207)
    ]
    db.session.execute(
        ChatMessage.__table__.insert(),
        [
            {
                "session_id": sid,
                "id": ids[i],
                "created_at": start + timedelta(microseconds=i // 5),
                "role": "assistant" if i % 2 else "user",
                "content": f"turn {i}",
            }
            for i in reversed(range(len(ids)))
        ],
    )
    db.session.commit()
    db.session.remove()

    def read(**params):
        with app.app_context():
            response = client.get(url, query_string=params)
        assert response.status_code == 200
        data = response.get_json()
        assert set(data) == ({"messages", "next_cursor"} if params else {"messages"})
        return data

    original = read()["messages"]
    assert [row["id"] for row in original] == [str(mid) for mid in ids]
    newest = read(limit=8)
    assert newest == {"messages": original[-8:], "next_cursor": str(ids[-8])}
    previous = read(before=newest["next_cursor"])
    assert previous == {"messages": original[-58:-8], "next_cursor": str(ids[-58])}

    # A distinct transaction commits a reply between reads of the same boundary.
    with app.app_context():
        db.session.add(
            ChatMessage(
                session_id=sid,
                role="assistant",
                content="new reply",
                created_at=start + timedelta(seconds=1),
            )
        )
        db.session.commit()
    assert read(before=newest["next_cursor"], limit=50) == previous
    assert read(before=str(ids[200]), limit=200) == {
        "messages": original[:-7],
        "next_cursor": None,
    }
    assert read(before=previous["next_cursor"], limit=200) == {
        "messages": original[:-58],
        "next_cursor": None,
    }
    assert read(before=str(ids[0])) == {"messages": [], "next_cursor": None}
    assert read(limit=1)["messages"][0]["content"] == "new reply"
    assert read()["messages"][:-1] == original


def test_paging_empty_history_and_undated_legacy_messages(app, client):
    owner = seed_login_session(client, app)
    sid = uuid4()
    url = f"/api/v1/gateway/sessions/{sid}/messages"
    db.session.add(ChatSession(id=sid, user_id=owner))
    db.session.commit()
    assert client.get(url + "?limit=1").get_json() == {
        "messages": [],
        "next_cursor": None,
    }

    older, newer, dated = sorted([uuid4(), uuid4(), uuid4()])
    for mid in (newer, dated, older):
        db.session.add(
            ChatMessage(id=mid, session_id=sid, role="user", content=str(mid))
        )
    db.session.flush()
    ChatMessage.query.filter(ChatMessage.id.in_([older, newer])).update(
        {ChatMessage.created_at: None}
    )
    db.session.commit()
    query = {"limit": 1}
    for mid in (dated, newer, older):
        response = client.get(url, query_string=query)
        assert response.status_code == 200
        data = response.get_json()
        assert [row["id"] for row in data["messages"]] == [str(mid)]
        assert data["next_cursor"] == (str(mid) if mid != older else None)
        query["before"] = data["next_cursor"]


def test_history_cursor_is_private_and_trace_reads_are_limited_to_the_page(app, client):
    owner = seed_login_session(client, app)
    other = create_test_user(username="other", email="other@example.com")
    sid, sibling, foreign = uuid4(), uuid4(), uuid4()
    for session_id, user_id in [(sid, owner), (sibling, owner), (foreign, other)]:
        db.session.add(ChatSession(id=session_id, user_id=user_id))
    db.session.flush()
    hidden, visible, sibling_message, foreign_message = (
        uuid4(),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    for i, (mid, session_id) in enumerate(
        [
            (hidden, sid),
            (visible, sid),
            (sibling_message, sibling),
            (foreign_message, foreign),
        ]
    ):
        db.session.add(
            ChatMessage(
                id=mid,
                session_id=session_id,
                created_at=datetime(2026, 1, 1) + timedelta(seconds=i),
                role="assistant",
                content=f"private-{mid}",
                run_id=mid,
            )
        )
        db.session.add(
            TraceRun(
                run_id=mid,
                user_id=other if session_id == foreign else owner,
                session_id=session_id,
                model_name=f"model-{mid}",
            )
        )
    db.session.commit()
    url = f"/api/v1/gateway/sessions/{sid}/messages"
    trace_reads = []

    def observe(_connection, _cursor, sql, params, _context, _many):
        if "from trace_runs" in " ".join(sql.lower().split()):
            trace_reads.append(params)

    engine = db.engine
    event.listen(engine, "before_cursor_execute", observe)
    try:
        for invalid in (
            "limit=",
            "limit=0",
            "limit=-1",
            "limit=201",
            "limit=1.5",
            "limit=invalid",
            "limit=10&limit=20",
            "before=",
            "before=invalid",
            f"before={visible}&before={visible}",
        ):
            response = client.get(f"{url}?{invalid}")
            assert response.status_code == 400, invalid
            assert set(response.get_json()) == {"error"}
        for cursor in (sibling_message, foreign_message, uuid4()):
            response = client.get(url, query_string={"before": str(cursor)})
            assert response.status_code == 404
            assert response.get_json() == {"error": "Message not found"}
        for denied in (foreign, uuid4()):
            response = client.get(f"/api/v1/gateway/sessions/{denied}/messages?limit=1")
            assert response.status_code == 404
            assert response.get_json() == {"error": "Session not found"}
        assert not trace_reads
        response = client.get(url + "?limit=1")
        assert response.status_code == 200
        data = response.get_json()
        assert data["next_cursor"] == str(visible)
        assert [row["model_used"] for row in data["messages"]] == [f"model-{visible}"]
        assert len(trace_reads) == 1
        assert visible.hex in trace_reads[0]
        assert hidden.hex not in trace_reads[0]

        # A removed cursor must not restart at the newest messages.
        ChatMessage.query.filter_by(id=visible).delete()
        db.session.commit()
        response = client.get(url, query_string={"before": data["next_cursor"]})
        assert response.status_code == 404
        assert response.get_json() == {"error": "Message not found"}
        assert len(trace_reads) == 1
    finally:
        event.remove(engine, "before_cursor_execute", observe)
