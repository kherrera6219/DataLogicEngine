"""
Comprehensive GDPR Compliance Testing Suite

Tests for GDPR compliance endpoints covering:
- Data export (Article 20 - Data Portability)
- Data deletion, consent management and access requests, which are not
  implemented and must answer 501 instead of claiming success
- Data completeness verification
"""

import pytest
import json
from unittest.mock import patch
from datetime import datetime, timedelta, UTC
from werkzeug.security import generate_password_hash

from tests._helpers import authenticate_client_session


class TestGDPRDataExport:
    """Test GDPR data export functionality (Article 20)"""

    def test_export_user_data_authenticated(self, authenticated_client, app):
        """Test authenticated user can export their data"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        assert response.status_code == 200
        assert (
            response.mimetype == "application/json"
            or "application/octet-stream" in response.mimetype
        )
        assert "attachment" in response.headers.get("Content-Disposition", "")

    def test_export_requires_authentication(self, client):
        """Test data export requires authentication"""
        response = client.post("/api/v1/gdpr/export")

        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()["code"] == "UNAUTHORIZED"

    def test_export_contains_user_profile(self, authenticated_client, app):
        """Test export includes user profile data"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            # Parse the response data
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    assert "user_profile" in export_data
                    assert "username" in export_data["user_profile"]
                    assert "email" in export_data["user_profile"]
                except json.JSONDecodeError:
                    # File download response, can't parse inline
                    pass

    def test_export_includes_timestamp(self, authenticated_client, app):
        """Test export includes export timestamp"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    assert "export_date" in export_data
                    # Verify timestamp is recent (within 1 minute)
                    export_time = datetime.fromisoformat(
                        export_data["export_date"].replace("Z", "+00:00")
                    )
                    assert datetime.now(UTC) - export_time < timedelta(minutes=1)
                except (json.JSONDecodeError, KeyError, ValueError):
                    pass

    def test_export_includes_export_type(self, authenticated_client, app):
        """Test export identifies export type"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    assert "export_type" in export_data
                    assert export_data["export_type"] == "gdpr_data_portability"
                except (json.JSONDecodeError, KeyError):
                    pass

    def test_export_filename_includes_date(self, authenticated_client, app):
        """Test export filename includes date"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            content_disposition = response.headers.get("Content-Disposition", "")
            assert datetime.now(UTC).strftime("%Y%m%d") in content_disposition
            assert ".json" in content_disposition

    def test_export_data_structure_complete(self, authenticated_client, app):
        """Test export data structure includes all required fields"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    required_fields = [
                        "export_date",
                        "export_type",
                        "user_profile",
                        "chat_sessions",
                        "knowledge_nodes",
                        "preferences",
                        "consent_records",
                    ]
                    for field in required_fields:
                        assert field in export_data, f"Missing required field: {field}"
                except json.JSONDecodeError:
                    pytest.fail("Export data is not valid JSON")

    def test_export_valid_json_format(self, authenticated_client, app):
        """Test export produces valid JSON"""
        response = authenticated_client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                # Should be parseable as JSON
                try:
                    export_data = json.loads(data)
                    assert isinstance(export_data, dict)
                except json.JSONDecodeError:
                    pytest.fail("Export data is not valid JSON")

    @patch("backend.routes.gdpr_routes.db")
    def test_export_fails_instead_of_omitting_chat_sessions(
        self, mock_db, authenticated_client, app
    ):
        """A section that cannot be read fails the export; no partial file."""
        mock_db.session.query.side_effect = Exception("Database error")

        response = authenticated_client.post("/api/v1/gdpr/export")

        assert response.status_code == 500
        assert response.is_json
        assert response.get_json()["code"] == "DATA_EXPORT_FAILED"
        assert "attachment" not in response.headers.get("Content-Disposition", "")

    def test_export_does_not_expose_other_users_data(self, client, app):
        """Test export only includes requesting user's data"""
        with app.app_context():
            # Create two users
            from models import User, db

            # Clear existing users to avoid conflicts
            db.session.query(User).delete()
            db.session.commit()
            # ...

            user1 = User(
                username="user1",
                _email="user1@test.com",
                password_hash=generate_password_hash("SecurePass123!"),
            )
            user2 = User(
                username="user2",
                _email="user2@test.com",
                password_hash=generate_password_hash("SecurePass123!"),
            )

            db.session.add_all([user1, user2])
            db.session.commit()
            user1_id = user1.id
            user2_id = user2.id

        authenticate_client_session(client, user1_id)

        # Export data
        response = client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    # Should only contain user1's data
                    assert export_data["user_profile"]["username"] == "user1"
                    assert export_data["user_profile"]["email"] == "user1@test.com"
                except json.JSONDecodeError:
                    pass

        with app.app_context():
            # Cleanup
            for user_id in (user1_id, user2_id):
                user = db.session.get(User, user_id)
                if user is not None:
                    db.session.delete(user)
            db.session.commit()

    def test_multiple_exports_allowed(self, authenticated_client, app):
        """Test user can export data multiple times"""
        # First export
        response1 = authenticated_client.post("/api/v1/gdpr/export")
        assert response1.status_code == 200

        # Second export
        response2 = authenticated_client.post("/api/v1/gdpr/export")
        assert response2.status_code == 200


