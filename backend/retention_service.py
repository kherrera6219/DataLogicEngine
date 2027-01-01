"""
Data Retention Policy Service for DataLogicEngine

This module provides configurable data retention policies for:
- Session data (chat sessions, simulation sessions)
- Audit logs
- Temporary files
- Archived data

Supports automated cleanup via scheduled tasks (Celery).
"""

import hashlib
import json
import logging
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
from uuid import UUID
from flask import current_app, has_app_context
from sqlalchemy import func

from backend.retention_store import (
    TRACE_BATCH_SIZE,
    PolicyStore,
    validate_settings,
    queue_session_cleanup,
    finish_session_cleanup,
    queue_trace_cleanup,
    finish_trace_cleanup,
    record_retention_tombstone,
)
from datetime import datetime, timedelta, UTC
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)
SESSION_CLEANUP_BATCH_SIZE = 100
AUDIT_LOG_CLEANUP_BATCH_SIZE = 1000
API_LOG_CLEANUP_BATCH_SIZE = 1000


class RetentionCategory(Enum):
    """Categories of data subject to retention policies."""

    SESSIONS = "sessions"
    AUDIT_LOGS = "audit_logs"
    TEMP_FILES = "temp_files"
    ARCHIVED_DATA = "archived_data"
    TRACE_RUNS = "trace_runs"
    API_LOGS = "api_logs"


@dataclass
class RetentionPolicy:
    """Configuration for a data retention policy."""

    category: RetentionCategory
    retention_days: int
    description: str
    enabled: bool = True
    archive_before_delete: bool = True


