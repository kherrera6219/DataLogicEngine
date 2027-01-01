"""Shared protocol and default-runtime adapter for legacy core KA facades.

New callers should pass an explicit ``runtime`` / ``controller`` implementing
:class:`KAControllerProtocol` so ``core`` carries no static dependency on
``backend.knowledge_algorithms``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol


class KAControllerProtocol(Protocol):
    """Minimal controller surface consumed by ``KAEngine`` and ``KALoader``."""

    manifest: Any

    def list_definitions(self) -> list[Any]: ...

    def execute(self, request: Any) -> Any: ...


@dataclass(frozen=True)
class KARuntimeBundle:
    """Injected canonical KA runtime collaborators."""

    controller: KAControllerProtocol
    context_factory: Callable[..., Any]
    mode_enum: Any
    request_factory: Callable[..., Any]
    id_normalizer: Callable[[str], str]


def load_default_ka_runtime() -> KARuntimeBundle:
    """Resolve the canonical backend KA runtime when callers do not inject one."""
    from backend.knowledge_algorithms.contracts import (
        KAExecutionContext,
        KAExecutionMode,
        KAExecutionRequest,
    )  # inversion:ok (see tests/unit/test_import_boundaries.py::test_ka_compatibility_adapters_injection_and_fallback) UP-4.8 — lazy default runtime for legacy KA facades
    from backend.knowledge_algorithms.controller import (
        get_ka_controller,
    )  # inversion:ok (see tests/unit/test_import_boundaries.py::test_ka_compatibility_adapters_injection_and_fallback) UP-4.8 — lazy default controller for legacy KA facades
    from backend.knowledge_algorithms.manifest import (
        normalize_ka_id,
    )  # inversion:ok (see tests/unit/test_import_boundaries.py::test_ka_compatibility_adapters_injection_and_fallback) UP-4.8 — lazy default KA ID normalizer for legacy KA facades

    return KARuntimeBundle(
        controller=get_ka_controller(),
        context_factory=KAExecutionContext,
        mode_enum=KAExecutionMode,
        request_factory=KAExecutionRequest,
        id_normalizer=normalize_ka_id,
    )
