"""Public and desktop chat requests share one field layout; only messages differ."""

import pytest
from pydantic import ValidationError

from backend.llm_gateway.schemas import DesktopGatewayChatRequest, GatewayChatRequest

MESSAGE = {"role": "user", "content": "hi"}


def test_both_requests_expose_the_same_fields_in_the_same_order():
    assert list(GatewayChatRequest.model_fields) == list(
        DesktopGatewayChatRequest.model_fields
    )
    assert list(GatewayChatRequest.model_fields)[0] == "messages"


def test_public_requests_cap_the_transcript_and_desktop_requests_do_not():
    with pytest.raises(ValidationError):
        GatewayChatRequest(messages=[MESSAGE] * 65)
    assert len(DesktopGatewayChatRequest(messages=[MESSAGE] * 65).messages) == 65


def test_desktop_messages_forbid_unknown_keys():
    with pytest.raises(ValidationError):
        DesktopGatewayChatRequest(messages=[{**MESSAGE, "extra": 1}])
