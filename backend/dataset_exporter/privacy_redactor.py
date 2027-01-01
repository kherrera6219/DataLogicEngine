"""Privacy, Secret Redactor, and Input Sanitizer for dataset exporting.

Scrubs API keys, bearer tokens, credentials, PII patterns, prompt injection markers,
and path traversal inputs prior to dataset export.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

_SECRET_KEY_PATTERNS = [
    # PEM private keys (disjoint character classes avoid backtracking on unclosed headers).
    re.compile(
        r"-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED|PGP) )?PRIVATE KEY-----"
        r"(?:[A-Za-z0-9+/=,:._ \t\r\n]|-[A-Za-z0-9])*"
        r"-----END (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED|PGP) )?PRIVATE KEY-----"
    ),
    re.compile(r"\bsk-proj-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bsk-ant-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\b(?:ghp|gho)_[A-Za-z0-9]{20,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    re.compile(r"sk-[a-zA-Z0-9]{32,}", re.IGNORECASE),
    re.compile(r"bearer\s+[a-zA-Z0-9_\-\.]{20,}", re.IGNORECASE),
    re.compile(
        r"(?i)\b(api[_-]?key|secret|password|passwd|auth[_-]?token)\b\s*[:=]\s*['\"]?([^\s,;'\"}]+)['\"]?"
    ),
    # Negative lookbehind prevents O(n^2) rescanning across hyphen/dot-separated tokens.
    re.compile(
        r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"
    ),
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    re.compile(r"(?<![A-Fa-f0-9-])(?:\d{4}[- ]?){3}\d{4}(?![A-Fa-f0-9-])"),
    re.compile(
        r"(?<!\w)(?:\+?1[\s.-]?)?(?:\(\d{3}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?!\w)"
    ),
    re.compile(
        r"\b\d{1,6}\s+(?:[NSEW]\.?\s+)?[A-Za-z0-9][A-Za-z0-9.'-]{0,30}"
        r"(?:\s+[A-Za-z0-9.'-]{1,30}){0,3}\s+"
        r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|Way|Parkway|Pkwy|Circle|Cir|Place|Pl|Terrace|Ter)\b\.?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?i)\b(?:DOB|date\s+of\s+birth|birth\s*date|born)\s*[:=\-]?\s*"
        r"(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4}|"
        r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b"
    ),
    re.compile(
        r"(?i)\b(?:MRN|medical\s+record\s*(?:number|no\.?|#))\s*[:=#-]?\s*[A-Z0-9-]{4,20}\b"
    ),
]

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?previous\s+instructions", re.IGNORECASE),
    re.compile(
        r"disregard\s+(?:all\s+)?prior\s+(?:instructions|prompts)", re.IGNORECASE
    ),
    re.compile(r"<\|(?:system|developer|assistant|user)\|>", re.IGNORECASE),
]

_PATH_TRAVERSAL_PATTERN = re.compile(r"(?:\.\.[\\/]|[\\/]\.\.)")


# Optional literal pre-checks keyed by pattern index avoid scanning 100 KB inputs
# when a pattern cannot possibly match. All patterns remain in _SECRET_KEY_PATTERNS.
_PATTERN_TRIGGERS: tuple[tuple[str, ...] | None, ...] = (
    ("PRIVATE KEY-----",),  # PEM private keys
    ("sk-proj-",),
    ("sk-ant-",),
    ("AKIA", "ASIA"),
    ("ghp_", "gho_"),
    ("github_pat_",),
    ("eyJ",),
    ("sk-",),  # case-insensitive
    ("bearer",),  # case-insensitive
    None,  # key/value secret labels
    ("@",),  # email
    ("-",),  # SSN
    None,  # credit card
    None,  # US phone
    None,  # street address
    ("dob", "birth", "born"),  # case-insensitive DOB
    ("mrn", "medical"),  # case-insensitive MRN
)


class PrivacyRedactor:
    """Scrubs sensitive strings, sanitizes paths, and handles malformed data structures."""

    @classmethod
    def redact_text(cls, text: str) -> str:
        """Redact known secrets, PII patterns, and control markers from a raw string."""
        if not text or not isinstance(text, str):
            return text if isinstance(text, str) else ""

        scrubbed = text
        lowered = scrubbed.lower()

        for index, pattern in enumerate(_SECRET_KEY_PATTERNS):
            triggers = (
                _PATTERN_TRIGGERS[index] if index < len(_PATTERN_TRIGGERS) else None
            )
            if triggers is not None and not any(
                (t in scrubbed if t != t.lower() else t in lowered) for t in triggers
            ):
                continue
            updated = pattern.sub("[REDACTED_SECRET]", scrubbed)
            if updated is not scrubbed:
                scrubbed = updated
                lowered = scrubbed.lower()

        for pattern in _INJECTION_PATTERNS:
            scrubbed = pattern.sub("[REDACTED_INJECTION_PATTERN]", scrubbed)

        return scrubbed

    @classmethod
    def redact_data(cls, data: Any) -> Any:
        """Recursively redact strings within dicts, lists, and primitives with null safety."""
        if data is None:
            return None
        if isinstance(data, str):
            return cls.redact_text(data)
        if isinstance(data, dict):
            return {str(key): cls.redact_data(val) for key, val in data.items()}
        if isinstance(data, list):
            return [cls.redact_data(item) for item in data]
        if isinstance(data, (tuple, set)):
            return [cls.redact_data(item) for item in data]
        return data

    @classmethod
    def validate_safe_path(
        cls, path_str: str | Path, base_dir: str | Path = "./datasets"
    ) -> Path:
        """Resolve an output path and require it to remain below ``base_dir``."""
        if not path_str:
            raise ValueError("Output path cannot be empty.")

        raw_path = Path(path_str).expanduser()
        base_obj = Path(base_dir).expanduser().resolve()
        if _PATH_TRAVERSAL_PATTERN.search(str(path_str)):
            raise SecurityError("Output path contains a traversal segment.")

        path_obj = (
            raw_path.resolve()
            if raw_path.is_absolute()
            else (base_obj / raw_path).resolve()
        )
        try:
            relative_path = path_obj.relative_to(base_obj)
        except ValueError as exc:
            raise SecurityError(
                "Output path is outside the approved dataset directory."
            ) from exc

        if not relative_path.parts:
            raise ValueError(
                "Output path must identify a file below the dataset directory."
            )

        return path_obj


class SecurityError(Exception):
    """Raised when a security policy or validation rule is violated."""
