"""Thread-safe dependency-inversion port registry for ``core/``.

``core/`` declares typed protocols and resolves named runtime adapters through
this module without importing backend packages. Composition roots register lazy
providers with :func:`register_port`.
"""

from __future__ import annotations

import threading
from typing import Any, Protocol


class PortNotRegisteredError(ImportError):
    """Raised when ``core/`` resolves a port that has no registered provider."""

    def __init__(self, name: str) -> None:
        self.port_name = name
        super().__init__(f"Core port '{name}' is not registered")


class GraphStorePort(Protocol):
    """Callable returning a graph store supporting ``cached_run_query``."""

    def __call__(self) -> Any: ...


class USKDMemoryGraphPort(Protocol):
    """Callable returning a USKD memory graph supporting ``search`` and ``neighborhood``."""

    def __call__(self) -> Any: ...


class MCPSamplingPort(Protocol):
    """Callable returning the async MCP sampling service."""

    def __call__(self) -> Any: ...


class FrostStoragePort(Protocol):
    """Lazy adapter surface for FROST object persistence and memory checkpoints."""

    def persist_object_artifact(self, **kwargs: Any) -> Any: ...

    def raise_if_object_store_required(
        self, exc: Exception, operation: str
    ) -> None: ...

    def get_unified_memory_service(self) -> Any: ...


class PersonaCacheAndDSQPPort(Protocol):
    """Lazy adapter surface for persona RAG caching and DSQP construction."""

    def get_rag_service(self) -> Any: ...

    def create_dsqp_chain(self) -> Any: ...

    def create_dsqp_validator(self) -> Any: ...


class KARuntimePort(Protocol):
    """Callable returning the canonical ``KARuntimeBundle``."""

    def __call__(self) -> Any: ...


_LOCK = threading.RLock()
_PORTS: dict[str, Any] = {}


def register_port(name: str, provider: Any) -> None:
    """Register or replace a named port provider."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("port name must be a non-empty string")
    with _LOCK:
        _PORTS[name] = provider


def resolve_port(name: str) -> Any:
    """Return the provider registered for ``name``, or raise ``PortNotRegisteredError``."""
    with _LOCK:
        if name not in _PORTS:
            raise PortNotRegisteredError(name)
        return _PORTS[name]


def clear_port(name: str) -> None:
    """Remove a registered port provider if present."""
    with _LOCK:
        _PORTS.pop(name, None)


def registered_port_names() -> tuple[str, ...]:
    """Return sorted names of currently registered ports."""
    with _LOCK:
        return tuple(sorted(_PORTS))


__all__ = [
    "FrostStoragePort",
    "GraphStorePort",
    "KARuntimePort",
    "MCPSamplingPort",
    "PersonaCacheAndDSQPPort",
    "PortNotRegisteredError",
    "USKDMemoryGraphPort",
    "clear_port",
    "register_port",
    "registered_port_names",
    "resolve_port",
]
