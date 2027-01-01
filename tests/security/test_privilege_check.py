"""CR-C4: the least-privilege startup check warns on excess privilege."""

from __future__ import annotations

import ast
import logging
from pathlib import Path

import pytest

from backend.security import privilege_check
from backend.security.privilege_check import (
    ELEVATED_WARNING,
    check_runtime_privilege,
    detect_privilege,
)

REPO = Path(__file__).resolve().parents[2]


def test_elevated_process_logs_prominent_warning(caplog):
    with caplog.at_level(logging.INFO, logger="dle.test"):
        result = check_runtime_privilege(
            logging.getLogger("dle.test"), probe=lambda: True
        )
    assert result.state == "elevated"
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert [r.getMessage() for r in warnings] == [ELEVATED_WARNING]
    assert "DEPLOYMENT_HARDENING" in ELEVATED_WARNING


def test_standard_user_logs_no_warning(caplog):
    with caplog.at_level(logging.INFO, logger="dle.test"):
        result = check_runtime_privilege(
            logging.getLogger("dle.test"), probe=lambda: False
        )
    assert result.state == "standard"
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize(
    "error", [OSError("denied"), AttributeError("windll"), ImportError("ctypes")]
)
def test_undetermined_privilege_is_unknown_and_warned_never_standard(caplog, error):
    def probe() -> bool:
        raise error

    with caplog.at_level(logging.INFO, logger="dle.test"):
        result = check_runtime_privilege(logging.getLogger("dle.test"), probe=probe)
    assert result.state == "unknown"
    assert result.reason == type(error).__name__
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and type(error).__name__ in warnings[0]


def test_unexpected_probe_errors_propagate():
    def probe() -> bool:
        raise ValueError("bug")

    with pytest.raises(ValueError):
        detect_privilege(probe)


def test_platform_selects_the_right_probe(monkeypatch):
    monkeypatch.setattr(privilege_check.sys, "platform", "win32")
    assert privilege_check.default_probe() is privilege_check._windows_is_elevated
    monkeypatch.setattr(privilege_check.sys, "platform", "linux")
    assert privilege_check.default_probe() is privilege_check._posix_is_elevated


def test_real_probe_determines_a_state_on_this_platform():
    assert detect_privilege().state in {"standard", "elevated"}


def test_packaged_entry_point_runs_the_check_before_starting_the_runtime():
    tree = ast.parse((REPO / "main.py").read_text(encoding="utf-8"))
    lines = {
        node.func.id: node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert lines["check_runtime_privilege"] < lines["create_app"]


def test_direct_wsgi_create_app_checks_runtime_privilege():
    tree = ast.parse((REPO / "app.py").read_text(encoding="utf-8"))
    create_app_fn = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "create_app"
    )
    called = {
        node.func.id
        for node in ast.walk(create_app_fn)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "check_runtime_privilege" in called


def test_hardening_guide_documents_the_required_rights():
    guide = (REPO / "docs" / "DEPLOYMENT_HARDENING.md").read_text(encoding="utf-8")
    for required in (
        "administrator",
        "standard user",
        "%APPDATA%",
        "loopback",
        "privilege_check",
    ):
        assert required in guide
