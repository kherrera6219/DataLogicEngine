"""Normalize governance measurements for native and compatible clients."""

from typing import Any


def measured_score(measurement: Any, fallback: Any = None) -> float | None:
    """Keep explicit non-measurement distinct from a measured zero."""
    if isinstance(measurement, dict):
        if measurement.get("status") == "not_measured":
            return None
        fallback = measurement.get("value", fallback)
    if (
        isinstance(fallback, (float, int))
        and not isinstance(fallback, bool)
        and 0 <= fallback <= 1
    ):
        return float(fallback)
    return None
