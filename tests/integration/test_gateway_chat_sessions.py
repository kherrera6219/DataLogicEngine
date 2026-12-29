import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.api import _desktop_session_messages
from extensions import db
from models import ChatMessage, ChatSession, User
from tests.conftest import create_test_user


@pytest.mark.asyncio
async def test_transcript_survives_but_index_failure_is_reported(app, monkeypatch):
    monkeypatch.setattr(
        "backend.services.rag_service.get_rag_service",
        lambda: SimpleNamespace(store_chat_message=lambda *args, **kwargs: False),
    )
    with app.app_context():
        user_id = create_test_user(
            username="index-failure",
            email="index-failure@example.com",
            password="SecureTest789$#@",
        )
        session_id = uuid.uuid4()
        db.session.add(ChatSession(id=session_id, user_id=user_id, mode="chat"))
        db.session.commit()
        result = await LLMGateway(db_session=db.session)._save_chat_message(
            str(session_id),
            user_id,
            "user",
            "Persist this message",
        )
        assert result.ok is True
        assert result.rag_status == "failed"
        assert (
            db.session.get(ChatMessage, uuid.UUID(result.message_id)).content
            == "Persist this message"
        )


@pytest.mark.asyncio
async def test_index_exception_keeps_transcript_and_redacts_exception(
    app, monkeypatch, caplog
):
    sensitive_marker = "synthetic-sensitive-index-detail"

    def fail_to_open_index():
        raise RuntimeError(sensitive_marker)

    monkeypatch.setattr(
        "backend.services.rag_service.get_rag_service", fail_to_open_index
    )
    with app.app_context():
        user_id = create_test_user(
            username="index-redaction",
            email="index-redaction@example.com",
            password="SecureTest789$#@",
        )
        session_id = uuid.uuid4()
        db.session.add(ChatSession(id=session_id, user_id=user_id, mode="chat"))
        db.session.commit()
        result = await LLMGateway(db_session=db.session)._save_chat_message(
            str(session_id),
            user_id,
            "user",
            "Keep the transcript",
        )
        assert result.ok is True
        assert result.rag_status == "failed"
        assert (
            db.session.get(ChatMessage, uuid.UUID(result.message_id)).content
            == "Keep the transcript"
        )
        assert sensitive_marker not in caplog.text


@pytest.mark.asyncio
async def test_deleted_session_is_not_reindexed_after_waiting_for_cleanup(
    app, monkeypatch
):
    with app.app_context():
        user_id = create_test_user(
            username="deleted-before-index",
            email="deleted-before-index@example.com",
            password="SecureTest789$#@",
        )
        session_id = uuid.uuid4()
        db.session.add(ChatSession(id=session_id, user_id=user_id, mode="chat"))
        db.session.commit()
        calls = []

        @contextmanager
        def delete_before_index(_root):
            db.session.delete(db.session.get(ChatSession, session_id))
            db.session.commit()
            yield

        monkeypatch.setattr(
            "backend.storage.chat_index_coordination.chat_index_guard",
            delete_before_index,
        )
        monkeypatch.setattr(
            "backend.services.rag_service.get_rag_service",
            lambda: SimpleNamespace(
                store_chat_message=lambda *args, **kwargs: calls.append(args)
            ),
        )
        result = await LLMGateway(db_session=db.session)._save_chat_message(
            str(session_id),
            user_id,
            "user",
            "Synthetic text",
        )
        assert result.ok is True
        assert result.rag_status == "failed"
        assert calls == []
        assert db.session.get(ChatSession, session_id) is None


def _authenticated_user_id(app) -> int:
    with app.app_context():
        user = User.query.filter_by(username="testuser").one()
        return int(user.id)


def test_desktop_continuation_uses_owner_transcript_even_if_client_history_is_stale(
    app,
):
    with app.app_context():
        owner_id = create_test_user(
            username="chat-context-owner",
            email="chat-context-owner@example.com",
            password="SecureTest789$#@",
        )
        other_id = create_test_user(
            username="chat-context-other",
            email="chat-context-other@example.com",
            password="SecureTest789$#@",
        )
        session_id = uuid.uuid4()
        session = ChatSession(id=session_id, user_id=owner_id, mode="standard")
        db.session.add(session)
        # A single flush can give both messages the same time and order them by UUID.
        asked_at = datetime(2026, 1, 1, tzinfo=UTC)
        db.session.add_all(
            [
                ChatMessage(
                    session_id=session_id,
                    role="user",
                    content="What is the capital of France?",
                    created_at=asked_at,
                ),
                ChatMessage(
                    session_id=session_id,
                    role="assistant",
                    content="Paris.",
                    created_at=asked_at + timedelta(seconds=1),
                ),
            ]
        )
        db.session.commit()

        incoming = [{"role": "user", "content": "And in 1324?"}]
        result = _desktop_session_messages(
            incoming, session_id=str(session_id), user_id=owner_id
        )
        assert result == [
            {"role": "user", "content": "What is the capital of France?"},
            {"role": "assistant", "content": "Paris."},
            incoming[0],
        ]
        assert (
            _desktop_session_messages(
                incoming, session_id=str(session_id), user_id=other_id
            )
            == incoming
        )


