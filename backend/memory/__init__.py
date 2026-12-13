"""Persistent local memory service for DataLogicEngine."""

from backend.memory.unified_memory_service import (
    UnifiedMemoryService,
    get_unified_memory_service,
)

__all__ = ["UnifiedMemoryService", "get_unified_memory_service"]
