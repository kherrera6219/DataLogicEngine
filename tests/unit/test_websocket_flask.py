import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from backend import websocket as ws
from backend.websocket import (
    handle_chat_message,
    handle_connect,
    handle_disconnect,
    handle_join,
    handle_join_run_room,
    handle_leave,
    handle_leave_run_room,
    init_socketio,
)


@pytest.fixture
def app():
    app = Flask(__name__)
    app.config["SECRET_KEY"] = "test"
    app.config["TESTING"] = True
    return app


@pytest.fixture(autouse=True)
def mock_flask_app():
    """Override conftest fixture to avoid conflict with test_request_context."""
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS.clear()
        ws._SOCKET_ROOMS.clear()
        ws._CONSUMED_IPC_NONCES.clear()
    yield
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS.clear()
        ws._SOCKET_ROOMS.clear()
        ws._CONSUMED_IPC_NONCES.clear()


@pytest.fixture
def socketio_client(app):
    # Mocking socketio for unit testing without full server
    with patch("backend.websocket.socketio") as mock_socketio:
        init_socketio(app)
        yield mock_socketio


def _register_authenticated_sid(sid: str = "123", user_id: int = 1) -> None:
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS[sid] = {"user_id": user_id, "auth_mode": "session"}
        ws._SOCKET_ROOMS.setdefault(sid, set())


@patch("backend.websocket.emit")
def test_connect(mock_emit, app):
    auth_user = SimpleNamespace(
        is_authenticated=True, id=1, active=True, is_active=True
    )
    with app.test_request_context(
        "/?sid=123", environ_base={"REMOTE_ADDR": "127.0.0.1"}
    ):
        with (
            patch("backend.websocket.request") as mock_request,
            patch("backend.websocket.current_user", auth_user),
        ):
            mock_request.sid = "123"
            mock_request.remote_addr = "127.0.0.1"
            mock_request.headers = {}
            assert handle_connect() is True
            mock_emit.assert_called_with(
                "connected", {"status": "connected", "sid": "123"}
            )


@patch("backend.websocket.logger")
def test_disconnect(mock_logger, app):
    _register_authenticated_sid("123", user_id=1)
    with app.test_request_context():
        with patch("backend.websocket.request") as mock_request:
            mock_request.sid = "123"
            handle_disconnect()
            mock_logger.info.assert_called_with("Client disconnected: sid=%s", "123")
    assert "123" not in ws._SOCKET_PRINCIPALS


@patch("backend.websocket.join_room")
@patch("backend.websocket.emit")
def test_join_room(mock_emit, mock_join_room, app):
    _register_authenticated_sid("123", user_id=1)
    with app.test_request_context():
        with patch("backend.websocket.request") as mock_request:
            mock_request.sid = "123"
            assert handle_join({"room": "user_1"}) is True
            mock_join_room.assert_called_with("user_1")
            mock_emit.assert_called_with("joined", {"room": "user_1"})


@patch("backend.websocket.leave_room")
def test_leave_room(mock_leave_room, app):
    _register_authenticated_sid("123", user_id=1)
    with ws._state_lock:
        ws._SOCKET_ROOMS["123"].add("user_1")
    with app.test_request_context():
        with patch("backend.websocket.request") as mock_request:
            mock_request.sid = "123"
            assert handle_leave({"room": "user_1"}) is True
            mock_leave_room.assert_called_with("user_1")


@patch("backend.websocket.join_room")
@patch("backend.websocket.emit")
def test_join_run_room(mock_emit, mock_join_room, app):
    _register_authenticated_sid("123", user_id=1)
    run_id = uuid.uuid4()
    fake_run_model = SimpleNamespace(
        query=SimpleNamespace(
            filter_by=lambda **kwargs: MagicMock(
                first=lambda: (
                    SimpleNamespace(run_id=run_id)
                    if kwargs.get("run_id") == run_id and kwargs.get("user_id") == 1
                    else None
                )
            )
        )
    )
    with app.test_request_context():
        with (
            patch("backend.websocket.request") as mock_request,
            patch("models.TraceRun", fake_run_model),
        ):
            mock_request.sid = "123"
            assert handle_join_run_room({"run_id": str(run_id)}) is True
            mock_join_room.assert_called_with(f"run_{run_id}")
            mock_emit.assert_called_with(
                "joined", {"run_id": str(run_id), "room": f"run_{run_id}"}
            )


@patch("backend.websocket.leave_room")
def test_leave_run_room(mock_leave_room, app):
    _register_authenticated_sid("123", user_id=1)
    run_id = uuid.uuid4()
    with ws._state_lock:
        ws._SOCKET_ROOMS["123"].add(f"run_{run_id}")
    with app.test_request_context():
        with patch("backend.websocket.request") as mock_request:
            mock_request.sid = "123"
            assert handle_leave_run_room({"run_id": str(run_id)}) is True
            mock_leave_room.assert_called_with(f"run_{run_id}")


@patch("backend.websocket.emit")
def test_chat_message_flow(mock_emit, app):
    _register_authenticated_sid("123", user_id=1)
    with app.test_request_context():
        with patch("backend.websocket.request") as mock_request:
            mock_request.sid = "123"
            data = {"message": "hello", "session_id": "sess_1"}
            result = handle_chat_message(data)

            assert result["status"] == "error"
            assert result["code"] == "governed_path_required"
            assert result["not_implemented"] is True
            mock_emit.assert_called_once_with("error", result)
