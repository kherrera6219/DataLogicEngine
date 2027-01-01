"""Composition-root registration of lazy backend adapters for ``core.ports``."""

from __future__ import annotations

import importlib
import sys
import threading
from types import ModuleType
from typing import Any

from core.ports import register_port

_REGISTER_LOCK = threading.RLock()


def _load_module(module_name: str) -> ModuleType:
    if module_name in sys.modules and sys.modules[module_name] is None:
        raise ImportError(f"{module_name} unavailable")
    return importlib.import_module(module_name)


def _get_graph_store() -> Any:
    return _load_module("backend.storage").get_graph_store()


def _get_uskd_memory_graph() -> Any:
    return _load_module("backend.storage").get_uskd_memory_graph()


def _get_mcp_sampling_service() -> Any:
    return _load_module("backend.mcp_server.sampling").sampling_service


class _FrostStorageAdapter:
    def persist_object_artifact(self, **kwargs: Any) -> Any:
        module = _load_module("backend.storage.artifact_materialization")
        return module.persist_object_artifact(**kwargs)

    def raise_if_object_store_required(self, exc: Exception, operation: str) -> None:
        module = _load_module("backend.storage.object_store")
        module.raise_if_object_store_required(exc, operation)

    def get_unified_memory_service(self) -> Any:
        module = _load_module("backend.memory")
        return module.get_unified_memory_service()


class _PersonaCacheAndDSQPAdapter:
    def get_rag_service(self) -> Any:
        module = _load_module("backend.services.rag_service")
        return module.get_rag_service()

    def create_dsqp_chain(self) -> Any:
        module = _load_module("backend.dsqp")
        return module.DSQPChain()

    def create_dsqp_validator(self) -> Any:
        module = _load_module("backend.dsqp")
        return module.DSQPValidator()


def _load_ka_runtime() -> Any:
    from core.knowledge_algorithm.ka_adapter import KARuntimeBundle

    contracts = _load_module("backend.knowledge_algorithms.contracts")
    controller = _load_module("backend.knowledge_algorithms.controller")
    manifest = _load_module("backend.knowledge_algorithms.manifest")
    return KARuntimeBundle(
        controller=controller.get_ka_controller(),
        context_factory=contracts.KAExecutionContext,
        mode_enum=contracts.KAExecutionMode,
        request_factory=contracts.KAExecutionRequest,
        id_normalizer=manifest.normalize_ka_id,
    )


_FROST_STORAGE = _FrostStorageAdapter()
_PERSONA_CACHE_AND_DSQP = _PersonaCacheAndDSQPAdapter()


def register_default_core_ports() -> None:
    """Idempotently register all default lazy backend adapters on ``core.ports``."""
    with _REGISTER_LOCK:
        register_port("graph_store", _get_graph_store)
        register_port("uskd_memory_graph", _get_uskd_memory_graph)
        register_port("mcp_sampling", _get_mcp_sampling_service)
        register_port("frost_storage", _FROST_STORAGE)
        register_port("persona_cache_and_dsqp", _PERSONA_CACHE_AND_DSQP)
        register_port("ka_runtime", _load_ka_runtime)


__all__ = ["register_default_core_ports"]
