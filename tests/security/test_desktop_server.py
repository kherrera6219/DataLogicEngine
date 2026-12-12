"""The packaged backend's HTTP server: no debugger when frozen, and connection timeouts."""

from __future__ import annotations

import socket
import threading
import time

import pytest
from flask import Flask

from backend.desktop_server import (
    CONNECTION_TIMEOUT_SECONDS,
    TimeoutRequestHandler,
    build_server,
    debugger_enabled,
)


@pytest.mark.parametrize(
    "environ",
    [{"FLASK_DEBUG": "true"}, {"FLASK_DEBUG": "1"}, {"FLASK_ENV": "development"}],
)
def test_installed_backend_never_enables_the_debugger(environ):
    assert debugger_enabled(environ, frozen=True) is False
    assert debugger_enabled(environ, frozen=False) is True


def test_debugger_is_off_without_a_request():
    assert debugger_enabled({}, frozen=False) is False


def test_connections_have_a_socket_timeout():
    assert TimeoutRequestHandler.timeout == CONNECTION_TIMEOUT_SECONDS
    assert 0 < CONNECTION_TIMEOUT_SECONDS <= 300


def _serve(app: Flask):
    server = build_server(app, host="127.0.0.1", port=0, debug=False)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


def test_server_serves_requests_threaded_and_without_the_debugger():
    app = Flask(__name__)

    @app.route("/ping")
    def ping() -> str:
        return "pong"

    server, thread = _serve(app)
    try:
        assert server.multithread is True
        assert server.app is app  # not wrapped in DebuggedApplication
        with socket.create_connection(("127.0.0.1", server.port), timeout=5) as conn:
            conn.sendall(
                b"GET /ping HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
            )
            response = b""
            while chunk := conn.recv(4096):
                response += chunk
        assert b"200 OK" in response and response.endswith(b"pong")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_stalled_connection_is_closed_by_the_timeout(monkeypatch):
    monkeypatch.setattr(TimeoutRequestHandler, "timeout", 0.5)
    server, thread = _serve(Flask(__name__))
    try:
        with socket.create_connection(("127.0.0.1", server.port), timeout=5) as conn:
            conn.sendall(
                b"GET /ping HTTP/1.1\r\nHost: local"
            )  # never finishes the request
            started = time.monotonic()
            remaining = conn.recv(4096)  # server gives up and closes
            elapsed = time.monotonic() - started
        assert elapsed < 4
        assert b"200 OK" not in remaining
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