def test_desktop_session_create_is_idempotent_and_principal_owned(
    app,
    authenticated_client,
):
    session_id = str(uuid.uuid4())

    created = authenticated_client.post(
        "/api/v1/gateway/sessions",
        json={"session_id": session_id, "mode": "chat"},
    )
    repeated = authenticated_client.post(
        "/api/v1/gateway/sessions",
        json={"session_id": session_id, "mode": "chat"},
    )

    assert created.status_code == 201, created.get_json()
    assert repeated.status_code == 200, repeated.get_json()
    assert created.get_json()["session"]["id"] == session_id
    assert repeated.get_json()["session"]["id"] == session_id
    assert created.get_json()["created"] is True
    assert repeated.get_json()["created"] is False
    assert created.get_json()["session"]["mode"] == "standard"

    user_id = _authenticated_user_id(app)
    with app.app_context():
        sessions = ChatSession.query.filter_by(id=uuid.UUID(session_id)).all()
        assert len(sessions) == 1
        assert sessions[0].user_id == user_id


def test_desktop_session_create_hides_another_principals_session(
    app,
    authenticated_client,
):
    session_id = uuid.uuid4()
    with app.app_context():
        other_id = create_test_user(
            username="chat-session-other",
            email="chat-session-other@example.com",
            password="SecureTest789$#@",
        )
        db.session.add(ChatSession(id=session_id, user_id=other_id, mode="chat"))
        db.session.commit()

    response = authenticated_client.post(
        "/api/v1/gateway/sessions",
        json={"session_id": str(session_id), "mode": "chat"},
    )

    assert response.status_code == 404
    assert response.get_json()["code"] == "CHAT_SESSION_NOT_FOUND"


@pytest.mark.asyncio
async def test_chat_message_persistence_rejects_wrong_principal(app):
    session_id = uuid.uuid4()
    with app.app_context():
        owner_id = create_test_user(
            username="chat-session-owner",
            email="chat-session-owner@example.com",
            password="SecureTest789$#@",
        )
        other_id = create_test_user(
            username="chat-session-writer",
            email="chat-session-writer@example.com",
            password="SecureTest789$#@",
        )
        db.session.add(ChatSession(id=session_id, user_id=owner_id, mode="chat"))
        db.session.commit()

        gateway = LLMGateway(db_session=db.session)
        result = await gateway._save_chat_message(
            str(session_id),
            other_id,
            "user",
            "Must not cross the principal boundary",
        )

        assert result.ok is False
        assert result.code == "CHAT_SESSION_NOT_FOUND"
        assert ChatMessage.query.filter_by(session_id=session_id).count() == 0


@pytest.mark.asyncio
async def test_chat_message_persistence_returns_correlation_receipt(app):
    session_id = uuid.uuid4()
    run_id = uuid.uuid4()
    with app.app_context():
        user_id = create_test_user(
            username="chat-session-receipt",
            email="chat-session-receipt@example.com",
            password="SecureTest789$#@",
        )
        db.session.add(ChatSession(id=session_id, user_id=user_id, mode="chat"))
        db.session.commit()

        gateway = LLMGateway(db_session=db.session)
        result = await gateway._save_chat_message(
            str(session_id),
            user_id,
            "user",
            "Correlate this transcript row",
            str(run_id),
        )

        assert result.ok is True
        assert result.code == "CHAT_MESSAGE_PERSISTED"
        assert result.session_id == str(session_id)
        assert result.run_id == str(run_id)
        message = db.session.get(ChatMessage, uuid.UUID(result.message_id))
        assert message is not None
        assert message.run_id == run_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("governed_mode", "expected_enhanced"),
    [("standard", False), ("enhanced", True)],
)
async def test_chat_message_legacy_enhanced_flag_uses_governed_mode(
    app,
    governed_mode,
    expected_enhanced,
):
    session_id = uuid.uuid4()
    with app.app_context():
        user_id = create_test_user(
            username=f"chat-mode-{governed_mode}",
            email=f"chat-mode-{governed_mode}@example.com",
            password="SecureTest789$#@",
        )
        db.session.add(ChatSession(id=session_id, user_id=user_id, mode=governed_mode))
        db.session.commit()

        gateway = LLMGateway(db_session=db.session)
        result = await gateway._save_chat_message(
            str(session_id),
            user_id,
            "assistant",
            "Mode-bound response",
            governed_mode=governed_mode,
        )

        assert result.ok is True
        message = db.session.get(ChatMessage, uuid.UUID(result.message_id))
        assert message.is_enhanced is expected_enhanced
