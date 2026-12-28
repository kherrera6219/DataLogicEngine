"""Durable cross-store outbox delivery and reconciliation worker."""

from __future__ import annotations

import base64
from contextlib import contextmanager, nullcontext
from time import monotonic
import hashlib
import json
import logging
import os
from pathlib import Path
from threading import Event, Thread, Lock, BoundedSemaphore
from typing import Callable
from uuid import UUID

from backend.storage.outbox import CrossStoreOutbox
from models import CrossStoreOutboxEvent


logger = logging.getLogger(__name__)
_SPOOL_TRANSFERS = BoundedSemaphore(2)


class MaterializationDeliveryError(RuntimeError):
    """Redaction-safe materialization failure."""


DeliveryHandler = Callable[[CrossStoreOutboxEvent], str]


def _chroma_handler(event: CrossStoreOutboxEvent) -> str:
    if event.operation == "upsert_chat_message":
        from backend.storage.chat_index_recovery import deliver_chat_index

        return deliver_chat_index(event)
    if (
        event.entity_type == "knowledge_graph_node"
        and event.operation == "upsert_knowledge_node"
    ):
        from backend.storage.knowledge_materialization import deliver_owned_knowledge

        return deliver_owned_knowledge(event, "chroma")
    if event.operation == "delete_knowledge_node":
        from backend.services.rag_service import get_rag_service

        if not get_rag_service().delete_knowledge_node(event.entity_id):
            raise MaterializationDeliveryError("chroma_delete_failed")
        return event.source_revision
    if event.operation != "upsert_knowledge_node":
        raise MaterializationDeliveryError("chroma_operation_unsupported")
    payload = event.payload or {}
    from backend.services.rag_service import get_rag_service

    metadata = dict(payload.get("metadata") or {})
    metadata.update(
        {
            "schema_version": event.schema_version,
            "source_revision": event.source_revision,
        }
    )
    delivered = get_rag_service().ingest_knowledge_node(
        str(payload.get("node_uid") or event.entity_id),
        str(payload.get("content") or ""),
        str(payload.get("node_type") or "knowledge_node"),
        metadata,
    )
    if not delivered:
        raise MaterializationDeliveryError("chroma_upsert_failed")
    return event.source_revision


def _neo4j_handler(event: CrossStoreOutboxEvent) -> str:
    if (
        event.entity_type == "knowledge_graph_node"
        and event.operation == "merge_knowledge_node"
    ):
        from backend.storage.knowledge_materialization import deliver_owned_knowledge

        return deliver_owned_knowledge(event, "neo4j")
    from backend.storage import get_graph_store

    store = get_graph_store()
    store.connect()
    if event.operation == "delete_knowledge_node":
        if not store.delete_knowledge_node(event.entity_id):
            raise MaterializationDeliveryError("neo4j_delete_failed")
        return event.source_revision
    if event.operation != "merge_knowledge_node":
        raise MaterializationDeliveryError("neo4j_operation_unsupported")
    payload = event.payload or {}
    properties = dict(payload.get("properties") or {})
    properties.update(
        {
            "uid": str(payload.get("node_uid") or event.entity_id),
            "schema_version": event.schema_version,
            "source_revision": event.source_revision,
        }
    )
    if not store.merge_knowledge_node(properties):
        raise MaterializationDeliveryError("neo4j_merge_failed")
    return event.source_revision


