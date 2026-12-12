"""The legacy SDK client raises UKGHTTPError with the right status and message."""

import sys
from pathlib import Path

import httpx
import pytest

SDK_PATH = Path(__file__).resolve().parents[2] / "sdk" / "UKG_Python_SDK"
if str(SDK_PATH) not in sys.path:
    sys.path.insert(0, str(SDK_PATH))

from ukg_sdk.client import UKGClient, UKGClientConfig  # noqa: E402
from ukg_sdk.exceptions import UKGHTTPError  # noqa: E402


def test_http_error_carries_status_reason_and_detail():
    client = UKGClient(
        UKGClientConfig(base_url="https://dle.example/api", max_retries=0)
    )
    client._client.close()
    client._client = httpx.Client(
        base_url="https://dle.example/api",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(404, json={"error": "missing"})
        ),
    )
    try:
        with pytest.raises(UKGHTTPError) as raised:
            client.request("GET", "/nodes/x")
    finally:
        client.close()

    assert raised.value.status_code == 404
    assert raised.value.message == "Not Found"
    assert raised.value.detail == {"error": "missing"}
    assert str(raised.value) == "HTTP 404: Not Found"
