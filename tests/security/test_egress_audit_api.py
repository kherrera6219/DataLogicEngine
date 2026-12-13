"""Only the local owner may inspect verified unfinished model attempts."""

from pathlib import Path
import sys
from types import SimpleNamespace

from backend.security.audit_logger import AuditLogger


def _gateway_api_module(app):
    view = app.view_functions["gateway_admin.get_pending_egress_audit_attempts"]
    return sys.modules[view.__module__]


def _enable_audit(app, tmp_path, monkeypatch):
    logger = AuditLogger(
        {
            "log_dir": str(tmp_path / "ordinary"),
            "immutable_replica_dir": str(tmp_path / "replica"),
            "immutable_replica_enabled": True,
            "immutable_hmac_secret": "test-key",
        },
        auto_start=False,
    )
    monkeypatch.setitem(app.config, "DLE_EXPERIMENTAL_EGRESS_AUDIT", True)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", logger)
    return logger


def test_pending_endpoint_requires_session_and_owner(
    app, client, tmp_path, monkeypatch
):
    _enable_audit(app, tmp_path, monkeypatch)
    url = "/api/v1/admin/gateway/egress-audit/pending"
    assert client.get(url).status_code == 401


def test_pending_endpoint_rejects_non_owner(
    app, authenticated_client, tmp_path, monkeypatch
):
    _enable_audit(app, tmp_path, monkeypatch)
    monkeypatch.setattr(
        _gateway_api_module(app), "current_user_is_owner", lambda: False
    )
    response = authenticated_client.get("/api/v1/admin/gateway/egress-audit/pending")
    assert response.status_code == 403


def test_pending_endpoint_rejects_non_owner_after_package_attribute_drift(
    app, authenticated_client, tmp_path, monkeypatch
):
    _enable_audit(app, tmp_path, monkeypatch)
    monkeypatch.setattr(
        "backend.llm_gateway.api",
        SimpleNamespace(current_user_is_owner=lambda: True),
    )
    monkeypatch.setattr(
        _gateway_api_module(app), "current_user_is_owner", lambda: False
    )
    response = authenticated_client.get("/api/v1/admin/gateway/egress-audit/pending")
    assert response.status_code == 403


def test_pending_endpoint_reports_unavailable_when_disabled(
    app, authenticated_client, monkeypatch
):
    monkeypatch.setitem(app.config, "DLE_EXPERIMENTAL_EGRESS_AUDIT", False)
    monkeypatch.setattr(_gateway_api_module(app), "current_user_is_owner", lambda: True)
    response = authenticated_client.get("/api/v1/admin/gateway/egress-audit/pending")
    assert response.status_code == 503


def test_owner_sees_verified_pending_then_completion(
    app, authenticated_client, tmp_path, monkeypatch
):
    logger = _enable_audit(app, tmp_path, monkeypatch)
    monkeypatch.setattr(_gateway_api_module(app), "current_user_is_owner", lambda: True)
    attempt = logger.log_egress_start(
        destination_host="127.0.0.1", request_id="request-123"
    )
    url = "/api/v1/admin/gateway/egress-audit/pending"
    response = authenticated_client.get(url)
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["scope"] == "experimental_model_http"
    assert "not established" in payload["notice"]
    assert [row["attempt_id"] for row in payload["pending_attempts"]] == [attempt]
    logger.log_egress_event(
        destination_host="127.0.0.1",
        request_id="request-123",
        result="allow",
        bytes_out=5,
        bytes_in=0,
        attempt_id=attempt,
    )
    assert authenticated_client.get(url).get_json()["pending_attempts"] == []


def test_pending_endpoint_fails_closed_on_tampered_chain(
    app, authenticated_client, tmp_path, monkeypatch
):
    logger = _enable_audit(app, tmp_path, monkeypatch)
    monkeypatch.setattr(_gateway_api_module(app), "current_user_is_owner", lambda: True)
    logger.log_egress_start(destination_host="127.0.0.1", request_id="request-123")
    path = Path(logger._immutable_log_file_path())
    path.write_bytes(path.read_bytes().replace(b"request-123", b"request-456"))
    response = authenticated_client.get("/api/v1/admin/gateway/egress-audit/pending")
    assert response.status_code == 503
    payload = response.get_json()
    assert payload == {"error": "An internal error occurred. Please try again later."}
    assert "request-123" not in response.get_data(as_text=True)
