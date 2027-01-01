"""
Universal Knowledge Graph (UKG) Audit Logging System

This module provides comprehensive audit logging capabilities for the UKG enterprise architecture,
supporting SOC 2 Type 2 compliance requirements.
"""

import os
import sys
import logging
import logging.handlers
import json
import hashlib
import hmac
import ipaddress
import re
import secrets
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, UTC, timedelta
from pathlib import Path
from typing import Dict, List, Any, Optional
import threading
import time
import uuid

from core.security.egress_guard import EgressDenied, require_loopback_host

logger = logging.getLogger("UKG-Audit")

AUDIT_CSV_MAX_EVENTS = 100_000


class AuditExportLimitExceeded(ValueError):
    """The requested CSV would omit matching events."""

    public_message = f"More than {AUDIT_CSV_MAX_EVENTS:,} audit events match. Choose a shorter date range."

    def __init__(self) -> None:
        super().__init__(self.public_message)


class DegradedAuditId(str):
    """Correlation only. The event did not reach all configured sinks."""

    degraded = True


class AuditReplicaError(EgressDenied):
    """The audit replica could not be safely verified or written."""


class AuditChainError(RuntimeError):
    """A stored audit record failed verification; names the first broken link (CR-C3)."""

    def __init__(
        self, *, file: str, line: int | None, event_id: str | None, reason: str
    ) -> None:
        self.file = file
        self.line = line
        self.event_id = event_id
        self.reason = reason
        location = f"line {line}" if line is not None else "file"
        super().__init__(
            f"Audit chain verification failed in {Path(file).name} at {location} "
            f"(event {event_id or 'unknown'}): {reason}"
        )


_replica_registry_lock = threading.Lock()
_replica_thread_locks: dict[str, threading.Lock] = {}


@contextmanager
def _replica_guard(directory: str):
    """Serialize replica changes across threads and local processes."""
    lock_path = Path(directory).resolve() / ".audit-replica.lock"
    with _replica_registry_lock:
        thread_lock = _replica_thread_locks.setdefault(str(lock_path), threading.Lock())
    if not thread_lock.acquire(timeout=5):
        raise AuditReplicaError("audit_replica_lock_unavailable")
    stream = None
    locked = False
    try:
        try:
            stream = lock_path.open("a+b")
        except OSError as exc:
            raise AuditReplicaError("audit_replica_lock_unavailable") from exc
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        deadline = time.monotonic() + 5
        while not locked:
            try:
                stream.seek(0)
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise AuditReplicaError("audit_replica_lock_unavailable") from exc
                time.sleep(0.05)
        yield
    finally:
        try:
            if stream is not None:
                try:
                    if locked:
                        stream.seek(0)
                        if sys.platform == "win32":
                            import msvcrt

                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                finally:
                    stream.close()
        finally:
            thread_lock.release()


def _is_within(path: str, root: str) -> bool:
    """Return True when ``path`` is ``root`` or lies beneath it."""
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:  # e.g. different drives on Windows
        return False


def _is_production_or_desktop_runtime() -> bool:
    """Return True when running under the production or desktop runtime profile."""
    flask_env = (os.environ.get("FLASK_ENV") or "").strip().lower()
    desktop_raw = (os.environ.get("IS_DESKTOP_APP") or "").strip().lower()
    return flask_env == "production" or desktop_raw in {"1", "true", "yes", "on"}


_MAX_CACHED_TAIL_LINE_BYTES = 65_536


@dataclass(frozen=True, slots=True)
class _ReplicaTailCache:
    """Cached verified replica tail state for O(1) steady-state appends."""

    path: str
    size: int
    tail_hash: str
    stat_key: tuple[int, int, int, int, int]
    last_line_offset: int
    last_line_bytes: bytes