NOT_IMPLEMENTED_CODE = "DATA_RIGHTS_REQUEST_NOT_IMPLEMENTED"


def _assert_not_implemented(response):
    """Unbuilt data-rights requests must say so, never claim success."""
    assert response.status_code == 501
    payload = response.get_json()
    assert payload["success"] is False
    assert payload["code"] == NOT_IMPLEMENTED_CODE
    assert "request_id" not in json.dumps(payload)


class TestGDPRDataDeletion:
    """Deletion requests are not implemented and must not pretend otherwise."""

    def test_deletion_request_answers_not_implemented(self, authenticated_client, app):
        _assert_not_implemented(authenticated_client.post("/api/v1/gdpr/delete"))

    def test_deletion_requires_authentication(self, client):
        """Test deletion request requires authentication"""
        response = client.post("/api/v1/gdpr/delete")

        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()["code"] == "UNAUTHORIZED"

    def test_deletion_request_promises_no_grace_period_or_schedule(
        self, authenticated_client, app
    ):
        payload = authenticated_client.post("/api/v1/gdpr/delete").get_json()

        assert "data" not in payload
        for promise in ("grace_period", "scheduled_deletion", "instructions"):
            assert promise not in json.dumps(payload)


class TestGDPRConsentManagement:
    """Consent preferences are not stored, so none are reported or saved."""

    def test_get_consent_answers_not_implemented(self, authenticated_client, app):
        _assert_not_implemented(authenticated_client.get("/api/v1/gdpr/consent"))

    def test_get_consent_reports_no_invented_values(self, authenticated_client, app):
        payload = authenticated_client.get("/api/v1/gdpr/consent").get_json()

        for category in (
            "analytics",
            "marketing_emails",
            "third_party_sharing",
            "ai_training",
            "personalization",
        ):
            assert category not in payload

    def test_get_consent_requires_authentication(self, client):
        """Test getting consent status requires authentication"""
        response = client.get("/api/v1/gdpr/consent")

        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()["code"] == "UNAUTHORIZED"

    def test_update_consent_answers_not_implemented(self, authenticated_client, app):
        _assert_not_implemented(
            authenticated_client.post(
                "/api/v1/gdpr/consent",
                json={"analytics": False, "marketing_emails": True},
            )
        )

    def test_update_consent_requires_authentication(self, client):
        """Test updating consent requires authentication"""
        response = client.post("/api/v1/gdpr/consent", json={"analytics": False})

        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()["code"] == "UNAUTHORIZED"


class TestGDPRAccessRequests:
    """Access requests are not implemented; /export is the working path."""

    def test_access_request_answers_not_implemented(self, authenticated_client, app):
        _assert_not_implemented(
            authenticated_client.post(
                "/api/v1/gdpr/access-request", json={"type": "full_export"}
            )
        )

    def test_access_request_requires_authentication(self, client):
        """Test access request requires authentication"""
        response = client.post("/api/v1/gdpr/access-request")

        assert response.status_code == 401
        assert response.is_json
        assert response.get_json()["code"] == "UNAUTHORIZED"

    def test_access_request_promises_no_response_time_or_contact(
        self, authenticated_client, app
    ):
        payload = authenticated_client.post(
            "/api/v1/gdpr/access-request", json={}
        ).get_json()

        for promise in ("estimated_response_time", "contact_email", "30 days"):
            assert promise not in json.dumps(payload)


class TestGDPRComplianceRequirements:
    """Test GDPR compliance requirements"""

    def test_data_export_within_time_limit(self, authenticated_client, app):
        """Test data export completes within reasonable time"""
        import time

        start_time = time.time()
        response = authenticated_client.post("/api/v1/gdpr/export")
        elapsed = time.time() - start_time

        assert response.status_code == 200
        # Export should complete in under 10 seconds
        assert elapsed < 10

    def test_consent_withdrawal_is_not_falsely_confirmed(
        self, authenticated_client, app
    ):
        """Nothing stores consent, so a withdrawal must not be confirmed."""
        _assert_not_implemented(
            authenticated_client.post(
                "/api/v1/gdpr/consent",
                json={
                    "analytics": False,
                    "marketing_emails": False,
                    "third_party_sharing": False,
                    "ai_training": False,
                    "personalization": False,
                },
            )
        )

    def test_user_only_accesses_own_data(self, client, app):
        """Test users can only access their own data"""
        with app.app_context():
            from models import User, db

            # Create two users
            user1 = User(
                username="privacy1",
                _email="privacy1@test.com",
                password_hash=generate_password_hash("SecurePass123!"),
            )
            user2 = User(
                username="privacy2",
                _email="privacy2@test.com",
                password_hash=generate_password_hash("SecurePass123!"),
            )

            db.session.add_all([user1, user2])
            db.session.commit()
            user1_id = user1.id
            user2_id = user2.id

        authenticate_client_session(client, user1_id)

        # Try to export data
        response = client.post("/api/v1/gdpr/export")

        if response.status_code == 200:
            data = response.get_data()
            if data:
                try:
                    export_data = json.loads(data)
                    # Should only see user1's data
                    assert export_data["user_profile"]["username"] == "privacy1"
                except json.JSONDecodeError:
                    pass

        with app.app_context():
            # Cleanup
            for user_id in (user1_id, user2_id):
                user = db.session.get(User, user_id)
                if user is not None:
                    db.session.delete(user)
            db.session.commit()


