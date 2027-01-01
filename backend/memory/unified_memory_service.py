"""Unified persistent memory service for TruthCore and L10 Lane B."""

from __future__ import annotations

import atexit
from contextlib import contextmanager
import copy
from dataclasses import asdict
from functools import wraps
from datetime import UTC, datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from typing import Any, Callable, Concatenate, Iterable, Iterator, ParamSpec, TypeVar

import numpy as np

from backend.dataset_exporter.privacy_redactor import PrivacyRedactor
from backend.truth_engine.truth_core.historical_embeddings import text_to_embedding
from core.persona.quad.mathematical_framework import (
    MemoryEdge,
    MemoryVertex,
    StructuredMemoryGraph,
)

logger = logging.getLogger(__name__)


_P = ParamSpec("_P")
_R = TypeVar("_R")


def _serialized(
    fn: Callable[Concatenate[UnifiedMemoryService, _P], _R],
) -> Callable[Concatenate[UnifiedMemoryService, _P], _R]:
    @wraps(fn)
    def synchronized(
        self: UnifiedMemoryService, /, *args: _P.args, **kwargs: _P.kwargs
    ) -> _R:
        with self._transaction():
            return fn(self, *args, **kwargs)

    return synchronized


class UnifiedMemoryService:
    """Wrap StructuredMemoryGraph with local persistence and layer/persona namespacing."""

    DEFAULT_PATH = Path("databases/memory/memory_graph.json")
    SCHEMA_VERSION = 2
    _SCOPE_FIELDS = ("owner_user_id", "principal_id", "tenant_id", "principal_scope")
    _STRUCTURAL_METADATA_KEYS = frozenset(
        {
            "owner_user_id",
            "principal_id",
            "principal_scope",
            "tenant_id",
            "session_id",
            "source_run_id",
            "simulation_id",
            "source_ids",
            "evidence_source_ids",
            "document_uid",
            "ingestion_id",
            "layer",
            "persona",
            "source",
            "policy_result",
            "validation_state",
            "retention_class",
            "lifecycle_state",
            "quarantined",
            "expires_at",
            "tier",
            "confidence",
        }
    )

    def __init__(
        self,
        *,
        graph: StructuredMemoryGraph | None = None,
        storage_path: str | Path | None = None,
        auto_load: bool = True,
        strict: bool = True,
    ):
        self.graph = graph or StructuredMemoryGraph()
        self.storage_path = Path(
            storage_path or os.environ.get("DLE_MEMORY_GRAPH_PATH") or self.DEFAULT_PATH
        )
        self.last_recall_timestamp: str | None = None
        self._checkpoints: dict[str, dict[str, Any]] = {}
        self._mutex = threading.RLock()
        self._locked = False
        self._revision: str | None = None
        self.strict = bool(strict)
        if auto_load:
            self.load()

    @staticmethod
    def _embedding(text: str) -> np.ndarray:
        return np.array(text_to_embedding(text or ""), dtype=float)

    @classmethod
    def _normalize_principal_scope(
        cls,
        principal_scope: str | dict[str, Any] | None,
    ) -> dict[str, str] | None:
        if principal_scope is None:
            return None
        if isinstance(principal_scope, str):
            stripped = principal_scope.strip()
            if not stripped:
                raise ValueError("unified_memory_principal_scope_invalid")
            return {"principal_scope": stripped}
        if isinstance(principal_scope, dict):
            normalized: dict[str, str] = {}
            for field in cls._SCOPE_FIELDS:
                if field not in principal_scope or principal_scope[field] is None:
                    continue
                value = str(principal_scope[field]).strip()
                if not value:
                    raise ValueError("unified_memory_principal_scope_invalid")
                normalized[field] = value
            if not normalized:
                raise ValueError("unified_memory_principal_scope_invalid")
            return normalized
        raise ValueError("unified_memory_principal_scope_invalid")

    @classmethod
    def _merge_and_check_scope(
        cls,
        principal_scope: str | dict[str, Any] | None,
        mapping: dict[str, Any] | None,
    ) -> dict[str, Any]:
        merged = dict(mapping or {})
        explicit = cls._normalize_principal_scope(principal_scope)
        if explicit is None:
            return merged
        for field, expected in explicit.items():
            existing = merged.get(field)
            if existing is not None and str(existing).strip() != expected:
                raise ValueError("unified_memory_scope_mismatch")
            merged[field] = expected
        return merged

    @classmethod
    def _scope_matches(
        cls,
        metadata: dict[str, Any],
        caller_scope: dict[str, Any],
    ) -> bool:
        for field in cls._SCOPE_FIELDS:
            mem_val = metadata.get(field)
            call_val = caller_scope.get(field)
            if mem_val is None and call_val is None:
                continue
            if mem_val is None or call_val is None:
                return False
            if str(mem_val) != str(call_val):
                return False
        return True

    @classmethod
    def _redact_metadata(cls, metadata: dict[str, Any]) -> dict[str, Any]:
        redacted: dict[str, Any] = {}
        for key, value in metadata.items():
            key_str = str(key)
            if key_str in cls._STRUCTURAL_METADATA_KEYS:
                redacted[key_str] = value
            else:
                redacted[key_str] = PrivacyRedactor.redact_data(value)
        return redacted

    @classmethod
    def _vertex_to_dict(
        cls, vertex: MemoryVertex, *, redact: bool = False
    ) -> dict[str, Any]:
        payload = asdict(vertex)
        if redact:
            payload["content"] = PrivacyRedactor.redact_text(str(payload["content"]))
            if isinstance(payload.get("metadata"), dict):
                payload["metadata"] = cls._redact_metadata(payload["metadata"])
        payload["embedding"] = (
            vertex.embedding.tolist() if vertex.embedding is not None else None
        )
        payload["timestamp"] = vertex.timestamp.isoformat()
        payload["last_accessed"] = vertex.last_accessed.isoformat()
        return payload

    @classmethod
    def _edge_to_dict(cls, edge: MemoryEdge, *, redact: bool = False) -> dict[str, Any]:
        payload = asdict(edge)
        if redact and isinstance(payload.get("metadata"), dict):
            payload["metadata"] = cls._redact_metadata(payload["metadata"])
        return payload

    @staticmethod
    def _parse_datetime(value: Any) -> datetime:
        if value:
            parsed = datetime.fromisoformat(str(value))
        else:
            parsed = datetime.now(UTC)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)

    @staticmethod
    def _vertex_from_dict(payload: dict[str, Any]) -> MemoryVertex:
        embedding = payload.get("embedding")
        return MemoryVertex(
            vertex_id=str(payload.get("vertex_id") or ""),
            content=str(payload.get("content") or ""),
            embedding=np.array(embedding, dtype=float)
            if isinstance(embedding, list)
            else None,
            timestamp=UnifiedMemoryService._parse_datetime(payload.get("timestamp")),
            importance=float(payload.get("importance", 1.0)),
            access_count=int(payload.get("access_count", 0)),
            last_accessed=UnifiedMemoryService._parse_datetime(
                payload.get("last_accessed")
            ),
            metadata=_raw_value
            if isinstance(_raw_value := payload.get("metadata"), dict)
            else {},
        )

    @staticmethod
    def _edge_from_dict(payload: dict[str, Any]) -> MemoryEdge:
        return MemoryEdge(
            source_id=str(payload.get("source_id") or ""),
            target_id=str(payload.get("target_id") or ""),
            edge_type=str(payload.get("edge_type") or "related"),
            weight=float(payload.get("weight", 1.0)),
            metadata=_raw_value
            if isinstance(_raw_value := payload.get("metadata"), dict)
            else {},
        )

    @staticmethod
    def _quarantined(vertex: MemoryVertex) -> bool:
        metadata = vertex.metadata or {}
        return (
            bool(metadata.get("quarantined"))
            or str(metadata.get("lifecycle_state") or "").lower() == "quarantined"
        )

    def _graph_view(
        self, *, visible_only: bool
    ) -> tuple[dict[str, MemoryVertex], Iterable[MemoryEdge]]:
        edges = (
            self.graph.edges.values()
            if isinstance(self.graph.edges, dict)
            else self.graph.edges
        )
        if not visible_only:
            return self.graph.vertices, edges
        visible = {
            key: vertex
            for key, vertex in self.graph.vertices.items()
            if not self._quarantined(vertex)
        }
        return visible, (
            edge
            for edge in edges
            if edge.source_id in visible and edge.target_id in visible
        )

    @_serialized
    def export_graph(
        self, *, principal_scope: str | dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Export owner-visible memories and only links between visible records."""
        scope = self._normalize_principal_scope(principal_scope)
        return self._snapshot(visible_only=True, scope_filter=scope)

    def _snapshot(
        self,
        *,
        visible_only: bool = False,
        scope_filter: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        # Persistence, checkpoint and rollback need the complete graph, including
        # records awaiting trace confirmation, even while owner reads hide them.
        vertices, edges = self._graph_view(visible_only=visible_only)
        if scope_filter is not None:
            scoped_vertices = {
                key: vertex
                for key, vertex in vertices.items()
                if self._scope_matches(vertex.metadata or {}, scope_filter)
            }
            edges = (
                edge
                for edge in edges
                if edge.source_id in scoped_vertices
                and edge.target_id in scoped_vertices
            )
            vertices = scoped_vertices
        payload = {
            "version": self.SCHEMA_VERSION,
            "saved_at": datetime.now(UTC).isoformat(),
            "last_recall_timestamp": self.last_recall_timestamp,
            "vertices": [
                self._vertex_to_dict(vertex, redact=True)
                for vertex in vertices.values()
            ],
            "edges": [self._edge_to_dict(edge, redact=True) for edge in edges],
        }
        payload["integrity_sha256"] = self._payload_sha256(payload)
        return payload

    def load_graph(self, payload: dict[str, Any]) -> None:
        if (
            not isinstance(payload, dict)
            or payload.get("version") != self.SCHEMA_VERSION
        ):
            raise ValueError("unified_memory_schema_version_incompatible")
        expected_hash = str(payload.get("integrity_sha256") or "")
        if not expected_hash or expected_hash != self._payload_sha256(payload):
            raise ValueError("unified_memory_integrity_invalid")
        self.graph.vertices.clear()
        self.graph.adjacency.clear()
        self.graph.edges = {}
        for vertex_payload in payload.get("vertices", []):
            if not isinstance(vertex_payload, dict):
                continue
            vertex = self._vertex_from_dict(vertex_payload)
            if vertex.vertex_id:
                self.graph.add_vertex(vertex)
        for edge_payload in payload.get("edges", []):
            if not isinstance(edge_payload, dict):
                continue
            edge = self._edge_from_dict(edge_payload)
            if edge.source_id and edge.target_id:
                self.graph.add_edge(edge)
        self.last_recall_timestamp = payload.get("last_recall_timestamp")

    @contextmanager
    def _transaction(self, *, refresh: bool = True) -> Iterator[None]:
        """Serialize graph read/modify/replace across threads and local processes."""
        with self._mutex:
            if self._locked:
                yield
                return
            path = self.storage_path
            path.parent.mkdir(parents=True, exist_ok=True)
            # Lock a stable sibling. Replacing the JSON changes its file identity.
            with path.with_suffix(path.suffix + ".lock").open("a+b") as handle:
                deadline = time.monotonic() + 5.0
                while True:
                    try:
                        handle.seek(0)
                        if sys.platform == "win32":
                            import msvcrt

                            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                        else:
                            import fcntl

                            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except OSError as exc:
                        if time.monotonic() >= deadline:
                            raise TimeoutError(
                                "unified_memory_lock_unavailable"
                            ) from exc
                        time.sleep(0.025)
                # Closing the handle releases the OS lock even on exceptions.
                self._locked = True
                try:
                    if self._pending.exists():
                        self._finish_restore()
                    if refresh:
                        self._refresh()
                    yield
                finally:
                    self._locked = False

    @property
    def _pending(self) -> Path:
        return self.storage_path.with_suffix(self.storage_path.suffix + ".rollback")

    def _refresh(self, *, force: bool = False) -> None:
        if not self.storage_path.exists():
            if self._revision is not None:
                raise ValueError("unified_memory_primary_missing")
            return
        try:
            payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if (
                not force
                and self._revision is not None
                and isinstance(payload, dict)
                and payload.get("integrity_sha256") == self._revision
                and self._payload_sha256(payload) == self._revision
            ):
                return
            self.load_graph(payload)
            self._revision = payload["integrity_sha256"]
        except (ValueError, TypeError, OSError) as exc:
            backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
            if not backup.exists():
                raise
            try:
                self.load_graph(json.loads(backup.read_text(encoding="utf-8")))
            except (ValueError, TypeError, OSError) as recovery_error:
                raise exc from recovery_error
            self._atomic_write(self._snapshot(), preserve_backup=True)
            logger.warning("Structured memory graph recovered from verified backup")

    def load(self) -> None:
        if not self.storage_path.exists() and not self._pending.exists():
            return
        try:
            with self._transaction(refresh=False):
                self._refresh(force=True)
        except (ValueError, TypeError, OSError) as exc:
            if self.strict:
                raise
            logger.warning("Structured memory graph load skipped: %s", exc)

    def save(self) -> None:
        try:
            with self._mutex:
                revision = self._revision
                with self._transaction():
                    # A stale shutdown flush must never rotate a newer writer's
                    # state into backup or overwrite it with the old graph.
                    if revision == self._revision:
                        self._atomic_write(self._snapshot(), preserve_backup=False)
        except (ValueError, TypeError, OSError) as exc:
            if self.strict:
                raise
            logger.warning("Structured memory graph save skipped: %s", exc)

    def _atomic_write(self, payload: dict[str, Any], *, preserve_backup: bool) -> None:
        backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        if self.storage_path.is_file() and not preserve_backup:
            try:
                current = json.loads(self.storage_path.read_text(encoding="utf-8"))
                if (
                    isinstance(current, dict)
                    and current.get("version") == self.SCHEMA_VERSION
                    and current.get("integrity_sha256") == self._payload_sha256(current)
                ):
                    shutil.copy2(self.storage_path, backup)
            except (OSError, ValueError):
                pass
        self._replace_graph_file(self.storage_path, payload)
        self._revision = payload["integrity_sha256"]

    @staticmethod
    def _replace_graph_file(destination: Path, payload: dict[str, Any]) -> None:
        temporary = destination.with_suffix(destination.suffix + ".tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(payload, sort_keys=True, indent=2) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    @staticmethod
    def _payload_sha256(payload: dict[str, Any]) -> str:
        canonical = dict(payload)
        canonical.pop("integrity_sha256", None)
        return hashlib.sha256(
            json.dumps(
                canonical, sort_keys=True, separators=(",", ":"), default=str
            ).encode("utf-8")
        ).hexdigest()

    @_serialized
    def recall(
        self,
        query: str,
        *,
        layer: str | None = None,
        persona: str | None = None,
        context: dict[str, Any] | None = None,
        principal_scope: str | dict[str, Any] | None = None,
        limit: int = 5,
    ) -> list[MemoryVertex]:
        """Return ranked memories for the query, optionally scoped by layer/persona."""
        query_vec = self._embedding(query)
        context = self._merge_and_check_scope(principal_scope, context)
        ranked: list[tuple[float, MemoryVertex]] = []
        now = datetime.now(UTC)
        for vertex in self.graph.vertices.values():
            metadata = vertex.metadata or {}
            validation_state = str(metadata.get("validation_state") or "working")
            same_working_session = bool(
                context.get("session_id")
                and metadata.get("session_id") == context.get("session_id")
            )
            if validation_state != "validated" and not same_working_session:
                continue
            if self._quarantined(vertex) or str(
                metadata.get("lifecycle_state") or ""
            ).lower() in {"contained", "deleted", "expired"}:
                continue
            expires_at = metadata.get("expires_at")
            if expires_at:
                try:
                    if self._parse_datetime(expires_at) <= now:
                        continue
                except (TypeError, ValueError):
                    continue
            if not self._scope_matches(metadata, context):
                continue
            if layer and metadata.get("layer") not in {layer, "global", None}:
                continue
            if persona and metadata.get("persona") not in {persona, "global", None}:
                continue
            if vertex.embedding is None:
                continue
            relevance = self.graph._relevance_function(vertex, query_vec, context)  # pylint: disable=protected-access
            if relevance < self.graph.theta_m:
                continue
            temporal = self.graph._temporal_importance(vertex)  # pylint: disable=protected-access
            score = relevance * temporal * float(vertex.importance)
            ranked.append((score, vertex))

        ranked.sort(key=lambda item: item[0], reverse=True)
        memories = [vertex for _, vertex in ranked[:limit]]
        self.last_recall_timestamp = now.isoformat()
        for vertex in memories:
            vertex.access_count += 1
            vertex.last_accessed = now
            vertex.importance = min(2.0, float(vertex.importance) + 0.01)
        return memories

    @_serialized
    def consolidate(
        self,
        content: str,
        *,
        layer: str = "global",
        persona: str = "global",
        metadata: dict[str, Any] | None = None,
        principal_scope: str | dict[str, Any] | None = None,
        importance: float = 1.0,
        trusted: bool = False,
        source_run_id: str | None = None,
        _undo: dict[str, Any] | None = None,
        policy_result: str | None = None,
        retention_class: str | None = None,
    ) -> MemoryVertex:
        """Persist or strengthen a memory vertex through StructuredMemoryGraph MC(M,I,t)."""
        if trusted and (not source_run_id or policy_result != "release_authorized"):
            raise ValueError("trusted_memory_requires_release_authority")
        scoped_metadata = self._merge_and_check_scope(principal_scope, metadata)
        redacted_content = PrivacyRedactor.redact_text(str(content))
        redacted_metadata = self._redact_metadata(scoped_metadata)
        metadata = {
            **redacted_metadata,
            "layer": layer,
            "persona": persona,
            "source": redacted_metadata.get("source", "unified_memory_service"),
            "source_run_id": source_run_id,
            "policy_result": policy_result or "working_only",
            "validation_state": "validated" if trusted else "working",
            "retention_class": retention_class
            or ("validated_reasoning_memory" if trusted else "session_working_memory"),
        }
        existing = self._find_existing(
            redacted_content,
            layer=layer,
            persona=persona,
            validation_state=metadata["validation_state"],
            scope=metadata,
        )
        if trusted and existing is not None and existing.metadata.get("quarantined"):
            raise ValueError("unified_memory_awaiting_trace")
        if (
            trusted
            and existing is not None
            and existing.metadata.get("source_run_id") == source_run_id
            and all(existing.metadata.get(k) == value for k, value in metadata.items())
        ):
            # A retry has no new effect to undo if its trace fails.
            if _undo is not None:
                _undo["replay"] = True
            return existing
        if trusted and _undo is not None:
            _undo["previous"] = (
                copy.deepcopy(self._vertex_to_dict(existing, redact=True))
                if existing
                else None
            )
        # Trusted writes must be durable even when ordinary working memory is
        # configured for best-effort saves. Consolidation can mutate an existing
        # vertex, so retain the complete pre-write graph until replacement.
        previous = self._snapshot() if trusted else None
        try:
            vertex = self.graph.memory_consolidation(
                {
                    "content": redacted_content,
                    "embedding": self._embedding(redacted_content),
                    "importance": importance,
                    "metadata": metadata,
                },
                existing_memory=existing,
            )
            if vertex.timestamp.tzinfo is None:
                vertex.timestamp = vertex.timestamp.replace(tzinfo=UTC)
            if vertex.last_accessed.tzinfo is None:
                vertex.last_accessed = vertex.last_accessed.replace(tzinfo=UTC)
            vertex.metadata.update(metadata)
            if trusted and _undo is not None and _undo.get("awaiting_trace"):
                # Evidence has passed validation, but cross-request use is unsafe
                # until the trace sink acknowledges this specific promotion.
                vertex.metadata.update(quarantined=True, lifecycle_state="quarantined")
            if trusted:
                self._atomic_write(self._snapshot(), preserve_backup=False)
            else:
                self.save()
        except Exception:
            if previous is not None:
                self.load_graph(previous)
            raise
        if trusted and _undo is not None:
            _undo.update(vertex_id=vertex.vertex_id, source_run_id=source_run_id)
        return vertex

    def record_layer_result(
        self,
        *,
        query: str,
        layer: str,
        step: str,
        result: dict[str, Any],
        context: dict[str, Any] | None = None,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> MemoryVertex:
        output = result.get("output")
        content = (
            json.dumps(output, sort_keys=True, default=str)
            if isinstance(output, dict)
            else str(output)
        )
        summary = f"{step}: {content[:1200]}"
        persona = str((context or {}).get("active_persona") or "global")
        return self.consolidate(
            summary,
            layer=layer,
            persona=persona,
            metadata={
                "query": query,
                "step": step,
                "session_id": (context or {}).get("session_id"),
                "confidence": result.get("confidence"),
                **{
                    field: (context or {}).get(field)
                    for field in self._SCOPE_FIELDS
                    if (context or {}).get(field) is not None
                },
            },
            principal_scope=principal_scope,
            trusted=False,
            source_run_id=str((context or {}).get("run_id") or "") or None,
            policy_result="working_only",
            retention_class="session_working_memory",
        )

    def record_release_commit(
        self,
        *,
        content: str,
        simulation_id: str,
        metadata: dict[str, Any] | None = None,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> MemoryVertex:
        return self.consolidate(
            content,
            layer="L10",
            persona="global",
            metadata={
                **(metadata or {}),
                "simulation_id": simulation_id,
                "source": "l10_lane_b",
            },
            principal_scope=principal_scope,
            importance=1.2,
            trusted=True,
            source_run_id=simulation_id,
            policy_result="release_authorized",
            retention_class="validated_reasoning_memory",
        )

    @_serialized
    def checkpoint(self, checkpoint_id: str) -> str:
        self._checkpoints[checkpoint_id] = copy.deepcopy(self._snapshot())
        return checkpoint_id

    def _finish_restore(self) -> None:
        """Finish a verified rollback after interruption between replacements."""
        payload = json.loads(self._pending.read_text(encoding="utf-8"))
        self.load_graph(payload)
        backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
        self._replace_graph_file(backup, payload)
        os.replace(self._pending, self.storage_path)
        self._revision = payload["integrity_sha256"]

    def _restore_copies(self, payload: dict[str, Any]) -> None:
        # The durable intent is consumed by the primary replacement. On a
        # crash the next transaction must finish it before using either copy.
        self._replace_graph_file(self._pending, payload)
        self._finish_restore()

    def restore(self, checkpoint_id: str) -> bool:
        with self._transaction(refresh=False):
            payload = self._checkpoints.get(checkpoint_id)
            if not payload:
                return False
            self._restore_copies(payload)
            return True

    @_serialized
    def confirm_release(self, undo: dict[str, Any]) -> None:
        """Make a validated promotion readable only after its required trace."""
        if undo.get("replay"):
            return
        current = self.graph.vertices.get(undo["vertex_id"])
        if (
            current is None
            or current.metadata.get("source_run_id") != undo["source_run_id"]
            or current.metadata.get("quarantined") is not True
        ):
            raise ValueError("unified_memory_confirmation_conflict")
        current.metadata.update(quarantined=False, lifecycle_state="validated")
        try:
            # Only withdrawal may leave a recoverable intent. A failed
            # confirmation must never make a later load publish the answer.
            self._atomic_write(self._snapshot(), preserve_backup=True)
        except (OSError, ValueError, TypeError):
            current.metadata.update(quarantined=True, lifecycle_state="quarantined")
            raise

    def withdraw_release(self, undo: dict[str, Any]) -> bool:
        """Reverse only the effect owned by this attempt, never a graph snapshot."""
        if undo.get("replay"):
            return True
        with self._transaction():
            key = undo["vertex_id"]
            current = self.graph.vertices.get(key)
            prior = undo["previous"]
            if (
                current is not None
                and current.metadata.get("source_run_id") != undo["source_run_id"]
            ):
                # Do not undo a newer promotion of the same record.
                if prior is None or self._vertex_to_dict(current, redact=True) != prior:
                    raise ValueError("unified_memory_rollback_conflict")
            snapshot = self._snapshot()
            try:
                if current is not None:
                    if prior is None:
                        self._delete_without_save(key)
                    else:
                        self.graph.vertices[key] = self._vertex_from_dict(prior)
                self._restore_copies(self._snapshot())
            except (OSError, ValueError, TypeError):
                self.load_graph(snapshot)
                raise
            return True

    @_serialized
    def stats(self) -> dict[str, Any]:
        vertices, edges = self._graph_view(visible_only=True)
        return {
            "status": "ok",
            "memory_vertices": len(vertices),
            "memory_edges": sum(1 for _ in edges),
            "last_recall_timestamp": self.last_recall_timestamp,
            "storage_path": str(self.storage_path),
        }

    @_serialized
    def review(
        self,
        *,
        include_working: bool = False,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return bounded memory records for owner review without embeddings."""
        scope = self._normalize_principal_scope(principal_scope)
        records: list[dict[str, Any]] = []
        for vertex in sorted(
            self.graph.vertices.values(), key=lambda item: item.timestamp, reverse=True
        ):
            state = str(vertex.metadata.get("validation_state") or "working")
            if self._quarantined(vertex):
                continue
            if state != "validated" and not include_working:
                continue
            if scope is not None and not self._scope_matches(
                vertex.metadata or {}, scope
            ):
                continue
            records.append(
                {
                    "vertex_id": vertex.vertex_id,
                    "content": vertex.content,
                    "validation_state": state,
                    "source_run_id": vertex.metadata.get("source_run_id"),
                    "policy_result": vertex.metadata.get("policy_result"),
                    "retention_class": vertex.metadata.get("retention_class"),
                    "session_id": vertex.metadata.get("session_id"),
                    "created_at": vertex.timestamp.isoformat(),
                    "last_accessed": vertex.last_accessed.isoformat(),
                }
            )
        return records

    @_serialized
    def delete(
        self,
        vertex_id: str,
        *,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> bool:
        """Delete one reviewed memory vertex and every connected edge."""
        scope = self._normalize_principal_scope(principal_scope)
        if scope is not None:
            vertex = self.graph.vertices.get(str(vertex_id or "").strip())
            if vertex is None:
                return False
            if not self._scope_matches(vertex.metadata or {}, scope):
                raise ValueError("unified_memory_scope_mismatch")
        if not self._delete_without_save(vertex_id):
            return False
        self.save()
        return True

    @_serialized
    def delete_by_sources(
        self,
        *,
        source_ids: set[str] | None = None,
        ingestion_id: str | None = None,
        document_uids: set[str] | None = None,
    ) -> int:
        """Delete memories whose recorded provenance references removed sources."""
        expected_sources = {str(value) for value in (source_ids or set()) if value}
        expected_documents = {str(value) for value in (document_uids or set()) if value}
        matched: list[str] = []
        for vertex in self.graph.vertices.values():
            metadata = vertex.metadata or {}
            recorded_sources = {
                str(value)
                for key in ("source_ids", "evidence_source_ids")
                for raw in (metadata.get(key),)
                for value in (raw if isinstance(raw, list) else [])
            }
            recorded_document = str(metadata.get("document_uid") or "")
            if (
                expected_sources.intersection(recorded_sources)
                or (
                    ingestion_id
                    and str(metadata.get("ingestion_id") or "") == ingestion_id
                )
                or (recorded_document and recorded_document in expected_documents)
            ):
                matched.append(vertex.vertex_id)
        for vertex_id in matched:
            self._delete_without_save(vertex_id)
        if matched:
            self.save()
        return len(matched)

    def delete_matching(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        *,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> int:
        """Delete matching vertices and atomically replace primary and backup.

        Validates the primary graph strictly without falling back to ``.bak``,
        recomputes ``integrity_sha256``, and replaces both the primary JSON and
        its ``.bak`` mirror via the crash-safe two-file restore path.
        """
        scope = self._normalize_principal_scope(principal_scope)

        def _matches(vertex: dict[str, Any]) -> bool:
            if scope is not None:
                metadata = vertex.get("metadata")
                if not isinstance(metadata, dict) or not self._scope_matches(
                    metadata, scope
                ):
                    return False
            return bool(predicate(vertex))

        backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
        if (
            not self.storage_path.is_file()
            and not backup.is_file()
            and not self._pending.is_file()
        ):
            return 0

        with self._transaction(refresh=False):
            if not self.storage_path.is_file():
                if backup.is_file():
                    raise ValueError("unified_memory_primary_missing")
                return 0

            payload = json.loads(self.storage_path.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("unified_memory_document_invalid")
            self.load_graph(payload)

            raw_vertices = payload.get("vertices", [])
            removed_ids = {
                str(vertex.get("vertex_id"))
                for vertex in raw_vertices
                if isinstance(vertex, dict) and _matches(vertex)
            }
            before_edges = len(self.graph.edges)
            for vertex_id in removed_ids:
                self._delete_without_save(vertex_id)
            removed_edges = before_edges - len(self.graph.edges)

            sync_backup = bool(removed_ids)
            if not sync_backup and backup.is_file():
                backup_payload = json.loads(backup.read_text(encoding="utf-8"))
                if (
                    not isinstance(backup_payload, dict)
                    or backup_payload.get("version") != self.SCHEMA_VERSION
                ):
                    raise ValueError("unified_memory_schema_version_incompatible")
                expected_hash = str(backup_payload.get("integrity_sha256") or "")
                if not expected_hash or expected_hash != self._payload_sha256(
                    backup_payload
                ):
                    raise ValueError("unified_memory_integrity_invalid")
                sync_backup = any(
                    isinstance(vertex, dict) and _matches(vertex)
                    for vertex in backup_payload.get("vertices", [])
                )

            if sync_backup:
                self._restore_copies(self._snapshot())
            else:
                self._revision = payload["integrity_sha256"]

            return len(removed_ids) + removed_edges

    def count_matching(
        self,
        predicate: Callable[[dict[str, Any]], bool],
        *,
        principal_scope: str | dict[str, Any] | None = None,
    ) -> int:
        """Count unique matching vertices across primary and backup without fallback."""
        scope = self._normalize_principal_scope(principal_scope)

        def _matches(vertex: dict[str, Any]) -> bool:
            if scope is not None:
                metadata = vertex.get("metadata")
                if not isinstance(metadata, dict) or not self._scope_matches(
                    metadata, scope
                ):
                    return False
            return bool(predicate(vertex))

        backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
        if (
            not self.storage_path.is_file()
            and not backup.is_file()
            and not self._pending.is_file()
        ):
            return 0

        with self._transaction(refresh=False):
            if not self.storage_path.is_file():
                if backup.is_file():
                    raise ValueError("unified_memory_primary_missing")
                return 0

            matched_ids: set[str] = set()
            for candidate in (self.storage_path, backup):
                if not candidate.is_file():
                    continue
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                if (
                    not isinstance(payload, dict)
                    or payload.get("version") != self.SCHEMA_VERSION
                ):
                    raise ValueError("unified_memory_schema_version_incompatible")
                expected_hash = str(payload.get("integrity_sha256") or "")
                if not expected_hash or expected_hash != self._payload_sha256(payload):
                    raise ValueError("unified_memory_integrity_invalid")
                for vertex in payload.get("vertices", []):
                    if isinstance(vertex, dict) and _matches(vertex):
                        matched_ids.add(str(vertex.get("vertex_id")))
            return len(matched_ids)

    def _delete_without_save(self, vertex_id: str) -> bool:
        normalized = str(vertex_id or "").strip()
        if normalized not in self.graph.vertices:
            return False
        self.graph.vertices.pop(normalized, None)
        self.graph.adjacency.pop(normalized, None)
        for targets in self.graph.adjacency.values():
            targets.discard(normalized)
        edges = self.graph.edges
        if isinstance(edges, dict):
            self.graph.edges = {
                key: edge
                for key, edge in edges.items()
                if edge.source_id != normalized and edge.target_id != normalized
            }
        else:
            self.graph.edges = [
                edge
                for edge in edges
                if edge.source_id != normalized and edge.target_id != normalized
            ]
        return True

    @_serialized
    def compact(self, *, max_working_vertices: int = 500) -> dict[str, int]:
        """Bound session-working state without deleting validated memories."""
        limit = max(0, min(10_000, int(max_working_vertices)))
        working = sorted(
            (
                vertex
                for vertex in self.graph.vertices.values()
                if vertex.metadata.get("validation_state") != "validated"
            ),
            key=lambda item: item.last_accessed,
            reverse=True,
        )
        removed = 0
        for vertex in working[limit:]:
            removed += self.delete(vertex.vertex_id)
        return {
            "working_before": len(working),
            "removed": removed,
            "working_after": len(working) - removed,
        }

    def recover_from_backup(self) -> dict[str, Any]:
        """Restore only from a schema-compatible, integrity-verified backup."""
        with self._transaction(refresh=False):
            backup = self.storage_path.with_suffix(self.storage_path.suffix + ".bak")
            payload = json.loads(backup.read_text(encoding="utf-8"))
            self.load_graph(payload)
            self._atomic_write(self._snapshot(), preserve_backup=True)
            return self.stats()

    def _find_existing(
        self,
        content: str,
        *,
        layer: str,
        persona: str,
        validation_state: str,
        scope: dict[str, Any],
    ) -> MemoryVertex | None:
        for vertex in self.graph.vertices.values():
            if (
                vertex.content == content
                and vertex.metadata.get("layer") == layer
                and vertex.metadata.get("persona") == persona
                and vertex.metadata.get("validation_state") == validation_state
            ):
                # Consolidation updates metadata in place. Only strengthen any
                # record within its original authorization scope.
                if any(
                    vertex.metadata.get(key) != scope.get(key)
                    for key in self._SCOPE_FIELDS
                ):
                    continue
                return vertex
        return None


_unified_memory_service: UnifiedMemoryService | None = None


def get_unified_memory_service() -> UnifiedMemoryService:
    """Return the memory service owned by the active application."""
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            service = current_app.extensions.get("dle_unified_memory_service")
            if service is None:
                runtime = current_app.extensions.get("dle_runtime")
                storage_path = (
                    runtime.runtime_root / "databases" / "memory" / "memory_graph.json"
                    if runtime is not None
                    else None
                )
                service = UnifiedMemoryService(storage_path=storage_path)
                current_app.extensions["dle_unified_memory_service"] = service
            return service
    except ImportError:
        pass

    global _unified_memory_service
    if _unified_memory_service is None:
        _unified_memory_service = UnifiedMemoryService()
        atexit.register(_unified_memory_service.save)
    return _unified_memory_service
