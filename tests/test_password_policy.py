import importlib

import pytest
from sqlalchemy.exc import SQLAlchemyError


@pytest.fixture
def app_module(monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "testing")
    monkeypatch.setenv("SECRET_KEY", "unit-test-secret")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")

    app_module = importlib.import_module("app")
    flask_app = app_module.create_app(
        "testing",
        {"SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"},
        start_runtime=False,
    )

    ctx = flask_app.app_context()
    ctx.push()

    try:
        yield app_module
    finally:
        ctx.pop()


def test_password_policy_requires_complexity(app_module):
    password_meets_policy = app_module.password_meets_policy

    assert password_meets_policy("ValidPass123!") is True
    assert password_meets_policy("short1!") is False
    assert password_meets_policy("nouppercase123!") is False
    assert password_meets_policy("NOLOWERCASE123!") is False
    assert password_meets_policy("NoSymbols123") is False


def test_config_health_reports_environment_and_secret(app_module, monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "testing")
    health = app_module._config_health()

    assert health["environment"] == "testing"
    assert health["secret_key"] == "set"


def test_database_health_success_path(monkeypatch, app_module):
    class DummyConnection:
        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

        def execute(self, stmt):
            return None

    monkeypatch.setattr(app_module.db.engine, "connect", lambda: DummyConnection())

    status = app_module._database_health()
    assert status["status"] == "ok"
    assert "chromadb" in status
    assert "redis" in status
    assert "object_store" in status
    assert "memory" in status


def test_database_health_failure_path(monkeypatch, app_module):
    def failing_connect():
        raise SQLAlchemyError("boom")

    monkeypatch.setattr(app_module.db.engine, "connect", failing_connect)

    status = app_module._database_health()
    assert status["status"] == "error"
    assert status["detail"] == "unavailable"


def test_managed_data_plane_ignores_retired_rate_limit_endpoint(
    monkeypatch, app_module
):
    from flask import Flask

    monkeypatch.setenv("RATELIMIT_STORAGE_URI", "redis://legacy-host:6379/0")
    application = Flask(__name__)
    application.config["DLE_MANAGED_DATA_SERVICES"] = ("redis",)

    assert (
        app_module._rate_limit_storage_uri(
            application,
            "redis://dle_app:managed@127.0.0.1:23633/0",
            use_redis=True,
        )
        == "redis://dle_app:managed@127.0.0.1:23633/0"
    )
