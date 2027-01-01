"""
Centralized Configuration Settings Module.

This module provides the single typed source of truth for all configurable
values and boolean flag parsing, eliminating hardcoded credentials and
duplicate config definitions throughout the codebase.

All settings can be overridden via environment variables.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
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
    try:
        return parse_bool_flag(os.getenv(name), default=default)
    except ValueError as exc:
        raise ValueError(f"Invalid boolean setting: {name}") from exc


def _env_int_setting(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer setting: {name}") from exc


def _env_float_setting(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float setting: {name}") from exc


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
    API_GATEWAY_PORT: int = _env_int_setting("API_GATEWAY_PORT", 5000)
    FRONTEND_PORT: int = _env_int_setting("FRONTEND_PORT", 3000)
    SERVICE_BIND_HOST: str = os.getenv("SERVICE_BIND_HOST", "127.0.0.1")
    API_HOST: str = os.getenv("API_HOST", SERVICE_BIND_HOST)
    STARTUP_TIMEOUT_SECONDS: int = _env_int_setting("STARTUP_TIMEOUT_SECONDS", 30)

    # ==========================================================================
    # SESSION & AUTHENTICATION
    # ==========================================================================
    SESSION_LIFETIME_MINUTES: int = _env_int_setting("SESSION_LIFETIME_MINUTES", 30)
    SESSION_COOKIE_SECURE: bool = _env_bool_setting("SESSION_COOKIE_SECURE", True)
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = os.getenv("SESSION_COOKIE_SAMESITE", "Strict")
    REMEMBER_COOKIE_SECURE: bool = _env_bool_setting("REMEMBER_COOKIE_SECURE", True)
    REMEMBER_COOKIE_HTTPONLY: bool = True
    JWT_ACCESS_TOKEN_EXPIRES: int = _env_int_setting("JWT_ACCESS_TOKEN_EXPIRES", 3600)
    JWT_EXPIRY_DAYS: int = _env_int_setting("JWT_EXPIRY_DAYS", 7)

    OIDC_CLIENT_ID: str | None = os.getenv("OIDC_CLIENT_ID")
    OIDC_CLIENT_SECRET: str | None = os.getenv("OIDC_CLIENT_SECRET")
    OIDC_DISCOVERY_URL: str = os.getenv(
        "OIDC_DISCOVERY_URL",
        "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
    )

    # Account lockout settings
    MAX_FAILED_LOGIN_ATTEMPTS: int = _env_int_setting("MAX_FAILED_LOGIN_ATTEMPTS", 5)
    ACCOUNT_LOCKOUT_MINUTES: int = _env_int_setting("ACCOUNT_LOCKOUT_MINUTES", 30)

    # Password policy
    PASSWORD_MIN_LENGTH: int = _env_int_setting("PASSWORD_MIN_LENGTH", 12)
    PASSWORD_EXPIRY_DAYS: int = _env_int_setting("PASSWORD_EXPIRY_DAYS", 90)
    PASSWORD_HISTORY_COUNT: int = _env_int_setting("PASSWORD_HISTORY_COUNT", 5)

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
    CIRCUIT_BREAKER_FAILURE_THRESHOLD: int = _env_int_setting(
        "CIRCUIT_BREAKER_FAILURE_THRESHOLD", 5
    )
    CIRCUIT_BREAKER_RECOVERY_TIMEOUT: int = _env_int_setting(
        "CIRCUIT_BREAKER_RECOVERY_TIMEOUT", 60
    )
    CIRCUIT_BREAKER_HALF_OPEN_REQUESTS: int = _env_int_setting(
        "CIRCUIT_BREAKER_HALF_OPEN_REQUESTS", 3
    )

    # ==========================================================================
    # REQUEST HANDLING & CORS
    # ==========================================================================
    REQUEST_TIMEOUT_SECONDS: int = _env_int_setting("REQUEST_TIMEOUT_SECONDS", 30)
    MAX_CONTENT_LENGTH: int = _env_int_setting(
        "MAX_CONTENT_LENGTH", 16 * 1024 * 1024
    )  # 16MB
    CORS_ORIGINS: list[str] = parse_cors_origins()

    # ==========================================================================
    # CACHING
    # ==========================================================================
    DEFAULT_CACHE_TTL: int = _env_int_setting("DEFAULT_CACHE_TTL", 300)  # 5 minutes
    UKG_CACHE_TTL: int = _env_int_setting("UKG_CACHE_TTL", 300)
    STATS_CACHE_TTL: int = _env_int_setting(
        "STATS_CACHE_TTL", 60
    )  # 1 minute for dashboard stats
    MEMORY_CACHE_SIZE: int = _env_int_setting("MEMORY_CACHE_SIZE", 4096)

    # ==========================================================================
    # PAGINATION
    # ==========================================================================
    DEFAULT_PAGE_SIZE: int = _env_int_setting("DEFAULT_PAGE_SIZE", 50)
    MAX_PAGE_SIZE: int = _env_int_setting("MAX_PAGE_SIZE", 100)

    # ==========================================================================
    # DATABASE & LOCAL DATA STORES
    # ==========================================================================
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///ukg_system.db")
    REDIS_URL: str = os.getenv("REDIS_URL", "redis://localhost:63790/0")
    NEO4J_URI: str = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USER: str = os.getenv("NEO4J_USER", "neo4j")
    NEO4J_PASSWORD: str | None = os.getenv("NEO4J_PASSWORD") or None
    DB_POOL_SIZE: int = _env_int_setting("DB_POOL_SIZE", 20)
    DB_POOL_MAX_OVERFLOW: int = _env_int_setting("DB_POOL_MAX_OVERFLOW", 30)
    DB_POOL_TIMEOUT: int = _env_int_setting("DB_POOL_TIMEOUT", 30)
    DB_POOL_RECYCLE: int = _env_int_setting("DB_POOL_RECYCLE", 300)

    # ==========================================================================
    # LLM GATEWAY
    # ==========================================================================
    LLM_DEFAULT_MAX_TOKENS: int = _env_int_setting("LLM_DEFAULT_MAX_TOKENS", 4096)
    LLM_DEFAULT_TEMPERATURE: float = _env_float_setting("LLM_DEFAULT_TEMPERATURE", 0.7)
    LLM_REQUEST_TIMEOUT: int = _env_int_setting("LLM_REQUEST_TIMEOUT", 120)

    # ==========================================================================
    # UKG SIMULATION
    # ==========================================================================
    UKG_MAX_SIMULATION_LAYERS: int = _env_int_setting("UKG_MAX_SIMULATION_LAYERS", 10)
    UKG_DEFAULT_CONFIDENCE_THRESHOLD: float = _env_float_setting(
        "UKG_DEFAULT_CONFIDENCE_THRESHOLD", 0.85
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
    SENTRY_TRACES_SAMPLE_RATE: float = _env_float_setting(
        "SENTRY_TRACES_SAMPLE_RATE", 0.1
    )
    SENTRY_PROFILES_SAMPLE_RATE: float = _env_float_setting(
        "SENTRY_PROFILES_SAMPLE_RATE", 0.1
    )

    @classmethod
    def validate(cls, environ: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Validate configuration strictly; raise ``ValueError`` naming keys only.

        Never includes raw setting values in error messages so accidentally
        misplaced secrets cannot leak into startup logs or tracebacks.
        """
        source: Mapping[str, Any] = environ if environ is not None else vars(cls)
        issues: list[str] = []

        bool_keys = (
            "DEBUG",
            "FLASK_DEBUG",
            "IS_DESKTOP_APP",
            "SESSION_COOKIE_SECURE",
            "REMEMBER_COOKIE_SECURE",
            "UKG_ENABLE_QUANTUM_SIMULATION",
        )
        for key in bool_keys:
            if key in source:
                try:
                    parse_bool_flag(source[key], default=bool(getattr(cls, key)))
                except ValueError:
                    issues.append(f"{key}:invalid_boolean")

        int_bounds: dict[str, tuple[int, int]] = {
            "API_GATEWAY_PORT": (1, 65535),
            "FRONTEND_PORT": (1, 65535),
            "STARTUP_TIMEOUT_SECONDS": (1, 600),
            "SESSION_LIFETIME_MINUTES": (1, 10080),
            "JWT_ACCESS_TOKEN_EXPIRES": (60, 86400 * 30),
            "JWT_EXPIRY_DAYS": (1, 365),
            "MAX_FAILED_LOGIN_ATTEMPTS": (1, 100),
            "ACCOUNT_LOCKOUT_MINUTES": (1, 1440),
            "PASSWORD_MIN_LENGTH": (8, 256),
            "PASSWORD_EXPIRY_DAYS": (1, 3650),
            "PASSWORD_HISTORY_COUNT": (0, 100),
            "CIRCUIT_BREAKER_FAILURE_THRESHOLD": (1, 1000),
            "CIRCUIT_BREAKER_RECOVERY_TIMEOUT": (1, 3600),
            "CIRCUIT_BREAKER_HALF_OPEN_REQUESTS": (1, 100),
            "REQUEST_TIMEOUT_SECONDS": (1, 600),
            "MAX_CONTENT_LENGTH": (1024, 1024 * 1024 * 1024),
            "DEFAULT_CACHE_TTL": (0, 86400 * 7),
            "UKG_CACHE_TTL": (0, 86400 * 7),
            "STATS_CACHE_TTL": (0, 86400),
            "MEMORY_CACHE_SIZE": (16, 1024 * 1024),
            "DEFAULT_PAGE_SIZE": (1, 1000),
            "MAX_PAGE_SIZE": (1, 10000),
            "DB_POOL_SIZE": (1, 500),
            "DB_POOL_MAX_OVERFLOW": (0, 500),
            "DB_POOL_TIMEOUT": (1, 300),
            "DB_POOL_RECYCLE": (1, 86400),
            "LLM_DEFAULT_MAX_TOKENS": (1, 1_000_000),
            "LLM_REQUEST_TIMEOUT": (1, 600),
            "UKG_MAX_SIMULATION_LAYERS": (1, 20),
        }
        parsed_ints: dict[str, int] = {}
        for key, (low, high) in int_bounds.items():
            raw = source.get(key, getattr(cls, key))
            if isinstance(raw, bool):
                issues.append(f"{key}:invalid_integer")
                continue
            try:
                val = int(raw)
            except (TypeError, ValueError):
                issues.append(f"{key}:invalid_integer")
                continue
            parsed_ints[key] = val
            if val < low or val > high:
                issues.append(f"{key}:out_of_range")

        if (
            "DEFAULT_PAGE_SIZE" in parsed_ints
            and "MAX_PAGE_SIZE" in parsed_ints
            and parsed_ints["DEFAULT_PAGE_SIZE"] > parsed_ints["MAX_PAGE_SIZE"]
        ):
            issues.append("DEFAULT_PAGE_SIZE:exceeds_MAX_PAGE_SIZE")

        float_bounds: dict[str, tuple[float, float]] = {
            "LLM_DEFAULT_TEMPERATURE": (0.0, 2.0),
            "UKG_DEFAULT_CONFIDENCE_THRESHOLD": (0.0, 1.0),
            "SENTRY_TRACES_SAMPLE_RATE": (0.0, 1.0),
            "SENTRY_PROFILES_SAMPLE_RATE": (0.0, 1.0),
        }
        for key, (flow, fhigh) in float_bounds.items():
            raw = source.get(key, getattr(cls, key))
            if isinstance(raw, bool):
                issues.append(f"{key}:invalid_float")
                continue
            try:
                fval = float(raw)
            except (TypeError, ValueError):
                issues.append(f"{key}:invalid_float")
                continue
            if not (flow <= fval <= fhigh):
                issues.append(f"{key}:out_of_range")

        same_site = (
            str(source.get("SESSION_COOKIE_SAMESITE", cls.SESSION_COOKIE_SAMESITE))
            .strip()
            .lower()
        )
        if same_site not in {"lax", "strict", "none"}:
            issues.append("SESSION_COOKIE_SAMESITE:invalid_choice")

        log_level = str(source.get("LOG_LEVEL", cls.LOG_LEVEL)).strip().upper()
        if log_level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            issues.append("LOG_LEVEL:invalid_choice")

        if issues:
            raise ValueError(
                "Invalid configuration settings (values omitted): " + ", ".join(issues)
            )
        return {"valid": True, "issues": []}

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
