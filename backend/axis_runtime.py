"""Wire the 17-axis system to the local graph store for the running application.

``app.config['AXIS_SYSTEM']`` and ``app.config['DB_MANAGER']`` are what the
Compliance, Regulatory, Methods and Honeycomb APIs read. They were never set,
so those APIs always answered 503. ``install_axis_system`` sets them; values
already present (tests inject fakes) are left alone.

Building ``AxisSystem`` imports every axis module, so it happens on first use
rather than at startup.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from flask import Flask

from backend.axis_graph_store import AxisGraphManager, AxisGraphStore
from backend.compliance_catalogues import seed_public_compliance_catalogues

logger = logging.getLogger(__name__)

_SEEDED_EXTENSION = "dle_compliance_catalogues_seeded"


class LazyAxisSystem:
    """Builds the ``AxisSystem`` on first attribute access, once."""

    def __init__(self, store: AxisGraphStore) -> None:
        self.store = store
        self._system: Any = None
        self._lock = threading.Lock()

    def _resolve(self) -> Any:
        if self._system is None:
            with self._lock:
                if self._system is None:
                    from core.axes.axis_system import AxisSystem

                    self._system = AxisSystem(
                        db_manager=self.store,
                        graph_manager=AxisGraphManager(self.store),
                    )
        return self._system

    def __getattr__(self, name: str) -> Any:
        return getattr(self._resolve(), name)


def install_axis_system(app: Flask) -> None:
    store = AxisGraphStore()
    app.config.setdefault("DB_MANAGER", store)
    app.config.setdefault("AXIS_SYSTEM", LazyAxisSystem(store))
    app.extensions.setdefault("dle_axis_seed_lock", threading.Lock())


def ensure_compliance_catalogues(app: Flask) -> None:
    """Seed the public NIST catalogues into the app's own store, once per app.

    Does nothing when ``AXIS_SYSTEM`` was injected from outside. Errors
    propagate: an unseeded registry must not look like an empty one.
    """
    axis_system = app.config.get("AXIS_SYSTEM")
    if not isinstance(axis_system, LazyAxisSystem) or app.extensions.get(
        _SEEDED_EXTENSION
    ):
        return
    with app.extensions["dle_axis_seed_lock"]:
        if app.extensions.get(_SEEDED_EXTENSION):
            return
        created = seed_public_compliance_catalogues(axis_system.store)
        app.extensions[_SEEDED_EXTENSION] = True
        if created:
            logger.info(
                "Seeded %d public NIST compliance standards into the local registry",
                created,
            )