def _minio_handler(event: CrossStoreOutboxEvent) -> str:
    payload = event.payload or {}
    bucket = str(payload.get("bucket") or "").strip()
    key = str(payload.get("key") or "").strip()
    if not bucket or not key:
        raise MaterializationDeliveryError("minio_object_location_invalid")
    if event.operation == "delete_object":
        from backend.storage import get_object_store

        store = get_object_store()
        if store.exists(bucket, key) and not store.delete(bucket, key):
            raise MaterializationDeliveryError("minio_object_delete_failed")
        if store.exists(bucket, key):
            raise MaterializationDeliveryError(
                "minio_object_delete_verification_failed"
            )
        if event.entity_type in {"ingestion_file_source", "ingestion_file_normalized"}:
            from sqlalchemy.orm import object_session

            from models import IngestionFile

            session = object_session(event)
            source_file = (
                session.get(IngestionFile, UUID(str(event.entity_id)))
                if session is not None
                else None
            )
            if session is None or source_file is None:
                raise MaterializationDeliveryError("ingestion_file_source_missing")
            if event.entity_type == "ingestion_file_normalized":
                source_file.normalized_object_status = "deleted"
            else:
                source_file.object_status = "deleted"
            session.add(source_file)
        return event.source_revision
    if event.operation != "put_object":
        raise MaterializationDeliveryError("minio_operation_unsupported")
    body: bytes = b""
    spooled_body_path: Path | None = None
    if payload.get("body_path"):
        spooled_body_path = _validated_ingestion_spool_path(payload["body_path"])
        with spooled_body_path.open("rb") as stream:
            body_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    elif isinstance(payload.get("body"), (dict, list)):
        body = json.dumps(
            payload["body"],
            sort_keys=True,
            default=str,
        ).encode("utf-8")
    else:
        try:
            body = base64.b64decode(
                str(payload.get("body_base64") or ""), validate=True
            )
        except ValueError as exc:
            raise MaterializationDeliveryError("minio_object_payload_invalid") from exc
    expected_body_hash = str(payload.get("body_sha256") or "").strip()
    if spooled_body_path is None:
        body_hash = hashlib.sha256(body).hexdigest()
    if expected_body_hash and body_hash != expected_body_hash:
        raise MaterializationDeliveryError("minio_object_hash_invalid")
    from backend.storage import get_object_store

    store = get_object_store()
    if not store.create_bucket(bucket):
        raise MaterializationDeliveryError("minio_bucket_unavailable")
    metadata = {
        str(name): str(value)
        for name, value in dict(payload.get("metadata") or {}).items()
    }
    metadata.update(
        {
            "schema_version": event.schema_version,
            "source_revision": event.source_revision,
            "payload_sha256": event.payload_sha256,
        }
    )
    from backend.storage.object_store import object_sha256

    with _SPOOL_TRANSFERS if spooled_body_path else nullcontext():
        with (
            spooled_body_path.open("rb")
            if spooled_body_path
            else nullcontext(body) as source
        ):
            stored_key = store.put(
                bucket,
                key,
                source,
                content_type=str(
                    payload.get("content_type") or "application/octet-stream"
                ),
                metadata=metadata,
            )
        if str(stored_key) != key or not store.exists(bucket, key):
            raise MaterializationDeliveryError("minio_object_verification_failed")
        if object_sha256(store, bucket, key) != body_hash:
            raise MaterializationDeliveryError("minio_object_verification_failed")
    if event.entity_type == "truth_audit_event":
        from sqlalchemy.orm import object_session

        from models import TruthAuditEvent

        session = object_session(event)
        audit_event = (
            session.query(TruthAuditEvent)
            .filter_by(event_id=event.entity_id)
            .one_or_none()
            if session is not None
            else None
        )
        if session is None or audit_event is None:
            raise MaterializationDeliveryError("truth_audit_event_missing")
        audit_event.object_store_bucket = bucket
        audit_event.object_store_key = key
        event_data = dict(audit_event.event_data or {})
        event_data["object_store"] = {"bucket": bucket, "key": key, "status": "ready"}
        audit_event.event_data = event_data
        session.add(audit_event)
    elif event.entity_type in {"ingestion_file_source", "ingestion_file_normalized"}:
        from sqlalchemy.orm import object_session

        from models import IngestionFile

        session = object_session(event)
        source_file = (
            session.get(IngestionFile, UUID(str(event.entity_id)))
            if session is not None
            else None
        )
        if session is None or source_file is None:
            raise MaterializationDeliveryError("ingestion_file_source_missing")
        if event.entity_type == "ingestion_file_normalized":
            source_file.normalized_object_bucket = bucket
            source_file.normalized_object_key = key
            source_file.normalized_object_sha256 = body_hash
            source_file.normalized_object_status = "ready"
        else:
            source_file.object_bucket = bucket
            source_file.object_key = key
            source_file.object_sha256 = body_hash
            source_file.object_status = "ready"
        session.add(source_file)
    elif event.entity_type == "simulation_artifact":
        from datetime import UTC, datetime
        from sqlalchemy.orm import object_session

        from models import SimulationArtifact, SimulationSession

        session = object_session(event)
        artifact = (
            session.query(SimulationArtifact).filter_by(object_key=key).one_or_none()
            if session is not None
            else None
        )
        if session is None or artifact is None:
            raise MaterializationDeliveryError("simulation_artifact_missing")
        if (
            artifact.sha256 != expected_body_hash
            or artifact.revision != expected_body_hash
            or event.source_revision != f"sha256:{expected_body_hash}"
        ):
            raise MaterializationDeliveryError("simulation_artifact_hash_mismatch")
        artifact.state = "ready"
        artifact.verified_at = datetime.now(UTC)
        metadata_json = dict(artifact.metadata_json or {})
        metadata_json["bucket"] = bucket
        artifact.metadata_json = metadata_json
        pending = (
            session.query(SimulationArtifact)
            .filter(
                SimulationArtifact.session_id == artifact.session_id,
                SimulationArtifact.id != artifact.id,
                SimulationArtifact.state != "ready",
            )
            .first()
        )
        if pending is None:
            simulation = (
                session.query(SimulationSession)
                .filter_by(session_id=artifact.session_id)
                .one_or_none()
            )
            if (
                simulation is not None
                and simulation.status == "materialization_pending"
            ):
                simulation.status = "completed"
                simulation.artifact_state = "ready"
                results = dict(simulation.results or {})
                results["status"] = "completed"
                for reference in results.get("artifacts") or []:
                    reference["state"] = "ready"
                simulation.results = results
                session.add(simulation)
        session.add(artifact)
    return event.source_revision


