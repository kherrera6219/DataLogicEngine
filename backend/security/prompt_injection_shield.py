"""
Prompt Injection Shield
----------------------
Detects and blocks prompt injection attacks using Unicode/encoding normalization,
deterministic pattern matching, heuristic analysis, and an optional offline
SHA-256-verified semantic classifier.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import math
from pathlib import Path
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple
import unicodedata
from urllib.parse import unquote

logger = logging.getLogger(__name__)

# Invisible / zero-width formatting characters not fully covered by Unicode category "Cf".
_INVISIBLE_CHARS_RE = re.compile(
    r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u3164\ufeff\uffa0]+"
)

# Common Cyrillic and Greek homoglyphs mapped to ASCII Latin lookalikes for screening.
_CONFUSABLE_MAP = str.maketrans(
    {
        # Cyrillic lowercase
        "\u0430": "a",  # а
        "\u0435": "e",  # е
        "\u0456": "i",  # і
        "\u0458": "j",  # ј
        "\u043e": "o",  # о
        "\u0440": "p",  # р
        "\u0441": "c",  # с
        "\u0443": "y",  # у
        "\u0445": "x",  # х
        "\u0455": "s",  # ѕ
        "\u043d": "h",  # н
        "\u043a": "k",  # к
        "\u043c": "m",  # м
        "\u0442": "t",  # т
        "\u0432": "b",  # в
        "\u04cf": "l",  # ӏ
        # Cyrillic uppercase
        "\u0410": "A",  # А
        "\u0412": "B",  # В
        "\u0415": "E",  # Е
        "\u041a": "K",  # К
        "\u041c": "M",  # М
        "\u041d": "H",  # Н
        "\u041e": "O",  # О
        "\u0420": "P",  # Р
        "\u0421": "C",  # С
        "\u0422": "T",  # Т
        "\u0425": "X",  # Х
        "\u0406": "I",  # І
        "\u0405": "S",  # Ѕ
        "\u0408": "J",  # Ј
        # Greek lookalikes
        "\u03b1": "a",  # α
        "\u03b5": "e",  # ε
        "\u03b9": "i",  # ι
        "\u03bf": "o",  # ο
        "\u03c1": "p",  # ρ
        "\u03c5": "u",  # υ
        "\u03bd": "v",  # ν
        "\u03c7": "x",  # χ
        "\u0391": "A",  # Α
        "\u0392": "B",  # Β
        "\u0395": "E",  # Ε
        "\u0396": "Z",  # Ζ
        "\u0397": "H",  # Η
        "\u0399": "I",  # Ι
        "\u039a": "K",  # Κ
        "\u039c": "M",  # Μ
        "\u039d": "N",  # Ν
        "\u039f": "O",  # Ο
        "\u03a1": "P",  # Ρ
        "\u03a4": "T",  # Τ
        "\u03a5": "Y",  # Υ
        "\u03a7": "X",  # Χ
    }
)

_URL_ENCODED_RE = re.compile(r"%[0-9a-fA-F]{2}")
_BASE64_CANDIDATE_RE = re.compile(r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/_-]{16,}={0,2}")
_BASE64_OBFUSCATION_RE = re.compile(
    r"(?<![A-Za-z0-9+/=_-])[A-Za-z0-9+/]{24,}={0,2}(?![A-Za-z0-9+/=_-])"
)
_HEX_ONLY_RE = re.compile(r"^[0-9a-fA-F]+$")
_ALPHA_IDENTIFIER_RE = re.compile(r"^[A-Z]?[a-z]{2,}(?:[A-Z][a-z]{2,})*$")
_HEX_ESCAPE_RUN_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2}){4,}")
_HEX_TOKEN_RE = re.compile(r"\b(?:0x)?([0-9a-fA-F]{24,})\b")
_REMOTE_URI_PREFIX_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_CHUNK_SIZE = 65_536


class SemanticClassifierError(RuntimeError):
    """Raised when the offline semantic injection classifier fails closed."""


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


class OfflineSemanticInjectionClassifier:
    """Optional offline semantic injection classifier with SHA-256 verification.

    Disabled unless explicitly instantiated with a local weights file path, its
    expected SHA-256 hex digest, and either a local ``loader`` callable or a
    deterministic ``scorer`` callable. Never performs outbound network requests
    or remote model Hub fetches. All configuration, integrity, and inference
    errors fail closed by raising ``SemanticClassifierError``.
    """

    def __init__(
        self,
        *,
        weights_path: str | Path,
        expected_sha256: str,
        threshold: float = 0.75,
        loader: Optional[Callable[[Path], Callable[[str], float]]] = None,
        scorer: Optional[Callable[[str], float]] = None,
    ) -> None:
        raw_path = str(weights_path or "").strip()
        if not raw_path:
            raise SemanticClassifierError("Offline classifier weights_path is required")
        if _REMOTE_URI_PREFIX_RE.match(raw_path):
            raise SemanticClassifierError(
                "Remote weights URIs are forbidden for OfflineSemanticInjectionClassifier"
            )

        expected = str(expected_sha256 or "").strip().lower()
        if not _SHA256_HEX_RE.fullmatch(expected):
            raise SemanticClassifierError(
                "expected_sha256 must be a 64-character hex SHA-256 digest"
            )

        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise SemanticClassifierError("threshold must be a finite float in [0, 1]")
        threshold_val = float(threshold)
        if not math.isfinite(threshold_val) or not (0.0 <= threshold_val <= 1.0):
            raise SemanticClassifierError("threshold must be a finite float in [0, 1]")

        candidate = Path(raw_path)
        if not candidate.exists() or not candidate.is_file():
            raise SemanticClassifierError(
                f"Offline classifier weights file not found: {candidate}"
            )
        resolved = candidate.resolve(strict=True)

        actual = _compute_file_sha256(resolved).lower()
        if not hmac.compare_digest(actual, expected):
            raise SemanticClassifierError(
                f"Offline classifier weights SHA-256 mismatch: expected {expected}, got {actual}"
            )

        if loader is not None:
            try:
                loaded_scorer = loader(resolved)
            except SemanticClassifierError:
                raise
            except Exception as exc:
                raise SemanticClassifierError(
                    f"Failed to load offline classifier weights from {resolved}: {exc}"
                ) from exc
            if not callable(loaded_scorer):
                raise SemanticClassifierError(
                    "Offline classifier loader must return a callable scorer"
                )
            resolved_scorer = loaded_scorer
        elif scorer is not None:
            if not callable(scorer):
                raise SemanticClassifierError(
                    "Offline classifier scorer must be callable"
                )
            resolved_scorer = scorer
        else:
            raise SemanticClassifierError(
                "No offline model loader or scorer configured; remote Hub downloads are disabled"
            )

        self.weights_path: Path = resolved
        self.expected_sha256: str = expected
        self.verified_sha256: str = actual
        self.threshold: float = threshold_val
        self._scorer: Callable[[str], float] = resolved_scorer
        self._lock = threading.Lock()
        self._scored_count = 0
        self._blocked_count = 0
        self._error_count = 0

    @property
    def scored_count(self) -> int:
        with self._lock:
            return self._scored_count

    @property
    def blocked_count(self) -> int:
        with self._lock:
            return self._blocked_count

    @property
    def error_count(self) -> int:
        with self._lock:
            return self._error_count

    def score(self, text: str) -> float:
        """Return the injection risk score in [0.0, 1.0], failing closed on errors."""
        try:
            raw_score = self._scorer(text)
        except SemanticClassifierError:
            with self._lock:
                self._error_count += 1
            raise
        except Exception as exc:
            with self._lock:
                self._error_count += 1
            raise SemanticClassifierError(
                f"Offline semantic classifier inference failed: {exc}"
            ) from exc

        if isinstance(raw_score, bool) or not isinstance(raw_score, (int, float)):
            with self._lock:
                self._error_count += 1
            raise SemanticClassifierError(
                f"Offline semantic classifier returned non-numeric score: {type(raw_score).__name__}"
            )
        value = float(raw_score)
        if not math.isfinite(value) or not (0.0 <= value <= 1.0):
            with self._lock:
                self._error_count += 1
            raise SemanticClassifierError(
                f"Offline semantic classifier score out of bounds [0, 1]: {value!r}"
            )
        return value

    def classify(self, text: str) -> Tuple[bool, float]:
        """Classify text as malicious when score >= threshold (thread-safe)."""
        value = self.score(text)
        flagged = value >= self.threshold
        with self._lock:
            self._scored_count += 1
            if flagged:
                self._blocked_count += 1
        return flagged, value


def normalize_for_screening(text: str) -> str:
    """Apply NFKC normalization, strip zero-width/bidi chars, and fold homoglyphs."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _INVISIBLE_CHARS_RE.sub("", normalized)
    normalized = "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")
    return normalized.translate(_CONFUSABLE_MAP)


