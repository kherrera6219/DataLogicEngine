"""
WebSocket Support for DataLogicEngine

Provides real-time communication for:
- Simulation progress updates
- Live notifications
- Trace-run progress updates

All Socket.IO connections require either an authenticated Flask-Login session or
a valid signed desktop loopback / IPC credential. Room joins are restricted to
server-derived canonical room IDs owned by the authenticated principal.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import uuid
from typing import Any, Optional, cast

from flask import Flask, current_app, has_app_context, request
from flask_login import current_user
from flask_socketio import SocketIO, emit, join_room, leave_room
from werkzeug.local import LocalProxy

from backend.auth.api_decorators import (
    _get_or_create_desktop_user,
    _is_user_active,
    check_desktop_request_auth,
)
from backend.observability.redaction import redact_text
from backend.security.desktop_local_auth import (
    get_or_create_install_secret,
    verify_desktop_ipc_signature,
)

logger = logging.getLogger(__name__)

DESKTOP_WEBSOCKET_IPC_CAPABILITY = "websocket"
_LOOPBACK_ADDRS = frozenset({"127.0.0.1", "::1", "localhost"})
_SAFE_SIMULATION_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})

_fallback_socketio: SocketIO | None = None
_state_lock = threading.Lock()
_SOCKET_PRINCIPALS: dict[str, dict[str, Any]] = {}
_SOCKET_ROOMS: dict[str, set[str]] = {}
_CONSUMED_IPC_NONCES: dict[str, int] = {}


class _RedactingLogFilter(logging.Filter):
    """Redact PII, secrets, and raw payloads before emitting Socket.IO logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            rendered = record.getMessage()
        except (TypeError, ValueError, KeyError, OverflowError):
            rendered = "socketio-log-message-unavailable"
        record.msg = redact_text(rendered)
        record.args = ()
        if record.exc_info:
            record.exc_info = None
        record.exc_text = None
        return True


def _build_redacted_logger(name: str) -> logging.Logger:
    redacted_logger = logging.getLogger(name)
    if not any(isinstance(f, _RedactingLogFilter) for f in redacted_logger.filters):
        redacted_logger.addFilter(_RedactingLogFilter())
    return redacted_logger


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in _TRUTHY_ENV_VALUES


def _redact_for_log(value: Any) -> str:
    return redact_text(str(value)) if value is not None else ""


def _current_sid() -> str | None:
    sid = getattr(request, "sid", None)
    if not isinstance(sid, str):
        return None
    cleaned = sid.strip()
    return cleaned or None


def _is_desktop_mode() -> bool:
    return os.environ.get("IS_DESKTOP_APP", "false").strip().lower() == "true"


def _is_loopback_remote_addr() -> bool:
    remote_addr = (getattr(request, "remote_addr", None) or "").strip().lower()
    return remote_addr in _LOOPBACK_ADDRS


def _consume_ipc_nonce(request_nonce: str) -> bool:
    """Return True if nonce is fresh and recorded; False on replay."""
    now = int(time.time())
    try:
        max_skew = int(os.environ.get("DESKTOP_AUTH_MAX_SKEW_SECONDS", "300"))
    except ValueError:
        max_skew = 300
    ttl = max(30, min(max_skew, 900))
    with _state_lock:
        expired = [k for k, exp in _CONSUMED_IPC_NONCES.items() if exp <= now]
        for key in expired:
            _CONSUMED_IPC_NONCES.pop(key, None)
        if request_nonce in _CONSUMED_IPC_NONCES:
            return False
        _CONSUMED_IPC_NONCES[request_nonce] = now + ttl
        return True