class TestGDPRErrorHandling:
    """Test error handling in GDPR endpoints"""

    @patch("backend.routes.gdpr_routes.db")
    def test_export_handles_database_errors(self, mock_db, authenticated_client, app):
        """Test export handles database errors gracefully"""
        mock_db.session.query.side_effect = Exception("Database error")

        response = authenticated_client.post("/api/v1/gdpr/export")

        assert response.status_code == 500
        assert response.get_json()["code"] == "DATA_EXPORT_FAILED"

    def test_consent_update_with_invalid_json(self, authenticated_client, app):
        """Invalid JSON gets the same honest answer: consent is not stored."""
        response = authenticated_client.post(
            "/api/v1/gdpr/consent", data="invalid json", content_type="application/json"
        )

        _assert_not_implemented(response)


class TestGDPRIntegration:
    """Integration tests for GDPR workflows"""

    def test_complete_gdpr_workflow(self, client, app):
        """Test complete GDPR workflow: export, consent, deletion"""
        # The public web login route was intentionally removed (desktop-only
        # auto-login). Seed the Flask-Login session directly to match the
        # session a successful desktop auto-login would produce.
        from tests.conftest import seed_login_session

        seed_login_session(client, app, username="gdpruser", email="gdpr@test.com")

        with app.app_context():
            # Step 1: Export data
            export_response = client.post("/api/v1/gdpr/export")
            assert export_response.status_code == 200

        # Steps 2-4: consent and deletion are not implemented and say so.
        _assert_not_implemented(client.get("/api/v1/gdpr/consent"))
        _assert_not_implemented(
            client.post("/api/v1/gdpr/consent", json={"analytics": False})
        )
        _assert_not_implemented(client.post("/api/v1/gdpr/delete"))

        # User cleanup is handled by the per-test schema teardown in conftest.

    def test_repeated_export_requests_consistent(self, authenticated_client, app):
        """Test repeated export requests return consistent data"""
        # First export
        response1 = authenticated_client.post("/api/v1/gdpr/export")
        # Second export immediately after
        response2 = authenticated_client.post("/api/v1/gdpr/export")

        assert response1.status_code == 200
        assert response2.status_code == 200

        # Both should succeed
        data1 = response1.get_data()
        data2 = response2.get_data()

        # Both should have data
        assert len(data1) > 0
        assert len(data2) > 0


def test_export_persisted_chat_uuid_and_messages(authenticated_client, app):
    from extensions import db
    from models import User, ChatSession, ChatMessage

    with app.app_context():
        owner = db.session.query(User).filter_by(username="testuser").one()
        chat = ChatSession(user_id=owner.id, title="Synthetic export")
        db.session.add(chat)
        db.session.flush()
        identifier = str(chat.id)
        db.session.add(
            ChatMessage(session_id=chat.id, role="user", content="Synthetic content")
        )
        db.session.commit()
    response = authenticated_client.post("/api/v1/gdpr/export")
    assert response.status_code == 200
    assert response.mimetype == "application/json"
    sessions = response.get_json()["chat_sessions"]
    exported = next(row for row in sessions if row["id"] == identifier)
    assert [(m["role"], m["content"]) for m in exported["messages"]] == [
        ("user", "Synthetic content")
    ]


def test_desktop_export_scope_and_degraded_receipt(
    authenticated_client, app, monkeypatch
):
    import extensions
    from extensions import db
    from models import (
        User,
        ChatSession,
        KnowledgeGraphNode,
        SimulationSession,
        UserAIPreferences,
    )

    with app.app_context():
        owner = db.session.query(User).filter_by(username="testuser").one()
        db.session.add_all(
            [
                ChatSession(user_id=owner.id, title="excluded-chat"),
                KnowledgeGraphNode(uid="excluded-node", content="excluded-document"),
                UserAIPreferences(
                    user_id=owner.id, preferred_model="excluded-preference"
                ),
                SimulationSession(
                    user_id=owner.id,
                    session_id="fixture",
                    status="completed",
                    results={"result": 42},
                ),
            ]
        )
        db.session.commit()

    def unavailable(**kwargs):
        raise OSError("unavailable")

    monkeypatch.setattr(extensions.audit_logger, "log_audit_event", unavailable)
    response = authenticated_client.get("/api/v1/user/data/export")
    assert response.status_code == 200
    assert response.headers["X-DLE-Audit-Reference"]
    data = response.get_json()
    assert set(data) == {
        "profile",
        "simulations",
        "simulation_count",
        "version",
        "export_date",
        "notice",
    }
    assert data["profile"]["username"] == "testuser"
    assert any(
        row["session_id"] == "fixture" and row["results"] == {"result": 42}
        for row in data["simulations"]
    )
    assert b"excluded-" not in response.data
