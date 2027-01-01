"""Source-identified retrieval for governed execution."""

from __future__ import annotations

import inspect
import json
import math
import os
from contextlib import closing, nullcontext
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from backend.governed_execution.contracts import (
    EvidenceRecord,
    GovernedRequest,
    SourceRecord,
)
from backend.governed_execution.web_evidence import (
    is_web_source_expired,
    parse_utc_timestamp,
    source_age_days,
    web_cache_ttl_days,
)
from backend.security.ai_guardrail import contains_override_directive
from backend.services.hybrid_bm25 import is_chunk_screened_safe


def _call_with_optional_filters(
    fn: Any, *args: Any, filters: dict[str, Any] | None = None, **kwargs: Any
) -> Any:
    """Pass pre-top-k ``filters`` when present and accepted by the retrieval callable."""
    if not filters:
        return fn(*args, **kwargs)
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return fn(*args, **kwargs)
    if "filters" in params or any(
        param.kind is inspect.Parameter.VAR_KEYWORD for param in params.values()
    ):
        return fn(*args, filters=filters, **kwargs)
    return fn(*args, **kwargs)


def _search_source(
    request: GovernedRequest,
    rag_service: Any,
    method_name: str,
    query: str,
    *,
    k: int,
    filters: dict[str, Any] | None,
    collection: str,
) -> Any:
    """Use ``hybrid_search`` when explicitly enabled and supported, else standard search."""
    use_hybrid = request.constraints.get("use_hybrid_retrieval") is True or (
        getattr(rag_service, "enable_hybrid", False) is True
        and request.constraints.get("use_hybrid_retrieval") is not False
    )
    hybrid_fn = getattr(rag_service, "hybrid_search", None)
    if use_hybrid and callable(hybrid_fn):
        return hybrid_fn(query, k=k, filters=filters, collection=collection)
    return _call_with_optional_filters(
        getattr(rag_service, method_name),
        query,
        k=k,
        filters=filters,
    )


def _principal_scope_filters(request: GovernedRequest) -> dict[str, Any]:
    """Build principal metadata filters pushed into Chroma ``where`` pre-top-k."""
    filters: dict[str, Any] = {}
    if request.user_id is not None:
        filters["user_id"] = str(request.user_id)
    tenant_id = request.metadata.get("tenant_id")
    if isinstance(tenant_id, str) and tenant_id.strip():
        filters["tenant_id"] = tenant_id.strip()
    elif tenant_id is not None and not isinstance(tenant_id, bool):
        cleaned = str(tenant_id).strip()
        if cleaned:
            filters["tenant_id"] = cleaned
    return filters


