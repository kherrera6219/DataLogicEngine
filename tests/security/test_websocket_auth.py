"""Security tests for WebSocket authentication, authorization, logging, and chat refusal (UP-1.8 / API-01)."""

from __future__ import annotations

import logging
import time
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from backend import websocket as ws
from backend.security.desktop_local_auth import build_desktop_ipc_signature


@pytest.fixture
def app():
    flask_app = Flask(__name__)
    flask_app.config["SECRET_KEY"] = "test-ws-secret"
    flask_app.config["TESTING"] = True
    return flask_app


@pytest.fixture(autouse=True)
def _clean_ws_state():
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS.clear()
        ws._SOCKET_ROOMS.clear()
        ws._CONSUMED_IPC_NONCES.clear()
    yield
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS.clear()
        ws._SOCKET_ROOMS.clear()
        ws._CONSUMED_IPC_NONCES.clear()


@pytest.fixture(autouse=True)
def mock_flask_app():
    """Avoid conftest app fixture conflicts with explicit test_request_context."""
    yield


def _set_sid(mock_request: MagicMock, sid: str, remote_addr: str = "127.0.0.1") -> None:
    mock_request.sid = sid
    mock_request.remote_addr = remote_addr
    mock_request.method = "GET"
    mock_request.full_path = "/socket.io/?EIO=4&transport=websocket"
    mock_request.headers = {}


def test_unauthenticated_connect_rejected(app, monkeypatch):
    monkeypatch.setenv("IS_DESKTOP_APP", "false")
    anon_user = SimpleNamespace(is_authenticated=False, id=None)
    with app.test_request_context(
        "/socket.io/?EIO=4&transport=websocket",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "current_user", anon_user),
            patch.object(ws, "emit") as mock_emit,
        ):
            _set_sid(mock_request, "sid-unauth")
            accepted = ws.handle_connect()
            assert accepted is False
            mock_emit.assert_not_called()
            assert "sid-unauth" not in ws._SOCKET_PRINCIPALS


def test_authenticated_session_connect_accepted(app, monkeypatch):
    monkeypatch.setenv("IS_DESKTOP_APP", "false")
    auth_user = SimpleNamespace(
        is_authenticated=True, id=42, active=True, is_active=True
    )
    with app.test_request_context(
        "/socket.io/?EIO=4&transport=websocket",
        environ_base={"REMOTE_ADDR": "127.0.0.1"},
    ):
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "current_user", auth_user),
            patch.object(ws, "emit") as mock_emit,
        ):
            _set_sid(mock_request, "sid-session")
            accepted = ws.handle_connect()
            assert accepted is True
            mock_emit.assert_called_once_with(
                "connected", {"status": "connected", "sid": "sid-session"}
            )
            assert ws._SOCKET_PRINCIPALS["sid-session"] == {
                "user_id": 42,
                "auth_mode": "session",
            }