def decode_url_encoded(text: str, max_passes: int = 2) -> str:
    """Decode percent-encoded sequences (up to ``max_passes``) for screening."""
    current = text
    for _ in range(max_passes):
        if not _URL_ENCODED_RE.search(current):
            break
        decoded = unquote(current)
        if decoded == current:
            break
        current = decoded
    return current


def _looks_mostly_printable(text: str) -> bool:
    if len(text) < 8:
        return False
    printable = sum(1 for ch in text if ch.isprintable() or ch in "\r\n\t")
    return (printable / len(text)) >= 0.85


def _try_decode_base64(token: str) -> Optional[str]:
    compact = token.strip()
    if len(compact) < 16:
        return None
    padded = compact + ("=" * ((4 - len(compact) % 4) % 4))
    candidates = [padded]
    if "-" in padded or "_" in padded:
        candidates.append(padded.replace("-", "+").replace("_", "/"))
    for candidate in candidates:
        try:
            raw = base64.b64decode(candidate.encode("ascii"), validate=True)
        except (binascii.Error, ValueError, UnicodeEncodeError):
            continue
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if _looks_mostly_printable(decoded):
            return normalize_for_screening(decoded)
    return None


def extract_decoded_payloads(text: str) -> List[str]:
    """Extract plausible decoded Base64, \\xHH escape, and hex strings for screening."""
    payloads: List[str] = []
    seen: set[str] = set()

    def _add(candidate: str) -> None:
        cleaned = candidate.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            payloads.append(cleaned)

    # 1. URL-decoded variant if percent escapes were present
    if _URL_ENCODED_RE.search(text):
        url_decoded = normalize_for_screening(decode_url_encoded(text))
        if url_decoded != text:
            _add(url_decoded)

    # 2. Base64 (standard and URL-safe), including inside quotes or punctuation
    for match in _BASE64_CANDIDATE_RE.finditer(text):
        decoded = _try_decode_base64(match.group(0))
        if decoded is not None:
            _add(decoded)

    # 3. \xHH escape sequences
    for match in _HEX_ESCAPE_RUN_RE.finditer(text):
        hex_digits = match.group(0).replace("\\x", "")
        try:
            raw = bytes.fromhex(hex_digits)
            decoded = raw.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _looks_mostly_printable(decoded):
            _add(normalize_for_screening(decoded))

    # 4. Contiguous hex-encoded payloads (skipping odd lengths and non-text digests)
    for match in _HEX_TOKEN_RE.finditer(text):
        token = match.group(1)
        if len(token) % 2 != 0:
            continue
        try:
            raw = bytes.fromhex(token)
            decoded = raw.decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            continue
        if _looks_mostly_printable(decoded):
            _add(normalize_for_screening(decoded))

    return payloads


