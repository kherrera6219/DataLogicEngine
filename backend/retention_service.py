"""
Data Retention Policy Service for DataLogicEngine

This module provides configurable data retention policies for:
- Session data (chat sessions, simulation sessions)
- Audit logs
- Temporary files
- Archived data

Supports automated cleanup via scheduled tasks (Celery).
"""

import logging
from contextlib import contextmanager, nullcontext
from pathlib import Path
from flask import current_app, has_app_context

from backend.retention_store import (
    TRACE_BATCH_SIZE,
    PolicyStore,
    validate_settings,
    queue_trace_cleanup,
    finish_trace_cleanup,
)
from datetime import datetime, timedelta, UTC
from typing import Dict, List, Any, Optional
from dataclasses import dataclass
from enum import Enum

logger = logging.getLogger(__name__)
SESSION_CLEANUP_BATCH_SIZE = 100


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

    def cleanup_sessions(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        Clean up old session data.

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

            if dry_run or policy.archive_before_delete:
                count = ChatSession.query.filter(
                    ChatSession.created_at < cutoff
                ).count()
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

                query = ChatSession.query.filter(ChatSession.created_at < cutoff)
                result["eligible_count"] = query.count()
                ids = (
                    query.with_entities(ChatSession.id)
                    .order_by(ChatSession.created_at, ChatSession.id)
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
                            db.session.delete(chat_session)
                            db.session.commit()
                            result["deleted_count"] += 1

            result["status"] = (
                "partial"
                if not dry_run
                and not policy.archive_before_delete
                and result["deleted_count"] < result["eligible_count"]
                else "success"
            )
        except Exception:
            if "db" in locals():
                db.session.rollback()
            logger.error("Session cleanup failed")
            result["status"] = "error"
            result["error"] = "Session cleanup failed"

        return result

    def cleanup_trace_runs(self, dry_run: bool = False) -> Dict[str, Any]:
        """Clean up old trace run data."""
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

            with self._confirmed_policy(policy) if not dry_run else nullcontext():
                query = TraceRun.query.filter(TraceRun.created_at < cutoff)
                if has_app_context():
                    if not dry_run and not policy.archive_before_delete:
                        if not finish_trace_cleanup(db):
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
                        selected.order_by(TraceRun.created_at, TraceRun.run_id)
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
                        if not finish_trace_cleanup(db):
                            result["status"] = "partial"
                            return result
                    else:
                        purge_staged_capture_runs([str(key) for key in ids])
                result["status"] = "partial" if len(ids) < count else "success"
        except Exception:
            if "db" in locals():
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
            RetentionCategory.TRACE_RUNS: self.cleanup_trace_runs,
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

    def check_health(self) -> Dict[str, Any]:
        """Health check for the retention service."""
        return {
            "healthy": True,
            "policies_count": len(self.policies),
            "enabled_policies": sum(1 for p in self.policies.values() if p.enabled),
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
