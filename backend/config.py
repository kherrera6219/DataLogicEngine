"""Deprecated compatibility shim delegating to ``backend.config.settings``."""

import os
import secrets
import warnings

from backend.config.settings import Settings
from backend.llm_gateway.model_defaults import OPENAI_LATEST_MODEL
from backend.security.secret_resolver import resolve_secret_with_source

warnings.warn(
    "backend.config is deprecated; import from backend.config.settings instead.",
    DeprecationWarning,
    stacklevel=2,
)


class APIConfig:
    """Deprecated API configuration view backed by ``Settings``."""

    def __init__(self) -> None:
        self.openai_api_key, _ = resolve_secret_with_source(
            "OPENAI_API_KEY", default=""
        )
        self.openai_model = os.environ.get("OPENAI_MODEL", OPENAI_LATEST_MODEL)
        self.app_version = "2.4.0"

        self.db_url = os.environ.get("DATABASE_URL", "sqlite:///ukg_production.db")

        self.jwt_secret, self.jwt_secret_source = resolve_secret_with_source(
            "JWT_SECRET_KEY"
        )
        if not self.jwt_secret:
            self.jwt_secret = secrets.token_hex(32)

        self.jwt_expiry_days = int(
            os.environ.get("JWT_EXPIRY_DAYS", str(Settings.JWT_EXPIRY_DAYS))
        )
