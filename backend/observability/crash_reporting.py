"""
Crash reporting initialization and fallback capture helpers.
"""

from __future__ import annotations

import logging
import threading
import uuid
from typing import Any, Dict, Optional

from core.security.egress_guard import EgressDenied

logger = logging.getLogger(__name__)

_STATE_LOCK = threading.Lock()
_STATE: Dict[str, Any] = {
    "enabled": False,
    "provider": "none",
    "initialized": False,
    "init_error": None,
    "captured_total": 0,
    "fallback_total": 0,
}


def initialize_crash_reporting(
    *,
    enabled: bool = False,
    dsn: Optional[str],
    environment: str,
    release: str,
    traces_sample_rate: float = 0.1,
    profiles_sample_rate: float = 0.1,
) -> Dict[str, Any]:
    """
    Initialize crash reporting provider if configured.

    Returns current crash reporting state.
    """
    with _STATE_LOCK:
        _STATE["initialized"] = True
        _STATE["enabled"] = False
        _STATE["provider"] = "none"

        if not enabled:
            _STATE["init_error"] = "external_telemetry_opt_in_required" if dsn else None
            return dict(_STATE)

        if not dsn:
            _STATE["init_error"] = None
            return dict(_STATE)

        _STATE["init_error"] = "external_crash_reporting_blocked"

    raise EgressDenied(
        "External crash reporting is unavailable under the installed-software "
        "egress policy. Disable DLE_EXTERNAL_TELEMETRY_ENABLED to start."
    )


def capture_exception_with_fallback(
    exc: BaseException,
    *,
    context: Optional[Dict[str, Any]] = None,
) -> str:
    """
    Capture an exception and always return a stable crash id.

    External crash reporting is disabled by egress policy, so a local fallback
    UUID is always returned and counted.
    """
    del exc, context
    fallback_id = f"crash_{uuid.uuid4().hex}"
    with _STATE_LOCK:
        _STATE["captured_total"] += 1
        _STATE["fallback_total"] += 1
    return fallback_id


def crash_reporting_state() -> Dict[str, Any]:
    """Return a shallow copy of crash reporting status state."""
    with _STATE_LOCK:
        return dict(_STATE)


def crash_reporting_prometheus_lines(prefix: str = "datalogicengine") -> list[str]:
    """Render crash reporting health counters for /metrics."""
    state = crash_reporting_state()
    provider_enabled = 1 if state.get("enabled") else 0
    return [
        f"# HELP {prefix}_crash_reporting_enabled Crash reporting provider enabled flag (1=true, 0=false).",
        f"# TYPE {prefix}_crash_reporting_enabled gauge",
        f"{prefix}_crash_reporting_enabled {provider_enabled}",
        f"# HELP {prefix}_crash_events_captured_total Total captured crash events.",
        f"# TYPE {prefix}_crash_events_captured_total counter",
        f"{prefix}_crash_events_captured_total {int(state.get('captured_total', 0))}",
        f"# HELP {prefix}_crash_events_fallback_total Total crashes handled by fallback IDs.",
        f"# TYPE {prefix}_crash_events_fallback_total counter",
        f"{prefix}_crash_events_fallback_total {int(state.get('fallback_total', 0))}",
    ]
