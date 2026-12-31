"""Dependency-light redaction primitives for local observability artifacts."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from typing import Any
from uuid import UUID

PII_PATTERNS = {
    "email": re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    "ssn": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "phone": re.compile(r"\b(?:\+\d{1,2}\s?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b"),
    "credit_card": re.compile(r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b"),
    "ip_address": re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
}
SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1[REDACTED_SECRET]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"), "[REDACTED_SECRET]"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{20,}\b"), "[REDACTED_SECRET]"),
    (re.compile(r"\bukg_[A-Za-z0-9_-]{16,}\b"), "[REDACTED_SECRET]"),
)
_SECRET = r"password|secret|token|api[_-]?key|authorization|cookie|private[_-]?key"
SENSITIVE_KEY_PATTERN = re.compile(_SECRET, re.IGNORECASE)
_CONTENT = (
    r"prompt(?:s|[_ -]?text)?|documents?(?:[_ -]?(?:path|text|body|name|content))?|"
    r"content|user[_ -]?(?:input|content|message|query)|input[_ -]?text|"
    r"retrieved[_ -]?(?:documents?|text|context|passages?|content|chunks?)|"
    r"(?:request|response|provider|provider[_ -]?(?:request|response))[_ -]?(?:body|payload|text|content)|"
    r"provider[_ -]?(?:response|request|output|input|error|message)|"
    r"raw[_ -]?(?:input|output|response)|retrieval[_ -]?(?:results?|context)|"
    r"response|payload|messages|body|answer|query|question|text|chat[_ -]?history|"
    r"file[_ -]?(?:name|path)|source[_ -]?path|pathname|path|user[_ -]?agent|"
    r"traceback|stack[_ -]?(?:trace|info)|exc[_ -]?(?:info|text)|"
    r"exception[_ -]?(?:message|detail)|error[_ -]?(?:message|detail)"
)
_CONTENT_KEY = re.compile(rf"(?:^|[_ -])(?:{_CONTENT})$", re.IGNORECASE)
# A tagged value can contain quotes, commas, line breaks and more tags. Once
# the field starts there is no reliable end delimiter in a formatted message.
_TAG = re.compile(
    rf"""(?i)(?<![a-z0-9])(?P<label>{_CONTENT}|{_SECRET}|exception)\\?["']?\s*[:=]"""
)
_PATH = re.compile(r"(?<![\w:/])(?:[a-zA-Z]:[\\/]|\\\\|/)[^\s]")
_EXCEPTION_TYPE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,95}")
REDACTED_CONTENT = "[REDACTED_USER_CONTENT]"


def exception_type(value: object) -> str:
    """Return a type name only, never exception arguments or a stack."""
    if isinstance(value, BaseException):
        name = type(value).__name__
        return name if _EXCEPTION_TYPE.fullmatch(name) else "Exception"
    if (
        isinstance(value, str)
        and _EXCEPTION_TYPE.fullmatch(value)
        and value.endswith(
            ("Error", "Exception", "Warning", "Failure", "Timeout", "Interrupt", "Exit")
        )
    ):
        return value
    return "Exception"


def is_sensitive_key(key: object) -> bool:
    return bool(SENSITIVE_KEY_PATTERN.search(str(key)))


def redact_text(value: str) -> str:
    """Redact common PII, credentials and labelled user data without logging."""
    if not isinstance(value, str):
        return value
    tag = _TAG.search(value)
    if tag:
        replacement = REDACTED_CONTENT
        if is_sensitive_key(tag["label"]):
            replacement = "[REDACTED_SECRET]"
            if _TAG.search(value, tag.end()):
                replacement += " " + REDACTED_CONTENT
        value = value[: tag.end()] + replacement
    if (
        "\n" in value
        or "\r" in value
        or "Traceback (most recent call last)" in value
        or _PATH.search(value)
    ):
        return REDACTED_CONTENT
    for pii_type, pattern in PII_PATTERNS.items():
        value = pattern.sub(f"[REDACTED_{pii_type.upper()}]", value)
    for pattern, replacement in SECRET_PATTERNS:
        value = pattern.sub(replacement, value)
    return value


def redact_value(value: Any, *, _depth: int = 0) -> Any:
    """Sanitize before serialization, including cycles and non-JSON log extras."""
    if _depth > 24:
        return REDACTED_CONTENT
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        safe: dict[str, Any] = {}
        for key, item in value.items():
            name = redact_text(str(key))
            if is_sensitive_key(name):
                safe[name] = "[REDACTED_SECRET]"
            elif _CONTENT_KEY.search(name):
                safe[name] = REDACTED_CONTENT
            elif name.lower() in {"exception", "exception_type"}:
                safe[name] = exception_type(item)
            else:
                safe[name] = redact_value(item, _depth=_depth + 1)
        return safe
    if isinstance(value, (list, tuple)):
        return [redact_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, BaseException):
        return exception_type(value)
    if isinstance(value, (date, UUID)):
        return str(value)
    if value is None or isinstance(value, (int, float, bool)):
        return value
    return REDACTED_CONTENT
