"""The renderer's health poll must not be throttled by the global rate limit.

The desktop renderer polls GET /api/v1/health every 30 seconds. With the
default "200 per hour" limit applied to it, an open window plus ordinary page
loads exhausted the budget and the app reported the backend as offline.
"""

from __future__ import annotations

from flask import Flask

from backend.routes.api_routes import api_bp
from extensions import limiter


def _rate_limited_app() -> Flask:
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        RATELIMIT_ENABLED=True,
        RATELIMIT_DEFAULT="2 per hour",
        RATELIMIT_STORAGE_URI="memory://",
        SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
    )
    limiter.init_app(app)
    app.register_blueprint(api_bp)

    @app.route("/limited-probe")
    def limited_probe() -> str:
        return "ok"

    return app


def test_api_health_is_not_counted_against_the_global_limit() -> None:
    client = _rate_limited_app().test_client()

    # The control route proves the low default limit is actually enforced here.
    control = [client.get("/limited-probe").status_code for _ in range(3)]
    assert control == [200, 200, 429]

    health = [client.get("/api/v1/health").status_code for _ in range(5)]
    assert 429 not in health
