"""
TruthMemory Audit Recorder

SHA-256 hash chain-based immutable audit logging for the TruthMemory reasoning
trace system. Records reasoning-level events (steps, confidence, provenance).

DISTINCT FROM backend/security/audit_logger.py (AuditLogger), which is the
SOC 2 security-level event logger with retention, export, and compliance hooks.

Integrity contract (CR-C3 follow-up, approved 2026-12-11):

* A write that cannot be persisted raises ``TruthAuditPersistenceError``; it is
  never logged and dropped.
* A database read failure propagates; there is no fallback to the in-memory
  chain, which would silently fork the persisted chain.
* ``get_trail`` verifies the chain before returning it and raises
  ``TruthAuditChainError`` naming the first broken link.
"""

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

GENESIS_HASH = "0" * 64


class TruthAuditPersistenceError(RuntimeError):
    """A reasoning-trace audit event could not be persisted."""

    def __init__(
        self, event_id: str, session_id: str | None, cause: BaseException
    ) -> None:
        self.event_id = event_id
        self.session_id = session_id
        super().__init__(
            f"TruthMemory audit event {event_id} (session {session_id}) was not "
            f"persisted: {type(cause).__name__}"
        )


class TruthAuditChainError(RuntimeError):
    """A stored reasoning-trace chain failed verification."""

    def __init__(
        self, *, session_id: str | None, index: int, event_id: str | None, reason: str
    ) -> None:
        self.session_id = session_id
        self.index = index
        self.event_id = event_id
        self.reason = reason
        super().__init__(
            f"TruthMemory audit chain for session {session_id} is broken at event "
            f"index {index} ({event_id}): {reason}"
        )


def _canonical_timestamp(value: Any) -> str:
    """Return the timestamp string exactly as it was hashed at write time.

    Events are written with an aware UTC ``isoformat()``. The ``DateTime``
    column stores naive UTC on SQLite and on PostgreSQL, so a naive value read
    back is UTC and is re-labelled as such before hashing.
    """
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC).isoformat()