def _validated_ingestion_spool_path(value: object) -> Path:
    """Accept only app-owned ingestion artifact spool files."""
    candidate = Path(str(value)).expanduser().resolve()
    allowed_roots: list[Path] = []
    explicit = os.environ.get("DATALOGIC_INGESTION_ARTIFACT_SPOOL_ROOT")
    if explicit:
        allowed_roots.append(Path(explicit).expanduser().resolve())
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            runtime = current_app.extensions.get("dle_runtime")
            runtime_root = getattr(runtime, "runtime_root", None)
            if runtime_root is not None:
                allowed_roots.append(
                    Path(runtime_root).resolve()
                    / "staging"
                    / "ingestion"
                    / "artifact-spool"
                )
    except Exception:
        allowed_roots = allowed_roots
    if not allowed_roots or not any(
        candidate == root or root in candidate.parents for root in allowed_roots
    ):
        raise MaterializationDeliveryError("ingestion_artifact_spool_path_invalid")
    if not candidate.is_file():
        raise MaterializationDeliveryError("ingestion_artifact_spool_file_missing")
    return candidate


def default_delivery_handlers() -> dict[str, DeliveryHandler]:
    return {
        "chroma": _chroma_handler,
        "minio": _minio_handler,
        "neo4j": _neo4j_handler,
    }


class CrossStoreMaterializationDispatcher:
    """Claim committed work, deliver idempotently, and persist each outcome."""

    def __init__(self, session, handlers: dict[str, DeliveryHandler] | None = None):
        self.session = session
        self.handlers = dict(handlers or default_delivery_handlers())
        self.changed_nodes: set[str] = set()
        self.changed_files: set[UUID] = set()

    def run_once(self, *, limit: int = 100) -> dict[str, int]:
        self.changed_nodes.clear()
        self.changed_files.clear()
        outbox = CrossStoreOutbox(self.session)
        claimed = outbox.claim_batch(limit=limit)
        event_ids = [event.id for event in claimed]
        self.session.commit()
        result = {"claimed": len(event_ids), "succeeded": 0, "failed": 0}
        for event_id in event_ids:
            event = self.session.get(CrossStoreOutboxEvent, event_id)
            if event is None or event.status != "processing":
                continue
            handler = self.handlers.get(event.destination)
            try:
                if handler is None:
                    raise MaterializationDeliveryError("destination_handler_missing")
                if event.entity_type == "knowledge_graph_node":
                    self.changed_nodes.add(event.entity_id)
                elif event.entity_type in {
                    "ingestion_file_source",
                    "ingestion_file_normalized",
                }:
                    self.changed_files.add(UUID(str(event.entity_id)))
                spool = (
                    _validated_ingestion_spool_path(event.payload["body_path"])
                    if handler is _minio_handler
                    and event.operation == "put_object"
                    and (event.payload or {}).get("body_path")
                    else None
                )
                observed_revision = handler(event)
                CrossStoreOutbox(self.session).mark_succeeded(
                    event,
                    observed_revision=observed_revision,
                )
                self.session.commit()
                result["succeeded"] += 1
            except Exception:
                self.session.rollback()
                event = self.session.get(CrossStoreOutboxEvent, event_id)
                if event is not None and event.status == "processing":
                    CrossStoreOutbox(self.session).mark_failed(
                        event,
                        safe_reason=f"{event.destination}_delivery_failed",
                    )
                    self.session.commit()
                result["failed"] += 1
            else:
                if spool is not None:
                    try:
                        spool.unlink(missing_ok=True)
                    except OSError:
                        logger.warning(
                            "Acknowledged spool cleanup pending for event %s", event_id
                        )
        return result


