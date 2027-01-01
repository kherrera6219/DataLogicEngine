from collections.abc import Mapping
from typing import Any

from celery import Celery, Task
from flask import Flask

# Explicit lowercase Celery 5 configuration allowlist (UP-4.12).
# Flask secrets (SECRET_KEY, API keys, DB URIs, passwords, etc.) must never
# be copied into celery.conf.
_LEGACY_TO_CELERY5_KEYS: dict[str, str] = {
    "CELERY_BROKER_URL": "broker_url",
    "CELERY_RESULT_BACKEND": "result_backend",
    "CELERY_TASK_SERIALIZER": "task_serializer",
    "CELERY_RESULT_SERIALIZER": "result_serializer",
    "CELERY_ACCEPT_CONTENT": "accept_content",
    "CELERY_TIMEZONE": "timezone",
    "CELERY_ENABLE_UTC": "enable_utc",
    "CELERY_TASK_ALWAYS_EAGER": "task_always_eager",
    "CELERY_TASK_EAGER_PROPAGATES": "task_eager_propagates",
    "CELERY_TASK_TRACK_STARTED": "task_track_started",
    "CELERY_TASK_TIME_LIMIT": "task_time_limit",
    "CELERY_TASK_SOFT_TIME_LIMIT": "task_soft_time_limit",
    "CELERY_TASK_IGNORE_RESULT": "task_ignore_result",
    "CELERY_TASK_ACKS_LATE": "task_acks_late",
    "CELERY_TASK_DEFAULT_QUEUE": "task_default_queue",
    "CELERY_RESULT_EXPIRES": "result_expires",
    "CELERY_RESULT_EXTENDED": "result_extended",
    "CELERY_WORKER_PREFETCH_MULTIPLIER": "worker_prefetch_multiplier",
    "CELERY_WORKER_CONCURRENCY": "worker_concurrency",
    "CELERY_WORKER_MAX_TASKS_PER_CHILD": "worker_max_tasks_per_child",
    "CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP": "broker_connection_retry_on_startup",
    "CELERY_BROKER_TRANSPORT_OPTIONS": "broker_transport_options",
}

CELERY_CONFIG_ALLOWLIST: frozenset[str] = frozenset(_LEGACY_TO_CELERY5_KEYS.values())


def extract_celery_config(app_config: Mapping[str, Any]) -> dict[str, Any]:
    """Return only allowlisted lowercase Celery 5 settings from Flask config.

    Explicit lowercase Celery 5 keys take precedence over legacy uppercase
    ``CELERY_*`` equivalents. Non-allowlisted keys (including ``SECRET_KEY``,
    API keys, and database credentials) are excluded.
    """
    filtered: dict[str, Any] = {}
    for legacy_key, celery_key in _LEGACY_TO_CELERY5_KEYS.items():
        if celery_key in app_config:
            filtered[celery_key] = app_config[celery_key]
        elif legacy_key in app_config:
            filtered[celery_key] = app_config[legacy_key]
    return filtered


def make_celery(app: Flask) -> Celery:
    """Create and configure a Celery instance for the Flask app."""
    celery_config = extract_celery_config(app.config)
    broker_url = celery_config.get("broker_url", "redis://localhost:6379/0")
    result_backend = celery_config.get("result_backend", "redis://localhost:6379/0")

    celery = Celery(
        app.import_name,
        backend=result_backend,
        broker=broker_url,
    )

    if celery_config:
        celery.conf.update(celery_config)

    class ContextTask(Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask
    return celery
