"""Client-key gateway calls are limited per key, not by the global IP limit.

Every client app reaches the loopback listener from 127.0.0.1. Under the
global "200 per hour" per-IP default, all apps and the desktop window shared
one bucket, so a client key's own limits (60 requests a minute by default)
could never be reached.
"""

from __future__ import annotations

from unittest.mock import patch

from flask import Flask

import backend.llm_gateway.api  # noqa: F401  registers the limiter filter
from extensions import limiter

VALID = "ukg_abcd1234_valid-secret"


def _rate_limited_app() -> Flask:
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        RATELIMIT_ENABLED=True,
        RATELIMIT_DEFAULT="2 per hour",
        RATELIMIT_STORAGE_URI="memory://",
    )
    limiter.init_app(app)

    for rule in ("/v1/models", "/api/v1/gateway/chat", "/api/v1/other"):
        app.add_url_rule(rule, rule, lambda: "ok")
    return app


def _verify(key):
    return object() if key == VALID else None


def _codes(client, path, headers, count=4):
    return [client.get(path, headers=headers).status_code for _ in range(count)]


def test_valid_client_key_skips_the_global_ip_limit() -> None:
    client = _rate_limited_app().test_client()
    with patch(
        "backend.llm_gateway.api.ExternalAPIKey.verify_key", side_effect=_verify
    ):
        assert 429 not in _codes(
            client, "/v1/models", {"Authorization": f"Bearer {VALID}"}
        )
        assert 429 not in _codes(client, "/api/v1/gateway/chat", {"X-API-Key": VALID})


def test_unknown_keys_and_other_routes_keep_the_global_limit() -> None:
    client = _rate_limited_app().test_client()
    with patch(
        "backend.llm_gateway.api.ExternalAPIKey.verify_key", side_effect=_verify
    ):
        assert _codes(
            client, "/v1/models", {"Authorization": "Bearer ukg_wrong_key"}
        ) == [200, 200, 429, 429]

    other = _rate_limited_app().test_client()
    with patch(
        "backend.llm_gateway.api.ExternalAPIKey.verify_key", side_effect=_verify
    ):
        assert _codes(other, "/api/v1/other", {"Authorization": f"Bearer {VALID}"}) == [
            200,
            200,
            429,
            429,
        ]
