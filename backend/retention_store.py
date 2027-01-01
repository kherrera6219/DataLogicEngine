"""Atomic policy overrides and a transactional outbox for staged trace cleanup."""

import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import delete, or_, select, update

from backend.storage.chat_index_coordination import chat_index_guard

TRACE_BATCH_SIZE = 100
_FIELDS = {"retention_days", "enabled", "archive_before_delete"}


def validate_settings(settings):
    if not isinstance(settings, dict) or settings.keys() != _FIELDS:
        raise ValueError("Invalid retention settings")
    days = settings["retention_days"]
    if type(days) is not int or days < 1 or days >= datetime.now(UTC).toordinal():
        raise ValueError("Invalid retention duration")
    if any(
        type(settings[key]) is not bool for key in ("enabled", "archive_before_delete")
    ):
        raise ValueError("Retention flags must be booleans")


class PolicyStore:
    def __init__(self, root: Path, categories: set[str]):
        self.path = root / "config" / "retention-policies.json"
        self.categories = categories

    def read(self):
        try:
            if self.path.is_symlink() or self.path.parent.is_symlink():
                raise RuntimeError("Invalid retention storage location")
            with self.path.open("rb") as stream:
                data = json.loads(stream.read(65537))
            if (
                not isinstance(data, dict)
                or data.keys() != {"version", "policies"}
                or type(data["version"]) is not int
                or data["version"] != 1
                or not isinstance(data["policies"], dict)
                or not data["policies"].keys() <= self.categories
            ):
                raise ValueError("Unsupported retention policy file")
            for values in data["policies"].values():
                validate_settings(values)
            return data["policies"]
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            raise RuntimeError("Stored retention policies are unreadable") from exc

    def mutation_guard(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.parent.is_symlink():
            raise RuntimeError("Invalid retention storage location")
        return chat_index_guard(self.path.parent)

    def update(self, category: str, settings: dict):
        validate_settings(settings)
        if category not in self.categories:
            raise ValueError("Unknown retention category")
        with self.mutation_guard():
            policies = self.read()
            policies[category] = settings
            stream = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, delete=False
            )
            try:
                with stream:
                    json.dump(
                        {"version": 1, "policies": policies}, stream, sort_keys=True
                    )
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(stream.name, self.path)
            finally:
                Path(stream.name).unlink(missing_ok=True)


# Only explicitly trace-owned relations participate. New unrelated references
# must block deletion through FK enforcement until their ownership is reviewed.
_DIRECT = (
    "trace_citations",
    "trace_validators",
    "evidence_conflicts",
    "trace_quality_decisions",
    "trace_spans",
    "trace_exports",
    "compliance_mappings",
    "trace_ka_invocations",
    "trace_policy_decisions",
    "trace_memory_events",
    "trace_artifacts",
    "trace_personas",
    "trace_axis_vectors",
    "trace_claims",
    "trace_evidence",
    "trace_stages",
)
_LINKS = (
    "trace_stage_logs",
    "claim_evidence_links",
    "artifact_redactions",
    "persona_evidence_links",
    "stage_artifact_links",
    "ka_artifact_links",
)


def queue_trace_cleanup(db, ids):
    """Delete dependents and record a replayable intent in the caller's transaction."""
    from models import DataDeletionTombstone

    tables = db.metadata.tables
    # Break the run -> selected vector -> run cycle for this batch only.
    runs = tables["trace_runs"]
    db.session.execute(
        update(runs).where(runs.c.run_id.in_(ids)).values(coordinate17_id=None)
    )
    for name in _LINKS:
        link = tables[name]
        conditions = [
            fk.parent.in_(select(fk.column).where(fk.column.table.c.run_id.in_(ids)))
            for fk in link.foreign_keys
            if fk.column.table.name in _DIRECT
        ]
        if not conditions:
            raise RuntimeError("Missing trace ownership relation")
        db.session.execute(delete(link).where(or_(*conditions)))
    for name in _DIRECT:
        table = tables[name]
        db.session.execute(delete(table).where(table.c.run_id.in_(ids)))
    keys = [str(run_id) for run_id in ids]
    db.session.add(
        DataDeletionTombstone(
            subject_type="trace_capture",
            subject_digest=hashlib.sha256(",".join(keys).encode()).hexdigest(),
            policy_version="trace-retention-v1",
            status="pending",
            store_status={"pending": keys},
        )
    )


