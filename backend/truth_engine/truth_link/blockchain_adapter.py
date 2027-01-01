"""
Blockchain Adapter — Local Merkle hashing only (external anchoring disabled).

Provides deterministic local SHA-256 Merkle tree computation for audit bundles.
External Web3/blockchain RPC anchoring is intentionally disabled and returns an
explicit typed ``disabled`` / ``not_configured`` result without fabricating
transaction hashes or confirmations.
"""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC, datetime
from typing import Any, Dict, List, Literal, Optional, TypedDict
from urllib.parse import urlsplit

from core.security.egress_guard import EgressDenied, loopback_service_url

logger = logging.getLogger(__name__)

ANCHOR_STATUS_DISABLED: Literal["disabled"] = "disabled"
ANCHOR_REASON_NOT_CONFIGURED: Literal["not_configured"] = "not_configured"


class BlockchainAnchorResult(TypedDict):
    """Explicit result returned when external blockchain anchoring is disabled."""

    status: Literal["disabled"]
    reason: Literal["not_configured"]
    merkle_root: str
    network: None
    transaction_hash: None
    confirmed: Literal[False]
    timestamp: str
    metadata: Dict[str, Any]


def _validate_loopback_rpc_url(rpc_url: str) -> str:
    """Validate an explicitly provided RPC URL stays on loopback with no userinfo."""
    normalized = loopback_service_url(rpc_url, schemes=frozenset({"http", "https"}))
    parts = urlsplit(normalized)
    if parts.username is not None or parts.password is not None:
        raise EgressDenied("Local service URL must not contain credentials")
    return normalized


class MerkleTree:
    """
    Merkle Tree implementation for creating tamper-evident local audit hashes.
    """

    def __init__(self, data_blocks: List[str]):
        self.leaves = [self._hash(block) for block in data_blocks]
        self.root = self._build_tree(self.leaves)

    def _hash(self, data: str) -> str:
        """Create SHA-256 hash of data."""
        return hashlib.sha256(data.encode("utf-8")).hexdigest()

    def _build_tree(self, nodes: List[str]) -> str:
        """Recursively build Merkle tree and return root hash."""
        if len(nodes) == 0:
            return self._hash("")
        if len(nodes) == 1:
            return nodes[0]

        next_level = []
        for i in range(0, len(nodes), 2):
            left = nodes[i]
            right = nodes[i + 1] if i + 1 < len(nodes) else nodes[i]
            combined = left + right
            next_level.append(self._hash(combined))

        return self._build_tree(next_level)

    def get_root(self) -> str:
        """Return the Merkle root hash."""
        return self.root


class BlockchainAdapter:
    """
    Local Merkle root helper with external blockchain anchoring disabled.

    External Web3 transports, RPC clients, and simulated transaction hashes have
    been removed. Any anchoring request returns an explicit ``disabled`` /
    ``not_configured`` result with ``transaction_hash=None`` and
    ``confirmed=False``.
    """

    def __init__(
        self, rpc_url: Optional[str] = None, private_key: Optional[str] = None
    ):
        del private_key  # External signing is disabled; never retain keys.
        configured_url = (
            rpc_url if rpc_url is not None else os.getenv("BLOCKCHAIN_RPC_URL")
        )
        self.rpc_url: Optional[str] = (
            _validate_loopback_rpc_url(configured_url) if configured_url else None
        )
        self.enabled: bool = False
        logger.info("BlockchainAdapter initialized with external anchoring disabled")

    def create_audit_hash(self, trace_events: List[Dict[str, Any]]) -> str:
        """
        Create a deterministic SHA-256 Merkle root hash from trace events.
        """
        event_strings = [
            f"{e.get('timestamp')}:{e.get('stage')}:{e.get('data')}"
            for e in trace_events
        ]

        tree = MerkleTree(event_strings)
        root_hash = tree.get_root()

        logger.info("Created local Merkle root: %s...", root_hash[:16])
        return root_hash

    def disabled_anchor(
        self, merkle_root: str, metadata: Optional[Dict[str, Any]] = None
    ) -> BlockchainAnchorResult:
        """Return the explicit disabled result without fabricating an anchor."""
        return {
            "status": ANCHOR_STATUS_DISABLED,
            "reason": ANCHOR_REASON_NOT_CONFIGURED,
            "merkle_root": merkle_root,
            "network": None,
            "transaction_hash": None,
            "confirmed": False,
            "timestamp": datetime.now(UTC).isoformat(),
            "metadata": dict(metadata) if metadata else {},
        }

    async def anchor_to_blockchain(
        self, merkle_root: str, metadata: Optional[Dict[str, Any]] = None
    ) -> BlockchainAnchorResult:
        """
        External blockchain anchoring is disabled.

        Returns an explicit typed ``disabled`` / ``not_configured`` result with
        no transaction hash and no confirmation.
        """
        logger.info(
            "External blockchain anchoring disabled; merkle_root=%s...",
            merkle_root[:16],
        )
        return self.disabled_anchor(merkle_root, metadata)


# Module-level local-only adapter (no Web3 client, no network connection).
blockchain_adapter = BlockchainAdapter()
