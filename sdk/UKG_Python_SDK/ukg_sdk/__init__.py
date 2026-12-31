"""UKG Python SDK — clients for the installed DataLogicEngine service.

Primary entrypoints:
- :class:`ukg_sdk.UKGClient` — sync HTTP API client
- :class:`ukg_sdk.UKGAsyncClient` — async HTTP API client
- :class:`ukg_sdk.UKGOverlay` — compatibility client for governed execution

"""

from .api_client import UKGClient, UKGAsyncClient, BaseClient
from .overlay import UKGOverlay
from .gateway import (
    AsyncGatewayClient,
    GatewayCapabilities,
    GatewayClient,
    GatewayJob,
    GatewayResult,
    GatewayQueuedReceipt,
    GatewayRunPage,
)
from .coordinates17 import CoordinateResolver17, Coordinate17

__version__ = "0.9.0"

from .dsqp import DSQPClient

__all__ = [
    # API Clients
    "UKGClient",
    "UKGAsyncClient",
    "BaseClient",
    "UKGOverlay",
    "GatewayClient",
    "AsyncGatewayClient",
    "GatewayResult",
    "GatewayQueuedReceipt",
    "GatewayRunPage",
    "GatewayJob",
    "GatewayCapabilities",
    # Coordinates
    "CoordinateResolver17",
    "Coordinate17",
    "DSQPClient",
]