def _extract_ipc_credentials(auth: Any) -> tuple[str, str, str, str]:
    auth_dict = auth if isinstance(auth, dict) else {}
    headers = request.headers
    capability = str(
        auth_dict.get("desktop_ipc_capability")
        or auth_dict.get("capability")
        or headers.get("X-Desktop-IPC-Capability")
        or ""
    ).strip()
    timestamp = str(
        auth_dict.get("desktop_auth_timestamp")
        or auth_dict.get("timestamp")
        or headers.get("X-Desktop-Auth-Timestamp")
        or ""
    ).strip()
    request_nonce = str(
        auth_dict.get("desktop_auth_request_nonce")
        or auth_dict.get("request_nonce")
        or headers.get("X-Desktop-Auth-Request-Nonce")
        or ""
    ).strip()
    signature = str(
        auth_dict.get("desktop_ipc_signature")
        or auth_dict.get("signature")
        or headers.get("X-Desktop-IPC-Signature")
        or ""
    ).strip()
    return capability, timestamp, request_nonce, signature


def _authenticate_desktop_ipc(auth: Any) -> dict[str, Any] | None:
    if not (_is_desktop_mode() and _is_loopback_remote_addr()):
        return None
    capability, timestamp, request_nonce, signature = _extract_ipc_credentials(auth)
    if not (capability or signature):
        return None
    if capability != DESKTOP_WEBSOCKET_IPC_CAPABILITY:
        return None
    if not request_nonce or len(request_nonce) < 16 or len(request_nonce) > 128:
        return None
    valid, _ = verify_desktop_ipc_signature(
        method=request.method,
        full_path=request.full_path,
        timestamp=timestamp,
        capability=capability,
        signature=signature,
        install_secret=get_or_create_install_secret(),
        request_nonce=request_nonce,
    )
    if not valid:
        return None
    if not _consume_ipc_nonce(request_nonce):
        return None
    user = _get_or_create_desktop_user()
    if user is None or not _is_user_active(user):
        return None
    user_id = getattr(user, "id", None)
    if user_id is None:
        return None
    return {"user_id": user_id, "auth_mode": "desktop_ipc"}


def _authenticate_socket_connection(auth: Any = None) -> dict[str, Any] | None:
    # 1. Signed desktop loopback request headers (with nonce replay protection).
    desktop_ok, desktop_user = check_desktop_request_auth()
    if desktop_ok and desktop_user is not None and _is_user_active(desktop_user):
        desktop_user_id = getattr(desktop_user, "id", None)
        if desktop_user_id is not None:
            return {"user_id": desktop_user_id, "auth_mode": "desktop"}

    # 2. Signed desktop main-process IPC credential (loopback + nonce replay check).
    ipc_principal = _authenticate_desktop_ipc(auth)
    if ipc_principal is not None:
        return ipc_principal

    # 3. Authenticated Flask-Login session.
    if getattr(current_user, "is_authenticated", False) and _is_user_active(
        current_user
    ):
        session_user_id = getattr(current_user, "id", None)
        if session_user_id is not None:
            return {"user_id": session_user_id, "auth_mode": "session"}

    return None


def _get_authenticated_socket_principal() -> dict[str, Any] | None:
    sid = _current_sid()
    if not sid:
        return None
    with _state_lock:
        principal = _SOCKET_PRINCIPALS.get(sid)
        return dict(principal) if principal is not None else None


def _record_joined_room(sid: str, room: str) -> None:
    with _state_lock:
        _SOCKET_ROOMS.setdefault(sid, set()).add(room)


def _remove_joined_room(sid: str, room: str) -> bool:
    with _state_lock:
        rooms = _SOCKET_ROOMS.get(sid)
        if not rooms or room not in rooms:
            return False
        rooms.discard(room)
        return True


def _parse_uuid(raw_id: Any) -> uuid.UUID | None:
    if not isinstance(raw_id, str):
        return None
    cleaned = raw_id.strip()
    if not cleaned:
        return None
    try:
        return uuid.UUID(cleaned)
    except ValueError:
        return None


def _user_owns_chat_session(user_id: Any, raw_session_id: Any) -> str | None:
    parsed = _parse_uuid(raw_session_id)
    if parsed is None:
        return None
    from models import ChatSession

    record = ChatSession.query.filter_by(id=parsed, user_id=user_id).first()
    if record is None:
        return None
    return f"chat_{parsed}"


