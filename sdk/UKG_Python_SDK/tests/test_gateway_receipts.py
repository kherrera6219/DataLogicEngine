"""Wire compatibility for both supported gateway clients."""

import httpx
import pytest
from pydantic import ValidationError

from ukg_sdk import (
    GatewayCapabilities,
    GatewayQueuedReceipt,
    GatewayRunPage,
    UKGAsyncClient,
    UKGClient,
)
from ukg_sdk.exceptions import AuthorizationError

DISCOVERY = {
    "contract_version": "dle-gateway.v1",
    "profile": "desktop_loopback",
    "virtual_models": {"dle-standard": {"mode": "standard"}},
    "scopes": ["chat"],
    "provider_credentials_exposed": False,
}
CURRENT = {
    **DISCOVERY,
    "generative_locality": "cloud_byok",
    "local_model_acceleration": False,
}
QUEUED = {
    "code": "GATEWAY_QUEUED_OFFLINE",
    "queued": True,
    "queue_item": {"id": "entry-001", "status": "pending", "attempts": 0},
    "contract_version": "governed.v1",
    "gateway_contract_version": "dle-gateway.v1",
    "request_id": "request-001",
    "status": "provider_failure",
    "virtual_model": "dle-standard",
}
QUESTION = [{"role": "user", "content": "hello"}]


def test_discovery_accepts_legacy_but_rejects_unknown_fields_and_credentials():
    assert GatewayCapabilities.model_validate(DISCOVERY).generative_locality is None
    for extra in (
        {"provider_credentials_exposed": True},
        {"unexpected": True},
        {"local_model_acceleration": True},
    ):
        with pytest.raises(ValidationError):
            GatewayCapabilities.model_validate({**CURRENT, **extra})


@pytest.mark.parametrize(
    "payload", [{}, {"jobs": None}, {"jobs": [], "next_cursor": ""}]
)
def test_missing_or_malformed_run_page_is_not_empty_history(payload):
    with pytest.raises(ValidationError):
        GatewayRunPage.model_validate(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
async def test_run_list_and_cursor_page_use_distinct_closed_responses(asynchronous):
    seen = []
    replies = iter(
        [
            {"jobs": []},
            {"jobs": [], "next_cursor": None},
            {"jobs": [], "next_cursor": None},
            {"jobs": []},
            {"jobs": [], "next_cursor": None, "extra": True},
        ]
    )

    def handler(request):
        assert request.method == "GET"
        assert request.url.path == "/api/v1/gateway/runs"
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=next(replies))

    transport = httpx.MockTransport(handler)
    if asynchronous:
        async with UKGAsyncClient(base_url="http://test/api/v1") as client:
            await client._client.aclose()
            client._client = httpx.AsyncClient(transport=transport)
            assert await client.gateway.runs(limit=8) == []
            page = await client.gateway.runs_page(limit=8)
            with pytest.raises(ValidationError):
                await client.gateway.runs()
            for _ in range(2):
                with pytest.raises(ValidationError):
                    await client.gateway.runs_page()
    else:
        with UKGClient(base_url="http://test/api/v1") as client:
            client._client.close()
            client._client = httpx.Client(transport=transport)
            assert client.gateway.runs(limit=8) == []
            page = client.gateway.runs_page(limit=8)
            with pytest.raises(ValidationError):
                client.gateway.runs()
            for _ in range(2):
                with pytest.raises(ValidationError):
                    client.gateway.runs_page()
    assert page.jobs == [] and page.next_cursor is None
    assert seen == [
        {"limit": "8"},
        {"limit": "8", "include_cursor": "true"},
        {"limit": "50"},
        {"limit": "50", "include_cursor": "true"},
        {"limit": "50", "include_cursor": "true"},
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
async def test_gateway_wire_responses(asynchronous):
    attempts = []

    def handler(request):
        if request.url.path.endswith("/capabilities"):
            return httpx.Response(200, json=CURRENT)
        if request.url.path.endswith("/runs"):
            assert request.url.params["cursor"] == "test+/="
            assert request.url.params["limit"] == "200"
            assert request.url.params["status"] == "failed"
            return httpx.Response(200, json={"jobs": [], "next_cursor": "resume"})
        attempts.append(request)
        if len(attempts) == 1:
            return httpx.Response(202, json=QUEUED)
        if len(attempts) == 2:
            return httpx.Response(
                403, json={"error": "Refused", "code": "POLICY_BLOCK"}
            )
        return httpx.Response(202, json={"response": "must never appear as an answer"})

    transport = httpx.MockTransport(handler)
    if asynchronous:
        async with UKGAsyncClient(base_url="http://test/api/v1") as client:
            await client._client.aclose()
            client._client = httpx.AsyncClient(transport=transport)
            capabilities = await client.gateway.capabilities()
            page = await client.gateway.runs_page(
                limit=300, status="failed", cursor="test+/="
            )
            receipt = await client.gateway.chat(QUESTION)
            assert len(attempts) == 1
            with pytest.raises(AuthorizationError) as denied:
                await client.gateway.chat(QUESTION)
            with pytest.raises(ValueError, match="queue receipt"):
                await client.gateway.chat(QUESTION)
    else:
        with UKGClient(base_url="http://test/api/v1") as client:
            client._client.close()
            client._client = httpx.Client(transport=transport)
            capabilities = client.gateway.capabilities()
            page = client.gateway.runs_page(
                limit=300, status="failed", cursor="test+/="
            )
            receipt = client.gateway.chat(QUESTION)
            assert len(attempts) == 1
            with pytest.raises(AuthorizationError) as denied:
                client.gateway.chat(QUESTION)
            with pytest.raises(ValueError, match="queue receipt"):
                client.gateway.chat(QUESTION)
    assert capabilities.generative_locality == "cloud_byok"
    assert capabilities.local_model_acceleration is False
    assert page.next_cursor == "resume"
    assert isinstance(receipt, GatewayQueuedReceipt)
    assert (
        receipt.queue_item.id == "entry-001" and receipt.queue_item.status == "pending"
    )
    assert not hasattr(receipt, "response")
    assert denied.value.code == "POLICY_BLOCK"
    assert len(attempts) == 3