def retrieve_evidence(
    request: GovernedRequest,
    query: str,
    *,
    rag_service: Any | None = None,
    memory_service: Any | None = None,
    now: datetime | None = None,
) -> tuple[list[EvidenceRecord], list[str]]:
    """Retrieve bounded document, knowledge, and prior-chat evidence.

    The returned IDs and citation labels are the exact identifiers supplied to
    the provider and later accepted by output validation.
    """

    # Graph context enriches ingested knowledge items whenever one is
    # retrieved; a request can still opt out with use_graph_context=false.
    graph_requested = request.constraints.get("use_graph_context") is not False
    request.metadata["_graph_context_status"] = (
        "not_evaluated" if graph_requested else "not_enabled"
    )
    if request.metadata.get("use_rag") is False:
        if graph_requested:
            request.metadata["_graph_context_status"] = "retrieval_disabled"
        return [], ["retrieval_disabled_by_request"]

    decisions: list[dict[str, Any]] = []
    request.metadata["_retrieval_decisions"] = decisions
    threshold = request.constraints.get("min_relevance_score")
    min_score = _score(
        os.environ.get("RAG_MIN_SCORE", "0.15") if threshold is None else threshold
    )
    if min_score is None:
        if graph_requested:
            request.metadata["_graph_context_status"] = "retrieval_unavailable"
        return [], ["invalid_min_relevance_score"]

    warnings: list[str] = []
    if rag_service is None:
        try:
            from backend.services.rag_service import get_rag_service

            rag_service = get_rag_service()
        except Exception as exc:
            if graph_requested:
                request.metadata["_graph_context_status"] = "retrieval_unavailable"
            return [], [f"retrieval_unavailable:{type(exc).__name__}"]

    principal_scoped = (
        request.constraints.get("require_principal_scope") is True
        or request.metadata.get("principal_scoped") is True
    )
    scope_filters = _principal_scope_filters(request)
    has_principal_id = isinstance(request.principal_id, str) and bool(
        request.principal_id.strip()
    )
    if principal_scoped and not scope_filters and not has_principal_id:
        if graph_requested:
            request.metadata["_graph_context_status"] = "retrieval_unavailable"
        return [], ["principal_scope_required"]

    max_items = _bounded_int(request.constraints.get("max_evidence_items"), 8, 1, 20)
    max_evidence_chars = _bounded_int(
        request.constraints.get("max_evidence_chars"), 12_000, 1_000, 40_000
    )
    max_per_source_kind = _bounded_int(
        request.constraints.get("max_evidence_per_source_kind"),
        max(1, (max_items + 1) // 2),
        1,
        max_items,
    )
    per_source = max(1, min(6, max_items // 2 or 1))
    raw: list[tuple[str, Any]] = []

    try:
        raw.extend(
            ("document", item)
            for item in _search_source(
                request,
                rag_service,
                "search_documents",
                query,
                k=per_source,
                filters=scope_filters,
                collection="documents",
            )
        )
    except Exception as exc:
        warnings.append(f"document_retrieval_failed:{type(exc).__name__}")

    try:
        raw.extend(
            ("knowledge", item)
            for item in _search_source(
                request,
                rag_service,
                "search_knowledge",
                query,
                k=per_source,
                filters=scope_filters,
                collection="knowledge_nodes",
            )
        )
    except Exception as exc:
        warnings.append(f"knowledge_retrieval_failed:{type(exc).__name__}")

    try:
        for item in _search_source(
            request,
            rag_service,
            "search_web_sources",
            query,
            k=per_source,
            filters=scope_filters,
            collection="web_sources",
        ):
            if not isinstance(item, dict):
                raw.append(("web_source", item))
                continue
            item_metadata = item.get("metadata")
            item_metadata = item_metadata if isinstance(item_metadata, dict) else {}
            url = str(item_metadata.get("url") or "")
            raw.append(
                (
                    "web_source",
                    {
                        **item,
                        "citation": {
                            "source_type": "web_search",
                            "source_title": item_metadata.get("title") or url,
                            "source_path": url or None,
                            "locator": {"url": url} if url else {},
                        },
                    },
                )
            )
    except Exception as exc:
        warnings.append(f"web_source_retrieval_failed:{type(exc).__name__}")

    if request.user_id is not None:
        try:
            raw.extend(
                ("chat_memory", item)
                for item in rag_service.search_user_chat_history(
                    user_id=str(request.user_id),
                    query=query,
                    k=per_source,
                    exclude_session_id=request.session_id,
                )
            )
        except Exception as exc:
            warnings.append(f"chat_memory_retrieval_failed:{type(exc).__name__}")

    if memory_service is not None and request.session_id:
        try:
            memories = memory_service.recall(
                query,
                context={
                    "session_id": request.session_id,
                    "owner_user_id": request.user_id,
                    "principal_id": request.principal_id,
                    "tenant_id": request.metadata.get("tenant_id"),
                },
                limit=per_source,
            )
            for vertex in memories:
                vertex_id = getattr(vertex, "vertex_id", None)
                content = getattr(vertex, "content", None)
                metadata = getattr(vertex, "metadata", None)
                if (
                    not vertex_id
                    or not isinstance(content, str)
                    or not isinstance(metadata, dict)
                ):
                    raw.append(("truth_memory", None))
                    continue
                importance = _score(getattr(vertex, "importance", None), maximum=2.0)
                raw.append(
                    (
                        "truth_memory",
                        {
                            "id": f"memory_{vertex_id}",
                            "text": content,
                            "score": importance / 2 if importance is not None else None,
                            "metadata": {
                                **metadata,
                                "origin": "UnifiedMemoryService",
                                "source_type": "validated_memory",
                                "title": "Validated session knowledge",
                                "content_hash": sha256(
                                    content.encode("utf-8")
                                ).hexdigest(),
                            },
                        },
                    )
                )
        except Exception as exc:
            warnings.append(f"truth_memory_retrieval_failed:{type(exc).__name__}")

    suspicious_markers = tuple(
        str(marker).lower()
        for marker in getattr(rag_service, "SUSPICIOUS_RETRIEVAL_MARKERS", ())
    )
    seen: set[str] = set()
    evidence: list[EvidenceRecord] = []
    selected_by_source_kind: dict[str, int] = {}
    selected_characters = 0
    graph_attempts = 0
    graph_failures = 0
    retrieval_now = now or datetime.now(UTC)
    for score, source_kind, item in _ranked_results(raw, decisions):
        text = (item.get("text") or "").strip()
        raw_metadata = item.get("metadata")
        metadata = raw_metadata if isinstance(raw_metadata, dict) else {}
        raw_citation = item.get("citation")
        citation: dict[str, Any] = (
            raw_citation if isinstance(raw_citation, dict) else {}
        )
        content_hash = str(
            citation.get("content_hash")
            or metadata.get("content_hash")
            or sha256(text.encode("utf-8")).hexdigest()
        )
        origin = (
            citation.get("source_path")
            or metadata.get("origin")
            or metadata.get("source_path")
        )
        source_id = str(item.get("id") or "").strip()
        if not source_id:
            stable_key = f"{source_kind}:{origin or 'unknown'}:{content_hash}"
            source_id = f"source_{sha256(stable_key.encode('utf-8')).hexdigest()[:24]}"
        decision = {
            "source_id": source_id,
            "source_kind": source_kind,
            "score": score,
        }
        rejected = next(
            (
                key
                for key in ("quarantined", "superseded", "disputed", "expired")
                if metadata.get(key)
            ),
            None,
        )
        if rejected:
            decisions.append(
                {**decision, "disposition": "rejected", "reason": rejected}
            )
            continue
        if not is_chunk_screened_safe(metadata):
            decisions.append(
                {
                    **decision,
                    "disposition": "rejected",
                    "reason": "content_defense_not_safe",
                }
            )
            continue
        if source_kind == "web_source" and is_web_source_expired(
            metadata, now=retrieval_now
        ):
            decisions.append(
                {
                    **decision,
                    "disposition": "rejected",
                    "reason": "web_cache_expired",
                }
            )
            continue
        if not text:
            decisions.append(
                {**decision, "disposition": "rejected", "reason": "empty_text"}
            )
            continue
        if score < min_score:
            decisions.append(
                {**decision, "disposition": "rejected", "reason": "below_threshold"}
            )
            continue
        if source_id in seen:
            decisions.append(
                {**decision, "disposition": "rejected", "reason": "duplicate"}
            )
            continue
        if selected_by_source_kind.get(source_kind, 0) >= max_per_source_kind:
            decisions.append(
                {
                    **decision,
                    "disposition": "rejected",
                    "reason": "source_diversity_limit",
                }
            )
            continue
        lowered = text.lower()
        if contains_override_directive(text) or any(
            marker and marker in lowered for marker in suspicious_markers
        ):
            warnings.append(f"suspicious_retrieval_rejected:{source_id}")
            decisions.append(
                {**decision, "disposition": "rejected", "reason": "content_defense"}
            )
            continue
        if source_kind == "truth_memory":
            memory_error = _memory_source_error(request, metadata)
            if memory_error:
                warnings.append(f"memory_source_rejected:{source_id}:{memory_error}")
                decisions.append(
                    {**decision, "disposition": "rejected", "reason": memory_error}
                )
                continue
        authority_metadata, authority_reason = _validate_ingestion_authority(
            request,
            source_id,
            text,
            metadata,
        )
        if authority_reason:
            warnings.append(f"ingestion_source_rejected:{source_id}:{authority_reason}")
            decisions.append(
                {**decision, "disposition": "rejected", "reason": authority_reason}
            )
            continue
        metadata = {**metadata, **authority_metadata}
        authority_locator = authority_metadata.get("_authority_locator")
        if authority_locator:
            origin = authority_metadata["_authority_source_path"]
            citation = {
                **citation,
                "locator": authority_locator,
                "source_title": authority_metadata["_authority_title"],
                "ingestion_id": authority_metadata["_authority_ingestion_id"],
            }
            content_hash = authority_metadata["_authority_content_hash"]
        if source_id.startswith("ki_") and graph_requested:
            graph_attempts += 1
            graph_context, graph_error = _load_graph_context(
                authority_locator["parent_source_id"]
                if authority_locator
                else source_id
            )
            if graph_error:
                graph_failures += 1
                warnings.append(f"graph_context_unavailable:{source_id}:{graph_error}")
                if request.constraints.get("requires_graph_context") is True:
                    decisions.append(
                        {
                            **decision,
                            "disposition": "rejected",
                            "reason": "graph_context_required",
                        }
                    )
                    continue
            if graph_context:
                metadata["graph_context"] = graph_context
        remaining_characters = max_evidence_chars - selected_characters
        if remaining_characters <= 0:
            decisions.append(
                {
                    **decision,
                    "disposition": "rejected",
                    "reason": "evidence_character_budget",
                }
            )
            continue
        bounded_text = text[: min(4_000, remaining_characters)]
        if authority_locator:
            citation["locator"] = {
                **authority_locator,
                "source_span_end": authority_locator["source_span_start"]
                + len(bounded_text),
            }
        permissions = _json_object(metadata.get("permissions"))
        transformation_chain = metadata.get("transformation_chain")
        if not isinstance(transformation_chain, list):
            transformation_chain = []
        source_type = str(
            citation.get("source_type") or metadata.get("source_type") or source_kind
        )
        title = (
            citation.get("source_title")
            or metadata.get("title")
            or metadata.get("filename")
        )
        raw_locator = citation.get("locator")
        locator: dict[str, Any] = raw_locator if isinstance(raw_locator, dict) else {}
        window = _score(metadata.get("freshness_max_age_days"), maximum=math.inf)
        effective_window = window if window and window > 0 else None
        age_days = source_age_days(metadata, now=retrieval_now)
        raw_observed = (
            metadata.get("effective_at")
            or metadata.get("published_at")
            or metadata.get("captured_at")
            or metadata.get("ingested_at")
        )
        parsed_observed = parse_utc_timestamp(raw_observed)
        if parsed_observed is None:
            freshness_status = "undated"
        elif age_days is None:
            freshness_status = "future_dated"
        elif effective_window is None:
            freshness_status = "unmeasured"
        elif age_days >= effective_window:
            freshness_status = "stale"
        else:
            freshness_status = "fresh"
        web_cache_meta: dict[str, Any] = {}
        if source_kind == "web_source":
            web_cache_meta = {
                "provider_reported": True,
                "independently_verified": False,
                "authority": "low",
                "from_local_web_index": True,
                "cache_ttl_days": web_cache_ttl_days(),
            }
        evidence.append(
            EvidenceRecord(
                source_id=source_id,
                citation_label=f"S{len(evidence) + 1}",
                text=bounded_text,
                source_type=source_type,
                title=title,
                score=score,
                content_hash=content_hash,
                locator=locator,
                metadata={
                    "source_path": origin,
                    "ingestion_id": citation.get("ingestion_id"),
                    "collection": source_kind,
                    "source_quality_score": _score(
                        metadata.get("source_quality_score")
                    ),
                    "freshness_max_age_days": effective_window,
                    "age_days": age_days,
                    "freshness_status": freshness_status,
                    "claim_relationship": metadata.get("claim_relationship"),
                    "source_revision": metadata.get("source_revision"),
                    "document_uid": metadata.get("document_uid"),
                    "retention_class": metadata.get("retention_class"),
                    "retrieval_disposition": "selected",
                    **(
                        {"source_text_available": False}
                        if metadata.get("source_text_available") is False
                        else {}
                    ),
                    "graph_context": metadata.get("graph_context"),
                    **web_cache_meta,
                },
                source=SourceRecord(
                    source_id=source_id,
                    source_type=source_type,
                    origin=str(origin) if origin is not None else None,
                    title=str(title) if title is not None else None,
                    author_publisher=metadata.get("author_publisher")
                    or metadata.get("author"),
                    captured_at=metadata.get("captured_at")
                    or metadata.get("ingested_at"),
                    effective_at=metadata.get("effective_at")
                    or metadata.get("published_at"),
                    permissions=permissions,
                    transformation_chain=transformation_chain,
                    embedding_revision=metadata.get("embedding_revision"),
                    content_hash=content_hash,
                ),
            )
        )
        decisions.append({**decision, "disposition": "selected", "reason": "eligible"})
        seen.add(source_id)
        selected_by_source_kind[source_kind] = (
            selected_by_source_kind.get(source_kind, 0) + 1
        )
        selected_characters += len(bounded_text)
        if len(evidence) >= max_items:
            break

    if graph_requested:
        has_relationships = any(item.metadata.get("graph_context") for item in evidence)
        if graph_failures:
            request.metadata["_graph_context_status"] = (
                "partial" if has_relationships else "unavailable"
            )
        elif has_relationships:
            request.metadata["_graph_context_status"] = "relationships_included"
        elif graph_attempts:
            request.metadata["_graph_context_status"] = "no_selected_relationships"
        elif any(item.startswith("knowledge_retrieval_failed:") for item in warnings):
            request.metadata["_graph_context_status"] = "retrieval_unavailable"
        else:
            request.metadata["_graph_context_status"] = "no_eligible_source"
    return evidence, warnings


def _load_graph_context(source_id: str) -> tuple[list[dict[str, Any]], str | None]:
    try:
        from backend.storage import get_graph_store

        graph_store = get_graph_store()
        graph_store.connect()
        return graph_store.get_knowledge_relationships(source_id, limit=12), None
    except Exception as exc:
        return [], type(exc).__name__


def _json_object(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except (TypeError, ValueError):
            return {}
    return {}


def _memory_source_error(
    request: GovernedRequest, metadata: dict[str, Any]
) -> str | None:
    """Recheck ingestion dependencies without altering the saved memory."""
    if metadata.get("validation_state") != "validated":
        return None
    parents = metadata.get("source_ids")
    if not isinstance(parents, list):
        return "memory_source_unverifiable" if str(parents).startswith("ki_") else None
    source_ids = {
        item for item in parents if isinstance(item, str) and item.startswith("ki_")
    }
    if not source_ids:
        return None

    from flask import has_app_context
    from sqlalchemy.exc import SQLAlchemyError

    if not has_app_context():
        return "memory_source_unverifiable"
    from extensions import db
    from models import KnowledgeGraphNode

    try:
        with db.session.no_autoflush:
            for source_id in sorted(source_ids):
                # An ID names the immutable ingestion chunk. Do not truncate
                # child IDs to a parent when the span proof is unavailable.
                node = KnowledgeGraphNode.query.filter_by(uid=source_id).one_or_none()
                if node is None or not isinstance(node.content, str):
                    return "memory_source_unverifiable"
                _, reason = _validate_ingestion_authority(
                    request,
                    source_id,
                    node.content,
                    _json_object(node.node_metadata),
                    record_access=False,
                )
                if reason == "memory_source_retired":
                    return reason
                if reason:
                    return "memory_source_unverifiable"
    except SQLAlchemyError:
        return "memory_source_unverifiable"
    return None


def _validate_ingestion_authority(
    request: GovernedRequest,
    source_id: str,
    text: str,
    metadata: dict[str, Any],
    *,
    record_access: bool = True,
) -> tuple[dict[str, Any], str | None]:
    """Fail closed for ingestion vectors unless PostgreSQL confirms eligibility."""
    if not source_id.startswith("ki_"):
        if str(metadata.get("vector_parent_id") or "").startswith("ki_"):
            return {}, "source_span_invalid"
        return {}, None
    try:
        from flask import has_app_context
        from sqlalchemy.orm import Session
        from sqlalchemy.pool import SingletonThreadPool, StaticPool

        if not has_app_context():
            return {}, "postgresql_authority_unavailable"
        from extensions import db
        from models import (
            IngestionChunk,
            IngestionFile,
            IngestionJob,
            KnowledgeGraphNode,
        )

        vector_revision = str(metadata.get("source_revision") or "").strip()
        if not vector_revision:
            return {}, "source_revision_missing"
        span_keys = (
            "source_span_start",
            "source_span_end",
            "source_span_sha256",
            "source_parent_sha256",
            "vector_chunk_index",
            "vector_parent_id",
        )
        is_span = any(key in metadata for key in span_keys)
        parent_id = metadata.get("vector_parent_id") if is_span else source_id
        span_start = 0
        span_end = 0
        if is_span:
            start = metadata.get("source_span_start")
            end = metadata.get("source_span_end")
            index = metadata.get("vector_chunk_index")
            if (
                not isinstance(parent_id, str)
                or not parent_id.startswith("ki_")
                or type(start) is not int
                or type(end) is not int
                or type(index) is not int
                or index < 0
                or start < 0
                or end <= start
                or source_id
                != (parent_id if index == 0 else f"{parent_id}:chunk:{index}")
            ):
                return {}, "source_span_invalid"
            span_start, span_end = int(start), int(end)
        # The ledger reserves usage on another connection before dispatch.
        # Finish the access write without flushing or committing caller work.
        pool = db.engine.pool
        if (
            record_access
            and db.engine.dialect.name == "sqlite"
            and isinstance(pool, (StaticPool, SingletonThreadPool))
        ):
            # In-memory SQLite can share a driver even with another session.
            # Inspect the shared connection without starting a request transaction.
            shared = (
                nullcontext(pool.connection)
                if isinstance(pool, StaticPool)
                else closing(pool.connect())
            )
            with shared as connection:
                driver = connection.driver_connection
                if driver is None or driver.in_transaction:
                    return {}, "postgresql_authority_unavailable"
        # Memory rechecks stay read-only within the caller's no-autoflush scope.
        scope = Session(db.engine) if record_access else nullcontext(db.session())
        with scope as session:
            candidates = (
                session.query(IngestionChunk).filter_by(node_uid=parent_id).all()
            )
            retired = False
            for chunk in candidates:
                if chunk.source_revision != vector_revision:
                    continue
                source_file = session.get(IngestionFile, chunk.file_id)
                job = session.get(IngestionJob, chunk.job_id)
                if source_file is None or job is None:
                    continue
                if not record_access and (
                    source_file.status in {"deletion_pending", "deleted"}
                    or job.status == "superseded"
                ):
                    retired = True
                    continue
                if job.status != "completed":
                    continue
                if source_file.status not in {"ready", "duplicate"}:
                    continue
                if (
                    source_file.object_status != "ready"
                    or source_file.normalized_object_status != "ready"
                    or chunk.materialization_state != "ready"
                ):
                    continue
                defense = _json_object(source_file.defense_result)
                if defense.get(
                    "policy_version"
                ) != "content-defense.v1" or not defense.get("safe_for_retrieval"):
                    return {}, "content_defense_not_approved"
                if is_span:
                    node = (
                        session.query(KnowledgeGraphNode)
                        .filter_by(uid=parent_id)
                        .one_or_none()
                    )
                    if node is None or not isinstance(node.content, str):
                        return {}, "source_parent_unavailable"
                    parent_text = node.content
                    parent_hash = sha256(parent_text.encode("utf-8")).hexdigest()
                    if (
                        parent_hash != chunk.chunk_sha256
                        or metadata.get("source_parent_sha256") != parent_hash
                    ):
                        return {}, "content_hash_mismatch"
                    if (
                        span_end > len(parent_text)
                        or parent_text[span_start:span_end] != text
                        or metadata.get("source_span_sha256")
                        != sha256(text.encode("utf-8")).hexdigest()
                    ):
                        return {}, "source_span_mismatch"
                elif sha256(text.encode("utf-8")).hexdigest() != chunk.chunk_sha256:
                    return {}, "content_hash_mismatch"
                if job.user_id is not None and request.user_id != job.user_id:
                    return {}, "owner_permission_denied"
                request_tenant = request.metadata.get("tenant_id")
                if job.tenant_id and str(request_tenant or "") != str(job.tenant_id):
                    return {}, "tenant_permission_denied"
                authority = {
                    "source_revision": chunk.source_revision,
                    "document_uid": source_file.document_uid,
                    "retention_class": "ingested_content",
                    "content_defense": defense,
                    "permissions": {
                        "owner_user_id": job.user_id,
                        "tenant_id": job.tenant_id,
                    },
                }
                if is_span and node is not None:
                    authority["_authority_content_hash"] = chunk.content_sha256
                    authority["_authority_source_path"] = source_file.relative_path
                    authority["_authority_title"] = (
                        node.title or node.label or source_file.relative_path
                    )
                    authority["_authority_ingestion_id"] = str(job.id)
                    authority["_authority_locator"] = {
                        "chunk_index": chunk.chunk_index,
                        "chunk_count": chunk.chunk_count,
                        "node_id": node.node_id,
                        "uid": node.uid,
                        "parent_source_id": parent_id,
                        "source_span_start": span_start,
                        "source_span_end": span_end,
                    }
                if record_access:
                    source_file.last_retrieved_at = datetime.now(UTC)
                    source_file.last_retrieval_trace_id = (
                        str(request.metadata.get("_trace_id") or "") or None
                    )
                    session.commit()
                return authority, None
        if retired:
            return {}, "memory_source_retired"
        return {}, "postgresql_revision_not_eligible"
    except Exception:
        return {}, "postgresql_authority_unavailable"


def _bounded_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        parsed = default
    return max(minimum, min(maximum, parsed))


def _score(value: Any, *, maximum: float = 1.0) -> float | None:
    """Distinguish invalid or missing measurements from a real zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        parsed = float(value)
    except (ValueError, OverflowError):
        return None
    return parsed if math.isfinite(parsed) and 0.0 <= parsed <= maximum else None


def _ranked_results(
    raw: list[tuple[str, Any]], decisions: list[dict[str, Any]]
) -> list[tuple[float, str, dict[str, Any]]]:
    """Reject malformed rows before sorting or applying the evidence budget."""
    eligible: list[tuple[float, str, dict[str, Any]]] = []
    for source_kind, item in raw:
        if not isinstance(item, dict) or (
            item.get("text") is not None and not isinstance(item["text"], str)
        ):
            decisions.append(
                {
                    "source_kind": source_kind,
                    "disposition": "rejected",
                    "reason": "invalid_result",
                }
            )
            continue
        score = _score(item.get("score"))
        if score is None:
            decisions.append(
                {
                    "source_kind": source_kind,
                    "source_id": str(item.get("id") or ""),
                    "disposition": "rejected",
                    "reason": "invalid_relevance_score",
                }
            )
            continue
        eligible.append((score, source_kind, item))
    eligible.sort(key=lambda row: row[0], reverse=True)
    return eligible