def _user_owns_trace_run(user_id: Any, raw_run_id: Any) -> str | None:
    parsed = _parse_uuid(raw_run_id)
    if parsed is None:
        return None
    from models import TraceRun

    record = TraceRun.query.filter_by(run_id=parsed, user_id=user_id).first()
    if record is None:
        return None
    return f"run_{parsed}"


def _user_owns_simulation(user_id: Any, raw_simulation_id: Any) -> str | None:
    if not isinstance(raw_simulation_id, str):
        return None
    cleaned = raw_simulation_id.strip()
    if not _SAFE_SIMULATION_ID.fullmatch(cleaned):
        return None
    from models import SimulationSession

    record = SimulationSession.query.filter_by(
        session_id=cleaned, user_id=user_id
    ).first()
    if record is None:
        return None
    return f"simulation_{cleaned}"


def _resolve_authorized_room(principal: dict[str, Any], raw_room: Any) -> str | None:
    if not isinstance(raw_room, str):
        return None
    room = raw_room.strip()
    if not room or any(ch.isspace() for ch in room):
        return None

    user_id = principal["user_id"]
    if room.startswith("user_"):
        requested_user_id = room[5:]
        if requested_user_id and requested_user_id == str(user_id):
            return f"user_{user_id}"
        return None
    if room.startswith("chat_"):
        return _user_owns_chat_session(user_id, room[5:])
    if room.startswith("run_"):
        return _user_owns_trace_run(user_id, room[4:])
    if room.startswith("simulation_"):
        return _user_owns_simulation(user_id, room[11:])
    return None


def _emit_auth_required() -> dict[str, Any]:
    payload = {
        "status": "error",
        "code": "authentication_required",
        "error": "Authentication required",
    }
    emit("error", payload)
    return payload


def _emit_forbidden_room(
    message: str = "Not authorized to join requested room",
) -> dict[str, Any]:
    payload = {
        "status": "error",
        "code": "forbidden_room",
        "error": message,
    }
    emit("error", payload)
    return payload


def get_socketio() -> SocketIO:
    """Return the Socket.IO extension owned by the active application."""
    if has_app_context():
        extension = current_app.extensions.get("dle_socketio")
        if extension is None:
            raise RuntimeError("Socket.IO is not initialized for this application")
        return extension
    global _fallback_socketio
    if _fallback_socketio is None:
        _fallback_socketio = SocketIO()
    return _fallback_socketio


# The cast only tells mypy which object the proxy forwards to.
socketio = cast("SocketIO", LocalProxy(get_socketio))


def init_socketio(app: Flask) -> SocketIO:
    """Initialize WebSocket support with Flask app."""
    # Configure SocketIO CORS — no wildcard allowed in production.
    raw_origins = os.environ.get("CORS_ORIGINS", "")
    is_production = os.environ.get("FLASK_ENV") == "production"

    if raw_origins and raw_origins.strip() != "*":
        cors_origins = [o.strip() for o in raw_origins.split(",") if o.strip()]
    elif is_production:
        raise RuntimeError(
            "CORS_ORIGINS must be explicitly configured in production (wildcard is disallowed for WebSockets)"
        )
    else:
        # Development / test fallback — never reaches production due to guard above.
        cors_origins = ["http://localhost:3000", "http://127.0.0.1:3000", "app://-"]

    socketio_logger_enabled = _env_flag(
        "SOCKETIO_LOGGER_ENABLED",
        bool(app.config.get("SOCKETIO_LOGGER_ENABLED", False)),
    )
    engineio_logger_enabled = _env_flag(
        "ENGINEIO_LOGGER_ENABLED",
        bool(app.config.get("ENGINEIO_LOGGER_ENABLED", False)),
    )
    sio_logger: bool | logging.Logger = (
        _build_redacted_logger("backend.websocket.socketio")
        if socketio_logger_enabled
        else False
    )
    eio_logger: bool | logging.Logger = (
        _build_redacted_logger("backend.websocket.engineio")
        if engineio_logger_enabled
        else False
    )

    extension = SocketIO()
    extension.init_app(
        app,
        cors_allowed_origins=cors_origins,
        async_mode="threading",  # Use 'eventlet' or 'gevent' in production
        logger=sio_logger,
        engineio_logger=eio_logger,
    )
    extension.on_event("connect", handle_connect)
    extension.on_event("disconnect", handle_disconnect)
    extension.on_event("join", handle_join)
    extension.on_event("leave", handle_leave)
    extension.on_event("join_run_room", handle_join_run_room)
    extension.on_event("leave_run_room", handle_leave_run_room)
    extension.on_event("subscribe_simulation", handle_subscribe_simulation)
    extension.on_event("chat_message", handle_chat_message)
    app.extensions["dle_socketio"] = extension
    logger.info("WebSocket support initialized")
    return extension