class CrossStoreMaterializationWorker:
    """Application-owned polling worker with deterministic shutdown."""

    def __init__(self, app, *, poll_seconds: float = 1.0, batch_size: int = 100):
        self.app = app
        self.poll_seconds = max(0.1, float(poll_seconds))
        self.batch_size = max(1, min(1000, int(batch_size)))
        self._stop = Event()
        self._thread: Thread | None = None
        self._lifecycle = Lock()
        self._cycle = Lock()
        self._sweep_cursor: UUID | None = None
        self._sweep_due = monotonic() + 60.0

    @contextmanager
    def pause_for_backup(self, timeout_seconds: float = 5.0):
        """Exclude new cycles and confirm the current cycle fully committed."""
        if not self._cycle.acquire(timeout=max(0.0, timeout_seconds)):
            raise MaterializationDeliveryError("backup_materialization_busy")
        try:
            if self._stop.is_set():
                raise MaterializationDeliveryError("backup_materializer_stopping")
            yield
        finally:
            self._cycle.release()

    def start(self, runtime) -> None:
        with self._lifecycle:
            if self._thread is not None and self._thread.is_alive():
                if self._stop.is_set():
                    raise MaterializationDeliveryError(
                        "materialization_shutdown_pending"
                    )
                return
            self._stop.clear()
            self._thread = Thread(
                target=self._run, name="dle-cross-store-materializer", daemon=True
            )
            runtime.track_thread(self._thread)
            self._thread.start()

    def stop(self, timeout_seconds: float = 5.0) -> None:
        with self._lifecycle:
            self._stop.set()
            if self._thread is not None:
                self._thread.join(timeout=max(0.0, float(timeout_seconds)))
                if self._thread.is_alive():
                    raise MaterializationDeliveryError(
                        "materialization_shutdown_timeout"
                    )

    def _run_cycle(self, session) -> None:
        from backend.ingestion.reconciliation import IngestionCorpusReconciler

        dispatcher = CrossStoreMaterializationDispatcher(session)
        outcome = dispatcher.run_once(limit=self.batch_size)
        if outcome["claimed"]:
            logger.info("Cross-store materialization outcome: %s", outcome)
        if dispatcher.changed_nodes or dispatcher.changed_files:
            report = IngestionCorpusReconciler().scan_changed(
                node_uids=dispatcher.changed_nodes, file_ids=dispatcher.changed_files
            )
            if report["divergence_count"]:
                logger.info(
                    "Ingestion corpus reconciliation pending: %s",
                    report["divergence_count"],
                )
        if monotonic() >= self._sweep_due:
            self._sweep_cursor = IngestionCorpusReconciler().sweep_page(
                after=self._sweep_cursor
            )
            self._sweep_due = monotonic() + 60.0

    def _run(self) -> None:
        from extensions import db

        with self.app.app_context():
            while not self._stop.is_set():
                if not self._cycle.acquire(timeout=0.1):
                    continue
                try:
                    if not self._stop.is_set():
                        self._run_cycle(db.session)
                except Exception:
                    db.session.rollback()
                    logger.error("Cross-store materialization cycle failed")
                finally:
                    try:
                        db.session.remove()
                    finally:
                        self._cycle.release()
                self._stop.wait(self.poll_seconds)