def test_desktop_ipc_credential_connect_and_replay_rejected(app, monkeypatch):
    monkeypatch.delenv("REDIS_URL", raising=False)
    monkeypatch.setattr(
        "backend.security.desktop_local_auth._CONSUMED_REQUEST_NONCES", {}
    )
    secret = "test-desktop-install-secret-value"
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", secret)
    anon_user = SimpleNamespace(is_authenticated=False, id=None)
    desktop_user = SimpleNamespace(id=7, active=True, is_active=True)

    timestamp = str(int(time.time()))
    nonce = f"n-{uuid.uuid4().hex}"
    full_path = "/socket.io/?EIO=4&transport=websocket"
    signature = build_desktop_ipc_signature(
        method="GET",
        full_path=full_path,
        timestamp=timestamp,
        capability=ws.DESKTOP_WEBSOCKET_IPC_CAPABILITY,
        install_secret=secret,
        request_nonce=nonce,
    )
    auth_payload = {
        "capability": ws.DESKTOP_WEBSOCKET_IPC_CAPABILITY,
        "timestamp": timestamp,
        "request_nonce": nonce,
        "signature": signature,
    }

    with app.test_request_context(full_path, environ_base={"REMOTE_ADDR": "127.0.0.1"}):
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "current_user", anon_user),
            patch.object(ws, "_get_or_create_desktop_user", return_value=desktop_user),
            patch.object(ws, "emit") as mock_emit,
        ):
            _set_sid(mock_request, "sid-ipc-1", remote_addr="127.0.0.1")
            assert ws.handle_connect(auth=auth_payload) is True
            mock_emit.assert_called_once_with(
                "connected", {"status": "connected", "sid": "sid-ipc-1"}
            )
            assert ws._SOCKET_PRINCIPALS["sid-ipc-1"]["auth_mode"] == "desktop_ipc"

            # Replayed nonce must be rejected.
            _set_sid(mock_request, "sid-ipc-replay", remote_addr="127.0.0.1")
            assert ws.handle_connect(auth=auth_payload) is False
            assert "sid-ipc-replay" not in ws._SOCKET_PRINCIPALS

            # Non-loopback remote address must be rejected even with valid signature.
            fresh_nonce = f"m-{uuid.uuid4().hex}"
            fresh_sig = build_desktop_ipc_signature(
                method="GET",
                full_path=full_path,
                timestamp=timestamp,
                capability=ws.DESKTOP_WEBSOCKET_IPC_CAPABILITY,
                install_secret=secret,
                request_nonce=fresh_nonce,
            )
            _set_sid(mock_request, "sid-ipc-remote", remote_addr="192.0.2.10")
            assert (
                ws.handle_connect(
                    auth={
                        "capability": ws.DESKTOP_WEBSOCKET_IPC_CAPABILITY,
                        "timestamp": timestamp,
                        "request_nonce": fresh_nonce,
                        "signature": fresh_sig,
                    }
                )
                is False
            )


def test_disconnect_clears_principal_state(app):
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS["sid-dc"] = {"user_id": 42, "auth_mode": "session"}
        ws._SOCKET_ROOMS["sid-dc"] = {"user_42"}
    with app.test_request_context():
        with patch.object(ws, "request") as mock_request:
            _set_sid(mock_request, "sid-dc")
            ws.handle_disconnect()
    assert "sid-dc" not in ws._SOCKET_PRINCIPALS
    assert "sid-dc" not in ws._SOCKET_ROOMS


def test_join_room_rejects_unauthenticated_and_arbitrary_rooms(app):
    with app.test_request_context():
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "join_room") as mock_join_room,
            patch.object(ws, "emit") as mock_emit,
        ):
            _set_sid(mock_request, "sid-noauth")
            assert ws.handle_join({"room": "user_42"}) is False
            mock_join_room.assert_not_called()
            mock_emit.assert_called_with(
                "error",
                {
                    "status": "error",
                    "code": "authentication_required",
                    "error": "Authentication required",
                },
            )

            # Authenticate sid as user 42
            with ws._state_lock:
                ws._SOCKET_PRINCIPALS["sid-auth"] = {
                    "user_id": 42,
                    "auth_mode": "session",
                }
            _set_sid(mock_request, "sid-auth")

            for forbidden in (
                "test_room",
                "admin",
                "user_99",
                "chat_not-a-uuid",
                "run_*",
            ):
                mock_join_room.reset_mock()
                mock_emit.reset_mock()
                assert ws.handle_join({"room": forbidden}) is False
                mock_join_room.assert_not_called()
                assert mock_emit.call_args[0][0] == "error"
                assert mock_emit.call_args[0][1]["code"] == "forbidden_room"