# Connection events
def handle_connect(auth=None) -> bool:
    """Authenticate and accept client connection, or return False to reject."""
    sid = _current_sid()
    if not sid:
        logger.warning("Rejected WebSocket connection without valid SID")
        return False

    principal = _authenticate_socket_connection(auth=auth)
    if principal is None:
        logger.warning(
            "Rejected unauthenticated WebSocket connection: sid=%s",
            _redact_for_log(sid),
        )
        return False

    with _state_lock:
        _SOCKET_PRINCIPALS[sid] = principal
        _SOCKET_ROOMS.setdefault(sid, set())

    logger.info(
        "Client connected: sid=%s auth_mode=%s",
        _redact_for_log(sid),
        principal["auth_mode"],
    )
    emit("connected", {"status": "connected", "sid": sid})
    return True


def handle_disconnect(reason=None) -> None:
    """Handle client disconnection and clear server-side auth state."""
    sid = _current_sid()
    if sid:
        with _state_lock:
            _SOCKET_PRINCIPALS.pop(sid, None)
            _SOCKET_ROOMS.pop(sid, None)
    logger.info("Client disconnected: sid=%s", _redact_for_log(sid))


# Room management
def handle_join(data) -> bool:
    """Join a server-authorized room for receiving targeted updates."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        _emit_auth_required()
        return False

    raw_room = data.get("room") if isinstance(data, dict) else None
    canonical_room = _resolve_authorized_room(principal, raw_room)
    if canonical_room is None:
        logger.warning(
            "Rejected unauthorized room join: sid=%s", _redact_for_log(_current_sid())
        )
        _emit_forbidden_room()
        return False

    sid = _current_sid()
    if sid is None:
        _emit_auth_required()
        return False

    join_room(canonical_room)
    _record_joined_room(sid, canonical_room)
    logger.info(
        "Client %s joined authorized room: %s",
        _redact_for_log(sid),
        _redact_for_log(canonical_room),
    )
    emit("joined", {"room": canonical_room})
    return True


def handle_leave(data) -> bool:
    """Leave a previously joined or authorized room."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        _emit_auth_required()
        return False

    sid = _current_sid()
    raw_room = data.get("room") if isinstance(data, dict) else None
    if not sid or not isinstance(raw_room, str):
        return False
    room = raw_room.strip()
    if not room:
        return False

    was_joined = _remove_joined_room(sid, room)
    if not was_joined:
        canonical_room = _resolve_authorized_room(principal, room)
        if canonical_room is None:
            _emit_forbidden_room("Not authorized to leave requested room")
            return False
        room = canonical_room

    leave_room(room)
    logger.info("Client %s left room: %s", _redact_for_log(sid), _redact_for_log(room))
    return True