def finish_trace_cleanup(db, *, memory_path: Path | None = None) -> bool:
    """Idempotent after any crash between SQL commit, unlink and acknowledgement."""
    from backend.dataset_exporter.runtime_capture import purge_staged_capture_runs
    from models import DataDeletionTombstone, TraceRun

    pending = (
        DataDeletionTombstone.query.filter_by(
            subject_type="trace_capture", status="pending"
        )
        .order_by(DataDeletionTombstone.requested_at)
        .limit(11)
        .with_for_update()
        .all()
    )
    for item in pending[:10]:
        ids = [UUID(key) for key in item.store_status["pending"]]
        if (
            not ids
            or len(ids) > TRACE_BATCH_SIZE
            or TraceRun.query.filter(TraceRun.run_id.in_(ids)).first()
        ):
            raise RuntimeError("Inconsistent trace retention intent")
        keys = [str(key) for key in ids]
        if hashlib.sha256(",".join(keys).encode()).hexdigest() != item.subject_digest:
            raise RuntimeError("Inconsistent trace retention intent")
        purge_staged_capture_runs(keys)
        memory_deleted = 0
        if memory_path is not None:
            from backend.memory.unified_memory_service import UnifiedMemoryService

            key_set = set(keys)

            def _matches_run(vertex, _key_set=key_set):
                return (
                    str((vertex.get("metadata") or {}).get("source_run_id") or "")
                    in _key_set
                )

            memory_deleted = UnifiedMemoryService(
                storage_path=memory_path, auto_load=False, strict=True
            ).delete_matching(_matches_run)
        item.status = "completed"
        item.store_status = (
            {"purged": len(ids), "memory_deleted": memory_deleted}
            if memory_deleted
            else {"purged": len(ids)}
        )
        item.completed_at = datetime.now(UTC)
    if pending:
        db.session.commit()
    return len(pending) <= 10


def queue_session_cleanup(db, ids) -> None:
    """Record a replayable session-memory deletion intent in the caller's transaction."""
    from models import DataDeletionTombstone

    keys = [str(session_id) for session_id in ids]
    if not keys:
        raise ValueError("Missing session retention identifiers")
    db.session.add(
        DataDeletionTombstone(
            subject_type="session_memory",
            subject_digest=hashlib.sha256(",".join(keys).encode()).hexdigest(),
            policy_version="session-retention-v1",
            status="pending",
            store_status={"pending": keys},
        )
    )


def finish_session_cleanup(db, *, memory_path: Path | None = None) -> bool:
    """Idempotently purge session-scoped memory vertices for committed deletions."""
    from models import ChatSession, DataDeletionTombstone

    pending = (
        DataDeletionTombstone.query.filter_by(
            subject_type="session_memory", status="pending"
        )
        .order_by(DataDeletionTombstone.requested_at)
        .limit(11)
        .with_for_update()
        .all()
    )
    for item in pending[:10]:
        ids = [UUID(key) for key in item.store_status["pending"]]
        if (
            not ids
            or len(ids) > TRACE_BATCH_SIZE
            or ChatSession.query.filter(ChatSession.id.in_(ids)).first()
        ):
            raise RuntimeError("Inconsistent session retention intent")
        keys = [str(key) for key in ids]
        if hashlib.sha256(",".join(keys).encode()).hexdigest() != item.subject_digest:
            raise RuntimeError("Inconsistent session retention intent")
        memory_deleted = 0
        if memory_path is not None:
            from backend.memory.unified_memory_service import UnifiedMemoryService

            key_set = set(keys)

            def _matches_session(vertex, _key_set=key_set):
                return (
                    str((vertex.get("metadata") or {}).get("session_id") or "")
                    in _key_set
                )

            memory_deleted = UnifiedMemoryService(
                storage_path=memory_path, auto_load=False, strict=True
            ).delete_matching(_matches_session)
        item.status = "completed"
        item.store_status = {"purged": len(ids), "memory_deleted": memory_deleted}
        item.completed_at = datetime.now(UTC)
    if pending:
        db.session.commit()
    return len(pending) <= 10


def record_retention_tombstone(
    db,
    *,
    subject_type: str,
    keys: list[str],
    policy_version: str,
    deleted_count: int,
) -> None:
    """Record a completed non-PII retention tombstone inside the active transaction."""
    from models import DataDeletionTombstone

    digest = hashlib.sha256(",".join(keys).encode("utf-8")).hexdigest()
    db.session.add(
        DataDeletionTombstone(
            subject_type=subject_type,
            subject_digest=digest,
            policy_version=policy_version,
            status="completed",
            store_status={"deleted": int(deleted_count)},
            completed_at=datetime.now(UTC),
        )
    )
