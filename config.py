"""Deprecated compatibility shim delegating to ``backend.config.settings``."""

import os
import warnings

from dotenv import load_dotenv

from backend.config.settings import (
    Settings,
    parse_bool_flag,
    parse_cors_origins,
)
from backend.security.secret_resolver import resolve_secret_with_source

warnings.warn(
    "config.py is deprecated; import from backend.config.settings instead.",
    DeprecationWarning,
    stacklevel=2,
)

load_dotenv()


def _resolve_secret(name: str, default: str | None = None) -> str | None:
    value, _ = resolve_secret_with_source(name, default=default)
    return value


class Config:
    """Base configuration compatibility view backed by ``Settings``."""

    APP_NAME = Settings.APP_NAME
    APP_VERSION = Settings.APP_VERSION

    SECRET_KEY = _resolve_secret("SECRET_KEY")
    JWT_SECRET_KEY = _resolve_secret("JWT_SECRET_KEY")
    JWT_ACCESS_TOKEN_EXPIRES = Settings.JWT_ACCESS_TOKEN_EXPIRES

    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_HTTPONLY = Settings.SESSION_COOKIE_HTTPONLY
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = True
    REMEMBER_COOKIE_HTTPONLY = Settings.REMEMBER_COOKIE_HTTPONLY

    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///ukg_system.db")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": Settings.DB_POOL_RECYCLE,
    }

    DEFAULT_CONFIDENCE_THRESHOLD = Settings.UKG_DEFAULT_CONFIDENCE_THRESHOLD
    MAX_SIMULATION_LAYERS = 7
    DEFAULT_REFINEMENT_STEPS = 12
    ENTROPY_SAMPLING_ENABLED = True
    MEMORY_CACHE_SIZE = Settings.MEMORY_CACHE_SIZE
    QUANTUM_SIMULATION_ENABLED = parse_bool_flag(
        os.getenv("UKG_ENABLE_QUANTUM_SIMULATION"), default=False
    )
    RECURSIVE_PROCESSING_ENABLED = True
    MAX_RECURSION_DEPTH = 8

    LOG_LEVEL = os.environ.get("LOG_LEVEL", Settings.LOG_LEVEL)
    LOG_FILE = os.environ.get("LOG_FILE", Settings.LOG_FILE)
    LOG_FORMAT = Settings.LOG_FORMAT

    CORS_ORIGINS = parse_cors_origins()

    OIDC_CLIENT_ID = os.getenv("OIDC_CLIENT_ID")
    OIDC_CLIENT_SECRET = os.getenv("OIDC_CLIENT_SECRET")
    OIDC_DISCOVERY_URL = os.getenv(
        "OIDC_DISCOVERY_URL",
        Settings.OIDC_DISCOVERY_URL,
    )


class DevelopmentConfig(Config):
    """Development defaults for local workflows."""

    DEBUG = True
    TESTING = False
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False

    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "dev-secret-key-for-local-development-only"
    )
    JWT_SECRET_KEY = os.environ.get(
        "JWT_SECRET_KEY", "dev-jwt-key-for-local-development-only"
    )

    MAX_SIMULATION_LAYERS = 5
    QUANTUM_SIMULATION_ENABLED = False
    LOG_LEVEL = "DEBUG"


class TestingConfig(Config):
    """Configuration used by automated tests."""

    DEBUG = False
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"

    MAX_SIMULATION_LAYERS = 3
    DEFAULT_REFINEMENT_STEPS = 3
    JWT_ACCESS_TOKEN_EXPIRES = 300


class ProductionConfig(Config):
    """Production configuration with secure defaults."""

    DEBUG = False
    TESTING = False

    SESSION_COOKIE_SECURE = True
    REMEMBER_COOKIE_SECURE = True

    JWT_ACCESS_TOKEN_EXPIRES = 30 * 60

    # Retained on the deprecated ProductionConfig shim for compatibility with
    # tests/test_config.py; Settings.UKG_ENABLE_QUANTUM_SIMULATION defaults False.
    QUANTUM_SIMULATION_ENABLED = True
    RECURSIVE_PROCESSING_ENABLED = True
    DEFAULT_CONFIDENCE_THRESHOLD = 0.90


class DesktopConfig(ProductionConfig):
    """Desktop/local packaged app profile."""

    DEBUG = parse_bool_flag(os.environ.get("FLASK_DEBUG"), default=False)
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", "postgresql://localhost:54320/ukg_local"
    )
    REDIS_URL = os.environ.get("REDIS_URL", Settings.REDIS_URL)
    NEO4J_URI = os.environ.get("NEO4J_URI", Settings.NEO4J_URI)
    NEO4J_USER = os.environ.get("NEO4J_USER", Settings.NEO4J_USER)
    NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD") or None

    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False

    QUANTUM_SIMULATION_ENABLED = parse_bool_flag(
        os.getenv("UKG_ENABLE_QUANTUM_SIMULATION"), default=False
    )


def get_config():
    """Return config object for the current environment."""
    env = os.environ.get("FLASK_ENV", "development")

    if parse_bool_flag(os.environ.get("IS_DESKTOP_APP"), default=False):
        return DesktopConfig()

    if env == "production":
        return ProductionConfig()
    if env == "testing":
        return TestingConfig()
    return DevelopmentConfig()
