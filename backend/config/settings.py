"""
Centralized Configuration Settings Module.

This module provides the single typed source of truth for all configurable
values and boolean flag parsing, eliminating hardcoded credentials and
duplicate config definitions throughout the codebase.

All settings can be overridden via environment variables.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from backend.product_version import PRODUCT_VERSION

_TRUE_BOOL_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_BOOL_VALUES = frozenset({"0", "false", "no", "off"})


def parse_bool_flag(value: Any, default: bool = False) -> bool:
    """Parse a boolean environment/config flag strictly.

    Accepts ``None`` or blank strings (returning ``default``), booleans, and
    the canonical string tokens ``1/true/yes/on`` and ``0/false/no/off``
    (case-insensitive, surrounding whitespace stripped). Raises ``ValueError``
    for any unexpected value so misconfigurations fail loudly.
    """
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if not normalized:
            return default
        if normalized in _TRUE_BOOL_VALUES:
            return True
        if normalized in _FALSE_BOOL_VALUES:
            return False
    raise ValueError(f"Invalid boolean flag value: {value!r}")


def _env_bool_setting(name: str, default: bool = False) -> bool:
    return parse_bool_flag(os.getenv(name), default=default)


def default_data_dir() -> str:
    """Return the default base data directory for the current platform."""
    base_default = "data"
    if os.name == "nt":
        program_data = os.environ.get("PROGRAMDATA", "C:\\ProgramData")
        base_default = os.path.join(program_data, "DataLogicEngine")
    return os.environ.get("UKG_DATA_DIR", base_default)


def default_desktop_db_url() -> str:
    """Resolve the desktop database URL without hardcoded passwords."""
    env_url = os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    if os.name == "nt":
        db_user = "ukg_app"
        db_name = "ukg_local"
        db_host = "localhost"
        db_port = 5432
        db_pwd = os.environ.get("UKG_DB_PASSWORD")
        if db_pwd:
            return f"postgresql://{db_user}:{db_pwd}@{db_host}:{db_port}/{db_name}"
        return f"postgresql://{db_user}@{db_host}:{db_port}/{db_name}"
    return "postgresql://localhost/ukg"


def parse_cors_origins(raw: str | None = None) -> list[str]:
    """Parse a comma-separated CORS origin list from ``raw`` or env."""
    source = (
        os.environ.get(
            "CORS_ORIGINS",
            "http://localhost:3000,http://localhost:8080",
        )
        if raw is None
        else raw
    )
    return [origin.strip() for origin in source.split(",") if origin.strip()]


class Settings:
    """Centralized application settings with environment variable support."""

    # ==========================================================================
    # APPLICATION IDENTITY & RUNTIME DEFAULTS
    # ==========================================================================
    APP_NAME: str = "Universal Knowledge Graph"
    APP_VERSION: str = PRODUCT_VERSION
    ENV: str = os.getenv("ENV", "development")
    FLASK_ENV: str = os.getenv("FLASK_ENV", "development")
    DEBUG: bool = _env_bool_setting("DEBUG", False)
    FLASK_DEBUG: bool = _env_bool_setting("FLASK_DEBUG", False)
    IS_DESKTOP_APP: bool = _env_bool_setting("IS_DESKTOP_APP", False)
    API_GATEWAY_PORT: int = int(os.getenv("API_GATEWAY_PORT", "5000"))
    FRONTEND_PORT: int = int(os.getenv("FRONTEND_PORT", "3000"))
    SERVICE_BIND_HOST: str = os.getenv("SERVICE_BIND_HOST", "127.0.0.1")
    API_HOST: str = os.getenv("API_HOST", SERVICE_BIND_HOST)
    STARTUP_TIMEOUT_SECONDS: int = int(os.getenv("STARTUP_TIMEOUT_SECONDS", "30"))

    # ==========================================================================
    # SESSION & AUTHENTICATION
    # ==========================================================================
    SESSION_LIFETIME_MINUTES: int = int(os.getenv("SESSION_LIFETIME_MINUTES", "30"))
    SESSION_COOKIE_SECURE: bool = _env_bool_setting("SESSION_COOKIE_SECURE", True)
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = os.getenv("SESSION_COOKIE_SAMESITE", "Strict")
    REMEMBER_COOKIE_SECURE: bool = _env_bool_setting("REMEMBER_COOKIE_SECURE", True)
    REMEMBER_COOKIE_HTTPONLY: bool = True
    JWT_ACCESS_TOKEN_EXPIRES: int = int(os.getenv("JWT_ACCESS_TOKEN_EXPIRES", "3600"))
    JWT_EXPIRY_DAYS: int = int(os.getenv("JWT_EXPIRY_DAYS", "7"))

    OIDC_CLIENT_ID: str | None = os.getenv("OIDC_CLIENT_ID")
    OIDC_CLIENT_SECRET: str | None = os.getenv("OIDC_CLIENT_SECRET")
    OIDC_DISCOVERY_URL: str = os.getenv(
        "OIDC_DISCOVERY_URL",
        "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
    )

    # Account lockout settings
    MAX_FAILED_LOGIN_ATTEMPTS: int = int(os.getenv("MAX_FAILED_LOGIN_ATTEMPTS", "5"))
    ACCOUNT_LOCKOUT_MINUTES: int = int(os.getenv("ACCOUNT_LOCKOUT_MINUTES", "30"))

    # Password policy
    PASSWORD_MIN_LENGTH: int = int(os.getenv("PASSWORD_MIN_LENGTH", "12"))
    PASSWORD_EXPIRY_DAYS: int = int(os.getenv("PASSWORD_EXPIRY_DAYS", "90"))
    PASSWORD_HISTORY_COUNT: int = int(os.getenv("PASSWORD_HISTORY_COUNT", "5"))

    # ==========================================================================
    # RATE LIMITING
    # ==========================================================================
    GLOBAL_RATE_LIMIT: str = os.getenv("GLOBAL_RATE_LIMIT", "200 per hour")
    AUTH_RATE_LIMIT: str = os.getenv("AUTH_RATE_LIMIT", "10 per minute")
    ADMIN_RATE_LIMIT: str = os.getenv("ADMIN_RATE_LIMIT", "30 per minute")
    API_RATE_LIMIT: str = os.getenv("API_RATE_LIMIT", "100 per minute")
    GATEWAY_RATE_LIMIT: str = os.getenv("GATEWAY_RATE_LIMIT", "60 per minute")

    # ==========================================================================
    # CIRCUIT BREAKER (LLM Gateway)
    # ==========================================================================
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = int(
        os.getenv("CIRCUIT_BREAKER_FAILURE_THRESHOLD", "5")
    )
    CIRCUIT_BREAKER_RECOVERY_TIMEOUT: int = int(
        os.getenv("CIRCUIT_BREAKER_RECOVERY_TIMEOUT", "60")
    )
    CIRCUIT_BREAKER_HALF_OPEN_REQUESTS: int = int(
        os.getenv("CIRCUIT_BREAKER_HALF_OPEN_REQUESTS", "3")
    )

    # ==========================================================================
    # REQUEST HANDLING & CORS
    # ==========================================================================
    REQUEST_TIMEOUT_SECONDS: int = int(os.getenv("REQUEST_TIMEOUT_SECONDS", "30"))
    MAX_CONTENT_LENGTH: int = int(
        os.getenv("MAX_CONTENT_LENGTH", str(16 * 1024 * 1024))
    )  # 16MB
    CORS_ORIGINS: list[str] = parse_cors_origins()

    # ==========================================================================
    # CACHING
    # ==========================================================================
    DEFAULT_CACHE_TTL: int = int(os.getenv("DEFAULT_CACHE_TTL", "300"))  # 5 minutes
    UKG_CACHE_TTL: int = int(os.getenv("UKG_CACHE_TTL", "300"))
    STATS_CACHE_TTL: int = int(
        os.getenv("STATS_CACHE_TTL", "60")
    )  # 1 minute for dashboard stats
    MEMORY_CACHE_SIZE: int = int(os.getenv("MEMORY_CACHE_SIZE", "4096"))

    # ==========================================================================
    # PAGINATION
    # ==========================================================================
    DEFAULT_PAGE_SIZE: int = int(os.getenv("DEFAULT_PAGE_SIZE", "50"))
    MAX_PAGE_SIZE: int = int(os.getenv("MAX_PAGE_SIZE", "100"))

    # ==========================================================================
    # DATABASE & LOCAL DATA STORES
    # ==========================================================================
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///ukg_system.db")
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:63790/0")
    NEO4J_URI: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USER: str = os.getenv("NEO4J_USER", "neo4j")
    NEO4J_PASSWORD: str | None = os.getenv("NEO4J_PASSWORD") or None
    DB_POOL_SIZE: int = int(os.getenv("DB_POOL_SIZE", "20"))
    DB_POOL_MAX_OVERFLOW: int = int(os.getenv("DB_POOL_MAX_OVERFLOW", "30"))
    DB_POOL_TIMEOUT: int = int(os.getenv("DB_POOL_TIMEOUT", "30"))
    DB_POOL_RECYCLE: int = int(os.getenv("DB_POOL_RECYCLE", "300"))

    # ==========================================================================
    # LLM GATEWAY
    # ==========================================================================
    LLM_DEFAULT_MAX_TOKENS: int = int(os.getenv("LLM_DEFAULT_MAX_TOKENS", "4096"))
    LLM_DEFAULT_TEMPERATURE: float = float(os.getenv("LLM_DEFAULT_TEMPERATURE", "0.7"))
    LLM_REQUEST_TIMEOUT: int = int(os.getenv("LLM_REQUEST_TIMEOUT", "120"))

    # ==========================================================================
    # UKG SIMULATION
    # ==========================================================================
    UKG_MAX_SIMULATION_LAYERS: int = int(os.getenv("UKG_MAX_SIMULATION_LAYERS", "10"))
    UKG_DEFAULT_CONFIDENCE_THRESHOLD: float = float(
        os.getenv("UKG_DEFAULT_CONFIDENCE_THRESHOLD", "0.85")
    )
    UKG_ENABLE_QUANTUM_SIMULATION: bool = _env_bool_setting(
        "UKG_ENABLE_QUANTUM_SIMULATION", False
    )

    # ==========================================================================
    # SECURITY
    # ==========================================================================
    ALLOWED_ROLES: frozenset[str] = frozenset(
        {
            "owner",
            "super_admin",
            "admin",
            "security_officer",
            "auditor",
            "data_scientist",
            "developer",
            "analyst",
            "user",
            "guest",
            "viewer",
        }
    )
    PROTECTED_ROLES: frozenset[str] = frozenset(
        {"owner", "super_admin"}
    )  # Cannot be assigned via API

    # ==========================================================================
    # OBSERVABILITY
    # ==========================================================================
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FILE: str = os.getenv("LOG_FILE", "ukg_system.log")
    LOG_FORMAT: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    SENTRY_TRACES_SAMPLE_RATE: float = float(
        os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0.1")
    )
    SENTRY_PROFILES_SAMPLE_RATE: float = float(
        os.getenv("SENTRY_PROFILES_SAMPLE_RATE", "0.1")
    )

    @classmethod
    def get(cls, key: str, default: Any = None) -> Any:
        """Get a setting value by key name."""
        return getattr(cls, key, default)

    @classmethod
    def to_dict(cls) -> dict[str, Any]:
        """Export all settings as dictionary (for debugging, excludes secrets)."""
        return {
            key: value
            for key, value in vars(cls).items()
            if not key.startswith("_")
            and not callable(value)
            and "SECRET" not in key
            and "KEY" not in key
            and "PASSWORD" not in key
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Get singleton Settings instance."""
    return Settings()


# Convenience exports
settings = get_settings()

__all__ = [
    "Settings",
    "default_data_dir",
    "default_desktop_db_url",
    "get_settings",
    "parse_bool_flag",
    "parse_cors_origins",
    "settings",
]
