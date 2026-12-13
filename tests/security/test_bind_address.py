"""CR-C1 exit gate: the application listener is loopback by default and fails closed.

Premise check (2026-12-10): the plan asked for a loopback default plus an
explicit opt-in flag and warning for non-loopback binding. The code is stricter:
``resolve_loopback_listener_host`` refuses every non-loopback address, and the
only profile that would allow private exposure (``private_windows_gateway``)
is itself refused until its Phase 8 qualification passes. There is no opt-in
flag to test, so these tests prove the stricter behavior instead: the default
is loopback, a non-loopback request stops startup with an explicit error, and
every product entry point routes its host through the policy.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from backend.security.listener_policy import resolve_loopback_listener_host

ROOT = Path(__file__).resolve().parents[2]

# Entry points that call ``.run(host=...)`` to open the HTTP listener.
# ``main.py`` is the packaged backend executable (see backend.spec).
LISTENER_ENTRY_POINTS = ("main.py", "app.py", "wsgi.py", "scripts/run_ukg_server.py")


@pytest.fixture(autouse=True)
def _default_profile(monkeypatch):
    monkeypatch.delenv("DLE_GATEWAY_PROFILE", raising=False)
    monkeypatch.delenv("FLASK_RUN_HOST", raising=False)


def test_default_binds_loopback_only():
    assert resolve_loopback_listener_host(None) == "127.0.0.1"
    assert resolve_loopback_listener_host("") == "127.0.0.1"


@pytest.mark.parametrize(
    "host", ["0.0.0.0", "::", "[::]", "10.1.2.3", "192.168.0.5", "example.test"]
)
def test_non_loopback_bind_fails_closed_with_explicit_error(host):
    with pytest.raises(RuntimeError) as excinfo:
        resolve_loopback_listener_host(host)
    assert "loopback" in str(excinfo.value) or "Phase 8" in str(excinfo.value)


def test_private_gateway_profile_cannot_unlock_exposure(monkeypatch):
    monkeypatch.setenv("DLE_GATEWAY_PROFILE", "private_windows_gateway")
    with pytest.raises(RuntimeError, match="private_windows_gateway is disabled"):
        resolve_loopback_listener_host("0.0.0.0")
    with pytest.raises(RuntimeError, match="private_windows_gateway is disabled"):
        resolve_loopback_listener_host("127.0.0.1")


def test_unknown_profile_is_refused(monkeypatch):
    monkeypatch.setenv("DLE_GATEWAY_PROFILE", "public")
    with pytest.raises(RuntimeError, match="Unsupported"):
        resolve_loopback_listener_host(None)


# Calls that open a listener: ``app.run(host=...)`` / ``socketio.run(host=...)``
# and the packaged backend's ``build_server(host=...)`` / ``make_server(host=...)``.
LISTENER_CALL_NAMES = {"run", "build_server", "make_server"}


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    if isinstance(call.func, ast.Name):
        return call.func.id
    return None


def _run_calls(tree: ast.AST) -> list[ast.Call]:
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and _call_name(node) in LISTENER_CALL_NAMES
        and any(keyword.arg == "host" for keyword in node.keywords)
    ]


@pytest.mark.parametrize("relative", LISTENER_ENTRY_POINTS)
def test_every_listener_entry_point_uses_the_policy(relative):
    """Each listener call (``.run``/``build_server``/``make_server`` with ``host=X``) must take X from ``resolve_loopback_listener_host``."""
    tree = ast.parse((ROOT / relative).read_text(encoding="utf-8"))
    calls = _run_calls(tree)
    assert calls, f"{relative} no longer opens a listener; update this test"
    policy_targets = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Call)
        and getattr(node.value.func, "id", None) == "resolve_loopback_listener_host"
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for call in calls:
        host = next(keyword.value for keyword in call.keywords if keyword.arg == "host")
        assert isinstance(host, ast.Name) and host.id in policy_targets, (
            f"{relative}:{call.lineno} binds a host not resolved by the listener policy"
        )


def test_packaged_executable_entry_point_is_main():
    spec = (ROOT / "backend.spec").read_text(encoding="utf-8")
    assert "['main.py']" in spec


# The internal data plane publishes container ports on 127.0.0.1 only; that is
# proven behaviorally by tests/unit/test_podman_data_plane.py
# (test_every_container_is_digest_pinned_loopback_and_hardened).
