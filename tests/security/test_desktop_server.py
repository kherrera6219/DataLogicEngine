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


def test_helper_environment_strips_host_secrets_and_nltk_data(monkeypatch):
    from backend import child_environment

    monkeypatch.setenv("PATH", "C:\\Windows\\System32")
    monkeypatch.setenv("SYSTEMROOT", "C:\\Windows")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "synthetic-aws-secret")
    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-gh-token")
    monkeypatch.setenv("NLTK_DATA", "C:\\stale\\nltk_data")
    monkeypatch.setenv("SESSION_SECRET", "synthetic-session-secret")
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "synthetic-kek-secret")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "synthetic-install-secret")

    filtered = child_environment.helper_environment()

    assert filtered["PATH"] == "C:\\Windows\\System32"
    assert filtered["SYSTEMROOT"] == "C:\\Windows"
    for blocked in (
        "AWS_SECRET_ACCESS_KEY",
        "GITHUB_TOKEN",
        "NLTK_DATA",
        "SESSION_SECRET",
        "ENCRYPTION_KEK_SECRET",
        "DESKTOP_INSTALL_SECRET",
    ):
        assert blocked not in filtered


def test_electron_backend_env_allowlist_and_os_key_parity():
    from pathlib import Path
    import re

    from backend import child_environment

    repo_root = Path(__file__).resolve().parents[2]
    main_ts = (repo_root / "frontend" / "electron" / "main.ts").read_text(
        encoding="utf-8"
    )
    helper_ts = (
        repo_root / "frontend" / "electron" / "helper-environment.ts"
    ).read_text(encoding="utf-8")

    # Never spread unfiltered process.env or pass stale NLTK_DATA to the backend.
    assert "...process.env" not in main_ts
    assert "NLTK_DATA" not in main_ts
    assert "buildBackendEnvironment(process.env, dotenvKeys," in main_ts
    assert "helperEnvironment(sourceEnv)" in main_ts

    # Verify the 3 desktop handoff keys are present with Phase 6 deferral noted.
    assert "DLE_DESKTOP_SECRET_HANDOFF: 'true'" in main_ts
    assert "Phase 6 runtime hardening" in main_ts

    # Verify Electron helper-environment.ts OS keys match backend/child_environment.py.
    _, start, tail = helper_ts.partition("const osKeys = new Set((")
    literals, end, _ = tail.partition(").split(' ')")
    assert start and end
    parts = [part.strip() for part in literals.split("+")]
    assert all(re.fullmatch(r"'[^']+'", part) for part in parts)
    ts_keys = set("".join(part[1:-1] for part in parts).split())
    assert ts_keys == child_environment._OS_KEYS
