import importlib
import json
import logging
import sys


def test_custom_json_formatter_falls_back_without_python_json_logger(monkeypatch):
    original_module = sys.modules.pop("backend.logging_config", None)
    original_find_spec = importlib.util.find_spec

    def fake_find_spec(name):
        if name == "pythonjsonlogger":
            return None
        return original_find_spec(name)

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)

    logging_config = importlib.import_module("backend.logging_config")
    logging_config = importlib.reload(logging_config)

    formatter = logging_config.CustomJsonFormatter("%(message)s")
    record = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="user email foo@example.com",
        args=(),
        exc_info=None,
    )

    rendered = formatter.format(record)
    payload = json.loads(rendered)

    assert payload["schema_version"] == "dle.log.v1"
    assert payload["component"] == "test"
    assert payload["event"] == "log"
    assert payload["correlation_id"] == "startup"
    assert "REDACTED" in payload["message"]

    if original_module is not None:
        sys.modules["backend.logging_config"] = original_module
    else:
        sys.modules.pop("backend.logging_config", None)


def test_custom_json_formatter_redacts_structured_extras():
    from backend.logging_config import CustomJsonFormatter

    formatter = CustomJsonFormatter("%(message)s")
    record = logging.LogRecord(
        name="provider.gateway",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="provider request failed token=raw-secret-value",
        args=(),
        exc_info=None,
    )
    record.event = "provider.failure"
    record.error_code = "PROVIDER_TIMEOUT"
    record.private_key = "not-for-logs"

    payload = json.loads(formatter.format(record))

    assert payload["severity"] == "ERROR"
    assert payload["event"] == "provider.failure"
    assert payload["error_code"] == "PROVIDER_TIMEOUT"
    assert payload["private_key"] == "[REDACTED_SECRET]"
    assert "raw-secret-value" not in payload["message"]


def test_custom_json_formatter_prefers_contextvars_over_flask_g_and_startup():
    from flask import Flask, g

    from backend.logging_config import CustomJsonFormatter
    from backend.observability.context import bound_observation_context

    app = Flask(__name__)
    formatter = CustomJsonFormatter("%(message)s")
    record = logging.LogRecord(
        name="worker.task",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="background event",
        args=(),
        exc_info=None,
    )

    with app.test_request_context("/api/v1/test"):
        g.correlation_id = "flask-g-corr"
        with bound_observation_context(
            "ctx-corr-123", run_id="run-abc", job_id="job-xyz"
        ):
            payload = json.loads(formatter.format(record))

    assert payload["correlation_id"] == "ctx-corr-123"
    assert payload["request_id"] == "ctx-corr-123"
    assert payload["job_id"] == "job-xyz"
    assert payload["run_id"] == "run-abc"


def test_redacted_text_formatter_redacts_secrets_and_pii():
    from backend.logging_config import _RedactedTextFormatter

    formatter = _RedactedTextFormatter()
    record = logging.LogRecord(
        name="test.text",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="contact alice@example.com token=super-secret-token",
        args=(),
        exc_info=None,
    )

    rendered = formatter.format(record)
    assert "alice@example.com" not in rendered
    assert "super-secret-token" not in rendered
    assert "[REDACTED_EMAIL]" in rendered
    assert "[REDACTED_SECRET]" in rendered


def test_configure_structured_logging_preserves_existing_handlers(tmp_path):
    from flask import Flask

    from backend.logging_config import configure_structured_logging

    root = logging.getLogger()
    old_handlers = list(root.handlers)
    old_level = root.level
    sentinel = logging.NullHandler()
    root.addHandler(sentinel)
    app = Flask(__name__)
    app.config.update(
        LOG_FORMAT="json",
        LOG_FILE=str(tmp_path / "app.log"),
        SECURITY_LOG_FILE=str(tmp_path / "security.log"),
        AUDIT_LOG_FILE=str(tmp_path / "audit.log"),
    )
    try:
        configure_structured_logging(app, preserve_existing_handlers=True)
        assert sentinel in root.handlers
        managed_first = [
            h for h in root.handlers if getattr(h, "_dle_managed_handler", False)
        ]
        assert managed_first
        # Re-running with preserve_existing_handlers replaces only managed handlers.
        configure_structured_logging(app, preserve_existing_handlers=True)
        assert sentinel in root.handlers
        managed_second = [
            h for h in root.handlers if getattr(h, "_dle_managed_handler", False)
        ]
        assert len(managed_second) == len(managed_first)
    finally:
        for handler in list(root.handlers):
            if handler not in old_handlers:
                root.removeHandler(handler)
                handler.close()
        for name in ("security", "audit"):
            child = logging.getLogger(name)
            for handler in list(child.handlers):
                if getattr(handler, "_dle_managed_handler", False):
                    child.removeHandler(handler)
                    handler.close()
        root.handlers = old_handlers
        root.setLevel(old_level)


def test_correlation_middleware_prefers_contextvar_and_preserves_redacting_formatter():
    from flask import Flask, g

    from backend.logging_config import CustomJsonFormatter
    from backend.middleware.correlation_id import (
        get_correlation_id,
        setup_correlation_logging,
    )
    from backend.observability.context import bound_observation_context

    app = Flask(__name__)
    with app.test_request_context("/test"):
        g.correlation_id = "flask-g-id"
        assert get_correlation_id() == "flask-g-id"
        with bound_observation_context("bound-ctx-id"):
            assert get_correlation_id() == "bound-ctx-id"

    root = logging.getLogger()
    old_handlers = list(root.handlers)
    json_handler = logging.NullHandler()
    json_formatter = CustomJsonFormatter()
    json_handler.setFormatter(json_formatter)
    plain_handler = logging.NullHandler()
    root.handlers = [json_handler, plain_handler]
    try:
        setup_correlation_logging()
        assert json_handler.formatter is json_formatter
        assert isinstance(plain_handler.formatter, CustomJsonFormatter)
    finally:
        root.handlers = old_handlers
