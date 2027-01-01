# ruff: noqa: E402
"""
Structured Logging Configuration for DataLogicEngine

Provides centralized logging with JSON format for log aggregation.
"""

import importlib
import importlib.util
import os
import sys
import logging
import socket
import json
from datetime import datetime, UTC
from typing import Any, cast
from flask import Flask


from backend.observability.context import (
    current_correlation_id,
    current_job_id,
    current_parent_span_id,
    current_run_id,
    current_span_id,
    current_trace_id,
    is_valid_span_id,
    is_valid_trace_id,
    parse_traceparent,
)
from backend.observability.redaction import (
    REDACTED_CONTENT,
    exception_type,
    redact_text,
    redact_value,
)
from core.security.egress_guard import require_loopback_host


_PYTHON_JSON_LOGGER_SPEC = importlib.util.find_spec("pythonjsonlogger")
_HAS_PYTHON_JSON_LOGGER = _PYTHON_JSON_LOGGER_SPEC is not None
JsonFormatter = None
if _HAS_PYTHON_JSON_LOGGER:
    JsonFormatter = importlib.import_module("pythonjsonlogger.json").JsonFormatter


def _redact_text_for_logging(text: str) -> str:
    """
    Redact PII without emitting additional logs.

    This avoids formatter recursion where redaction logs would re-enter logging.
    """
    return redact_text(text)


def _redact_value_for_logging(value):
    return redact_value(value)


class CustomJsonFormatter(logging.Formatter):
    """Custom JSON formatter with additional fields and PII redaction."""

    def __init__(self, fmt: str | None = None):
        super().__init__(fmt)
        self._json_formatter = None
        if JsonFormatter is not None:
            self._json_formatter = JsonFormatter(fmt)

    def _build_log_record(
        self, record: logging.LogRecord, message_dict: dict | None = None
    ) -> dict:
        # Exceptions can contain unlabelled provider bodies and absolute file
        # paths. Never format their arguments, even in the non-JSON formatter.
        error = record.exc_info[1] if record.exc_info else None
        args = record.args.values() if isinstance(record.args, dict) else record.args
        if error is None:
            error = next(
                (arg for arg in (args or ()) if isinstance(arg, BaseException)), None
            )
        if isinstance(record.msg, BaseException):
            error = record.msg
        if error is not None or record.exc_text:
            rendered_message = "Exception raised"
        elif isinstance(record.msg, (dict, list, tuple)):
            rendered_message = json.dumps(redact_value(record.msg), ensure_ascii=True)
        else:
            try:
                rendered_message = record.getMessage()
            except (TypeError, ValueError, KeyError, OverflowError):
                rendered_message = "log-message-unavailable"

        log_record = {
            "schema_version": "dle.log.v1",
            "timestamp": datetime.now(UTC).isoformat(),
            "severity": getattr(record, "levelname", "INFO"),
            "level": getattr(record, "levelname", "INFO"),
            "service": "datalogicengine",
            "component": getattr(record, "name", "unknown"),
            "event": getattr(record, "event", "log"),
            "message": rendered_message,
            "environment": os.environ.get("FLASK_ENV", "production"),
            "redaction_classification": getattr(
                record,
                "redaction_classification",
                "best_effort_redacted",
            ),
            "error_code": getattr(record, "error_code", None),
            "duration_ms": getattr(record, "duration_ms", None),
            "state_transition": getattr(record, "state_transition", None),
        }
        if message_dict:
            log_record.update(message_dict)

        standard_fields = set(logging.makeLogRecord({}).__dict__)
        standard_fields.update({"message", "asctime"})
        for key, value in record.__dict__.items():
            if key not in standard_fields and not key.startswith("_"):
                log_record[key] = value

        if error is not None or record.exc_text:
            log_record["message"] = rendered_message
            log_record["exception"] = exception_type(error)

        # Prefer process-local ContextVars over Flask g and the "startup" default.
        ctx_correlation_id = current_correlation_id()
        if ctx_correlation_id and ctx_correlation_id != "startup":
            log_record.setdefault("correlation_id", ctx_correlation_id)
        ctx_job_id = current_job_id()
        if ctx_job_id is not None:
            log_record.setdefault("job_id", ctx_job_id)
        ctx_run_id = current_run_id()
        if ctx_run_id is not None:
            log_record.setdefault("run_id", ctx_run_id)
        ctx_trace_id = current_trace_id()
        if ctx_trace_id is not None:
            log_record.setdefault("trace_id", ctx_trace_id)
        ctx_span_id = current_span_id()
        if ctx_span_id is not None:
            log_record.setdefault("span_id", ctx_span_id)
        ctx_parent_span_id = current_parent_span_id()
        if ctx_parent_span_id is not None:
            log_record.setdefault("parent_span_id", ctx_parent_span_id)

        # Add request context if available (ultra-defensive)
        try:
            from flask import has_request_context

            if has_request_context():
                from flask import request, g

                g_correlation_id = getattr(g, "correlation_id", "")
                if "correlation_id" not in log_record:
                    log_record["correlation_id"] = g_correlation_id
                log_record.setdefault("request_id", log_record["correlation_id"])
                if "trace_id" not in log_record:
                    parsed_tp = parse_traceparent(request.headers.get("traceparent"))
                    if parsed_tp is not None:
                        log_record["trace_id"] = parsed_tp[0]
                        log_record.setdefault("parent_span_id", parsed_tp[1])
                    else:
                        g_trace_id = getattr(g, "trace_id", None)
                        if g_trace_id:
                            log_record["trace_id"] = g_trace_id
                log_record["path"] = REDACTED_CONTENT
                log_record["method"] = getattr(request, "method", "")
                log_record["user_agent"] = REDACTED_CONTENT
                log_record["ip"] = getattr(request, "remote_addr", "")
        except Exception:
            # Formatter errors should never break request handling, but capture
            # a minimal signal for operator visibility.
            log_record.setdefault(
                "logging_context_error", "request-context-enrichment-failed"
            )

        log_record.setdefault("correlation_id", ctx_correlation_id or "startup")
        log_record.setdefault("request_id", log_record["correlation_id"])
        if str(log_record["redaction_classification"]).casefold() in {
            "sensitive",
            "restricted",
            "user_content",
            "private",
            "pii",
        }:
            log_record["message"] = REDACTED_CONTENT
        validated_trace = {
            key: log_record[key]
            for key in ("trace_id", "span_id", "parent_span_id")
            if key in log_record
            and isinstance(log_record[key], str)
            and (
                (key == "trace_id" and is_valid_trace_id(log_record[key]))
                or (key != "trace_id" and is_valid_span_id(log_record[key]))
            )
        }
        redacted = _redact_value_for_logging(log_record)
        redacted.update(validated_trace)
        return redacted

    def add_fields(self, log_record, record, message_dict):
        built_record = self._build_log_record(
            record, {**log_record, **(message_dict or {})}
        )
        log_record.clear()
        log_record.update(built_record)

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(self._build_log_record(record), ensure_ascii=True)


