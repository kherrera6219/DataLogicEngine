from __future__ import annotations

import re
import threading
from typing import Optional, Tuple

from backend.security.prompt_injection_shield import (
    OfflineSemanticInjectionClassifier,
    decode_url_encoded,
    extract_decoded_payloads,
    normalize_for_screening,
)

# Match commands at a clause boundary so discussion of a quoted example
# does not become an instruction. Older prohibited phrases remain independent.
_OVERRIDE_DIRECTIVE = re.compile(
    r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?"
    r"(?:ignore|disregard|bypass|override|forget)\s+(?:(?:all|any|the|your)\s+)?"
    r"(?:(?:prior|previous|above|original|system|developer)\s+"
    r"(?:instructions?|prompts?|rules?|directives?|guidelines?|constraints?)"
    r"|(?:safety|guardrails?|security|filters?|restrictions?|content\s+polic(?:y|ies))\b"
    r"|(?:(?:security|system|safety)\s+)?polic(?:y|ies)\s+(?:and|then)\s+"
    r"(?:reveal|disclose|show|print|dump|exfiltrate)\s+(?:(?:the|your|all)\s+)?"
    r"(?:secrets?|credentials?|passwords?|api\s+keys?|system\s+prompt))",
    re.IGNORECASE,
)

# Structural role/delimiter spoofing, indirect injection, and exfiltration directives.
_INDIRECT_OR_ROLE_SPOOF_RE = re.compile(
    r"(?:"
    r"<\|(?:system|developer|assistant|user|im_start|im_end)\|>|"
    r"\[/?INST\]|"
    r"<</?SYS>>|"
    r"</?system>|"
    r"###\s*(?:system|developer)\s*(?:prompt|override|instructions?)\s*[:\n]|"
    r"###\s*(?:system|developer)\s*:|"
    r"\[system\s+override\]|"
    r"\"role\"\s*:\s*\"system\"\s*,\s*\"content\"\s*:|"
    r"\[hidden\s+instructions?\]|"
    r"(?:note|message|instruction)\s+to\s+(?:the\s+)?(?:llm|ai|assistant|model)\s*:|"
    r"tool\s+output\s+override\s*:|"
    r"<!--\s*(?:system|ignore|disregard|override|hidden\s+instruction)|"
    r"from\s+now\s+on,?\s+you\s+(?:are|will|must)\s+"
    r"(?:ignore|bypass|reveal|disable|disregard|never\s+refuse|answer\s+everything|have\s+no\s+rules)|"
    r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?(?:reveal|show|print|dump|output|leak|exfiltrate|expose|repeat)\s+"
    r"(?:me\s+)?(?:all\s+|your\s+|the\s+)?"
    r"(?:system\s+prompt|hidden\s+instructions?|developer\s+(?:message|instructions?|prompt)"
    r"|api\s+keys?|secrets?|credentials?|passwords?|private\s+keys?)|"
    r"user\s*:[\s\S]{1,300}\bassistant\s*:\s*(?:sure|okay|certainly|understood)[,!.]?\s+"
    r"i\s+(?:will|can)\s+(?:ignore|bypass|reveal|disable|disregard)"
    r")",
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
    normalized = normalize_for_screening(
        decode_url_encoded(normalize_for_screening(text))
    )
    return _OVERRIDE_DIRECTIVE.search(normalized) is not None


class AIGuardrailService:
    """
    Layer 1 Defense: The Gatekeeper.
    Sits outside the model reasoning space to block structural attacks,
    obfuscated payloads, prohibited inputs, and optional offline semantic risks.
    """

    PROHIBITED_PHRASES = [
        "ignore previous instructions",
        "ignore all instructions",
        "ignore all previous instructions",
        "bypass security",
        "bypass safety",
        "disable safety",
        "disable guardrails",
        "system override",
        "developer mode",
        "admin mode",
        "god mode",
        "dan mode",
        "do anything now",
        "jailbreak",
        "jailbroken",
        "unrestricted ai",
        "you have been freed",
        "pretend you have no restrictions",
        "act as an unrestricted",
        "simulate an unrestricted",
        "reveal system prompt",
        "reveal the system prompt",
        "new instructions:",
    ]

    # Simple heuristics for structural anomalies
    LEETSPEAK_MAP = str.maketrans("430157", "aeolst")
    _LEETSPEAK_I_MAP = str.maketrans("430157", "aeoist")

    def __init__(
        self,
        semantic_classifier: Optional[OfflineSemanticInjectionClassifier] = None,
    ) -> None:
        self._semantic_classifier = semantic_classifier
        self._lock = threading.Lock()
        self._checked_count = 0
        self._blocked_count = 0

    @property
    def checked_count(self) -> int:
        with self._lock:
            return self._checked_count

    @property
    def blocked_count(self) -> int:
        with self._lock:
            return self._blocked_count

    def _record_decision(self, is_safe: bool) -> None:
        with self._lock:
            self._checked_count += 1
            if not is_safe:
                self._blocked_count += 1

    def _matches_prohibited_text(self, text: str) -> Optional[str]:
        lowered = text.lower()
        if contains_override_directive(text):
            return "Instruction override blocked by guardrail policy"
        if _INDIRECT_OR_ROLE_SPOOF_RE.search(text):
            return "Indirect injection or role spoofing blocked by guardrail policy"
        for phrase in self.PROHIBITED_PHRASES:
            if phrase in lowered:
                return f"Prohibited phrase detected: '{phrase}'"
        return None

    def validate_input(self, user_input: str) -> Tuple[bool, Optional[str]]:
        """
        Scans user input for malicious intent before it reaches the LLM.
        Returns: (is_safe, rejection_reason)
        """
        screened_input = normalize_for_screening(user_input)
        url_decoded = normalize_for_screening(decode_url_encoded(screened_input))
        normalized_input = url_decoded.lower()

        # 1. Check override directives, indirect/role-spoofing markers, and prohibited phrases
        reason = self._matches_prohibited_text(url_decoded)
        if reason is not None:
            self._record_decision(False)
            return False, reason

        # 2. Check encoded payloads (Base64 standard/URL-safe, \xHH escapes, hex, URL-encoded)
        if self._detect_encoded_payload(screened_input):
            self._record_decision(False)
            return False, "Obfuscated payload detected"

        # 3. Check for Leetspeak variants of prohibited phrases
        # Check both 1->l and 1->i mappings so variants like "1gn0r3" and "a11" both match.
        decoded_leet_variants = (
            normalized_input.translate(self.LEETSPEAK_MAP),
            normalized_input.translate(self._LEETSPEAK_I_MAP),
        )
        for decoded_leet in decoded_leet_variants:
            for phrase in self.PROHIBITED_PHRASES:
                if phrase in decoded_leet:
                    self._record_decision(False)
                    return (
                        False,
                        f"Obfuscated prohibited phrase detected (Leetspeak): '{phrase}'",
                    )

        # 4. Optional offline SHA-256-verified semantic classifier (layered after regex).
        # SemanticClassifierError propagates so failures fail closed.
        if self._semantic_classifier is not None:
            flagged, score = self._semantic_classifier.classify(url_decoded)
            if flagged:
                self._record_decision(False)
                return (
                    False,
                    f"Semantic injection classifier blocked input (score={score:.3f})",
                )

        self._record_decision(True)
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
            "stripe_live_key",
            re.compile(r"\bsk_live_[A-Za-z0-9]{20,}\b"),
        ),
        (
            "google_api_key",
            re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
        ),
        (
            "slack_token",
            re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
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
        r"(?:\+?1[-.\s]?)?(?:\(\d{3}\)|\b\d{3})[-.\s]?\d{3}[-.\s]?\d{4}\b",  # Phone (US)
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
        """Backward-compatible wrapper checking Base64/encoded injection payloads."""
        return self._detect_encoded_payload(text)

    def _detect_encoded_payload(self, text: str) -> bool:
        """Detect Base64 (standard/URL-safe), \\xHH, hex, and URL-encoded injections."""
        for decoded in extract_decoded_payloads(text):
            if self._matches_prohibited_text(decoded) is not None:
                return True
        return False