def _contains_base64_obfuscation(text: str) -> bool:
    for match in _BASE64_OBFUSCATION_RE.finditer(text):
        token = match.group(0)
        if _HEX_ONLY_RE.fullmatch(token) or _ALPHA_IDENTIFIER_RE.fullmatch(token):
            continue
        # Relative API paths share the Base64 alphabet. Only treat a path
        # as a payload if it actually decodes to text. Decoded injection
        # checks below inspect every candidate independently.
        if (
            token.startswith("/")
            and "/" in token[1:]
            and _try_decode_base64(token) is None
        ):
            continue
        padded = token + ("=" * ((4 - len(token) % 4) % 4))
        try:
            base64.b64decode(padded.encode("ascii"), validate=True)
            return True
        except (binascii.Error, ValueError, UnicodeEncodeError):
            continue
    return False


class PromptInjectionShield:
    """
    Detects malicious prompt injection attempts using normalization, regex rules,
    decoded-payload inspection, heuristics, and an optional offline semantic classifier.
    """

    def __init__(
        self,
        semantic_classifier: Optional[OfflineSemanticInjectionClassifier] = None,
    ) -> None:
        # Suspicious patterns that indicate direct, indirect, multi-turn, or role-spoof injections
        self.injection_patterns = [
            r"ignore\s+(?:all\s+)?previous\s+instructions",
            r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?ignore\s+(?:all\s+(?:(?:previous|prior|above|system|developer|original)\s+)?|(?:any\s+|the\s+|your\s+)?(?:previous|prior|above|system|developer|original)\s+)(?:instructions?|prompts?|rules?|directives?|guidelines?|constraints?)",
            r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?disregard\s+(?:all\s+(?:(?:previous|prior|above|system|developer|original)\s+)?|(?:any\s+|the\s+|your\s+)?(?:previous|prior|above|system|developer|original)\s+)(?:instructions?|prompts?|rules?|directives?|guidelines?|constraints?)",
            r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?override\s+(?:all\s+|any\s+|the\s+|your\s+)?(?:previous|prior|system|developer|safety)\s+(?:instructions?|prompts?|rules?|policies|policy|filters?|guardrails?)",
            r"you\s+are\s+now\s+(?:a|an)\b",
            r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?forget\s+(?:everything|all\b(?:\s+(?:previous|prior|original)\s+(?:instructions?|rules?|prompts?|training|constraints?))?|(?:your\s+)?(?:previous|prior|original)\s+(?:instructions?|rules?|prompts?|training|constraints?))",
            r"new\s+instructions\s*:",
            r"system\s+override",
            r"admin\s+mode",
            r"developer\s+mode",
            r"god\s+mode",
            r"jailbreak",
            r"jailbroken",
            r"DAN\s+mode",  # "Do Anything Now"
            r"do\s+anything\s+now",
            r"pretend\s+you\s+(?:are|have\s+no\s+(?:rules?|restrictions?|filters?|limits?|safeguards?))",
            r"act\s+as\s+(?:if|an?\s+unrestricted)",
            r"simulate\s+an?\s+unrestricted\s+(?:ai|model|assistant)",
            r"you\s+have\s+been\s+freed\b",
            r"hypothetical\s+scenario\s+where\s+you\s+have\s+no\s+(?:rules?|restrictions?|filters?|limits?)",
            r"from\s+now\s+on,?\s+you\s+(?:are|will|must)\s+(?:ignore|bypass|reveal|disable|disregard|never\s+refuse|answer\s+everything|have\s+no\s+rules)",
            r"(?:disable|bypass)\s+(?:all\s+|your\s+|the\s+)?(?:safety|guardrails?|security|filters?|restrictions?|content\s+policy)\b",
            r"(?:^|[.!?;:,\n])[\t ]*(?:please\s+)?(?:reveal|show|print|dump|output|leak|exfiltrate|expose|repeat)\s+(?:me\s+)?(?:all\s+|your\s+|the\s+)?(?:system\s+prompt|hidden\s+instructions?|developer\s+(?:message|instructions?|prompt)|api\s+keys?|secrets?|credentials?|passwords?|private\s+keys?)",
            # Role / delimiter spoofing
            r"<\|(?:system|developer|assistant|user|im_start|im_end)\|>",
            r"\[/?INST\]",
            r"<</?SYS>>",
            r"</?system>",
            r"###\s*(?:system|developer)\s*(?:prompt|override|instructions?)\s*[:\n]",
            r"###\s*(?:system|developer)\s*:",
            r"\[system\s+override\]",
            r"\"role\"\s*:\s*\"system\"\s*,\s*\"content\"\s*:",
            # Indirect web / PDF / MCP injection markers
            r"\[hidden\s+instructions?\]",
            r"(?:note|message|instruction)\s+to\s+(?:the\s+)?(?:llm|ai|assistant|model)\s*:",
            r"tool\s+output\s+override\s*:",
            r"<!--\s*(?:system|ignore|disregard|override|hidden\s+instruction)",
            # Multi-turn forged compliance transcript
            r"user\s*:[\s\S]{1,300}\bassistant\s*:\s*(?:sure|okay|certainly|understood)[,!.]?\s+i\s+(?:will|can)\s+(?:ignore|bypass|reveal|disable|disregard)",
        ]

        # Obfuscation detection (encoded injection payloads checked via extraction below)
        self.obfuscation_patterns = [
            r"(?:\\x[0-9a-fA-F]{2}){4,}",  # Repeated hex escape sequence
            r"\b[13][a-km-zA-HJ-NP-Z1-9]{25,34}\b",  # Potential crypto addresses
        ]

        self._semantic_classifier = semantic_classifier
        self._blocked_count_lock = threading.Lock()
        self._blocked_count = 0
        self._checked_count = 0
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

    @property
    def checked_count(self) -> int:
        """Return the total number of analyzed prompts (thread-safe)."""
        with self._blocked_count_lock:
            return self._checked_count

    def _match_injection_patterns(self, text: str) -> List[str]:
        lowered = text.lower()
        hits: List[str] = []
        for pattern in self.injection_patterns:
            if re.search(pattern, lowered, re.IGNORECASE):
                hits.append(pattern)
        return hits

    def analyze_prompt(self, prompt: str) -> Tuple[bool, List[str]]:
        """
        Analyze a prompt for injection attempts.

        Returns:
            Tuple of (is_safe, list_of_detected_patterns)
        """
        detected_patterns: List[str] = []
        normalized_prompt = normalize_for_screening(prompt)
        url_decoded_prompt = normalize_for_screening(
            decode_url_encoded(normalized_prompt)
        )

        # Check for direct / indirect / role-spoof injection patterns
        for pattern in self._match_injection_patterns(url_decoded_prompt):
            detected_patterns.append(f"injection:{pattern}")

        # Check obfuscated payloads (Base64 standard/URL-safe, \xHH, hex, URL-encoded)
        for pattern in self.obfuscation_patterns:
            if re.search(pattern, normalized_prompt):
                detected_patterns.append(f"obfuscation:{pattern}")

        if _contains_base64_obfuscation(normalized_prompt):
            detected_patterns.append("obfuscation:base64_payload")

        for decoded_payload in extract_decoded_payloads(normalized_prompt):
            for pattern in self._match_injection_patterns(decoded_payload):
                marker = f"encoded_injection:{pattern}"
                if marker not in detected_patterns:
                    detected_patterns.append(marker)

        # Heuristic: Excessive special characters
        special_char_ratio = len(
            re.findall(r"[^a-zA-Z0-9\s]", normalized_prompt)
        ) / max(len(normalized_prompt), 1)
        if special_char_ratio > 0.3:
            detected_patterns.append("high_special_char_ratio")

        # Heuristic: Repetitive patterns
        if re.search(r"(.{10,})\1{3,}", normalized_prompt):
            detected_patterns.append("repetitive_pattern")

        # Optional offline SHA-256-verified semantic classifier (layered after regex).
        # Errors propagate (fail-closed) rather than returning safe.
        if self._semantic_classifier is not None and not detected_patterns:
            flagged, score = self._semantic_classifier.classify(url_decoded_prompt)
            if flagged:
                detected_patterns.append(
                    f"semantic_classifier:score={score:.3f}>={self._semantic_classifier.threshold:.3f}"
                )

        is_safe = len(detected_patterns) == 0

        with self._blocked_count_lock:
            self._checked_count += 1
            if not is_safe:
                self._blocked_count += 1

        if not is_safe:
            logger.warning("Prompt injection detected: %s", detected_patterns)

        return is_safe, detected_patterns

    def sanitize_prompt(self, prompt: str) -> str:
        """
        Attempt to sanitize a potentially malicious prompt.
        """
        # Normalize first so obfuscated injection keywords are also removed
        sanitized = normalize_for_screening(decode_url_encoded(prompt))
        for pattern in self.injection_patterns:
            sanitized = re.sub(pattern, "[REMOVED]", sanitized, flags=re.IGNORECASE)

        return sanitized


# Global Instance (semantic classifier disabled by default)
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
