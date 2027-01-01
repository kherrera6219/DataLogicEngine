"""
PII Redaction Middleware
-----------------------
Automatically detects and redacts Personally Identifiable Information (PII)
from user inputs and LLM outputs to prevent data leakage.
"""

import logging
import re
from typing import Any, Dict, List, Tuple

logger = logging.getLogger(__name__)


class PIIRedactionError(RuntimeError):
    """Raised when PII redaction fails so callers never receive raw text."""


class PIIRedactor:
    """
    Detects and redacts PII using regex patterns and heuristics.
    """

    def __init__(self, max_text_length: int = 1000000):
        # Regex patterns for common PII (non-capturing groups only).
        self.patterns = {
            "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
            "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
            "phone": r"(?<!\w)(?:\+\d{1,2}\s?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b",
            "credit_card": r"\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b",
            "ip_address": r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b",
        }

        self.max_text_length = max_text_length
        self.redaction_count = 0
        logger.info("PIIRedactor initialized (max text length: %s)", max_text_length)

    def redact_text(
        self, text: str, preserve_format: bool = True
    ) -> Tuple[str, List[str]]:
        """
        Redact PII from text with input validation.

        Args:
            text: Input text to redact
            preserve_format: Whether to preserve PII type in redaction

        Returns:
            Tuple of (redacted_text, list_of_pii_types_found)

        Raises:
            ValueError: If input validation fails
            PIIRedactionError: If redaction fails (fail-closed)
        """
        # Input validation
        if not isinstance(text, str):
            raise ValueError("Input must be a string")

        if len(text) > self.max_text_length:
            raise ValueError(
                f"Text exceeds maximum length of {self.max_text_length} characters"
            )

        try:
            redacted = text
            pii_found: list[str] = []

            for pii_type, pattern in self.patterns.items():
                replacement = (
                    f"[REDACTED_{pii_type.upper()}]"
                    if preserve_format
                    else "[REDACTED]"
                )
                matched = False

                def _replace(_match: re.Match[str], repl: str = replacement) -> str:
                    nonlocal matched
                    matched = True
                    return repl

                redacted = re.sub(pattern, _replace, redacted)
                if matched:
                    pii_found.append(pii_type)

            if pii_found:
                self.redaction_count += len(pii_found)
                logger.warning(
                    "Redacted PII types: %s (total redactions: %s)",
                    pii_found,
                    self.redaction_count,
                )

            return redacted, pii_found
        except PIIRedactionError:
            raise
        except Exception as exc:
            logger.error("PII redaction failed: %s", type(exc).__name__, exc_info=True)
            raise PIIRedactionError("PII redaction failed") from exc

    def redact_dict(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Recursively redact PII from dictionary values.
        """
        redacted_data: dict[str, Any] = {}
        for key, value in data.items():
            if isinstance(value, str):
                redacted_data[key], _ = self.redact_text(value)
            elif isinstance(value, dict):
                redacted_data[key] = self.redact_dict(value)
            elif isinstance(value, list):
                redacted_data[key] = [
                    self.redact_text(item)[0] if isinstance(item, str) else item
                    for item in value
                ]
            else:
                redacted_data[key] = value
        return redacted_data


# Global Instance
pii_redactor = PIIRedactor()


def pii_redaction_middleware(request_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Flask/FastAPI middleware to redact PII from incoming requests.
    """
    return pii_redactor.redact_dict(request_data)
