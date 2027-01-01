"""Shared protocol and default-runtime adapter for legacy core KA facades.

New callers should pass an explicit ``runtime`` / ``controller`` implementing
:class:`KAControllerProtocol` so ``core`` carries no static dependency on
``backend.knowledge_algorithms``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Protocol, cast

from core.ports import resolve_port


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
    """Resolve the registered default KA runtime port when callers do not inject one."""
    loader = resolve_port("ka_runtime")
    return cast(KARuntimeBundle, loader())
