from backend.security.desktop_local_auth import build_desktop_auth_signature
from models import User


def _desktop_headers(nonce=None, signature=None):
    headers = {"X-DataLogic-Desktop": "true"}
    if nonce:
        headers["X-Desktop-Auth-Nonce"] = nonce
    if signature:
        headers["X-Desktop-Auth-Signature"] = signature
    return headers


def _issue_desktop_challenge(client):
    response = client.post("/api/v1/auth/desktop/challenge", headers=_desktop_headers())
    assert response.status_code == 200
    payload = response.get_json()
    return payload["data"]["nonce"]


def _desktop_auth_headers(client, install_secret: str):
    nonce = _issue_desktop_challenge(client)
    signature = build_desktop_auth_signature(nonce, install_secret)
    return _desktop_headers(nonce=nonce, signature=signature)


def test_desktop_auto_login_requires_desktop_header(app, client, monkeypatch):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )

    response = client.post("/api/v1/auth/desktop/auto-login")
    assert response.status_code == 403
    payload = response.get_json()
    assert payload["success"] is False


def test_desktop_auto_login_rejects_fallback_identity(app, client, monkeypatch):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )
    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {
            "username": "fallback-user",
            "sid": "S-1-5-local-fallback",
            "domain": "LOCAL",
            "is_fallback": True,
        },
    )

    response = client.post(
        "/api/v1/auth/desktop/auto-login",
        headers=_desktop_auth_headers(client, "test-install-secret"),
    )
    assert response.status_code == 403
    payload = response.get_json()
    assert payload["success"] is False


def test_desktop_auto_login_rejects_invalid_challenge_signature(
    app, client, monkeypatch
):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )

    nonce = _issue_desktop_challenge(client)
    response = client.post(
        "/api/v1/auth/desktop/auto-login",
        headers=_desktop_headers(nonce=nonce, signature="invalid-signature"),
    )

    assert response.status_code == 403
    payload = response.get_json()
    assert payload["success"] is False
    assert payload["code"] == "DESKTOP_AUTH_CHALLENGE_FAILED"


def test_desktop_auto_login_defaults_first_user_to_standard_role(
    app, client, monkeypatch
):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setenv("DESKTOP_AUTOLOGIN_BOOTSTRAP_OWNER", "false")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )
    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {
            "username": "owner",
            "sid": "S-1-5-21-1000-1000-1000-1001",
            "domain": "LOCAL",
            "is_fallback": False,
        },
    )

    response = client.post(
        "/api/v1/auth/desktop/auto-login",
        headers=_desktop_auth_headers(client, "test-install-secret"),
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    # Single-mode: every authenticated user reports as the owner/admin.
    assert payload["data"]["user"]["role"] == "owner"
    assert payload["data"]["user"]["is_admin"] is True

    with app.app_context():
        user = User.query.filter_by(sid="S-1-5-21-1000-1000-1000-1001").first()
        assert user is not None


def test_desktop_auto_login_accepts_stateless_app_protocol_challenge(
    app, client, monkeypatch
):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setenv("DESKTOP_AUTOLOGIN_BOOTSTRAP_OWNER", "true")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )
    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {
            "username": "stateless-desktop",
            "sid": "S-1-5-21-1000-1000-1000-3001",
            "domain": "LOCAL",
            "is_fallback": False,
        },
    )

    nonce = _issue_desktop_challenge(client)
    signature = build_desktop_auth_signature(nonce, "test-install-secret")

    with app.test_client() as stateless_client:
        response = stateless_client.post(
            "/api/v1/auth/desktop/auto-login",
            headers=_desktop_headers(nonce=nonce, signature=signature),
        )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["user"]["username"] == "stateless-desktop"


def test_desktop_auto_login_can_bootstrap_owner_when_explicitly_enabled(
    app, client, monkeypatch
):
    monkeypatch.setenv("IS_DESKTOP_APP", "true")
    monkeypatch.setenv("DESKTOP_INSTALL_SECRET", "test-install-secret")
    monkeypatch.setenv("DESKTOP_AUTOLOGIN_BOOTSTRAP_OWNER", "true")
    monkeypatch.setattr(
        "backend.routes.auth_routes._is_windows_desktop_host", lambda: True
    )
    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {
            "username": "bootstrap-owner",
            "sid": "S-1-5-21-1000-1000-1000-9001",
            "domain": "LOCAL",
            "is_fallback": False,
        },
    )

    response = client.post(
        "/api/v1/auth/desktop/auto-login",
        headers=_desktop_auth_headers(client, "test-install-secret"),
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["user"]["role"] == "owner"
    assert payload["data"]["user"]["is_admin"] is True


class _RacingUserModel:
    """Stand-in for ``User`` whose first SID lookup misses a row another request
    commits a moment later, reproducing the first-launch provisioning race."""

    def __init__(self, winner_sid: str):
        self._winner_sid = winner_sid
        self._sid_lookups = 0

    def __call__(self):
        return User()

    @property
    def query(self):
        model = self

        class _Query:
            def filter_by(self, **kwargs):
                if kwargs.get("sid") == model._winner_sid:
                    model._sid_lookups += 1
                    if model._sid_lookups == 1:
                        return type("_Miss", (), {"first": lambda self: None})()
                return User.query.filter_by(**kwargs)

            def count(self):
                return User.query.count()

        return _Query()


def test_desktop_user_provisioning_race_reuses_the_winning_row(app, monkeypatch):
    import secrets

    from backend.auth import api_decorators
    from extensions import db

    sid = "S-1-5-21-race"
    winner = User()
    winner.username = "race_winner"
    winner.email = "race_winner@local.ukg"
    winner.set_password(secrets.token_urlsafe(32) + "!A1a")
    winner.sid = sid
    db.session.add(winner)
    db.session.commit()

    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {"sid": sid, "username": "race_loser"},
    )
    monkeypatch.setattr(api_decorators, "User", _RacingUserModel(sid))

    user = api_decorators._get_or_create_desktop_user()

    assert user.id == winner.id
    assert User.query.filter_by(sid=sid).count() == 1


def test_desktop_user_provisioning_reraises_unrelated_integrity_errors(
    app, monkeypatch
):
    import pytest
    from sqlalchemy.exc import IntegrityError

    from backend.auth import api_decorators
    from extensions import db

    monkeypatch.setattr(
        "backend.auth.windows_identity.get_windows_user_identity",
        lambda: {"sid": "S-1-5-21-other", "username": "other_user"},
    )

    def _fail_commit():
        raise IntegrityError("INSERT", {}, Exception("unrelated constraint"))

    monkeypatch.setattr(db.session, "commit", _fail_commit)

    with pytest.raises(IntegrityError):
        api_decorators._get_or_create_desktop_user()
