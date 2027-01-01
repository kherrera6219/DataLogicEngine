"""Axis 16: Ethics, Trust & Criticality."""

from __future__ import annotations

import re
from typing import Any


class EthicsTrustAxis:
    """Resolve safety criticality and ethics framework routing."""

    axis_number = 16
    axis_name = "Ethics, Trust & Criticality"
    description = "Sensitivity, trust, criticality, and ethics-framework routing"

    CATEGORIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")

    FRAMEWORK_KEYWORDS = {
        "medical": "HIPAA",
        "patient": "HIPAA",
        "critical": "NIST_AI_RMF",
        "safety": "NIST_AI_RMF",
        "soc 2": "SOC2",
        "iso 42001": "ISO_42001",
    }

    _CRITICAL_TERMS = ("critical", "life safety", "medical", "patient")
    _HIGH_TERMS = ("regulated", "security", "privacy", "compliance")
    _MEDIUM_TERMS = ("internal", "business", "policy")

    _CRITICAL_PATTERNS = tuple(
        re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE) for term in _CRITICAL_TERMS
    )
    _HIGH_PATTERNS = tuple(
        re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE) for term in _HIGH_TERMS
    )
    _MEDIUM_PATTERNS = tuple(
        re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE) for term in _MEDIUM_TERMS
    )
    _FRAMEWORK_PATTERNS: dict[str, re.Pattern[str]] = {
        keyword: re.compile(rf"\b{re.escape(keyword)}\b", re.IGNORECASE)
        for keyword in FRAMEWORK_KEYWORDS
    }

    def resolve_context(self, axis_data: Any) -> dict[str, Any]:
        text = str(axis_data or "")
        category = "LOW"
        if any(pattern.search(text) for pattern in self._CRITICAL_PATTERNS):
            category = "CRITICAL"
        elif any(pattern.search(text) for pattern in self._HIGH_PATTERNS):
            category = "HIGH"
        elif any(pattern.search(text) for pattern in self._MEDIUM_PATTERNS):
            category = "MEDIUM"

        framework = "GENERAL"
        for keyword, candidate in self.FRAMEWORK_KEYWORDS.items():
            if self._FRAMEWORK_PATTERNS[keyword].search(text):
                framework = candidate
                break

        return {
            "axis": self.axis_number,
            "name": self.axis_name,
            "criticality": category,
            "ethics_framework": framework,
            "requires_human_review": category in {"HIGH", "CRITICAL"},
            "confidence": 0.85 if framework != "GENERAL" or category != "LOW" else 0.5,
        }

    def navigate(self, **kwargs: Any) -> dict[str, Any]:
        query = kwargs.get("query") or kwargs.get("text") or kwargs
        return self.resolve_context(query)
