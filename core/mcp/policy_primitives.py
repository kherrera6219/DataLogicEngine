"""Shared MCP policy constants and redaction helpers with no backend dependency."""

from __future__ import annotations

import re

SUPPORTED_MCP_PROTOCOL_VERSION = "2025-11-25"

_SECRET_VALUE_PATTERNS = (
    re.compile(
        r"(?i)\b([a-z0-9_-]*(?:api[_-]?key|token|secret|password|credential))\s*[:=]\s*([^\s,;]+)"
    ),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._~+/-]+=*"),
)


def redact_sensitive_text(text: str) -> str:
    """Redact common secret assignments and bearer tokens from connector text."""
    redacted = text
    for pattern in _SECRET_VALUE_PATTERNS:
        if pattern.groups >= 2:
            redacted = pattern.sub(
                lambda match: f"{match.group(1)}=[REDACTED]", redacted
            )
        else:
            redacted = pattern.sub("Bearer [REDACTED]", redacted)
    return redacted