class TruthAuditRecorder:
    """
    Immutable reasoning-trace recorder with hash chains.

    Each event is linked to the previous via SHA-256 hash, creating a
    tamper-evident audit trail of the truth engine's reasoning steps.

    For security-level SOC 2 audit events, see backend/security/audit_logger.py.
    """

    def __init__(self, db_session=None, retention_years: int = 7):
        """Initialize audit logger."""
        self.db_session = db_session
        self.retention_years = retention_years
        self.in_memory_chain: Dict[Optional[str], List[Dict[str, Any]]] = {}
        self.event_count = 0
        logger.info("AuditLogger initialized")

    def log_event(
        self,
        session_id: Optional[str],
        event_type: str,
        event_data: Dict[str, Any],
        category: str = "general",
        *,
        commit: bool = True,
    ) -> Dict[str, Any]:
        """
        Log an audit event with hash chain linking.

        Returns event record with hash. Raises ``TruthAuditPersistenceError``
        when a database session is configured and the event cannot be stored.
        """
        event_id = str(uuid.uuid4())
        timestamp = datetime.now(UTC)

        previous_hash = self._get_previous_hash(session_id)

        event_payload = {
            "event_id": event_id,
            "session_id": session_id,
            "event_type": event_type,
            "category": category,
            "data": event_data,
            "timestamp": timestamp.isoformat(),
        }

        current_hash = self._compute_hash(previous_hash, event_payload)

        retention_until = timestamp + timedelta(days=365 * self.retention_years)

        event_record = {
            "event_id": event_id,
            "session_id": session_id,
            "event_type": event_type,
            "event_category": category,
            "event_data": event_data,
            "hash_chain": current_hash,
            "previous_hash": previous_hash,
            "timestamp": timestamp.isoformat(),
            "retention_until": retention_until.isoformat(),
        }

        if self.db_session:
            from models import TruthAuditEvent

            try:
                db_event = TruthAuditEvent(
                    event_id=event_id,
                    session_id=session_id,
                    event_type=event_type,
                    event_category=category,
                    event_data=event_data,
                    hash_chain=current_hash,
                    previous_hash=previous_hash,
                    timestamp=timestamp,
                    retention_until=retention_until,
                    compliance_flags={"eu_ai_act_article_53": True},
                )
                self.db_session.add(db_event)
                if commit:
                    self.db_session.commit()
                else:
                    self.db_session.flush()
            except Exception as exc:
                self.db_session.rollback()
                raise TruthAuditPersistenceError(event_id, session_id, exc) from exc
            logger.info(
                "Persisted audit event %s with hash %s...", event_id, current_hash[:16]
            )
        else:
            self.in_memory_chain.setdefault(session_id, []).append(event_record)

        self.event_count += 1

        return event_record

    def _get_previous_hash(self, session_id: Optional[str]) -> str:
        """Get the hash of the previous event in the chain."""
        if self.db_session:
            from models import TruthAuditEvent

            previous = (
                self.db_session.query(TruthAuditEvent)
                .filter_by(session_id=session_id)
                .order_by(TruthAuditEvent.id.desc())
                .first()
            )
            return previous.hash_chain if previous else GENESIS_HASH

        chain = self.in_memory_chain.get(session_id)
        return chain[-1]["hash_chain"] if chain else GENESIS_HASH

    def _compute_hash(self, previous_hash: str, payload: Dict[str, Any]) -> str:
        """Compute SHA-256 hash linking to previous event."""
        payload_str = json.dumps(payload, sort_keys=True, default=str)
        combined = f"{previous_hash}{payload_str}"
        return hashlib.sha256(combined.encode()).hexdigest()

    def _load_trail(self, session_id: str) -> List[Dict[str, Any]]:
        """Read the stored trail in write order, without verification."""
        if self.db_session:
            from models import TruthAuditEvent

            events = (
                self.db_session.query(TruthAuditEvent)
                .filter_by(session_id=session_id)
                .order_by(TruthAuditEvent.id)
                .all()
            )
            return [event.to_dict() for event in events]
        return list(self.in_memory_chain.get(session_id, []))

    def _verify(self, session_id: str, events: List[Dict[str, Any]]) -> None:
        """Raise ``TruthAuditChainError`` at the first broken link."""
        expected_previous = GENESIS_HASH
        for index, event in enumerate(events):
            event_id = event.get("event_id")
            if event.get("previous_hash") != expected_previous:
                raise TruthAuditChainError(
                    session_id=session_id,
                    index=index,
                    event_id=event_id,
                    reason="previous_hash_mismatch",
                )
            try:
                payload = {
                    "event_id": event["event_id"],
                    "session_id": event["session_id"],
                    "event_type": event["event_type"],
                    "category": event.get("event_category") or "general",
                    "data": event.get("event_data") or {},
                    "timestamp": _canonical_timestamp(event["timestamp"]),
                }
            except (KeyError, TypeError, ValueError) as exc:
                raise TruthAuditChainError(
                    session_id=session_id,
                    index=index,
                    event_id=event_id,
                    reason="incomplete_record",
                ) from exc
            if event.get("hash_chain") != self._compute_hash(
                expected_previous, payload
            ):
                raise TruthAuditChainError(
                    session_id=session_id,
                    index=index,
                    event_id=event_id,
                    reason="event_hash_mismatch",
                )
            expected_previous = event["hash_chain"]

    def verify_chain(self, session_id: str) -> Dict[str, Any]:
        """Verify integrity of audit chain for session and report the result."""
        events = self._load_trail(session_id)

        if not events:
            return {
                "valid": True,
                "events_checked": 0,
                "message": "No events to verify",
            }

        try:
            self._verify(session_id, events)
        except TruthAuditChainError as exc:
            return {
                "valid": False,
                "events_checked": len(events),
                "broken_at": exc.index,
                "event_id": exc.event_id,
                "reason": exc.reason,
                "message": f"Chain broken at event {exc.index}",
            }
        return {
            "valid": True,
            "events_checked": len(events),
            "broken_at": None,
            "message": "Chain verified successfully",
        }

    def get_trail(self, session_id: str) -> List[Dict[str, Any]]:
        """Get the complete, verified audit trail for a session."""
        events = self._load_trail(session_id)
        self._verify(session_id, events)
        return events

    def get_stats(self) -> Dict[str, Any]:
        """Get audit logger statistics."""
        return {
            "total_events": self.event_count,
            "sessions_tracked": len(self.in_memory_chain),
            "retention_years": self.retention_years,
        }
