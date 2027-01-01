"""Unit tests for ResourceGovernor concurrency tracking and teardown safety."""

from __future__ import annotations

import hashlib

from flask import Flask, g

from backend.middleware.resource_governor import (
    ResourceGovernor,
    configure_resource_governor,
)


def _build_app(monkeypatch, *, default_limit: int = 1, admin_limit: int = 1):
    monkeypatch.setenv("RESOURCE_GOVERNOR_ENABLED", "true")
    monkeypatch.setenv("RESOURCE_GOVERNOR_DEFAULT_CONCURRENCY", str(default_limit))
    monkeypatch.setenv("RESOURCE_GOVERNOR_ADMIN_CONCURRENCY", str(admin_limit))
    app = Flask(__name__)
    app.config["TESTING"] = False
    governor = configure_resource_governor(app)
    return app, governor


def test_unhandled_exception_releases_slot_via_teardown(monkeypatch):
    app, governor = _build_app(monkeypatch, default_limit=1)
    app.config["PROPAGATE_EXCEPTIONS"] = False

    @app.route("/api/boom")
    def boom():
        raise RuntimeError("unhandled boom")

    @app.route("/api/ok")
    def ok():
        return {"ok": True}

    client = app.test_client()
    failing = client.get("/api/boom", headers={"X-API-Key": "ukg_secret_alpha"})
    assert failing.status_code == 500
    assert governor._inflight == {}

    subsequent = client.get("/api/ok", headers={"X-API-Key": "ukg_secret_alpha"})
    assert subsequent.status_code == 200
    assert governor._inflight == {}


def test_release_is_idempotent_and_clears_request_key(monkeypatch):
    app, governor = _build_app(monkeypatch, default_limit=2)

    with app.test_request_context("/api/item", headers={"X-API-Key": "ukg_idem_key"}):
        assert governor.acquire_or_reject() is None
        key = g.resource_governor_key
        assert governor._inflight[key] == 1

        # Simulate a second concurrent request holding a slot for the same key.
        governor._inflight[key] = 2

        governor.release()
        assert g.resource_governor_key is None
        assert governor._inflight[key] == 1

        # Repeated release must not decrement the other request's slot.
        governor.release()
        assert governor._inflight[key] == 1


def test_api_key_uses_full_key_sha256_prefix_and_ignores_tenant_header(monkeypatch):
    app, _governor = _build_app(monkeypatch, default_limit=1)
    governor = ResourceGovernor(enabled=True, default_limit=1, admin_limit=1)

    shared_prefix = "ukg_same1234"
    key_a = f"{shared_prefix}_suffix_alpha"
    key_b = f"{shared_prefix}_suffix_beta"

    with app.test_request_context(
        "/api/data",
        headers={"X-API-Key": key_a, "X-Tenant-ID": "tenant-one"},
    ):
        assert governor.acquire_or_reject() is None
        bucket_a = g.resource_governor_key
        assert bucket_a.startswith("api_key:")
        assert len(bucket_a.split(":", 1)[1]) == 24
        assert shared_prefix not in bucket_a
        assert key_a not in bucket_a
        # Must not equal an unkeyed SHA-256 digest (CodeQL password-hash fix).
        assert (
            bucket_a
            != f"api_key:{hashlib.sha256(key_a.encode('utf-8')).hexdigest()[:24]}"
        )
        assert "tenant" not in bucket_a

    # Spoofing a different X-Tenant-ID for the same key must still hit the limit.
    with app.test_request_context(
        "/api/data",
        headers={"X-API-Key": key_a, "X-Tenant-ID": "tenant-two"},
    ):
        rejected = governor.acquire_or_reject()
        assert rejected is not None
        response, status_code = rejected
        assert status_code == 429
        assert (
            response.get_json()["error"]["code"] == "RESOURCE_GOVERNOR_LIMIT_EXCEEDED"
        )

    # A different key sharing the first 12 characters gets its own bucket.
    with app.test_request_context(
        "/api/data",
        headers={"X-API-Key": key_b, "X-Tenant-ID": "tenant-one"},
    ):
        assert governor.acquire_or_reject() is None
        bucket_b = g.resource_governor_key
        assert bucket_b.startswith("api_key:")
        assert bucket_b != bucket_a
        assert shared_prefix not in bucket_b
        assert key_b not in bucket_b
        governor.release()


def test_non_api_and_options_requests_bypass_governor(monkeypatch):
    app, governor = _build_app(monkeypatch, default_limit=1)

    with app.test_request_context("/health"):
        assert governor.acquire_or_reject() is None
        assert not hasattr(g, "resource_governor_key")

    with app.test_request_context("/api/data", method="OPTIONS"):
        assert governor.acquire_or_reject() is None
        assert not hasattr(g, "resource_governor_key")
