from .base import MemoryAdapter, MemoryRecord
from .in_memory import InMemoryMemoryAdapter

# The Postgres and Redis adapters import their drivers when constructed, so
# importing them here works without the optional extras installed.
from .postgres import PostgresMemoryAdapter
from .redis import RedisMemoryAdapter

__all__ = [
    "MemoryAdapter",
    "MemoryRecord",
    "InMemoryMemoryAdapter",
    "PostgresMemoryAdapter",
    "RedisMemoryAdapter",
]
