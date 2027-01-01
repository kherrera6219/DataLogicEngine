"""Tests for backend.security.pii_redaction (UP-1.1 / CMP-01)."""

from __future__ import annotations

import re

import pytest

from backend.security.pii_redaction import PIIRedactionError, PIIRedactor


def test_phone_redaction_exact_replacement():
    redactor = PIIRedactor()
    redacted, types = redactor.redact_text("Call 555-123-4567 today")
    assert redacted == "Call [REDACTED_PHONE] today"
    assert "phone" in types
    assert "555-123-4567" not in redacted


@pytest.mark.parametrize(
    "phone",
    [
        "555-123-4567",
        "+1 555-123-4567",
        "(555) 123-4567",
        "555.123.4567",
        "5551234567",
    ],
)
def test_phone_variants_redacted_cleanly(phone):
    redactor = PIIRedactor()
    redacted, types = redactor.redact_text(f"Reach us at {phone} now.")
    assert redacted == "Reach us at [REDACTED_PHONE] now."
    assert types == ["phone"]
    assert phone not in redacted


def test_patterns_have_no_capturing_groups():
    redactor = PIIRedactor()
    for pii_type, pattern in redactor.patterns.items():
        compiled = re.compile(pattern)
        assert compiled.groups == 0, f"Pattern {pii_type!r} has capturing group(s)"


def test_all_defined_patterns_redacted():
    redactor = PIIRedactor()
    text = (
        "Email alice@example.com, SSN 123-45-6789, "
        "phone 555-987-6543, card 4111-1111-1111-1111, ip 192.168.1.42."
    )
    redacted, types = redactor.redact_text(text)

    assert "alice@example.com" not in redacted
    assert "123-45-6789" not in redacted
    assert "555-987-6543" not in redacted
    assert "4111-1111-1111-1111" not in redacted
    assert "192.168.1.42" not in redacted

    assert "[REDACTED_EMAIL]" in redacted
    assert "[REDACTED_SSN]" in redacted
    assert "[REDACTED_PHONE]" in redacted
    assert "[REDACTED_CREDIT_CARD]" in redacted
    assert "[REDACTED_IP_ADDRESS]" in redacted
    assert set(types) == {"email", "ssn", "phone", "credit_card", "ip_address"}


def test_preserve_format_false_uses_generic_marker():
    redactor = PIIRedactor()
    redacted, types = redactor.redact_text("Call 555-123-4567", preserve_format=False)
    assert redacted == "Call [REDACTED]"
    assert types == ["phone"]


def test_no_redaction_map_cleartext_storage():
    redactor = PIIRedactor()
    assert not hasattr(redactor, "redaction_map")
    redactor.redact_text("alice@example.com 123-45-6789 555-123-4567")
    assert not hasattr(redactor, "redaction_map")


def test_redaction_exception_raises_pii_redaction_error(monkeypatch):
    from types import SimpleNamespace

    import backend.security.pii_redaction as pii_module

    redactor = PIIRedactor()
    secret = "Secret SSN 123-45-6789"

    def _boom(*_args, **_kwargs):
        raise RuntimeError("regex engine failure")

    monkeypatch.setattr(pii_module, "re", SimpleNamespace(sub=_boom))
    with pytest.raises(PIIRedactionError, match="PII redaction failed"):
        redactor.redact_text(secret)


def test_invalid_pattern_raises_pii_redaction_error():
    redactor = PIIRedactor()
    redactor.patterns["broken"] = r"[unclosed"
    with pytest.raises(PIIRedactionError, match="PII redaction failed"):
        redactor.redact_text("Call 555-123-4567")


def test_input_validation_errors():
    redactor = PIIRedactor(max_text_length=10)
    with pytest.raises(ValueError, match="string"):
        redactor.redact_text(12345)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="maximum length"):
        redactor.redact_text("x" * 11)


def test_redact_dict_recursive():
    redactor = PIIRedactor()
    payload = {
        "user": "alice@example.com",
        "nested": {"phone": "555-123-4567"},
        "items": ["ssn 123-45-6789", 42],
    }
    redacted = redactor.redact_dict(payload)
    assert redacted["user"] == "[REDACTED_EMAIL]"
    assert redacted["nested"]["phone"] == "[REDACTED_PHONE]"
    assert redacted["items"] == ["ssn [REDACTED_SSN]", 42]