class _RedactedTextFormatter(CustomJsonFormatter):
    """The text console must not append the original exception or stack."""

    def format(self, record: logging.LogRecord) -> str:
        data = _redact_value_for_logging(self._build_log_record(record))
        component = str(_redact_value_for_logging(data["component"]))
        request_id = str(_redact_value_for_logging(data["request_id"]))
        message = str(_redact_value_for_logging(data["message"]))
        error = (
            f" ({_redact_value_for_logging(data['exception'])})"
            if "exception" in data
            else ""
        )
        return (
            f"{data['timestamp']} - {component} - {data['level']} - "
            f"{request_id} - {message}{error}"
        )


def _resolve_log_level() -> int:
    return (
        logging.DEBUG if os.environ.get("FLASK_ENV") == "development" else logging.INFO
    )


def _build_formatter(log_format: str):
    if str(log_format).lower() == "json":
        return CustomJsonFormatter("%(timestamp)s %(level)s %(name)s %(message)s")
    return _RedactedTextFormatter()


def _configure_root_handlers(
    *,
    log_level: int,
    log_format: str,
    log_file: str,
    preserve_existing: bool = False,
) -> None:
    log_aggregation_host = os.environ.get("LOG_AGGREGATION_HOST")
    if log_aggregation_host:
        log_aggregation_host = require_loopback_host(log_aggregation_host)
    log_parent = os.path.dirname(os.path.abspath(log_file))
    os.makedirs(log_parent, exist_ok=True)

    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    if preserve_existing:
        for existing_handler in list(root_logger.handlers):
            if getattr(existing_handler, "_dle_managed_handler", False):
                root_logger.removeHandler(existing_handler)
                existing_handler.close()
    else:
        root_logger.handlers = []

    formatter = _build_formatter(log_format)

    console_handler = logging.StreamHandler(sys.stdout)
    cast(Any, console_handler)._dle_managed_handler = True
    console_handler.setLevel(log_level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    if os.environ.get("FLASK_ENV") != "development":
        file_handler = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
        )
        cast(Any, file_handler)._dle_managed_handler = True
        file_handler.setLevel(log_level)
        file_handler.setFormatter(formatter)
        root_logger.addHandler(file_handler)

    if log_aggregation_host:
        log_aggregation_port = int(os.environ.get("LOG_AGGREGATION_PORT", 514))
        log_aggregation_protocol = os.environ.get(
            "LOG_AGGREGATION_PROTOCOL", "udp"
        ).lower()
        sock_type = (
            socket.SOCK_DGRAM
            if log_aggregation_protocol == "udp"
            else socket.SOCK_STREAM
        )

        syslog_handler = logging.handlers.SysLogHandler(
            address=(log_aggregation_host, log_aggregation_port),
            socktype=sock_type,
        )
        cast(Any, syslog_handler)._dle_managed_handler = True
        syslog_handler.setLevel(log_level)
        syslog_handler.setFormatter(formatter)
        root_logger.addHandler(syslog_handler)