class AuditLogger:
    """
    Audit Logger for UKG Enterprise System

    Provides comprehensive audit logging capabilities to support SOC 2 compliance
    and security monitoring.
    """

    def __init__(self, config=None, *, auto_start: bool = True):
        """
        Initialize the Audit Logger.

        Args:
            config: Configuration settings
        """
        self.config = config or {}

        # Create the application-owned audit directory.
        self.log_dir = str(self.config.get("log_dir", "logs/audit"))
        os.makedirs(self.log_dir, exist_ok=True)

        # Initialize the current log file
        self.current_date = datetime.now().strftime("%Y%m%d")
        self.current_log_file = os.path.join(
            self.log_dir, f"audit_{self.current_date}.jsonl"
        )
        is_prod_or_desktop = _is_production_or_desktop_runtime()
        if "immutable_replica_enabled" in self.config:
            self.immutable_replica_enabled = bool(
                self.config.get("immutable_replica_enabled")
            )
        else:
            default_replica = "true" if is_prod_or_desktop else "false"
            self.immutable_replica_enabled = str(
                os.environ.get("AUDIT_IMMUTABLE_REPLICA_ENABLED", default_replica)
            ).strip().lower() in {"1", "true", "yes", "on"}
        self.immutable_replica_dir = self.config.get(
            "immutable_replica_dir",
            os.environ.get("AUDIT_IMMUTABLE_REPLICA_DIR", "logs/audit_immutable"),
        )
        configured_secret = str(
            self.config.get("immutable_hmac_secret")
            or os.environ.get("AUDIT_IMMUTABLE_HMAC_SECRET")
            or ""
        ).strip()
        self._immutable_hmac_secret_configured = bool(configured_secret)
        if self.immutable_replica_enabled and not configured_secret:
            if is_prod_or_desktop:
                raise AuditReplicaError(
                    "AUDIT_IMMUTABLE_HMAC_SECRET is required when the immutable audit replica is enabled in production/desktop runtime"
                )
            configured_secret = secrets.token_hex(32)
            logger.warning(
                "Using ephemeral HMAC secret for immutable audit replica outside production/desktop runtime; set AUDIT_IMMUTABLE_HMAC_SECRET for cross-process verification."
            )
        self.immutable_hmac_secret = configured_secret
        self._immutable_last_hash = ""
        self._replica_tail_cache: Optional[_ReplicaTailCache] = None
        if self.immutable_replica_enabled:
            os.makedirs(self.immutable_replica_dir, exist_ok=True)

        # Initialize log rotation thread
        self.log_rotation_active = False
        self.log_rotation_thread: Optional[threading.Thread] = None
        self._rotation_stop_event = threading.Event()
        self._write_lock = threading.Lock()
        self._managed_handlers: List[logging.Handler] = []

        # Runtime owners may defer thread creation until the startup phase.
        if auto_start:
            self.start_log_rotation()

        logger.info("Audit Logger initialized")

    def _normalize_logger_handlers(self) -> None:
        """Ensure attached handlers have comparable log levels."""
        for handler in list(logger.handlers):
            level = getattr(handler, "level", logging.NOTSET)
            if not isinstance(level, int):
                try:
                    handler.level = logging.NOTSET
                except Exception:
                    logger.removeHandler(handler)

    def start_log_rotation(self):
        """Start the log rotation thread"""
        self._normalize_logger_handlers()
        if not self.log_rotation_active:
            self.log_rotation_active = True
            self._rotation_stop_event.clear()
            self.log_rotation_thread = threading.Thread(
                target=self._log_rotation_loop, daemon=True
            )
            self.log_rotation_thread.start()
            logger.info("Audit log rotation started")

    def stop_log_rotation(self):
        """Stop the log rotation thread"""
        self.log_rotation_active = False
        self._rotation_stop_event.set()
        thread = self.log_rotation_thread
        if thread is not None:
            thread.join(timeout=1)
            if thread.is_alive():
                logger.warning("Audit log rotation thread did not stop within timeout")
        for handler in list(self._managed_handlers):
            try:
                logger.removeHandler(handler)
                handler.close()
            except Exception:
                pass
        self._managed_handlers.clear()
        self._normalize_logger_handlers()
        logger.info("Audit log rotation stopped")

    def _log_rotation_loop(self):
        """Background thread for log rotation"""
        while self.log_rotation_active and not self._rotation_stop_event.is_set():
            try:
                current_date = datetime.now().strftime("%Y%m%d")

                # If the date has changed, rotate the log file
                if current_date != self.current_date:
                    self.current_date = current_date
                    self.current_log_file = os.path.join(
                        self.log_dir, f"audit_{self.current_date}.jsonl"
                    )
                    logger.info(f"Rotated audit log to {self.current_log_file}")

                # Wait up to an hour but wake immediately on shutdown.
                if self._rotation_stop_event.wait(timeout=3600):
                    break

            except Exception as e:
                logger.error(f"Error in log rotation: {str(e)}")
                if self._rotation_stop_event.wait(timeout=300):
                    break  # Retry after 5 minutes

    @staticmethod
    def _hash_json(payload: Dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    def _immutable_log_file_path(self) -> str:
        return os.path.join(
            self.immutable_replica_dir, f"audit_immutable_{self.current_date}.jsonl"
        )

    def _compute_immutable_replica_hash(
        self, event_hash: str, previous_replica_hash: str, replica_timestamp: str
    ) -> str:
        seed = f"{event_hash}|{previous_replica_hash}|{replica_timestamp}"
        if not self.immutable_hmac_secret:
            raise AuditReplicaError("audit_replica_hmac_secret_missing")
        return hmac.new(
            self.immutable_hmac_secret.encode("utf-8"),
            seed.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()

    def _replica_hash_matches(
        self,
        stored_hash: str,
        event_hash: str,
        previous_replica_hash: str,
        replica_timestamp: str,
    ) -> bool:
        expected = self._compute_immutable_replica_hash(
            event_hash, previous_replica_hash, replica_timestamp
        )
        if hmac.compare_digest(stored_hash, expected):
            return True
        if not self._immutable_hmac_secret_configured:
            # Preserve read compatibility for historical unsalted SHA-256 entries
            # only when no dedicated HMAC secret is configured.
            seed = f"{event_hash}|{previous_replica_hash}|{replica_timestamp}"
            legacy = hashlib.sha256(seed.encode("utf-8")).hexdigest()
            return hmac.compare_digest(stored_hash, legacy)
        return False

    @staticmethod
    def _stat_key(stat_result: os.stat_result) -> tuple[int, int, int, int, int]:
        return (
            stat_result.st_dev,
            stat_result.st_ino,
            stat_result.st_size,
            stat_result.st_mtime_ns,
            stat_result.st_ctime_ns,
        )

    def _verified_replica_tail(self, path: Path, *, force_verify: bool = False) -> str:
        """Verify the on-disk chain before continuing an externally changed file.

        Caches verified ``(size, tail_hash)`` under ``_replica_guard()`` and
        re-verifies the full chain only on startup, rollover, stat mismatch,
        tail-line mismatch, or ``force_verify=True``.
        """
        resolved = str(path.resolve())
        if not path.exists():
            if self._replica_tail_cache is not None and (
                self._replica_tail_cache.path == resolved
            ):
                self._replica_tail_cache = None
            return ""
        try:
            current_stat = path.stat()
        except OSError as exc:
            self._replica_tail_cache = None
            raise AuditReplicaError("audit_replica_read_failed") from exc

        current_stat_key = self._stat_key(current_stat)
        cache = self._replica_tail_cache
        if (
            not force_verify
            and cache is not None
            and cache.path == resolved
            and cache.size == current_stat.st_size
            and cache.stat_key == current_stat_key
        ):
            if current_stat.st_size == 0 and cache.tail_hash == "":
                return ""
            try:
                with path.open("rb") as stream:
                    stream.seek(cache.last_line_offset)
                    tail_bytes = stream.read(len(cache.last_line_bytes) + 1)
                if tail_bytes == cache.last_line_bytes:
                    return cache.tail_hash
            except OSError as exc:
                self._replica_tail_cache = None
                raise AuditReplicaError("audit_replica_read_failed") from exc

        previous = ""
        last_line_offset = 0
        last_line_bytes = b""
        try:
            with path.open("rb") as stream:
                while True:
                    offset = stream.tell()
                    raw_line = stream.readline()
                    if not raw_line:
                        break
                    if not raw_line.endswith(b"\n"):
                        raise AuditReplicaError("audit_replica_incomplete_record")
                    line = raw_line.decode("utf-8")
                    if not line.strip():
                        continue
                    entry = json.loads(line)
                    event = dict(entry["event"])
                    event.pop("hash", None)
                    event_hash = self._hash_json(event)
                    if not hmac.compare_digest(
                        str(entry["event_hash"]), event_hash
                    ) or not hmac.compare_digest(
                        str(entry["previous_replica_hash"]), previous
                    ):
                        raise AuditReplicaError("audit_replica_integrity_failure")
                    stored_replica_hash = str(entry["replica_hash"])
                    if not self._replica_hash_matches(
                        stored_replica_hash,
                        event_hash,
                        previous,
                        str(entry["replica_timestamp"]),
                    ):
                        raise AuditReplicaError("audit_replica_integrity_failure")
                    previous = stored_replica_hash
                    last_line_offset = offset
                    last_line_bytes = raw_line
            verified_stat = path.stat()
        except AuditReplicaError:
            self._replica_tail_cache = None
            raise
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            self._replica_tail_cache = None
            raise AuditReplicaError("audit_replica_integrity_failure") from exc
        except OSError as exc:
            self._replica_tail_cache = None
            raise AuditReplicaError("audit_replica_read_failed") from exc

        if not force_verify and len(last_line_bytes) <= _MAX_CACHED_TAIL_LINE_BYTES:
            self._replica_tail_cache = _ReplicaTailCache(
                path=resolved,
                size=verified_stat.st_size,
                tail_hash=previous,
                stat_key=self._stat_key(verified_stat),
                last_line_offset=last_line_offset,
                last_line_bytes=last_line_bytes,
            )
        return previous

    def _daily_checkpoint_path(self, day: Optional[str] = None) -> str:
        target_day = day or self.current_date
        return os.path.join(
            self.immutable_replica_dir, f"audit_checkpoint_{target_day}.json"
        )

    def _compute_checkpoint_signature(self, payload: Dict[str, Any]) -> str:
        if not self.immutable_hmac_secret:
            raise AuditReplicaError("audit_replica_hmac_secret_missing")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        return hmac.new(
            self.immutable_hmac_secret.encode("utf-8"),
            canonical,
            hashlib.sha256,
        ).hexdigest()

    def _verify_replica_chain_with_hashes(
        self, replica_file: Optional[str] = None
    ) -> tuple[Dict[str, str], List[str]]:
        """Single O(n) pass verifying a daily replica chain and collecting replica hashes."""
        path = replica_file or self._immutable_log_file_path()
        verified: Dict[str, str] = {}
        replica_hashes: List[str] = []
        previous = ""
        try:
            stream = open(path, "r", encoding="utf-8")
        except OSError as exc:
            raise AuditChainError(
                file=path, line=None, event_id=None, reason="replica_unreadable"
            ) from exc
        with stream:
            for number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                event_id: Optional[str] = None
                if not line.endswith("\n"):
                    raise AuditChainError(
                        file=path,
                        line=number,
                        event_id=None,
                        reason="incomplete_record",
                    )
                try:
                    entry = json.loads(line)
                    event_id = entry.get("event_id")
                    event = dict(entry["event"])
                    event.pop("hash", None)
                    stored_event_hash = str(entry["event_hash"])
                    stored_previous = str(entry["previous_replica_hash"])
                    stored_replica_hash = str(entry["replica_hash"])
                    replica_timestamp = str(entry["replica_timestamp"])
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise AuditChainError(
                        file=path,
                        line=number,
                        event_id=event_id,
                        reason="invalid_record",
                    ) from exc
                if not hmac.compare_digest(self._hash_json(event), stored_event_hash):
                    raise AuditChainError(
                        file=path,
                        line=number,
                        event_id=event_id,
                        reason="event_hash_mismatch",
                    )
                if not hmac.compare_digest(stored_previous, previous):
                    raise AuditChainError(
                        file=path,
                        line=number,
                        event_id=event_id,
                        reason="previous_hash_mismatch",
                    )
                if not self._replica_hash_matches(
                    stored_replica_hash,
                    stored_event_hash,
                    previous,
                    replica_timestamp,
                ):
                    raise AuditChainError(
                        file=path,
                        line=number,
                        event_id=event_id,
                        reason="replica_hash_mismatch",
                    )
                previous = stored_replica_hash
                verified[stored_event_hash] = str(event_id or "")
                replica_hashes.append(stored_replica_hash)
        return verified, replica_hashes

    def verify_replica_chain(
        self, replica_file: Optional[str] = None
    ) -> Dict[str, str]:
        """Verify a daily replica's hash chain and raise at the first broken link.

        Returns a mapping of verified event hash to event id. Raises
        ``AuditChainError`` naming the file, line, event and reason for an
        altered entry (``event_hash_mismatch`` / ``replica_hash_mismatch``), a
        removed or reordered entry (``previous_hash_mismatch``), a truncated
        record (``incomplete_record``) or an unreadable record
        (``invalid_record``).
        """
        verified, _ = self._verify_replica_chain_with_hashes(replica_file)
        return verified

    def write_daily_checkpoint(self, day: Optional[str] = None) -> Dict[str, Any]:
        """Write an HMAC-signed daily checkpoint anchor for a verified replica chain."""
        if not self.immutable_replica_enabled:
            raise AuditReplicaError("audit_replica_disabled")
        target_day = day or self.current_date
        if not re.fullmatch(r"\d{8}", target_day):
            raise ValueError("checkpoint_day_invalid")
        replica_path = os.path.join(
            self.immutable_replica_dir, f"audit_immutable_{target_day}.jsonl"
        )
        checkpoint_path = self._daily_checkpoint_path(target_day)
        with _replica_guard(self.immutable_replica_dir):
            _, replica_hashes = self._verify_replica_chain_with_hashes(replica_path)
            payload: Dict[str, Any] = {
                "schema": "dle.audit-checkpoint.v1",
                "day": target_day,
                "entry_count": len(replica_hashes),
                "tail_hash": replica_hashes[-1] if replica_hashes else "",
                "created_at": datetime.now(UTC).isoformat(),
            }
            signed = {
                **payload,
                "signature": self._compute_checkpoint_signature(payload),
            }
            tmp_path = f"{checkpoint_path}.{uuid.uuid4().hex}.tmp"
            try:
                with open(tmp_path, "x", encoding="utf-8") as stream:
                    json.dump(signed, stream, sort_keys=True, indent=2)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(tmp_path, checkpoint_path)
            finally:
                if os.path.exists(tmp_path):
                    os.unlink(tmp_path)
        return signed

    def _validate_checkpoint_against_hashes(
        self,
        *,
        target_day: str,
        checkpoint_path: str,
        replica_hashes: List[str],
        strict_exact_count: bool = False,
    ) -> Dict[str, Any]:
        try:
            raw = Path(checkpoint_path).read_text(encoding="utf-8")
        except OSError as exc:
            raise AuditChainError(
                file=checkpoint_path,
                line=None,
                event_id=None,
                reason="checkpoint_unreadable",
            ) from exc
        try:
            checkpoint = json.loads(raw)
            if not isinstance(checkpoint, dict):
                raise ValueError("checkpoint_not_object")
            signature = checkpoint["signature"]
            schema = checkpoint["schema"]
            cp_day = checkpoint["day"]
            entry_count = checkpoint["entry_count"]
            tail_hash = checkpoint["tail_hash"]
            created_at = checkpoint["created_at"]
            if (
                schema != "dle.audit-checkpoint.v1"
                or cp_day != target_day
                or type(entry_count) is not int
                or entry_count < 0
                or not isinstance(tail_hash, str)
                or not isinstance(created_at, str)
                or not isinstance(signature, str)
            ):
                raise ValueError("checkpoint_fields_invalid")
        except (ValueError, TypeError, KeyError) as exc:
            raise AuditChainError(
                file=checkpoint_path,
                line=None,
                event_id=None,
                reason="checkpoint_invalid",
            ) from exc

        unsigned = {
            key: value for key, value in checkpoint.items() if key != "signature"
        }
        expected_sig = self._compute_checkpoint_signature(unsigned)
        if not hmac.compare_digest(signature, expected_sig):
            raise AuditChainError(
                file=checkpoint_path,
                line=None,
                event_id=None,
                reason="checkpoint_signature_invalid",
            )
        if len(replica_hashes) < entry_count or (
            strict_exact_count and len(replica_hashes) != entry_count
        ):
            raise AuditChainError(
                file=checkpoint_path,
                line=entry_count,
                event_id=None,
                reason="checkpoint_count_mismatch",
            )
        actual_anchor = replica_hashes[entry_count - 1] if entry_count > 0 else ""
        if not hmac.compare_digest(actual_anchor, tail_hash):
            raise AuditChainError(
                file=checkpoint_path,
                line=entry_count,
                event_id=None,
                reason="checkpoint_tail_hash_mismatch",
            )
        return {
            "verified": True,
            "day": target_day,
            "checkpoint_file": checkpoint_path,
            "checkpoint_entry_count": entry_count,
            "replica_entry_count": len(replica_hashes),
            "tail_hash": tail_hash,
        }

    def verify_daily_checkpoint(
        self,
        day: Optional[str] = None,
        checkpoint_file: Optional[str] = None,
        *,
        strict_exact_count: bool = False,
    ) -> Dict[str, Any]:
        """Verify a daily replica chain against its HMAC-signed checkpoint anchor."""
        if not self.immutable_replica_enabled:
            raise AuditReplicaError("audit_replica_disabled")
        target_day = day or self.current_date
        if not re.fullmatch(r"\d{8}", target_day):
            raise ValueError("checkpoint_day_invalid")
        replica_path = os.path.join(
            self.immutable_replica_dir, f"audit_immutable_{target_day}.jsonl"
        )
        checkpoint_path = checkpoint_file or self._daily_checkpoint_path(target_day)
        _, replica_hashes = self._verify_replica_chain_with_hashes(replica_path)
        return self._validate_checkpoint_against_hashes(
            target_day=target_day,
            checkpoint_path=checkpoint_path,
            replica_hashes=replica_hashes,
            strict_exact_count=strict_exact_count,
        )

    def _append_immutable_replica(
        self, audit_event: Dict[str, Any], *, required: bool = False
    ) -> None:
        if not self.immutable_replica_enabled:
            if required:
                raise AuditReplicaError("egress_audit_replica_disabled")
            return

        path = Path(self._immutable_log_file_path()).resolve()
        event = dict(audit_event)
        supplied_hash = event.pop("hash", None)
        event_hash = self._hash_json(event)
        if supplied_hash is not None and supplied_hash != event_hash:
            raise AuditReplicaError("audit_event_hash_mismatch")
        with _replica_guard(self.immutable_replica_dir):
            previous = self._verified_replica_tail(path)
            timestamp = datetime.now(UTC).isoformat()
            replica_hash = self._compute_immutable_replica_hash(
                event_hash, previous, timestamp
            )
            replica_event = {
                "replica_timestamp": timestamp,
                "event_id": audit_event.get("id"),
                "event_hash": event_hash,
                "previous_replica_hash": previous,
                "replica_hash": replica_hash,
                "event": audit_event,
            }
            line_text = json.dumps(replica_event) + "\n"
            line_bytes = line_text.encode("utf-8")
            try:
                offset = path.stat().st_size if path.exists() else 0
                with path.open("a", encoding="utf-8", newline="\n") as replica_file:
                    replica_file.write(line_text)
                    replica_file.flush()
                    os.fsync(replica_file.fileno())
                after_stat = path.stat()
            except OSError as exc:
                self._replica_tail_cache = None
                raise AuditReplicaError("audit_replica_write_failed") from exc
            self._immutable_last_hash = replica_hash
            if (
                after_stat.st_size == offset + len(line_bytes)
                and len(line_bytes) <= _MAX_CACHED_TAIL_LINE_BYTES
            ):
                self._replica_tail_cache = _ReplicaTailCache(
                    path=str(path),
                    size=after_stat.st_size,
                    tail_hash=replica_hash,
                    stat_key=self._stat_key(after_stat),
                    last_line_offset=offset,
                    last_line_bytes=line_bytes,
                )
            else:
                self._replica_tail_cache = None

    def log_egress_start(self, *, destination_host: str, request_id: str) -> str:
        """Durably record an approved attempt before the transport can send."""
        self._validate_egress_identity(destination_host, request_id)
        event: Dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.now(UTC).isoformat(),
            "event_type": "egress_start",
            "status": "pending",
            "request_id": request_id,
            "details": {"destination_host": destination_host},
        }
        event["hash"] = self._hash_json(event)
        self._append_immutable_replica(event, required=True)
        return event["id"]

    def _validate_egress_identity(self, destination_host: str, request_id: str) -> None:
        if not self.immutable_replica_enabled:
            raise AuditReplicaError("egress_audit_replica_disabled")
        if (
            not isinstance(destination_host, str)
            or not destination_host
            or len(destination_host) > 253
        ):
            raise AuditReplicaError("egress_audit_invalid_host")
        try:
            ipaddress.ip_address(destination_host)
        except ValueError:
            if not re.fullmatch(r"[A-Za-z0-9.-]+", destination_host):
                raise AuditReplicaError("egress_audit_invalid_host") from None
        if not isinstance(request_id, str) or not re.fullmatch(
            r"[A-Za-z0-9._:-]{1,128}", request_id
        ):
            raise AuditReplicaError("egress_audit_invalid_request_id")

    def log_egress_event(
        self,
        *,
        destination_host: str,
        bytes_out: int,
        bytes_in: int,
        result: str,
        request_id: str,
        attempt_id: str | None = None,
    ) -> str:
        """Write a metadata-only event to the verified replica or fail visibly."""
        self._validate_egress_identity(destination_host, request_id)
        if attempt_id is not None:
            try:
                if str(uuid.UUID(attempt_id)) != attempt_id:
                    raise ValueError("noncanonical")
            except (ValueError, TypeError, AttributeError):
                raise AuditReplicaError("egress_audit_invalid_attempt_id") from None
        if not isinstance(result, str) or result not in {"allow", "deny"}:
            raise AuditReplicaError("egress_audit_invalid_result")
        if any(type(count) is not int or count < 0 for count in (bytes_out, bytes_in)):
            raise AuditReplicaError("egress_audit_invalid_byte_count")
        event: Dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.now(UTC).isoformat(),
            "event_type": "egress",
            "status": result,
            "request_id": request_id,
            "details": {
                "destination_host": destination_host,
                "bytes_out": bytes_out,
                "bytes_in": bytes_in,
            },
        }
        if attempt_id is not None:
            event["details"]["attempt_id"] = attempt_id
        event["hash"] = self._hash_json(event)
        self._append_immutable_replica(event, required=True)
        return event["id"]

    def pending_egress_attempts(self) -> list[Dict[str, Any]]:
        """Return verified starts without a completion; they may still be active."""
        if not self.immutable_replica_enabled:
            raise AuditReplicaError("egress_audit_replica_disabled")
        pending: dict[str, Dict[str, Any]] = {}
        completed: set[str] = set()
        try:
            with _replica_guard(self.immutable_replica_dir):
                paths = sorted(
                    Path(self.immutable_replica_dir).glob("audit_immutable_*.jsonl")
                )
                # Check every file first, so no output is returned from a partial chain.
                for path in paths:
                    if path.is_symlink() or not path.is_file():
                        raise AuditReplicaError("egress_audit_invalid_replica_file")
                    self._verified_replica_tail(path, force_verify=True)
                for path in paths:
                    with path.open("r", encoding="utf-8") as stream:
                        for line in stream:
                            event = json.loads(line)["event"]
                            if event.get("event_type") == "egress_start":
                                attempt_id = event.get("id")
                                if (
                                    not isinstance(attempt_id, str)
                                    or str(uuid.UUID(attempt_id)) != attempt_id
                                    or event.get("status") != "pending"
                                    or attempt_id in pending
                                    or attempt_id in completed
                                ):
                                    raise AuditReplicaError(
                                        "egress_audit_invalid_attempt_chain"
                                    )
                                self._validate_egress_identity(
                                    event["details"]["destination_host"],
                                    event["request_id"],
                                )
                                pending[attempt_id] = {
                                    "attempt_id": attempt_id,
                                    "request_id": event["request_id"],
                                    "destination_host": event["details"][
                                        "destination_host"
                                    ],
                                    "timestamp": event["timestamp"],
                                }
                            elif event.get("event_type") == "egress":
                                details = event.get("details", {})
                                attempt_id = details.get("attempt_id")
                                if attempt_id is None:
                                    continue  # Pre-journal or denied event.
                                start = pending.pop(attempt_id, None)
                                if (
                                    start is None
                                    or event.get("request_id") != start["request_id"]
                                    or details.get("destination_host")
                                    != start["destination_host"]
                                ):
                                    raise AuditReplicaError(
                                        "egress_audit_invalid_attempt_chain"
                                    )
                                completed.add(attempt_id)
        except (
            OSError,
            UnicodeError,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
        ) as exc:
            raise AuditReplicaError("egress_audit_reconciliation_failed") from exc
        return list(pending.values())

    def _degraded_receipt(
        self,
        event_id: str,
        sinks: list[str],
        digest: str | None,
        request_id: str | None,
    ) -> DegradedAuditId:
        # Reconciliation metadata only. Never replay the action or store its input.
        record = {
            "event_id": event_id,
            "failed_sinks": sinks,
            "time": datetime.now(UTC).isoformat(),
            "event_hash": digest,
        }
        if (
            isinstance(request_id, str)
            and len(request_id) == 32
            and all(c in "0123456789abcdef" for c in request_id)
        ):
            record["request_id"] = request_id
        logger.error(
            "Audit degraded event=%s failed_sinks=%s", event_id, ",".join(sinks)
        )
        try:
            with self._write_lock:
                with (Path(self.log_dir) / "pending-reconciliation.jsonl").open(
                    "a", encoding="utf-8"
                ) as out:
                    out.write(json.dumps(record, sort_keys=True) + "\n")
                    out.flush()
                    os.fsync(out.fileno())
        except OSError:
            logger.error("Audit recovery receipt unavailable event=%s", event_id)
        return DegradedAuditId(event_id)

    def log_audit_event(
        self,
        event_type: str,
        user_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        action: Optional[str] = None,
        status: str = "success",
        details: Optional[Dict[str, Any]] = None,
        request_id: Optional[str] = None,
        ip_address: Optional[str] = None,
    ) -> str:
        """
        Log an audit event.

        Args:
            event_type: Type of event (e.g., authentication, data_access)
            user_id: ID of the user who performed the action
            resource_id: ID of the resource affected
            action: The action performed
            status: Outcome status (success, failure)
            details: Additional details about the event
            request_id: ID of the associated request
            ip_address: IP address of the client

        Returns:
            The generated event ID
        """
        event_id = str(uuid.uuid4())
        digest = None
        failed_sinks: list[str] = []
        try:
            timestamp = datetime.now(UTC).isoformat()

            # Create the audit event
            audit_event: Dict[str, Any] = {
                "id": event_id,
                "timestamp": timestamp,
                "event_type": event_type,
                "status": status,
            }

            # Add optional fields if provided
            if user_id:
                audit_event["user_id"] = user_id

            if resource_id:
                audit_event["resource_id"] = resource_id

            if action:
                audit_event["action"] = action

            if details:
                audit_event["details"] = details

            if request_id:
                audit_event["request_id"] = request_id

            if ip_address:
                audit_event["ip_address"] = ip_address

            # Generate event hash for integrity
            digest = self._hash_json(audit_event)
            audit_event["hash"] = digest

            # Write to the audit log file
            with self._write_lock:
                with open(self.current_log_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(audit_event) + "\n")
                    f.flush()
                    os.fsync(f.fileno())
                try:
                    self._append_immutable_replica(audit_event)
                except Exception:
                    failed_sinks.append("replica")

            # --- Windows Desktop: Database Persistence ---
            try:
                # Use deferred import to avoid circular dependency with models
                from models import AuditLog
                from extensions import db
                from flask import has_app_context

                if has_app_context():
                    if not db.session.is_active:
                        db.session.rollback()

                    db_audit = AuditLog(
                        user_id=user_id,
                        action=action or event_type,
                        details=json.dumps(details) if details else None,
                        ip_address=ip_address,
                    )

                    # If this is a Windows identity, we might have SID in details or as user_id prefix
                    if details and "windows_sid" in details:
                        db_audit.windows_sid = details["windows_sid"]
                    elif user_id and str(user_id).startswith("S-"):
                        db_audit.windows_sid = str(user_id)

                    db.session.add(db_audit)
                    db.session.commit()
            except Exception:
                # Roll back failed transaction so the request-scoped session stays usable.
                try:
                    from extensions import db as _db

                    _db.session.rollback()
                except Exception:
                    pass
                # Log error but don't fail the primary file logging
                failed_sinks.append("database")
        except Exception:
            failed_sinks.append("primary")
        if failed_sinks:
            return self._degraded_receipt(event_id, failed_sinks, digest, request_id)
        return event_id

    def log_authentication(
        self,
        user_id: str,
        status: str,
        ip_address: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log an authentication event.

        Args:
            user_id: ID of the user
            status: Outcome (success, failure)
            ip_address: IP address of the client
            details: Additional details

        Returns:
            The generated event ID
        """
        return self.log_audit_event(
            event_type="authentication",
            user_id=user_id,
            action="login",
            status=status,
            ip_address=ip_address,
            details=details,
        )

    def log_authorization(
        self,
        user_id: str,
        resource_id: str,
        action: str,
        status: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log an authorization event.

        Args:
            user_id: ID of the user
            resource_id: ID of the resource
            action: The action attempted
            status: Outcome (success, failure)
            details: Additional details

        Returns:
            The generated event ID
        """
        return self.log_audit_event(
            event_type="authorization",
            user_id=user_id,
            resource_id=resource_id,
            action=action,
            status=status,
            details=details,
        )

    def log_data_access(
        self,
        user_id: str,
        resource_id: str,
        action: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log a data access event.

        Args:
            user_id: ID of the user
            resource_id: ID of the resource
            action: The access action (read, write, delete)
            details: Additional details

        Returns:
            The generated event ID
        """
        return self.log_audit_event(
            event_type="data_access",
            user_id=user_id,
            resource_id=resource_id,
            action=action,
            status="success",
            details=details,
        )

    def log_api_request(
        self,
        request_id: str,
        user_id: Optional[str],
        endpoint: str,
        method: str,
        status_code: int,
        ip_address: Optional[str] = None,
    ) -> str:
        """
        Log an API request event.

        Args:
            request_id: ID of the request
            user_id: ID of the user (if authenticated)
            endpoint: API endpoint
            method: HTTP method
            status_code: HTTP status code
            ip_address: IP address of the client

        Returns:
            The generated event ID
        """
        details = {"endpoint": endpoint, "method": method, "status_code": status_code}

        status = "success" if status_code < 400 else "failure"

        return self.log_audit_event(
            event_type="api_request",
            user_id=user_id,
            action="request",
            status=status,
            details=details,
            request_id=request_id,
            ip_address=ip_address,
        )

    def log_system_event(
        self,
        event_type: str,
        action: str,
        status: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Log a system event.

        Args:
            event_type: Type of system event
            action: The action performed
            status: Outcome (success, failure)
            details: Additional details

        Returns:
            The generated event ID
        """
        return self.log_audit_event(
            event_type=f"system_{event_type}",
            action=action,
            status=status,
            details=details,
        )

    def get_audit_events(
        self,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        event_type: Optional[str] = None,
        user_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        action: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 100,
    ) -> List[Dict[str, Any]]:
        """Return audit events matching the filters, verified on read (CR-C3).

        Every returned record's own hash is recomputed. When the immutable
        replica is enabled, each day's replica chain is verified first and every
        ordinary record must appear in that verified chain, so an altered,
        removed or injected record is detected. Verification failures raise
        ``AuditChainError`` naming the broken link; read errors propagate. A
        failure is never reported as an empty result.

        Without the replica, records carry only their own hash: alteration is
        detected, but a removed record is not.
        """
        if start_time and end_time:
            # The writer rotates by local date, up to an hour after midnight.
            # Look in adjacent partitions too. Exact event times still decide
            # inclusion after each partition has passed integrity verification.
            first = start_time.astimezone(UTC).date()
            last = end_time.astimezone(UTC).date()
            if first > datetime.min.date():
                first -= timedelta(days=1)
            if last < datetime.max.date():
                last += timedelta(days=1)
            lower, upper = first.strftime("%Y%m%d"), last.strftime("%Y%m%d")
            days = sorted(
                match[1]
                for name in os.listdir(self.log_dir)
                if (match := re.fullmatch(r"audit_([0-9]{8})\.jsonl", name))
                and lower <= match[1] <= upper
            )
        else:
            days = [self.current_date]

        events: List[Dict[str, Any]] = []
        for day in days:
            for event in self._verified_day_events(day):
                if (
                    start_time
                    and datetime.fromisoformat(event["timestamp"]) < start_time
                ):
                    continue
                if end_time and datetime.fromisoformat(event["timestamp"]) > end_time:
                    continue
                if event_type and event.get("event_type") != event_type:
                    continue
                if user_id and event.get("user_id") != user_id:
                    continue
                if resource_id and event.get("resource_id") != resource_id:
                    continue
                if action and event.get("action") != action:
                    continue
                if status and event.get("status") != status:
                    continue
                if len(events) < limit:
                    events.append(event)
        return events

    def _verified_day_events(self, day: str) -> List[Dict[str, Any]]:
        """Read one day's ordinary records after verifying them (see get_audit_events)."""
        if not isinstance(day, str) or not re.fullmatch(r"[0-9]{8}", day):
            raise ValueError(f"Invalid audit partition date: {day!r}")
        log_root = Path(self.log_dir).resolve()
        log_file_path = (log_root / f"audit_{day}.jsonl").resolve()
        if not log_file_path.is_relative_to(log_root):
            raise ValueError("Resolved audit log path escapes log directory")
        log_file = str(log_file_path)
        if not log_file_path.exists():
            return []
        verified_hashes: Optional[Dict[str, str]] = None
        if self.immutable_replica_enabled:
            replica_root = Path(self.immutable_replica_dir).resolve()
            replica_path = (replica_root / f"audit_immutable_{day}.jsonl").resolve()
            if not replica_path.is_relative_to(replica_root):
                raise ValueError(
                    "Resolved immutable replica path escapes replica directory"
                )
            replica_file = str(replica_path)
            verified_hashes = (
                self.verify_replica_chain(replica_file) if replica_path.exists() else {}
            )
        events: List[Dict[str, Any]] = []
        with open(log_file, "r", encoding="utf-8") as stream:
            for number, line in enumerate(stream, start=1):
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                    stored_hash = event.get("hash")
                    body = {key: value for key, value in event.items() if key != "hash"}
                except (ValueError, AttributeError) as exc:
                    raise AuditChainError(
                        file=log_file,
                        line=number,
                        event_id=None,
                        reason="invalid_record",
                    ) from exc
                if not stored_hash:
                    raise AuditChainError(
                        file=log_file,
                        line=number,
                        event_id=event.get("id"),
                        reason="missing_hash",
                    )
                if stored_hash != self._hash_json(body):
                    raise AuditChainError(
                        file=log_file,
                        line=number,
                        event_id=event.get("id"),
                        reason="event_hash_mismatch",
                    )
                if verified_hashes is not None and stored_hash not in verified_hashes:
                    raise AuditChainError(
                        file=log_file,
                        line=number,
                        event_id=event.get("id"),
                        reason="event_not_in_verified_chain",
                    )
                events.append(event)
        return events

    def verify_audit_log_integrity(
        self, log_file: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Verify the integrity of audit log entries.

        Args:
            log_file: Path to the log file to verify, defaults to current log file

        Returns:
            Dictionary with verification results
        """
        if not log_file:
            log_file = self.current_log_file

        results: dict[str, Any] = {
            "log_file": log_file,
            "verified": True,
            "total_entries": 0,
            "valid_entries": 0,
            "invalid_entries": 0,
            "invalid_entry_ids": [],
        }

        # Only files inside the audit log directory may be verified; a caller
        # must not be able to probe arbitrary paths on the host. Relative
        # names are accepted either from the working directory (as the
        # default current_log_file is) or from the audit log directory.
        log_root = os.path.realpath(self.log_dir)
        candidates = [os.path.realpath(log_file)]
        if not os.path.isabs(log_file):
            candidates.append(os.path.realpath(os.path.join(log_root, log_file)))
        resolved_log_file = next(
            (path for path in candidates if _is_within(path, log_root)), None
        )
        if resolved_log_file is None:
            results["verified"] = False
            results["error"] = "Log file is outside the audit log directory"
            return results
        log_root_prefix = os.path.normpath(log_root) + os.sep
        safe_log_file = os.path.normpath(resolved_log_file)
        if not safe_log_file.startswith(log_root_prefix):
            results["verified"] = False
            results["error"] = "Log file is outside the audit log directory"
            return results

        try:
            if not os.path.exists(safe_log_file):
                results["verified"] = False
                results["error"] = "Log file does not exist"
                return results

            with open(safe_log_file, "r", encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        results["total_entries"] += 1

                        try:
                            event = json.loads(line)

                            # Skip if no hash (old entries may not have it)
                            if "hash" not in event:
                                results["valid_entries"] += 1
                                continue

                            # Extract and remove the hash
                            stored_hash = event["hash"]
                            event_copy = event.copy()
                            del event_copy["hash"]

                            # Calculate the hash
                            event_data = json.dumps(event_copy, sort_keys=True)
                            calculated_hash = hashlib.sha256(
                                event_data.encode()
                            ).hexdigest()

                            # Verify the hash
                            if hmac.compare_digest(
                                str(calculated_hash), str(stored_hash)
                            ):
                                results["valid_entries"] += 1
                            else:
                                results["invalid_entries"] += 1
                                if "id" in event:
                                    results["invalid_entry_ids"].append(event["id"])

                        except Exception as e:
                            results["invalid_entries"] += 1
                            logger.error(f"Error verifying audit entry: {str(e)}")

            # Set the verified flag based on invalid entries
            results["verified"] = results["invalid_entries"] == 0

            return results

        except Exception:
            logger.exception("Error verifying audit log")
            results["verified"] = False
            results["error"] = "Audit log verification failed"
            return results

    def verify_all(self) -> Dict[str, Any]:
        """Verify every stored day: replica chains and ordinary records (CR-C3).

        Raises ``AuditChainError`` at the first broken link. Returns a summary
        of the files and records verified.
        """
        summary: Dict[str, Any] = {
            "replica_enabled": self.immutable_replica_enabled,
            "days": [],
            "records_verified": 0,
            "replica_entries_verified": 0,
        }
        days = sorted(
            name[len("audit_") : -len(".jsonl")]
            for name in os.listdir(self.log_dir)
            if re.fullmatch(r"audit_\d{8}\.jsonl", name)
        )
        if self.immutable_replica_enabled and os.path.isdir(self.immutable_replica_dir):
            replica_days = {
                name[len("audit_immutable_") : -len(".jsonl")]
                for name in os.listdir(self.immutable_replica_dir)
                if re.fullmatch(r"audit_immutable_\d{8}\.jsonl", name)
            }
            days = sorted(set(days) | replica_days)
        for day in days:
            if self.immutable_replica_enabled:
                replica_file = os.path.join(
                    self.immutable_replica_dir, f"audit_immutable_{day}.jsonl"
                )
                if os.path.exists(replica_file):
                    verified_map, replica_hashes = (
                        self._verify_replica_chain_with_hashes(replica_file)
                    )
                    summary["replica_entries_verified"] += len(verified_map)
                    checkpoint_path = self._daily_checkpoint_path(day)
                    if os.path.exists(checkpoint_path):
                        self._validate_checkpoint_against_hashes(
                            target_day=day,
                            checkpoint_path=checkpoint_path,
                            replica_hashes=replica_hashes,
                        )
                        summary["checkpoints_verified"] = (
                            summary.get("checkpoints_verified", 0) + 1
                        )
            summary["records_verified"] += len(self._verified_day_events(day))
            summary["days"].append(day)
        summary["verified"] = True
        return summary

    def verify_immutable_replica_integrity(
        self, replica_file: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Verify immutable replica hash-chain integrity.
        """
        if not replica_file:
            replica_file = self._immutable_log_file_path()

        results: dict[str, Any] = {
            "replica_file": replica_file,
            "verified": True,
            "total_entries": 0,
            "valid_entries": 0,
            "invalid_entries": 0,
            "invalid_event_ids": [],
        }

        try:
            if not os.path.exists(replica_file):
                results["verified"] = False
                results["error"] = "Replica file does not exist"
                return results

            previous_replica_hash = ""
            with open(replica_file, "r", encoding="utf-8") as file_obj:
                for line in file_obj:
                    if not line.strip():
                        continue
                    results["total_entries"] += 1
                    entry: Dict[str, Any] = {}
                    try:
                        entry = json.loads(line)
                        event = entry.get("event") or {}
                        stored_event_hash = str(entry.get("event_hash") or "")
                        event_for_hash = dict(event)
                        event_for_hash.pop("hash", None)
                        expected_event_hash = self._hash_json(event_for_hash)
                        if not hmac.compare_digest(
                            stored_event_hash, expected_event_hash
                        ):
                            raise ValueError("event_hash_mismatch")

                        if not hmac.compare_digest(
                            str(entry.get("previous_replica_hash") or ""),
                            previous_replica_hash,
                        ):
                            raise ValueError("replica_chain_previous_hash_mismatch")

                        stored_replica_hash = str(entry.get("replica_hash") or "")
                        if not self._replica_hash_matches(
                            stored_replica_hash,
                            event_hash=stored_event_hash,
                            previous_replica_hash=previous_replica_hash,
                            replica_timestamp=str(entry.get("replica_timestamp") or ""),
                        ):
                            raise ValueError("replica_hash_mismatch")

                        previous_replica_hash = stored_replica_hash
                        results["valid_entries"] += 1
                    except Exception:
                        results["invalid_entries"] += 1
                        if entry_id := (entry or {}).get("event_id"):
                            results["invalid_event_ids"].append(str(entry_id))

            results["verified"] = results["invalid_entries"] == 0
            return results
        except Exception:
            logger.exception("Error verifying immutable replica log")
            results["verified"] = False
            results["error"] = "Immutable audit replica verification failed"
            return results

    def enable_syslog_forwarding(
        self,
        host: str,
        port: int = 514,
        facility: int = logging.handlers.SysLogHandler.LOG_USER,
    ) -> bool:
        """
        Enable forwarding audit logs to a local Syslog server.

        Args:
            host: Syslog server hostname or IP
            port: Syslog server port (default 514)
            facility: Syslog facility (default LOG_USER)

        Returns:
            True if configured successfully
        """
        host = require_loopback_host(host)
        try:
            handler = logging.handlers.SysLogHandler(
                address=(host, port), facility=facility
            )
            formatter = logging.Formatter("%(name)s: [%(levelname)s] %(message)s")
            handler.setFormatter(formatter)
            try:
                handler.setLevel(logging.NOTSET)
            except Exception:
                pass
            if not isinstance(getattr(handler, "level", None), int):
                handler.level = logging.NOTSET
            logger.addHandler(handler)
            self._managed_handlers.append(handler)
            logger.info(f"Syslog forwarding enabled to {host}:{port}")
            return True
        except Exception as e:
            logger.error(f"Failed to enable Syslog forwarding: {str(e)}")
            return False

    def export_to_csv(
        self,
        output_file: str,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
    ) -> int:
        """
        Export audit logs to a CSV file for compliance reporting.

        Args:
            output_file: Path to the output CSV file
            start_time: Filter events after this time
            end_time: Filter events before this time

        Returns:
            Number of events exported

        Raises:
            AuditExportLimitExceeded: Too many events match to export a complete CSV.
        """
        import csv

        # Read one extra match to distinguish a complete export at the limit
        # from a truncated one. Verify all candidate files before deciding.
        events = self.get_audit_events(
            start_time=start_time, end_time=end_time, limit=AUDIT_CSV_MAX_EVENTS + 1
        )
        if len(events) > AUDIT_CSV_MAX_EVENTS:
            raise AuditExportLimitExceeded()
        if not events:
            return 0

        # Determine all possible fields from the events
        fieldnames: set[str] = set()
        for event in events:
            fieldnames.update(event.keys())
            if "details" in event and isinstance(event["details"], dict):
                # Flatten details for CSV if needed, or keep as JSON string
                pass

        # Standard fields order
        ordered_fields = [
            "timestamp",
            "event_type",
            "status",
            "user_id",
            "action",
            "resource_id",
            "ip_address",
            "id",
            "hash",
        ]
        # Add remaining fields
        for field in fieldnames:
            if field not in ordered_fields:
                ordered_fields.append(field)

        try:
            with open(output_file, "w", newline="", encoding="utf-8") as csvfile:
                writer = csv.DictWriter(
                    csvfile, fieldnames=ordered_fields, extrasaction="ignore"
                )
                writer.writeheader()
                for event in events:
                    # Ensure details is valid JSON string if it exists, for CSV readability
                    row = event.copy()
                    if "details" in row and isinstance(row["details"], (dict, list)):
                        row["details"] = json.dumps(row["details"])
                    writer.writerow(row)

            logger.info(f"Exported {len(events)} audit events to {output_file}")
            return len(events)
        except Exception as e:
            logger.error(f"Failed to export audit logs to CSV: {str(e)}")
            raise e