class DataRetentionService:
    """
    Manages data retention policies and automated cleanup.

    Usage:
        service = DataRetentionService()
        service.set_policy(RetentionCategory.SESSIONS, 90)  # Keep for 90 days
        service.run_cleanup()  # Execute cleanup for all policies
    """

    # Default retention periods (in days)
    DEFAULT_POLICIES = {
        RetentionCategory.SESSIONS: 90,  # 3 months
        RetentionCategory.AUDIT_LOGS: 365,  # 1 year (regulatory requirement)
        RetentionCategory.TEMP_FILES: 7,  # 1 week
        RetentionCategory.ARCHIVED_DATA: 730,  # 2 years
        RetentionCategory.TRACE_RUNS: 180,  # 6 months
        RetentionCategory.API_LOGS: 30,  # 1 month
    }

    def __init__(self, db_session=None, *, runtime_root=None):
        """
        Initialize the retention service.

        Args:
            db_session: Optional SQLAlchemy session (uses Flask's db.session if not provided)
        """
        self.db_session = db_session
        self.policies: Dict[RetentionCategory, RetentionPolicy] = {}
        if runtime_root is None and has_app_context():
            runtime_root = current_app.extensions["dle_runtime"].runtime_root
        self.store = (
            PolicyStore(Path(runtime_root), {c.value for c in RetentionCategory})
            if runtime_root is not None
            else None
        )
        self._init_default_policies()
        self._reload()

    def _reload(self):
        if self.store is None:
            return
        overrides = self.store.read()
        self._init_default_policies()
        for name, settings in overrides.items():
            category = RetentionCategory(name)
            self.policies[category] = RetentionPolicy(
                category=category,
                description=f"Custom {settings['retention_days']}-day retention for {name}",
                **settings,
            )

    def _init_default_policies(self):
        """Initialize with default retention policies."""
        for category, days in self.DEFAULT_POLICIES.items():
            self.policies[category] = RetentionPolicy(
                category=category,
                retention_days=days,
                description=f"Default {days}-day retention for {category.value}",
                enabled=True,
                archive_before_delete=category != RetentionCategory.TEMP_FILES,
            )

    def get_policy(self, category: RetentionCategory) -> Optional[RetentionPolicy]:
        """Get the retention policy for a category."""
        self._reload()
        return self.policies.get(category)

    def set_policy(
        self,
        category: RetentionCategory,
        retention_days: int,
        archive_before_delete: bool = True,
        enabled: bool = True,
    ) -> RetentionPolicy:
        """
        Set or update a retention policy.

        Args:
            category: The data category
            retention_days: Number of days to retain data
            archive_before_delete: Whether to archive data before deletion
            enabled: Whether the policy is active

        Returns:
            The updated RetentionPolicy
        """
        values = dict(
            retention_days=retention_days,
            enabled=enabled,
            archive_before_delete=archive_before_delete,
        )
        validate_settings(values)
        if self.store is not None:
            self.store.update(category.value, values)
        policy = RetentionPolicy(
            category=category,
            retention_days=retention_days,
            description=f"Custom {retention_days}-day retention for {category.value}",
            enabled=enabled,
            archive_before_delete=archive_before_delete,
        )
        self.policies[category] = policy
        logger.info(
            f"Updated retention policy: {category.value} = {retention_days} days"
        )
        return policy

    def list_policies(self) -> List[Dict[str, Any]]:
        """Get all retention policies as a list of dictionaries."""
        self._reload()
        return [
            {
                "category": policy.category.value,
                "retention_days": policy.retention_days,
                "description": policy.description,
                "enabled": policy.enabled,
                "archive_before_delete": policy.archive_before_delete,
                "cutoff_date": (
                    datetime.now(UTC) - timedelta(days=policy.retention_days)
                ).isoformat(),
            }
            for policy in self.policies.values()
        ]

    def get_cutoff_date(self, category: RetentionCategory) -> datetime:
        """Get the cutoff date for a category (data older than this should be cleaned up)."""
        policy = self.policies.get(category)
        if not policy:
            raise ValueError(f"No policy defined for category: {category}")
        return datetime.now(UTC) - timedelta(days=policy.retention_days)

    @contextmanager
    def _confirmed_policy(self, policy):
        # Hold the same cross-process lock as PUT from the final read through
        # commit. A changed policy invalidates all remaining selections.
        with self.store.mutation_guard() if self.store else nullcontext():
            if self.get_policy(policy.category) != policy:
                raise RuntimeError("Retention policy changed during cleanup")
            yield

    def _runtime_root(self) -> Optional[Path]:
        if self.store is not None:
            return self.store.path.parent.parent
        if has_app_context() and "dle_runtime" in current_app.extensions:
            return Path(current_app.extensions["dle_runtime"].runtime_root)
        return None

    def _memory_graph_path(self) -> Optional[Path]:
        root = self._runtime_root()
        if root is None:
            return None
        return root / "databases" / "memory" / "memory_graph.json"

    @staticmethod
    def _iter_expired_files(
        roots: tuple[Path, ...],
        cutoff_ts: float,
        *,
        name_prefixes: tuple[str, ...] | None = None,
        name_contains: str | None = None,
    ) -> List[Path]:
        expired: list[tuple[float, Path]] = []
        for root in roots:
            if not root.exists() or root.is_symlink():
                continue
            resolved_root = root.resolve()
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                current_dir = Path(dirpath)
                dirnames[:] = [
                    name for name in dirnames if not (current_dir / name).is_symlink()
                ]
                for filename in filenames:
                    candidate = current_dir / filename
                    if candidate.is_symlink() or filename.endswith(".lock"):
                        continue
                    lowered = filename.lower()
                    if name_prefixes is not None and not lowered.startswith(
                        name_prefixes
                    ):
                        continue
                    if name_contains is not None and name_contains not in lowered:
                        continue
                    try:
                        resolved_file = candidate.resolve()
                        resolved_file.relative_to(resolved_root)
                        if not candidate.is_file():
                            continue
                        mtime = candidate.stat().st_mtime
                    except (OSError, ValueError):
                        continue
                    if mtime < cutoff_ts:
                        expired.append((mtime, candidate))
        expired.sort(key=lambda item: (item[0], str(item[1])))
        return [path for _, path in expired]

    def _delete_expired_files(
        self,
        *,
        category: RetentionCategory,
        subdirs: tuple[str, ...],
        dry_run: bool,
        archive_error: str,
        label: str,
        name_prefixes: tuple[str, ...] | None = None,
        name_contains: str | None = None,
    ) -> Dict[str, Any]:
        policy = self.get_policy(category)
        if not policy or not policy.enabled:
            return {"status": "skipped", "reason": "Policy disabled"}

        cutoff = self.get_cutoff_date(category)
        result: dict[str, Any] = {
            "category": category.value,
            "cutoff_date": cutoff.isoformat(),
            "dry_run": dry_run,
            "deleted_count": 0,
            "archived_count": 0,
        }
        root = self._runtime_root()
        if root is None:
            result["status"] = "skipped"
            result["reason"] = "No runtime root configured"
            result["eligible_count"] = 0
            return result

        try:
            targets = tuple(root / sub for sub in subdirs)
            with self._confirmed_policy(policy) if not dry_run else nullcontext():
                files = self._iter_expired_files(
                    targets,
                    cutoff.timestamp(),
                    name_prefixes=name_prefixes,
                    name_contains=name_contains,
                )
                result["eligible_count"] = len(files)
                if dry_run or not files:
                    result["status"] = "success"
                    return result
                if policy.archive_before_delete:
                    result["status"] = "error"
                    result["error"] = archive_error
                    return result

                deleted_keys: list[str] = []
                for path in files:
                    path.unlink()
                    deleted_keys.append(str(path.relative_to(root)))
                result["deleted_count"] = len(deleted_keys)
                if deleted_keys and has_app_context():
                    from extensions import db

                    record_retention_tombstone(
                        db,
                        subject_type=f"{category.value}_retention",
                        keys=deleted_keys,
                        policy_version=f"{category.value}-retention-v1",
                        deleted_count=len(deleted_keys),
                    )
                    db.session.commit()
            result["status"] = "success"
        except Exception:
            if "db" in locals() and has_app_context():
                db.session.rollback()
            logger.error("%s cleanup failed", label)
            result["status"] = "error"
            result["error"] = f"{label} cleanup failed"
        return result

    def cleanup_sessions(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Clean up old session data using updated_at (falling back to created_at when NULL).

        Args:
            dry_run: If True, only report what would be deleted

        Returns:
            Summary of cleanup operation
        """
        policy = self.get_policy(RetentionCategory.SESSIONS)
        if not policy or not policy.enabled:
            return {"status": "skipped", "reason": "Policy disabled"}

        cutoff = self.get_cutoff_date(RetentionCategory.SESSIONS)
        result: dict[str, Any] = {
            "category": "sessions",
            "cutoff_date": cutoff.isoformat(),
            "dry_run": dry_run,
            "deleted_count": 0,
            "archived_count": 0,
        }

        try:
            from extensions import db
            from models import ChatSession

            active_at = func.coalesce(ChatSession.updated_at, ChatSession.created_at)
            memory_path = self._memory_graph_path()

            if dry_run or policy.archive_before_delete:
                count = ChatSession.query.filter(active_at < cutoff).count()
                result["eligible_count"] = count
                if not dry_run and count and policy.archive_before_delete:
                    result["status"] = "error"
                    result["error"] = (
                        "Session archival is unavailable; no sessions were deleted"
                    )
                    return result
            else:
                from flask import current_app
                from backend.services.rag_service import get_rag_service
                from backend.storage.chat_index_coordination import chat_index_guard

                runtime = current_app.extensions["dle_runtime"]
                from backend.storage.chat_index_recovery import remove_session_retries

                with self._confirmed_policy(policy):
                    if not finish_session_cleanup(db, memory_path=memory_path):
                        result["eligible_count"] = 0
                        result["status"] = "partial"
                        return result

                query = ChatSession.query.filter(active_at < cutoff)
                result["eligible_count"] = query.count()
                ids = (
                    query.with_entities(ChatSession.id)
                    .order_by(active_at, ChatSession.id)
                    .limit(SESSION_CLEANUP_BATCH_SIZE)
                    .all()
                )
                if ids:
                    rag = get_rag_service()
                    for (session_id,) in ids:
                        # Yield to other writers between transcripts and recheck
                        # eligibility after acquiring the mutation lock.
                        with (
                            chat_index_guard(runtime.runtime_root),
                            self._confirmed_policy(policy),
                        ):
                            chat_session = (
                                query.filter(ChatSession.id == session_id)
                                .with_for_update()
                                .first()
                            )
                            if chat_session is None:
                                continue
                            rag.delete_chat_session(str(session_id))
                            remove_session_retries(db.session, session_id)
                            queue_session_cleanup(db, [session_id])
                            db.session.delete(chat_session)
                            db.session.commit()
                            result["deleted_count"] += 1
                            if not finish_session_cleanup(db, memory_path=memory_path):
                                result["status"] = "partial"
                                return result

            result["status"] = (
                "partial"
                if not dry_run
                and not policy.archive_before_delete
                and result["deleted_count"] < result["eligible_count"]
                else "success"
            )
        except Exception:
            if "db" in locals() and has_app_context():
                db.session.rollback()
            logger.error("Session cleanup failed")
            result["status"] = "error"
            result["error"] = "Session cleanup failed"

        return result

    def cleanup_audit_logs(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up expired audit log entries, honoring archive_before_delete."""
        policy = self.get_policy(RetentionCategory.AUDIT_LOGS)
        if not policy or not policy.enabled:
            return {"status": "skipped", "reason": "Policy disabled"}

        cutoff = self.get_cutoff_date(RetentionCategory.AUDIT_LOGS)
        result: dict[str, Any] = {
            "category": "audit_logs",
            "cutoff_date": cutoff.isoformat(),
            "dry_run": dry_run,
            "deleted_count": 0,
            "archived_count": 0,
        }

        try:
            from extensions import db
            from models import AuditLog

            with self._confirmed_policy(policy) if not dry_run else nullcontext():
                query = AuditLog.query.filter(AuditLog.timestamp < cutoff)
                count = query.count()
                result["eligible_count"] = count
                if dry_run or not count:
                    result["status"] = "success"
                    return result
                if policy.archive_before_delete:
                    result["status"] = "error"
                    result["error"] = (
                        "Audit log archival is unavailable; no audit logs were deleted"
                    )
                    return result

                selected = (
                    query.with_entities(AuditLog.id)
                    .order_by(AuditLog.timestamp, AuditLog.id)
                    .limit(AUDIT_LOG_CLEANUP_BATCH_SIZE)
                    .with_for_update()
                )
                ids = [row[0] for row in selected.all()]
                if ids:
                    removed = AuditLog.query.filter(AuditLog.id.in_(ids)).delete(
                        synchronize_session=False
                    )
                    if removed != len(ids):
                        raise RuntimeError("Audit log selection changed during cleanup")
                    record_retention_tombstone(
                        db,
                        subject_type="audit_log_retention",
                        keys=[str(key) for key in ids],
                        policy_version="audit-retention-v1",
                        deleted_count=removed,
                    )
                    db.session.commit()
                    result["deleted_count"] = removed
                result["status"] = "partial" if len(ids) < count else "success"
        except Exception:
            if "db" in locals() and has_app_context():
                db.session.rollback()
            logger.error("Audit log cleanup failed")
            result["status"] = "error"
            result["error"] = "Audit log cleanup failed"

        return result

    def cleanup_temp_files(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up expired temporary files under runtime_root."""
        return self._delete_expired_files(
            category=RetentionCategory.TEMP_FILES,
            subdirs=("tmp", "temp"),
            dry_run=dry_run,
            archive_error="Temp file archival is unavailable; no temp files were deleted",
            label="Temp file",
        )

    def cleanup_archived_data(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up expired archive/backup files, honoring archive_before_delete."""
        return self._delete_expired_files(
            category=RetentionCategory.ARCHIVED_DATA,
            subdirs=("archives", "backups"),
            dry_run=dry_run,
            archive_error=(
                "Archive relocation is unavailable; no archived data was deleted"
            ),
            label="Archived data",
        )

    def cleanup_api_logs(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up expired API/provider usage logs and rotated API log files."""
        policy = self.get_policy(RetentionCategory.API_LOGS)
        if not policy or not policy.enabled:
            return {"status": "skipped", "reason": "Policy disabled"}

        cutoff = self.get_cutoff_date(RetentionCategory.API_LOGS)
        result: dict[str, Any] = {
            "category": "api_logs",
            "cutoff_date": cutoff.isoformat(),
            "dry_run": dry_run,
            "deleted_count": 0,
            "archived_count": 0,
        }

        try:
            from extensions import db
            from models import LLMProviderUsage

            root = self._runtime_root()
            with self._confirmed_policy(policy) if not dry_run else nullcontext():
                query = LLMProviderUsage.query.filter(
                    LLMProviderUsage.created_at < cutoff
                )
                db_count = query.count()
                log_files = (
                    self._iter_expired_files(
                        (root / "logs",),
                        cutoff.timestamp(),
                        name_prefixes=("api", "access", "gateway"),
                        name_contains=".log",
                    )
                    if root is not None
                    else []
                )
                total_count = db_count + len(log_files)
                result["eligible_count"] = total_count
                if dry_run or not total_count:
                    result["status"] = "success"
                    return result
                if policy.archive_before_delete:
                    result["status"] = "error"
                    result["error"] = (
                        "API log archival is unavailable; no API logs were deleted"
                    )
                    return result

                selected = (
                    query.with_entities(LLMProviderUsage.id)
                    .order_by(LLMProviderUsage.created_at, LLMProviderUsage.id)
                    .limit(API_LOG_CLEANUP_BATCH_SIZE)
                    .with_for_update()
                )
                ids = [row[0] for row in selected.all()]
                db_deleted = 0
                if ids:
                    db_deleted = LLMProviderUsage.query.filter(
                        LLMProviderUsage.id.in_(ids)
                    ).delete(synchronize_session=False)
                    if db_deleted != len(ids):
                        raise RuntimeError("API log selection changed during cleanup")
                    record_retention_tombstone(
                        db,
                        subject_type="api_log_retention",
                        keys=[str(key) for key in ids],
                        policy_version="api-log-retention-v1",
                        deleted_count=db_deleted,
                    )
                    db.session.commit()

                file_deleted_keys: list[str] = []
                for path in log_files:
                    path.unlink()
                    file_deleted_keys.append(
                        str(path.relative_to(root)) if root is not None else path.name
                    )
                if file_deleted_keys and has_app_context():
                    record_retention_tombstone(
                        db,
                        subject_type="api_log_file_retention",
                        keys=file_deleted_keys,
                        policy_version="api-log-file-retention-v1",
                        deleted_count=len(file_deleted_keys),
                    )
                    db.session.commit()

                result["deleted_count"] = db_deleted + len(file_deleted_keys)
                result["status"] = "partial" if len(ids) < db_count else "success"
        except Exception:
            if "db" in locals() and has_app_context():
                db.session.rollback()
            logger.error("API log cleanup failed")
            result["status"] = "error"
            result["error"] = "API log cleanup failed"

        return result

    def cleanup_trace_runs(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up old trace run data using completed_at (falling back to created_at)."""
        policy = self.get_policy(RetentionCategory.TRACE_RUNS)
        if not policy or not policy.enabled:
            return {"status": "skipped", "reason": "Policy disabled"}

        cutoff = self.get_cutoff_date(RetentionCategory.TRACE_RUNS)
        result = {
            "category": "trace_runs",
            "cutoff_date": cutoff.isoformat(),
            "dry_run": dry_run,
            "deleted_count": 0,
        }

        try:
            from extensions import db
            from backend.dataset_exporter.runtime_capture import (
                purge_staged_capture_runs,
            )
            from models import TraceRun

            active_at = func.coalesce(TraceRun.completed_at, TraceRun.created_at)
            memory_path = self._memory_graph_path()

            with self._confirmed_policy(policy) if not dry_run else nullcontext():
                query = TraceRun.query.filter(active_at < cutoff)
                if has_app_context():
                    if not dry_run and not policy.archive_before_delete:
                        if not finish_trace_cleanup(db, memory_path=memory_path):
                            result["status"] = "partial"
                            return result
                    count = query.count()
                else:
                    count = len(query.with_entities(TraceRun.run_id).all())
                result["eligible_count"] = count

                if dry_run or not count:
                    result["status"] = "success"
                    return result
                if policy.archive_before_delete:
                    result["status"] = "error"
                    result["error"] = (
                        "Trace archival is unavailable; no traces were deleted"
                    )
                    return result

                selected = query.with_entities(TraceRun.run_id)
                if has_app_context():
                    selected = (
                        selected.order_by(active_at, TraceRun.run_id)
                        .limit(TRACE_BATCH_SIZE)
                        .with_for_update()
                    )
                ids = [row[0] for row in selected.all()]
                if ids:
                    if has_app_context():
                        queue_trace_cleanup(db, ids)
                        query = query.filter(TraceRun.run_id.in_(ids))
                    removed = query.delete(synchronize_session=False)
                    if has_app_context() and removed != len(ids):
                        raise RuntimeError("Trace selection changed during cleanup")
                    db.session.commit()
                    result["deleted_count"] = len(ids)
                    if has_app_context():
                        if not finish_trace_cleanup(db, memory_path=memory_path):
                            result["status"] = "partial"
                            return result
                    else:
                        purge_staged_capture_runs([str(key) for key in ids])
                result["status"] = "partial" if len(ids) < count else "success"
        except Exception:
            if "db" in locals() and has_app_context():
                db.session.rollback()
            logger.error("Trace run cleanup failed")
            result["status"] = "error"
            result["error"] = "Trace run cleanup failed"

        return result

    def run_cleanup(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Run cleanup for all enabled retention policies.

        Args:
            dry_run: If True, only report what would be deleted

        Returns:
            Summary of all cleanup operations
        """
        logger.info(f"Starting retention cleanup (dry_run={dry_run})")

        results: dict[str, Any] = {
            "started_at": datetime.now(UTC).isoformat(),
            "dry_run": dry_run,
            "cleanups": [],
        }

        # Run cleanup for each category
        cleanup_methods = {
            RetentionCategory.SESSIONS: self.cleanup_sessions,
            RetentionCategory.AUDIT_LOGS: self.cleanup_audit_logs,
            RetentionCategory.TEMP_FILES: self.cleanup_temp_files,
            RetentionCategory.ARCHIVED_DATA: self.cleanup_archived_data,
            RetentionCategory.TRACE_RUNS: self.cleanup_trace_runs,
            RetentionCategory.API_LOGS: self.cleanup_api_logs,
        }

        for category, method in cleanup_methods.items():
            try:
                result = method(dry_run=dry_run)
                results["cleanups"].append(result)
            except Exception:
                logger.exception("Cleanup failed for category %s", category.value)
                results["cleanups"].append(
                    {
                        "category": category.value,
                        "status": "error",
                        "error": "Category cleanup failed",
                    }
                )

        results["completed_at"] = datetime.now(UTC).isoformat()
        results["diff_receipt"] = self._build_diff_receipt(
            results["cleanups"], dry_run=dry_run
        )
        results["status"] = (
            "error"
            if any(
                item.get("status") in {"error", "partial"}
                for item in results["cleanups"]
            )
            else "success"
        )

        logger.info(
            f"Retention cleanup completed: {len(results['cleanups'])} categories processed"
        )
        return results

    @staticmethod
    def _build_diff_receipt(
        cleanups: List[Dict[str, Any]], *, dry_run: bool
    ) -> Dict[str, Any]:
        """Build a deterministic 6-category retention diff receipt with SHA-256 digest."""
        expected = [category.value for category in RetentionCategory]
        categories: dict[str, dict[str, Any]] = {}
        eligible_total = 0
        deleted_total = 0
        remaining_total = 0
        all_clean = True
        for item in cleanups:
            name = str(item.get("category") or "")
            if not name:
                continue
            status = str(item.get("status") or "unknown")
            eligible = item.get("eligible_count")
            deleted = item.get("deleted_count")
            archived = item.get("archived_count")
            eligible_int = int(eligible) if isinstance(eligible, int) else 0
            deleted_int = int(deleted) if isinstance(deleted, int) else 0
            archived_int = int(archived) if isinstance(archived, int) else 0
            remaining_int: Optional[int]
            if isinstance(eligible, int) and isinstance(deleted, int):
                remaining_int = max(0, eligible_int - deleted_int)
                remaining_total += remaining_int
            else:
                remaining_int = None
            eligible_total += eligible_int
            deleted_total += deleted_int
            if status in {"error", "partial"}:
                all_clean = False
            categories[name] = {
                "status": status,
                "eligible_count": eligible_int,
                "deleted_count": deleted_int,
                "archived_count": archived_int,
                "remaining_count": remaining_int,
            }
        processed = list(categories.keys())
        receipt: dict[str, Any] = {
            "schema_version": "retention-diff-receipt.v1",
            "dry_run": bool(dry_run),
            "expected_categories": expected,
            "processed_categories": processed,
            "categories": categories,
            "eligible_total": eligible_total,
            "deleted_total": deleted_total,
            "remaining_total": remaining_total,
            "parity_ok": (set(expected) == set(processed)) and all_clean,
        }
        canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )
        receipt["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
        return receipt

    def check_health(self) -> Dict[str, Any]:
        """Health check for the retention service."""
        return {
            "healthy": True,
            "policies_count": len(self.policies),
            "enabled_policies": sum(1 for p in self.policies.values() if p.enabled),
        }


def replay_pending_retention_tombstones(
    session,
    *,
    memory_path: Path | None = None,
    purge_captures: bool = True,
) -> Dict[str, Any]:
    """Replay pending session/trace retention tombstones using a plain SQLAlchemy session.

    Safe for offline backup-restore verification without requiring a Flask app context.
    Verifies tombstone digest integrity, confirms SQL authority rows are absent,
    purges matching vertices from ``memory_path`` (primary and ``.bak`` atomically),
    and marks each replayed tombstone completed.
    """
    from models import ChatSession, DataDeletionTombstone, TraceRun

    pending = (
        session.query(DataDeletionTombstone)
        .filter(
            DataDeletionTombstone.subject_type.in_(("session_memory", "trace_capture")),
            DataDeletionTombstone.status == "pending",
        )
        .order_by(DataDeletionTombstone.requested_at)
        .all()
    )
    trace_replayed = 0
    session_replayed = 0
    memory_deleted_total = 0

    for item in pending:
        store_status = item.store_status if isinstance(item.store_status, dict) else {}
        raw_keys = store_status.get("pending")
        if not isinstance(raw_keys, list) or not raw_keys:
            raise RuntimeError("Inconsistent retention tombstone during replay")
        ids = [UUID(str(key)) for key in raw_keys]
        if len(ids) > TRACE_BATCH_SIZE:
            raise RuntimeError("Inconsistent retention tombstone during replay")
        keys = [str(key) for key in ids]
        expected_digest = hashlib.sha256(",".join(keys).encode("utf-8")).hexdigest()
        if expected_digest != item.subject_digest:
            raise RuntimeError("Inconsistent retention tombstone during replay")

        if item.subject_type == "trace_capture":
            if session.query(TraceRun.run_id).filter(TraceRun.run_id.in_(ids)).first():
                raise RuntimeError("Inconsistent trace retention intent")
            if purge_captures:
                from backend.dataset_exporter.runtime_capture import (
                    purge_staged_capture_runs,
                )

                purge_staged_capture_runs(keys)
            metadata_field = "source_run_id"
            trace_replayed += 1
        else:
            if session.query(ChatSession.id).filter(ChatSession.id.in_(ids)).first():
                raise RuntimeError("Inconsistent session retention intent")
            metadata_field = "session_id"
            session_replayed += 1

        memory_deleted = 0
        if memory_path is not None and memory_path.is_file():
            from backend.memory.unified_memory_service import UnifiedMemoryService

            key_set = set(keys)

            def _matches_tombstone(
                vertex: dict[str, Any],
                _field: str = metadata_field,
                _key_set: set[str] = key_set,
            ) -> bool:
                return str((vertex.get("metadata") or {}).get(_field) or "") in _key_set

            memory_deleted = UnifiedMemoryService(
                storage_path=memory_path, auto_load=False, strict=True
            ).delete_matching(_matches_tombstone)
            memory_deleted_total += memory_deleted

        item.status = "completed"
        item.store_status = {
            "purged": len(ids),
            "memory_deleted": memory_deleted,
            "replayed": True,
        }
        item.completed_at = datetime.now(UTC)

    if pending:
        session.commit()

    return {
        "status": "pass",
        "replayed_count": len(pending),
        "trace_tombstones": trace_replayed,
        "session_tombstones": session_replayed,
        "memory_deleted": memory_deleted_total,
    }


# Celery task for scheduled cleanup
def register_celery_tasks(celery_app):
    """Register retention cleanup tasks with Celery."""

    @celery_app.task(name="retention.run_cleanup")
    def run_retention_cleanup():
        """Celery task to run data retention cleanup."""
        from flask import current_app

        with current_app.app_context():
            service = DataRetentionService()
            return service.run_cleanup(dry_run=False)

    return run_retention_cleanup
