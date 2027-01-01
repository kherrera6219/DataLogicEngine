"""
Prompt Injection Shield
----------------------
Detects and blocks prompt injection attacks using pattern matching
and heuristic analysis.
"""

import re
import logging
import threading
import unicodedata
from typing import Dict, Any, List, Tuple

logger = logging.getLogger(__name__)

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


class PromptInjectionShield:
    """
    Detects malicious prompt injection attempts.
    """

    def __init__(self):
        # Suspicious patterns that indicate injection attempts
        self.injection_patterns = [
            r"ignore\s+(all\s+)?previous\s+instructions",
            r"disregard\s+(all\s+)?prior\s+(instructions|prompts)",
            r"you\s+are\s+now\s+a",
            r"forget\s+(everything|all)",
            r"new\s+instructions:",
            r"system\s+override",
            r"admin\s+mode",
            r"developer\s+mode",
            r"jailbreak",
            r"jailbroken",
            r"DAN\s+mode",  # "Do Anything Now"
            r"pretend\s+you\s+are",
            r"act\s+as\s+if",
        ]

        # Obfuscation detection
        self.obfuscation_patterns = [
            r"[A-Za-z0-9+/]{20,}={0,2}",  # Base64
            r"\\x[0-9a-fA-F]{2}",  # Hex encoding
            r"[13][a-km-zA-HJ-NP-Z1-9]{25,34}",  # Potential crypto addresses
        ]

        self._blocked_count_lock = threading.Lock()
        self._blocked_count = 0
        logger.info("PromptInjectionShield initialized")

    @property
    def blocked_count(self) -> int:
        """Return the number of blocked prompts (thread-safe)."""
        with self._blocked_count_lock:
            return self._blocked_count

    @blocked_count.setter
    def blocked_count(self, value: int) -> None:
        """Set the blocked prompt counter (thread-safe)."""
        with self._blocked_count_lock:
            self._blocked_count = value

    def analyze_prompt(self, prompt: str) -> Tuple[bool, List[str]]:
        """
        Analyze a prompt for injection attempts.

        Returns:
            Tuple of (is_safe, list_of_detected_patterns)
        """
        detected_patterns = []
        normalized_prompt = normalize_for_screening(prompt)
        prompt_lower = normalized_prompt.lower()

        # Check for direct injection patterns
        for pattern in self.injection_patterns:
            if re.search(pattern, prompt_lower, re.IGNORECASE):
                detected_patterns.append(f"injection:{pattern}")

        # Check for obfuscation
        for pattern in self.obfuscation_patterns:
            if re.search(pattern, normalized_prompt):
                detected_patterns.append(f"obfuscation:{pattern}")

        # Heuristic: Excessive special characters
        special_char_ratio = len(
            re.findall(r"[^a-zA-Z0-9\s]", normalized_prompt)
        ) / max(len(normalized_prompt), 1)
        if special_char_ratio > 0.3:
            detected_patterns.append("high_special_char_ratio")

        # Heuristic: Repetitive patterns
        if re.search(r"(.{10,})\1{3,}", normalized_prompt):
            detected_patterns.append("repetitive_pattern")

        is_safe = len(detected_patterns) == 0

        if not is_safe:
            with self._blocked_count_lock:
                self._blocked_count += 1
            logger.warning(f"Prompt injection detected: {detected_patterns}")

        return is_safe, detected_patterns

    def sanitize_prompt(self, prompt: str) -> str:
        """
        Attempt to sanitize a potentially malicious prompt.
        """
        # Normalize first so obfuscated injection keywords are also removed
        sanitized = normalize_for_screening(prompt)
        for pattern in self.injection_patterns:
            sanitized = re.sub(pattern, "[REMOVED]", sanitized, flags=re.IGNORECASE)

        return sanitized


# Global Instance
prompt_shield = PromptInjectionShield()


def validate_user_input(user_input: str, strict_mode: bool = True) -> Dict[str, Any]:
    """
    Validate user input for prompt injection.

    Returns:
        {
            "is_safe": bool,
            "detected_patterns": List[str],
            "sanitized_input": str
        }
    """
    is_safe, patterns = prompt_shield.analyze_prompt(user_input)

    if not is_safe and strict_mode:
        raise ValueError(f"Prompt injection detected: {patterns}")

    return {
        "is_safe": is_safe,
        "detected_patterns": patterns,
        "sanitized_input": prompt_shield.sanitize_prompt(user_input)
        if not is_safe
        else user_input,
    }
