"""The desktop owner's own requests are not throttled by the global IP limit.

The desktop window and every client app share 127.0.0.1, so the global
"200 per hour" default could throttle the owner's screens.
"""

from __future__ import annotations

from flask import Flask
from flask_login import LoginManager, UserMixin, login_user

import app as app_module  # noqa: F401  registers the limiter filter
from extensions import limiter


class _Owner(UserMixin):
    id = "owner"


def _rate_limited_app() -> Flask:
    flask_app = Flask(__name__)
    flask_app.config.update(
        TESTING=True,
        SECRET_KEY="test",
        RATELIMIT_ENABLED=True,
        RATELIMIT_DEFAULT="2 per hour",
        RATELIMIT_STORAGE_URI="memory://",
    )
    login = LoginManager()
    login.init_app(flask_app)
    login.user_loader(lambda user_id: _Owner() if user_id == "owner" else None)
    limiter.init_app(flask_app)

    @flask_app.route("/probe")
    def probe() -> str:
        return "ok"

    @flask_app.route("/sign-in")
    @limiter.exempt
    def sign_in() -> str:
        login_user(_Owner())
        return "signed in"

    return flask_app


def test_signed_in_owner_is_not_counted_against_the_global_limit() -> None:
    client = _rate_limited_app().test_client()
    client.get("/sign-in")
    assert 429 not in [client.get("/probe").status_code for _ in range(5)]


def test_anonymous_requests_keep_the_global_limit() -> None:
    client = _rate_limited_app().test_client()
    assert [client.get("/probe").status_code for _ in range(3)] == [200, 200, 429]
