"""Deprecated compatibility shim delegating to ``backend.config.settings``."""

from __future__ import annotations

import json
import logging
import os
import warnings
from typing import Any, Dict, Optional

from backend.config.settings import (
    Settings,
    default_data_dir,
    default_desktop_db_url,
    parse_bool_flag,
)

warnings.warn(
    "backend.config_manager is deprecated; import from backend.config.settings instead.",
    DeprecationWarning,
    stacklevel=2,
)

logger = logging.getLogger("UKG-Config")


class ConfigManager:
    """Deprecated singleton configuration manager backed by ``Settings``."""

    _instance: Optional["ConfigManager"] = None
    _initialized: bool = False

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super(ConfigManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:
            return

        base_data_dir = default_data_dir()
        default_bind_host = os.environ.get(
            "SERVICE_BIND_HOST", Settings.SERVICE_BIND_HOST
        )
        api_host = os.environ.get("API_HOST", default_bind_host)

        self._config: Dict[str, Any] = {
            "ports": {
                "api_gateway": int(
                    os.environ.get("API_GATEWAY_PORT", Settings.API_GATEWAY_PORT)
                ),
                "frontend": int(
                    os.environ.get("FRONTEND_PORT", Settings.FRONTEND_PORT)
                ),
            },
            "services": {
                "api_gateway": {
                    "host": api_host,
                    "health_check_path": "/health",
                    "workers": 2,
                    "enable_cors": True,
                },
                "frontend": {
                    "host": default_bind_host,
                    "api_url": f"http://{api_host}:5000",
                },
            },
            "system": {
                "log_directory": os.path.join(base_data_dir, "logs"),
                "data_directory": base_data_dir,
                "debug": parse_bool_flag(os.environ.get("DEBUG"), default=False),
                "environment": os.environ.get("ENV", Settings.ENV),
                "startup_timeout": Settings.STARTUP_TIMEOUT_SECONDS,
            },
            "database": {
                "url": self._get_db_url(),
                "pool_size": 10,
                "pool_recycle": 3600,
                "engine_options": {
                    "pool_pre_ping": True,
                    "connect_args": {"connect_timeout": 10},
                },
            },
        }

        self._initialized = True
        logger.info("Configuration manager initialized")

    def _get_db_url(self) -> str:
        """Resolve the database URL via ``backend.config.settings``."""
        return default_desktop_db_url()

    def load_from_file(self, file_path: str) -> bool:
        """Load configuration overrides from a JSON file."""
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                file_config = json.load(f)
            if not isinstance(file_config, dict):
                raise ValueError("Configuration JSON root must be an object")
            self._update_config(file_config)
            logger.info("Loaded configuration from %s", file_path)
            return True
        except (OSError, json.JSONDecodeError, ValueError) as exc:
            logger.error("Failed to load configuration from %s: %s", file_path, exc)
            return False

    def _update_config(
        self,
        new_config: Dict[str, Any],
        target: Optional[Dict[str, Any]] = None,
        path: str = "",
    ) -> None:
        if target is None:
            target = self._config

        for key, value in new_config.items():
            current_path = f"{path}.{key}" if path else key
            if (
                isinstance(value, dict)
                and key in target
                and isinstance(target[key], dict)
            ):
                self._update_config(value, target[key], current_path)
            else:
                target[key] = value
                logger.debug("Updated config %s = %s", current_path, value)

    def get(self, path: str, default: Any = None) -> Any:
        parts = path.split(".")
        value: Any = self._config
        for part in parts:
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    def get_port(self, service_name: str) -> int:
        return self.get(f"ports.{service_name}")

    def get_service_url(self, service_name: str) -> str:
        port = self.get_port(service_name)
        host = self.get(f"services.{service_name}.host", "127.0.0.1")
        return f"http://{host}:{port}"

    def get_health_check_url(self, service_name: str) -> str:
        service_url = self.get_service_url(service_name)
        health_path = self.get(f"services.{service_name}.health_check_path", "/health")
        return f"{service_url}{health_path}"

    @property
    def UKG_DATA_DIR(self) -> str:
        return self.get("system.data_directory")

    def as_dict(self) -> Dict[str, Any]:
        return self._config.copy()

    def get_env_dict(self) -> Dict[str, str]:
        env_dict: Dict[str, str] = {}
        for service, port in self._config["ports"].items():
            env_dict[f"{service.upper()}_PORT"] = str(port)
        env_dict["DEBUG"] = str(self._config["system"]["debug"]).lower()
        env_dict["ENV"] = self._config["system"]["environment"]
        env_dict["NEXT_PUBLIC_API_URL"] = self.get_service_url("api_gateway")
        return env_dict


def get_config() -> ConfigManager:
    """Get the singleton ConfigManager instance."""
    return ConfigManager()
