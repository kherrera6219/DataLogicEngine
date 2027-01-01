"""Process-local correlation/run context for requests and background tasks."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
import hashlib
import re
import secrets
from typing import Iterator, TypeGuard
import uuid

_CORRELATION_ID: ContextVar[str] = ContextVar("dle_correlation_id", default="startup")
_JOB_ID: ContextVar[str | None] = ContextVar("dle_job_id", default=None)
_RUN_ID: ContextVar[str | None] = ContextVar("dle_run_id", default=None)
_TRACE_ID: ContextVar[str | None] = ContextVar("dle_trace_id", default=None)
_SPAN_ID: ContextVar[str | None] = ContextVar("dle_span_id", default=None)
_PARENT_SPAN_ID: ContextVar[str | None] = ContextVar("dle_parent_span_id", default=None)
_TRACE_FLAGS: ContextVar[str] = ContextVar("dle_trace_flags", default="01")

_W3C_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
_W3C_TRACE_ID_RE = re.compile(r"^[0-9a-f]{32}$")
_W3C_SPAN_ID_RE = re.compile(r"^[0-9a-f]{16}$")
_W3C_FLAGS_RE = re.compile(r"^[0-9a-f]{2}$")
_ZERO_TRACE_ID = "0" * 32
_ZERO_SPAN_ID = "0" * 16


def current_correlation_id() -> str:
    return _CORRELATION_ID.get()


def current_job_id() -> str | None:
    return _JOB_ID.get()


def current_run_id() -> str | None:
    return _RUN_ID.get()


def current_trace_id() -> str | None:
    return _TRACE_ID.get()


def current_span_id() -> str | None:
    return _SPAN_ID.get()


def current_parent_span_id() -> str | None:
    return _PARENT_SPAN_ID.get()


def current_trace_flags() -> str:
    return _TRACE_FLAGS.get()


def is_valid_trace_id(value: str | None) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and bool(_W3C_TRACE_ID_RE.fullmatch(value))
        and value != _ZERO_TRACE_ID
    )


def is_valid_span_id(value: str | None) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and bool(_W3C_SPAN_ID_RE.fullmatch(value))
        and value != _ZERO_SPAN_ID
    )


def generate_trace_id() -> str:
    candidate = secrets.token_hex(16)
    return candidate if candidate != _ZERO_TRACE_ID else ("0" * 31 + "1")


def generate_span_id() -> str:
    candidate = secrets.token_hex(8)
    return candidate if candidate != _ZERO_SPAN_ID else ("0" * 15 + "1")


def trace_id_from_run_id(run_id: str) -> str:
    """Deterministically map a run ID / UUID to a valid non-zero W3C trace ID."""
    text = str(run_id or "").strip()
    try:
        candidate = uuid.UUID(text).hex
    except (TypeError, ValueError, AttributeError):
        candidate = hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]
    return candidate if is_valid_trace_id(candidate) else generate_trace_id()


def span_id_from_seed(seed: str) -> str:
    """Deterministically derive a valid non-zero 16-hex W3C span ID."""
    candidate = hashlib.sha256(str(seed or "").encode("utf-8")).hexdigest()[:16]
    return candidate if is_valid_span_id(candidate) else generate_span_id()


def parse_traceparent(header: str | None) -> tuple[str, str, str] | None:
    """Parse a strict W3C traceparent header locally (zero network egress)."""
    if not isinstance(header, str):
        return None
    match = _W3C_TRACEPARENT_RE.fullmatch(header.strip())
    if not match:
        return None
    trace_id, parent_span_id, flags = match.groups()
    if trace_id == _ZERO_TRACE_ID or parent_span_id == _ZERO_SPAN_ID:
        return None
    return trace_id, parent_span_id, flags


def format_traceparent(trace_id: str, span_id: str, flags: str = "01") -> str:
    """Format a validated W3C traceparent header value."""
    if not is_valid_trace_id(trace_id):
        raise ValueError("invalid_w3c_trace_id")
    if not is_valid_span_id(span_id):
        raise ValueError("invalid_w3c_span_id")
    normalized_flags = flags if _W3C_FLAGS_RE.fullmatch(flags or "") else "01"
    return f"00-{trace_id}-{span_id}-{normalized_flags}"


def current_trace_context() -> dict[str, str | None]:
    """Return the active local W3C trace fields (never triggers egress)."""
    trace_id = _TRACE_ID.get()
    span_id = _SPAN_ID.get()
    parent_span_id = _PARENT_SPAN_ID.get()
    traceparent = (
        format_traceparent(trace_id, span_id, _TRACE_FLAGS.get())
        if is_valid_trace_id(trace_id) and is_valid_span_id(span_id)
        else None
    )
    return {
        "trace_id": trace_id,
        "span_id": span_id,
        "parent_span_id": parent_span_id,
        "traceparent": traceparent,
    }


def bind_correlation_id(correlation_id: str) -> Token[str]:
    if not correlation_id:
        raise ValueError("correlation_id_required")
    return _CORRELATION_ID.set(correlation_id)


def reset_correlation_id(token: Token[str]) -> None:
    _CORRELATION_ID.reset(token)


def correlation_headers() -> dict[str, str]:
    correlation_id = current_correlation_id()
    headers = {
        "X-Correlation-ID": correlation_id,
        "X-Request-ID": correlation_id,
    }
    trace_id = _TRACE_ID.get()
    span_id = _SPAN_ID.get()
    if (
        trace_id is not None
        and span_id is not None
        and is_valid_trace_id(trace_id)
        and is_valid_span_id(span_id)
    ):
        headers["traceparent"] = format_traceparent(
            trace_id, span_id, _TRACE_FLAGS.get()
        )
    return headers


@contextmanager
def bound_trace_span(
    *,
    trace_id: str | None = None,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    trace_flags: str | None = None,
) -> Iterator[dict[str, str | None]]:
    """Bind a local-only W3C (trace_id, span_id, parent_span_id) span context."""
    active_trace_id = (
        trace_id
        if is_valid_trace_id(trace_id)
        else (_TRACE_ID.get() if is_valid_trace_id(_TRACE_ID.get()) else None)
    )
    if active_trace_id is None:
        active_trace_id = generate_trace_id()
    active_parent = (
        parent_span_id
        if is_valid_span_id(parent_span_id)
        else (
            _SPAN_ID.get()
            if is_valid_span_id(_SPAN_ID.get())
            else (
                _PARENT_SPAN_ID.get()
                if is_valid_span_id(_PARENT_SPAN_ID.get())
                else None
            )
        )
    )
    active_span_id = span_id if is_valid_span_id(span_id) else generate_span_id()
    active_flags = (
        trace_flags
        if isinstance(trace_flags, str) and _W3C_FLAGS_RE.fullmatch(trace_flags)
        else _TRACE_FLAGS.get()
    )
    trace_token = _TRACE_ID.set(active_trace_id)
    span_token = _SPAN_ID.set(active_span_id)
    parent_token = _PARENT_SPAN_ID.set(active_parent)
    flags_token = _TRACE_FLAGS.set(active_flags)
    try:
        yield {
            "trace_id": active_trace_id,
            "span_id": active_span_id,
            "parent_span_id": active_parent,
            "traceparent": format_traceparent(
                active_trace_id, active_span_id, active_flags
            ),
        }
    finally:
        _TRACE_FLAGS.reset(flags_token)
        _PARENT_SPAN_ID.reset(parent_token)
        _SPAN_ID.reset(span_token)
        _TRACE_ID.reset(trace_token)


@contextmanager
def bound_observation_context(
    correlation_id: str,
    *,
    run_id: str | None = None,
    job_id: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
    parent_span_id: str | None = None,
    trace_flags: str | None = None,
) -> Iterator[None]:
    correlation_token = _CORRELATION_ID.set(correlation_id)
    run_token = _RUN_ID.set(run_id)
    job_token = _JOB_ID.set(job_id)
    trace_token: Token[str | None] | None = None
    span_token: Token[str | None] | None = None
    parent_token: Token[str | None] | None = None
    flags_token: Token[str] | None = None
    if trace_id is not None:
        if not is_valid_trace_id(trace_id):
            raise ValueError("invalid_w3c_trace_id")
        trace_token = _TRACE_ID.set(trace_id)
    if span_id is not None:
        if not is_valid_span_id(span_id):
            raise ValueError("invalid_w3c_span_id")
        span_token = _SPAN_ID.set(span_id)
    if parent_span_id is not None:
        if not is_valid_span_id(parent_span_id):
            raise ValueError("invalid_w3c_span_id")
        parent_token = _PARENT_SPAN_ID.set(parent_span_id)
    if trace_flags is not None:
        if not _W3C_FLAGS_RE.fullmatch(trace_flags):
            raise ValueError("invalid_w3c_trace_flags")
        flags_token = _TRACE_FLAGS.set(trace_flags)
    try:
        yield
    finally:
        if flags_token is not None:
            _TRACE_FLAGS.reset(flags_token)
        if parent_token is not None:
            _PARENT_SPAN_ID.reset(parent_token)
        if span_token is not None:
            _SPAN_ID.reset(span_token)
        if trace_token is not None:
            _TRACE_ID.reset(trace_token)
        _JOB_ID.reset(job_token)
        _RUN_ID.reset(run_token)
        _CORRELATION_ID.reset(correlation_token)


__all__ = [
    "bind_correlation_id",
    "bound_observation_context",
    "bound_trace_span",
    "correlation_headers",
    "current_correlation_id",
    "current_job_id",
    "current_parent_span_id",
    "current_run_id",
    "current_span_id",
    "current_trace_context",
    "current_trace_flags",
    "current_trace_id",
    "format_traceparent",
    "generate_span_id",
    "generate_trace_id",
    "is_valid_span_id",
    "is_valid_trace_id",
    "parse_traceparent",
    "reset_correlation_id",
    "span_id_from_seed",
    "trace_id_from_run_id",
]