def test_join_room_allows_only_server_derived_authorized_rooms(app):
    chat_id = uuid.uuid4()
    run_id = uuid.uuid4()
    sim_id = "sim-owned-123"
    other_run_id = uuid.uuid4()

    with ws._state_lock:
        ws._SOCKET_PRINCIPALS["sid-owner"] = {"user_id": 42, "auth_mode": "session"}

    def fake_chat_filter_by(**kwargs):
        match = kwargs.get("id") == chat_id and kwargs.get("user_id") == 42
        return MagicMock(first=lambda: SimpleNamespace(id=chat_id) if match else None)

    def fake_run_filter_by(**kwargs):
        match = kwargs.get("run_id") == run_id and kwargs.get("user_id") == 42
        return MagicMock(
            first=lambda: SimpleNamespace(run_id=run_id) if match else None
        )

    def fake_sim_filter_by(**kwargs):
        match = kwargs.get("session_id") == sim_id and kwargs.get("user_id") == 42
        return MagicMock(
            first=lambda: SimpleNamespace(session_id=sim_id) if match else None
        )

    fake_chat_model = SimpleNamespace(
        query=SimpleNamespace(filter_by=fake_chat_filter_by)
    )
    fake_run_model = SimpleNamespace(
        query=SimpleNamespace(filter_by=fake_run_filter_by)
    )
    fake_sim_model = SimpleNamespace(
        query=SimpleNamespace(filter_by=fake_sim_filter_by)
    )

    with app.test_request_context():
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "join_room") as mock_join_room,
            patch.object(ws, "emit") as mock_emit,
            patch("models.ChatSession", fake_chat_model),
            patch("models.TraceRun", fake_run_model),
            patch("models.SimulationSession", fake_sim_model),
        ):
            _set_sid(mock_request, "sid-owner")

            # Own user room
            assert ws.handle_join({"room": "user_42"}) is True
            mock_join_room.assert_called_with("user_42")
            mock_emit.assert_called_with("joined", {"room": "user_42"})

            # Own chat room
            assert ws.handle_join({"room": f"chat_{chat_id}"}) is True
            mock_join_room.assert_called_with(f"chat_{chat_id}")

            # Own trace run room
            assert ws.handle_join_run_room({"run_id": str(run_id)}) is True
            mock_join_room.assert_called_with(f"run_{run_id}")

            # Foreign trace run room rejected
            mock_join_room.reset_mock()
            assert ws.handle_join_run_room({"run_id": str(other_run_id)}) is False
            mock_join_room.assert_not_called()

            # Own simulation room
            assert ws.handle_subscribe_simulation({"simulation_id": sim_id}) is True
            mock_join_room.assert_called_with(f"simulation_{sim_id}")

            # Foreign simulation room rejected
            mock_join_room.reset_mock()
            assert (
                ws.handle_subscribe_simulation({"simulation_id": "sim-other-999"})
                is False
            )
            mock_join_room.assert_not_called()


def test_init_socketio_loggers_default_false_and_redact_when_enabled(app, monkeypatch):
    monkeypatch.delenv("SOCKETIO_LOGGER_ENABLED", raising=False)
    monkeypatch.delenv("ENGINEIO_LOGGER_ENABLED", raising=False)
    monkeypatch.setenv("FLASK_ENV", "development")

    captured: dict[str, object] = {}

    def fake_init_app(self, flask_app, **kwargs):
        captured.update(kwargs)

    with patch.object(ws.SocketIO, "init_app", new=fake_init_app):
        ws.init_socketio(app)
        assert captured["logger"] is False
        assert captured["engineio_logger"] is False

        captured.clear()
        monkeypatch.setenv("SOCKETIO_LOGGER_ENABLED", "true")
        monkeypatch.setenv("ENGINEIO_LOGGER_ENABLED", "true")
        ws.init_socketio(app)
        assert isinstance(captured["logger"], logging.Logger)
        assert isinstance(captured["engineio_logger"], logging.Logger)

        record = logging.LogRecord(
            name="backend.websocket.socketio",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="auth token=super-secret-token-value email=alice@example.com",
            args=(),
            exc_info=None,
        )
        flt = next(
            f
            for f in captured["logger"].filters
            if isinstance(f, ws._RedactingLogFilter)
        )
        assert flt.filter(record) is True
        assert "super-secret-token-value" not in record.msg
        assert "alice@example.com" not in record.msg


def test_handle_chat_message_refuses_ungoverned_bypass(app):
    with ws._state_lock:
        ws._SOCKET_PRINCIPALS["sid-chat"] = {"user_id": 42, "auth_mode": "session"}

    with app.test_request_context():
        with (
            patch.object(ws, "request") as mock_request,
            patch.object(ws, "emit") as mock_emit,
        ):
            _set_sid(mock_request, "sid-chat")
            result = ws.handle_chat_message(
                {"message": "bypass governance", "session_id": str(uuid.uuid4())}
            )
            assert result["status"] == "error"
            assert result["code"] == "governed_path_required"
            assert result["not_implemented"] is True
            mock_emit.assert_called_once_with("error", result)
            emitted_events = [call.args[0] for call in mock_emit.call_args_list]
            assert "chat_response" not in emitted_events
            assert "chat_typing" not in emitted_events