def handle_join_run_room(data) -> bool:
    """Join an authorized trace-run room for live stage updates."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        _emit_auth_required()
        return False

    run_id = data.get("run_id") if isinstance(data, dict) else None
    canonical_room = _user_owns_trace_run(principal["user_id"], run_id)
    if canonical_room is None:
        logger.warning(
            "Rejected unauthorized trace room join: sid=%s",
            _redact_for_log(_current_sid()),
        )
        _emit_forbidden_room("Not authorized to join requested run room")
        return False

    sid = _current_sid()
    if sid is None:
        _emit_auth_required()
        return False

    join_room(canonical_room)
    _record_joined_room(sid, canonical_room)
    logger.info(
        "Client %s joined trace room: %s",
        _redact_for_log(sid),
        _redact_for_log(canonical_room),
    )
    emit(
        "joined",
        {"run_id": canonical_room.removeprefix("run_"), "room": canonical_room},
    )
    return True


def handle_leave_run_room(data) -> bool:
    """Leave a trace-run room."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        _emit_auth_required()
        return False

    sid = _current_sid()
    run_id = data.get("run_id") if isinstance(data, dict) else None
    parsed = _parse_uuid(run_id)
    if not sid or parsed is None:
        return False

    room = f"run_{parsed}"
    was_joined = _remove_joined_room(sid, room)
    if not was_joined:
        canonical_room = _user_owns_trace_run(principal["user_id"], str(parsed))
        if canonical_room is None:
            _emit_forbidden_room("Not authorized to leave requested run room")
            return False
        room = canonical_room

    leave_room(room)
    logger.info(
        "Client %s left trace room: %s", _redact_for_log(sid), _redact_for_log(room)
    )
    return True


# Simulation events
def handle_subscribe_simulation(data) -> bool:
    """Subscribe to updates for an owned simulation."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        _emit_auth_required()
        return False

    simulation_id = data.get("simulation_id") if isinstance(data, dict) else None
    canonical_room = _user_owns_simulation(principal["user_id"], simulation_id)
    if canonical_room is None:
        logger.warning(
            "Rejected unauthorized simulation subscription: sid=%s",
            _redact_for_log(_current_sid()),
        )
        _emit_forbidden_room("Not authorized to subscribe to requested simulation")
        return False

    sid = _current_sid()
    if sid is None:
        _emit_auth_required()
        return False

    join_room(canonical_room)
    _record_joined_room(sid, canonical_room)
    emit(
        "subscribed",
        {
            "simulation_id": canonical_room.removeprefix("simulation_"),
            "room": canonical_room,
        },
    )
    return True


def emit_simulation_progress(simulation_id: str, progress: dict):
    """Emit simulation progress update to subscribers."""
    room = f"simulation_{simulation_id}"
    get_socketio().emit(
        "simulation_progress", {"simulation_id": simulation_id, **progress}, to=room
    )


def emit_simulation_complete(simulation_id: str, results: dict):
    """Emit simulation completion to subscribers."""
    room = f"simulation_{simulation_id}"
    get_socketio().emit(
        "simulation_complete",
        {"simulation_id": simulation_id, "results": results},
        to=room,
    )


def emit_trace_stage_update(run_id: str, stage: dict):
    """Emit a run-scoped trace stage update."""
    room = f"run_{run_id}"
    get_socketio().emit(
        "trace_stage_update",
        {
            "run_id": str(run_id),
            **stage,
        },
        to=room,
    )


# Notification events
def emit_notification(user_id: str, notification: dict):
    """Emit notification to a specific user."""
    room = f"user_{user_id}"
    get_socketio().emit("notification", notification, to=room)


def emit_broadcast(event: str, data: dict):
    """Broadcast event to all connected clients."""
    get_socketio().emit(event, data)


# Chat events
def handle_chat_message(data) -> dict[str, Any]:
    """Reject ungoverned WebSocket chat execution explicitly."""
    principal = _get_authenticated_socket_principal()
    if principal is None:
        return _emit_auth_required()

    payload: dict[str, Any] = {
        "status": "error",
        "code": "governed_path_required",
        "error": "Direct WebSocket chat is not implemented; use the governed HTTP API.",
        "not_implemented": True,
    }
    emit("error", payload)
    return payload


def emit_chat_response(session_id: str, response: str, personas: Optional[list] = None):
    """Emit chat response to session."""
    room = f"chat_{session_id}"
    get_socketio().emit(
        "chat_response",
        {"session_id": session_id, "response": response, "personas": personas or []},
        to=room,
    )
