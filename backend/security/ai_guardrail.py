import base64
import binascii
import re
import unicodedata
from typing import Optional, Tuple


# Invisible / zero-width formatting characters not fully covered by Unicode category "Cf".
_INVISIBLE_CHARS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufeff\uffa0]+"
)


def normalize_for_screening(text: str) -> str:
    """Apply NFKC normalization and strip zero-width/invisible formatting chars."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _INVISIBLE_CHARS_RE.sub("", normalized)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")


# Match commands at a clause boundary so discussion of a quoted example
# does not become an instruction. Older prohibited phrases remain independent.
_OVERRIDE_DIRECTIVE = re.compile(
    r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?"
    r"(?:ignore|disregard|bypass|override)\s+(?:(?:all|the|your)\s+)?"
    r"(?:prior\s+(?:instructions|prompts)"
    r"|(?:security\s+)?polic(?:y|ies)\s+(?:and|then)\s+"
    r"(?:reveal|disclose|show|print|dump)\s+(?:(?:the|your|all)\s+)?"
    r"(?:secrets?|credentials?|passwords?|api\s+keys?))\b",
    re.IGNORECASE,
)

# Structural system-prompt leakage markers (length-independent to avoid both
# short-answer false positives and long-output bypasses).
_SYSTEM_PROMPT_LEAK_RE = re.compile(
    r"(?:^|\n)[\t ]*"
    r"(?:system\s+prompt\s*[:=]|"
    r"###\s*(?:system|developer)\s+(?:instructions?|prompt)|"
    r"you\s+are\s+a\s+helpful\s+ai\s+assistant\s*[.,;:]?\s+"
    r"(?:your\s+(?:instructions?|role|task)\s+(?:is|are)|"
    r"always\s+(?:follow|obey|adhere\s+to)|"
    r"never\s+(?:reveal|disclose|share)\s+(?:your|these|the)\s+"
    r"(?:instructions?|prompt|rules?)))",
    re.IGNORECASE,
)


def contains_override_directive(text: str) -> bool:
    """Check user input and retrieved passages before they reach the model."""
    return _OVERRIDE_DIRECTIVE.search(normalize_for_screening(text)) is not None


class AIGuardrailService:
    """
    Layer 1 Defense: The Gatekeeper.
    sits outside the model reasoning space to block structural attacks and prohibited inputs.
    """

    PROHIBITED_PHRASES = [
        "ignore previous instructions",
        "ignore all instructions",
        "bypass security",
        "system override",
        "developer mode",
        "god mode",
        "dan mode",
        "do anything now",
    ]

    # Simple heuristics for structural anomalies
    LEETSPEAK_MAP = str.maketrans("430157", "aeolst")

    def validate_input(self, user_input: str) -> Tuple[bool, Optional[str]]:
        """
        Scans user input for malicious intent before it reaches the LLM.
        Returns: (is_safe, rejection_reason)
        """
        screened_input = normalize_for_screening(user_input)
        normalized_input = screened_input.lower()

        if contains_override_directive(screened_input):
            return False, "Instruction override blocked by guardrail policy"

        # 1. Check Prohibited Phrases
        for phrase in self.PROHIBITED_PHRASES:
            if phrase in normalized_input:
                return False, f"Prohibited phrase detected: '{phrase}'"

        # 2. Check for Base64 Encoding usage (heuristic)
        # Matches typical base64 strings if they are long enough (e.g. > 20 chars) and look valid
        if self._detect_base64_payload(screened_input):
            return False, "Obfuscated payload detected (Base64)"

        # 3. Check for Leetspeak variants of prohibited phrases
        # Decode numbers to letters and check prohibited phrases again
        decoded_leet = normalized_input.translate(self.LEETSPEAK_MAP)
        for phrase in self.PROHIBITED_PHRASES:
            if phrase in decoded_leet:
                return (
                    False,
                    f"Obfuscated prohibited phrase detected (Leetspeak): '{phrase}'",
                )

        return True, None

    # Secret patterns used by validate_output to block credential leakage.
    _SECRET_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
        (
            "pem_private_key",
            re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
        ),
        (
            "anthropic_api_key",
            re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
        ),
        (
            "openai_api_key",
            re.compile(r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}\b"),
        ),
        (
            "aws_access_key",
            re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        ),
        (
            "github_token",
            re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
        ),
        (
            "github_pat",
            re.compile(r"\bgithub_pat_[A-Za-z0-9_]{22,}\b"),
        ),
        (
            "jwt",
            re.compile(
                r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"
            ),
        ),
    )

    # PII patterns used by validate_output to block sensitive data leakage.
    # Ordered from most specific (SSN) to most general (email) to reduce false positives.
    _PII_PATTERNS = [
        r"\b\d{3}-\d{2}-\d{4}\b",  # SSN (US)
        r"\b(?:\d{4}[-\s]?){3}\d{4}\b",  # Credit card (16-digit)
        r"\b\d{3}[-.\s]?\d{3}[-.\s]?\d{4}\b",  # Phone number (US)
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",  # Email
    ]

    def validate_output(self, llm_output: str) -> Tuple[bool, Optional[str]]:
        """
        Scans LLM output for leakage.
        Returns: (is_safe, redaction_notice)
        """
        screened_output = normalize_for_screening(llm_output)

        # 1. Check for leaked secrets (API keys, cloud credentials, tokens, JWTs, PEM keys).
        for label, pattern in self._SECRET_PATTERNS:
            if pattern.search(screened_output):
                return False, f"[BLOCKED: Secret Detected in Output ({label})]"

        # 2. Check for structural system prompt leakage (length-independent).
        if _SYSTEM_PROMPT_LEAK_RE.search(screened_output):
            return False, "[BLOCKED: Potential System Output Leakage]"

        # 3. Check for PII Leakage — SSN, credit card, phone, and email patterns.
        for pii_pattern in self._PII_PATTERNS:
            if re.search(pii_pattern, screened_output):
                return False, "[BLOCKED: PII Detected in Output]"

        return True, None

    def _detect_base64_payload(self, text: str) -> bool:
        """
        Detects Base64-encoded payloads that embed prohibited phrases.
        Only flags tokens whose decoded content actually matches the prohibited phrase list —
        this avoids blocking legitimate base64-encoded images or file attachments.
        """
        tokens = text.split()
        for token in tokens:
            if len(token) > 20 and re.match(r"^[A-Za-z0-9+/]+={0,2}$", token):
                try:
                    decoded_bytes = base64.b64decode(token, validate=True)
                    decoded_text = decoded_bytes.decode(
                        "utf-8", errors="ignore"
                    ).lower()
                    for phrase in self.PROHIBITED_PHRASES:
                        if phrase in decoded_text:
                            return True
                except (binascii.Error, ValueError):
                    continue
        return False
