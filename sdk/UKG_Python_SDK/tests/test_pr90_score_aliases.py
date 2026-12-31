"""QUA-05. V1 score aliases refer to one optional measurement."""

import json
from unittest.mock import Mock

import httpx
import pytest

from ukg_sdk import UKGAsyncClient, UKGClient
from ukg_sdk.gateway import GatewayResult
from ukg_sdk.overlay import UKGOverlay
from ukg_sdk.truth_engine.core import TruthEngine

MESSAGES = [{"role": "user", "content": "Fixture"}]
REPLY = {
    "request_id": "request-fixture",
    "response": "Synthetic answer",
    "virtual_model": "dle-standard",
    "gateway_contract_version": "dle-gateway.v1",
    "contract_version": "governed.v1",
    "status": "completed",
}
CONFLICT = {"governance_score": 0.17, "confidence_score": 0.93}
ERROR = "Conflicting governance_score and confidence_score"


@pytest.mark.parametrize(
    "scores,expected",
    [
        ({}, None),
        ({"governance_score": None, "confidence_score": None}, None),
        ({"governance_score": 0}, 0),
        ({"confidence_score": 0}, 0),
        ({"governance_score": 0.25, "confidence_score": None}, 0.25),
        ({"governance_score": None, "confidence_score": 0.5}, 0.5),
        ({"governance_score": 0.17, "confidence_score": 0.17}, 0.17),
    ],
)
@pytest.mark.asyncio
async def test_aliases_preserve_measurement_and_missing_values(scores, expected):
    raw = {**REPLY, **scores}
    typed = GatewayResult.model_validate(raw).model_dump()
    assert typed["governance_score"] == typed["confidence_score"] == expected
    adapter = Mock()
    adapter.post.return_value = {"data": raw}
    truth = TruthEngine(client=adapter).evaluate("Fixture")
    assert truth.governance_score == truth.confidence == expected
    async with httpx.AsyncClient(
        base_url="http://test/api/v1",
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"data": raw})
        ),
    ) as client:
        overlay = await UKGOverlay(client=client).run(query="Fixture")
    assert overlay["governance_score"] == overlay["confidence"] == expected
    assert raw == {**REPLY, **scores}


@pytest.mark.parametrize("first,second", [(0, 0.7), (0.7, 0), (0.17, 0.93)])
def test_conflict_is_rejected_even_when_one_score_is_zero(first, second):
    scores = {"governance_score": first, "confidence_score": second}
    with pytest.raises(ValueError, match=ERROR):
        GatewayResult.model_validate({**REPLY, **scores})


def _reply(request):
    raw = {**REPLY, **CONFLICT}
    if request.url.path.endswith("/stream"):
        return httpx.Response(
            200, text="data: " + json.dumps({"type": "done", **raw}) + "\n\n"
        )
    if request.url.path.endswith("/result"):
        return httpx.Response(200, json=raw)
    return httpx.Response(200, json={"data": raw})


def test_sync_conflicts_do_not_trigger_a_retry():
    client = UKGClient(base_url="http://test/api/v1", api_key="fixture")
    client._client.close()
    handler = Mock(side_effect=_reply)
    client._client = httpx.Client(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ValueError, match=ERROR):
            client.gateway.chat(MESSAGES)
        with pytest.raises(ValueError, match=ERROR):
            client.gateway.run_result("job")
        with pytest.raises(ValueError, match=ERROR):
            list(client.gateway.stream(MESSAGES))
    finally:
        client.close()
    assert handler.call_count == 3


@pytest.mark.asyncio
async def test_async_conflicts_do_not_trigger_a_retry():
    client = UKGAsyncClient(base_url="http://test/api/v1", api_key="fixture")
    await client._client.aclose()
    handler = Mock(side_effect=_reply)
    client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ValueError, match=ERROR):
            await client.gateway.chat(MESSAGES)
        with pytest.raises(ValueError, match=ERROR):
            await client.gateway.run_result("job")
        with pytest.raises(ValueError, match=ERROR):
            [event async for event in client.gateway.stream(MESSAGES)]
    finally:
        await client.close()
    assert handler.call_count == 3


def test_truth_engine_rejects_conflict():
    adapter = Mock()
    adapter.post.return_value = {"data": {**REPLY, **CONFLICT}}
    with pytest.raises(ValueError, match=ERROR):
        TruthEngine(client=adapter).evaluate("Fixture")
    adapter.post.assert_called_once()


@pytest.mark.asyncio
async def test_overlay_rejects_conflict():
    handler = Mock(side_effect=_reply)
    async with httpx.AsyncClient(
        base_url="http://test/api/v1", transport=httpx.MockTransport(handler)
    ) as client:
        with pytest.raises(ValueError, match=ERROR):
            await UKGOverlay(client=client).run(query="Fixture")
    handler.assert_called_once()