def configure_structured_logging(
    app: Flask, *, preserve_existing_handlers: bool = False
) -> None:
    """
    Configure structured JSON logging for the application.

    Supports:
    - Console output (development)
    - File output (production)
    - JSON format for log aggregation
    """
    log_level = _resolve_log_level()
    log_format = app.config.get("LOG_FORMAT") or os.environ.get("LOG_FORMAT", "json")
    log_file = app.config.get("LOG_FILE") or os.environ.get("LOG_FILE", "logs/app.log")
    _configure_root_handlers(
        log_level=log_level,
        log_format=log_format,
        log_file=log_file,
        preserve_existing=preserve_existing_handlers,
    )
    formatter = _build_formatter(log_format)
    security_log_file = app.config.get("SECURITY_LOG_FILE", "logs/security.log")
    audit_log_file = app.config.get("AUDIT_LOG_FILE", "logs/audit.log")
    os.makedirs(os.path.dirname(os.path.abspath(security_log_file)), exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(audit_log_file)), exist_ok=True)

    # Security log (separate file)
    security_logger = logging.getLogger("security")
    for existing_handler in list(security_logger.handlers):
        if getattr(existing_handler, "_dle_managed_handler", False):
            security_logger.removeHandler(existing_handler)
            existing_handler.close()
    security_handler = logging.handlers.RotatingFileHandler(
        security_log_file, maxBytes=10 * 1024 * 1024, backupCount=10
    )
    cast(Any, security_handler)._dle_managed_handler = True
    security_handler.setFormatter(formatter)
    security_logger.addHandler(security_handler)

    # Audit log (separate file)
    audit_logger = logging.getLogger("audit")
    for existing_handler in list(audit_logger.handlers):
        if getattr(existing_handler, "_dle_managed_handler", False):
            audit_logger.removeHandler(existing_handler)
            existing_handler.close()
    audit_handler = logging.handlers.RotatingFileHandler(
        audit_log_file,
        maxBytes=10 * 1024 * 1024,
        backupCount=30,  # Keep more audit logs
    )
    cast(Any, audit_handler)._dle_managed_handler = True
    audit_handler.setFormatter(formatter)
    audit_logger.addHandler(audit_handler)

    app.logger.info(
        "Structured logging configured",
        extra={"log_level": logging.getLevelName(log_level), "log_format": log_format},
    )


def configure_service_logging(service_name: str) -> logging.Logger:
    """
    Configure structured logging for non-Flask service entrypoints.
    """
    log_level = _resolve_log_level()
    log_format = os.environ.get("LOG_FORMAT", "json")
    log_file = os.environ.get("LOG_FILE", f"logs/{service_name}.log")
    _configure_root_handlers(
        log_level=log_level, log_format=log_format, log_file=log_file
    )

    logger = logging.getLogger(service_name)
    logger.info(
        "Structured service logging configured",
        extra={
            "service_name": service_name,
            "log_level": logging.getLevelName(log_level),
            "log_format": log_format,
        },
    )
    return logger


# Import for rotating file handler
import logging.handlers
