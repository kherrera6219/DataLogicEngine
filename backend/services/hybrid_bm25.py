"""Pure-Python hybrid retrieval primitives: Okapi BM25, RRF fusion, and offline reranker.

Zero outbound network calls, zero model downloads, and zero extra dependencies.
Pre-top-k principal, freshness, and content-defense screening filters run BEFORE
term-frequency aggregation and scoring so foreign, expired, or unscreened chunks
cannot leak into results or distort IDF statistics.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
import hashlib
import hmac
import math
from pathlib import Path
import re
from threading import Lock
from typing import Any, Callable, Mapping, Sequence

from backend.storage.vector_store import build_principal_where_filter

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_DISALLOWED_DISPOSITIONS = frozenset(
    {"blocked", "rejected", "quarantined", "unscreened", "flagged_unsafe"}
)
_UNUSABLE_FLAGS = ("quarantined", "superseded", "disputed", "expired")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")


class CrossEncoderRerankerError(RuntimeError):
    """An enabled offline cross-encoder reranker failed verification or loading."""


class HybridRetrievalError(ValueError):
    """Invalid configuration or inputs for hybrid BM25/RRF retrieval."""


def tokenize(text: str) -> list[str]:
    """Deterministically tokenize text into lowercase alphanumeric terms."""
    if not isinstance(text, str) or not text:
        return []
    return _TOKEN_RE.findall(text.lower())


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def is_chunk_fresh(
    metadata: Mapping[str, Any] | None,
    *,
    now: datetime,
    max_age_days: float | None = None,
) -> bool:
    """Return True when metadata passes expiry and optional max-age checks."""
    meta = metadata if isinstance(metadata, Mapping) else {}
    expires_at = _parse_utc_timestamp(meta.get("expires_at"))
    if expires_at is not None and now >= expires_at:
        return False
    observed = _parse_utc_timestamp(
        meta.get("effective_at")
        or meta.get("published_at")
        or meta.get("captured_at")
        or meta.get("ingested_at")
    )
    if observed is None:
        return True
    age_days = (now - observed).total_seconds() / 86400.0
    if not math.isfinite(age_days) or age_days < 0.0:
        return False
    raw_window = meta.get("freshness_max_age_days")
    doc_window: float | None = None
    if (
        not isinstance(raw_window, bool)
        and isinstance(raw_window, (int, float))
        and math.isfinite(raw_window)
        and raw_window > 0
    ):
        doc_window = float(raw_window)
    effective_window = max_age_days if max_age_days is not None else doc_window
    if (
        max_age_days is not None
        and doc_window is not None
        and doc_window < max_age_days
    ):
        effective_window = doc_window
    if effective_window is not None and age_days >= effective_window:
        return False
    return True


def is_chunk_screened_safe(
    metadata: Mapping[str, Any] | None,
    *,
    require_explicit_screening: bool = False,
) -> bool:
    """Check pre-top-k poison-screening and lifecycle flags on chunk metadata."""
    meta = metadata if isinstance(metadata, Mapping) else {}
    for flag in _UNUSABLE_FLAGS:
        if meta.get(flag):
            return False
    disposition = meta.get("content_defense_disposition")
    if (
        isinstance(disposition, str)
        and disposition.strip().lower() in _DISALLOWED_DISPOSITIONS
    ):
        return False
    safe_flag = meta.get("content_defense_safe")
    if safe_flag is False:
        return False
    if require_explicit_screening and safe_flag is not True:
        return False
    return True


def matches_where_filter(
    metadata: Mapping[str, Any] | None,
    where: Mapping[str, Any] | None,
) -> bool:
    """Evaluate a Chroma-style ``where`` predicate dict against chunk metadata."""
    if not where:
        return True
    meta = metadata if isinstance(metadata, Mapping) else {}
    for key, condition in where.items():
        if key == "$and":
            if not isinstance(condition, list):
                return False
            if not all(
                isinstance(clause, Mapping) and matches_where_filter(meta, clause)
                for clause in condition
            ):
                return False
        elif key == "$or":
            if not isinstance(condition, list):
                return False
            if not any(
                isinstance(clause, Mapping) and matches_where_filter(meta, clause)
                for clause in condition
            ):
                return False
        else:
            actual = meta.get(key)
            if not _matches_operator(actual, condition):
                return False
    return True


def _matches_operator(actual: Any, condition: Any) -> bool:
    if isinstance(condition, Mapping):
        for op, expected in condition.items():
            if op == "$eq":
                if isinstance(actual, bool) != isinstance(expected, bool):
                    return False
                if actual != expected:
                    return False
            elif op == "$ne":
                if isinstance(actual, bool) == isinstance(expected, bool) and (
                    actual == expected
                ):
                    return False
            elif op == "$in":
                if not isinstance(expected, (list, tuple, set, frozenset)):
                    return False
                if actual not in expected:
                    return False
            elif op == "$nin":
                if not isinstance(expected, (list, tuple, set, frozenset)):
                    return False
                if actual in expected:
                    return False
            elif op in {"$gt", "$gte", "$lt", "$lte"}:
                if (
                    isinstance(actual, bool)
                    or isinstance(expected, bool)
                    or not isinstance(actual, (int, float))
                    or not isinstance(expected, (int, float))
                ):
                    return False
                if not (math.isfinite(actual) and math.isfinite(expected)):
                    return False
                if op == "$gt" and not (actual > expected):
                    return False
                if op == "$gte" and not (actual >= expected):
                    return False
                if op == "$lt" and not (actual < expected):
                    return False
                if op == "$lte" and not (actual <= expected):
                    return False
            else:
                return False
        return True
    if type(condition) is bool:
        return type(actual) is bool and actual is condition
    if type(actual) is bool:
        return False
    return bool(actual == condition)


@dataclass(frozen=True, slots=True)
class BM25Document:
    """Indexed document stored in ``BM25Index``."""

    id: str
    text: str
    collection: str
    metadata: dict[str, Any]
    term_freqs: dict[str, int]
    length: int


@dataclass(frozen=True, slots=True)
class BM25SearchResult:
    """Ranked BM25 search hit with bounded ``score`` and unbounded ``raw_score``."""

    id: str
    text: str
    score: float
    raw_score: float
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "score": self.score,
            "raw_score": self.raw_score,
            "metadata": dict(self.metadata),
        }


class BM25Index:
    """Pure-Python Okapi BM25 index with strict pre-top-k filtering.

    All filters (collection, principal scope, Chroma-style ``where`` predicates,
    freshness, and poison-screening flags) are applied BEFORE computing IDF,
    average document length, and BM25 scores so ineligible chunks can neither
    appear in results nor influence ranking statistics.
    """

    def __init__(self, *, k1: float = 1.5, b: float = 0.75) -> None:
        if (
            isinstance(k1, bool)
            or not isinstance(k1, (int, float))
            or not math.isfinite(k1)
            or k1 < 0.0
        ):
            raise HybridRetrievalError("bm25_k1_invalid")
        if (
            isinstance(b, bool)
            or not isinstance(b, (int, float))
            or not math.isfinite(b)
            or not (0.0 <= b <= 1.0)
        ):
            raise HybridRetrievalError("bm25_b_invalid")
        self.k1 = float(k1)
        self.b = float(b)
        self._lock = Lock()
        self._docs: dict[tuple[str, str], BM25Document] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._docs)

    def clear(self, collection: str | None = None) -> None:
        """Clear all indexed documents, or only those in ``collection``."""
        with self._lock:
            if collection is None:
                self._docs.clear()
                return
            target = str(collection)
            for key in [k for k in self._docs if k[0] == target]:
                del self._docs[key]

    def add_document(
        self,
        doc_id: str,
        text: str,
        metadata: Mapping[str, Any] | None = None,
        *,
        collection: str = "documents",
    ) -> None:
        """Add or replace one document in the index."""
        cleaned_id = str(doc_id or "").strip()
        if not cleaned_id:
            raise HybridRetrievalError("bm25_doc_id_empty")
        if not isinstance(text, str):
            raise HybridRetrievalError("bm25_doc_text_invalid")
        cleaned_collection = str(collection or "documents")
        tokens = tokenize(text)
        term_freqs = dict(Counter(tokens))
        doc = BM25Document(
            id=cleaned_id,
            text=text,
            collection=cleaned_collection,
            metadata=dict(metadata) if metadata else {},
            term_freqs=term_freqs,
            length=len(tokens),
        )
        with self._lock:
            self._docs[(cleaned_collection, cleaned_id)] = doc

    def add_documents(
        self,
        ids: Sequence[str],
        texts: Sequence[str],
        metadatas: Sequence[Mapping[str, Any] | None] | None = None,
        *,
        collection: str = "documents",
    ) -> int:
        """Add or replace multiple documents atomically."""
        if len(ids) != len(texts):
            raise HybridRetrievalError("bm25_batch_length_mismatch")
        if metadatas is not None and len(metadatas) != len(ids):
            raise HybridRetrievalError("bm25_batch_length_mismatch")
        prepared: list[tuple[tuple[str, str], BM25Document]] = []
        cleaned_collection = str(collection or "documents")
        for idx, (doc_id, text) in enumerate(zip(ids, texts, strict=True)):
            cleaned_id = str(doc_id or "").strip()
            if not cleaned_id:
                raise HybridRetrievalError("bm25_doc_id_empty")
            if not isinstance(text, str):
                raise HybridRetrievalError("bm25_doc_text_invalid")
            meta = metadatas[idx] if metadatas is not None else None
            tokens = tokenize(text)
            doc = BM25Document(
                id=cleaned_id,
                text=text,
                collection=cleaned_collection,
                metadata=dict(meta) if meta else {},
                term_freqs=dict(Counter(tokens)),
                length=len(tokens),
            )
            prepared.append(((cleaned_collection, cleaned_id), doc))
        with self._lock:
            for key, doc in prepared:
                self._docs[key] = doc
        return len(prepared)

    def remove_document(self, doc_id: str, *, collection: str = "documents") -> bool:
        """Remove one document by ID; returns True if present."""
        with self._lock:
            return self._docs.pop((str(collection), str(doc_id)), None) is not None

    def remove_parent(self, parent_id: str, *, collection: str = "documents") -> int:
        """Remove all chunks belonging to ``vector_parent_id`` or ``doc_id``."""
        target_coll = str(collection)
        target_parent = str(parent_id)
        removed = 0
        with self._lock:
            for key, doc in list(self._docs.items()):
                if key[0] != target_coll:
                    continue
                if (
                    doc.id == target_parent
                    or doc.metadata.get("vector_parent_id") == target_parent
                    or doc.metadata.get("doc_id") == target_parent
                ):
                    del self._docs[key]
                    removed += 1
        return removed

    def search(
        self,
        query: str,
        k: int = 10,
        *,
        filters: Mapping[str, Any] | None = None,
        collection: str = "documents",
        principal_scope: dict[str, Any] | None = None,
        require_principal_scope: bool = False,
        exclude_unscreened: bool = True,
        require_explicit_screening: bool = False,
        enforce_freshness: bool = True,
        max_age_days: float | None = None,
        now: datetime | None = None,
    ) -> list[BM25SearchResult]:
        """Run Okapi BM25 scoring strictly AFTER metadata/principal/safety filtering."""
        where_clause = build_principal_where_filter(
            principal_scope,
            required=require_principal_scope,
            existing_filters=dict(filters) if filters is not None else None,
        )
        if isinstance(k, bool) or not isinstance(k, int) or k <= 0:
            return []
        query_terms = tokenize(query)
        if not query_terms:
            return []
        reference_now = now or datetime.now(UTC)
        if reference_now.tzinfo is None:
            reference_now = reference_now.replace(tzinfo=UTC)
        if max_age_days is not None and (
            isinstance(max_age_days, bool)
            or not math.isfinite(max_age_days)
            or max_age_days <= 0
        ):
            raise HybridRetrievalError("bm25_max_age_days_invalid")

        target_collection = str(collection or "documents")
        with self._lock:
            pool = [
                doc
                for (coll, _), doc in self._docs.items()
                if coll == target_collection
            ]

        eligible: list[BM25Document] = []
        for doc in pool:
            if not matches_where_filter(doc.metadata, where_clause):
                continue
            if exclude_unscreened and not is_chunk_screened_safe(
                doc.metadata,
                require_explicit_screening=require_explicit_screening,
            ):
                continue
            if enforce_freshness and not is_chunk_fresh(
                doc.metadata, now=reference_now, max_age_days=max_age_days
            ):
                continue
            eligible.append(doc)

        if not eligible:
            return []

        unique_query_terms = list(dict.fromkeys(query_terms))
        query_term_counts = Counter(query_terms)
        n_docs = len(eligible)
        total_len = sum(doc.length for doc in eligible)
        avgdl = total_len / n_docs if n_docs > 0 else 0.0
        if avgdl <= 0.0:
            return []

        doc_freqs: dict[str, int] = {}
        for term in unique_query_terms:
            doc_freqs[term] = sum(1 for doc in eligible if term in doc.term_freqs)

        idf: dict[str, float] = {}
        for term, df in doc_freqs.items():
            if df <= 0:
                continue
            idf[term] = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))

        if not idf:
            return []

        scored: list[BM25SearchResult] = []
        k1 = self.k1
        b = self.b
        for doc in eligible:
            raw_score = 0.0
            norm_factor = k1 * (1.0 - b + b * (doc.length / avgdl))
            for term, term_idf in idf.items():
                tf = doc.term_freqs.get(term, 0)
                if tf <= 0:
                    continue
                q_boost = 1.0 + 0.1 * (query_term_counts[term] - 1)
                denom = tf + norm_factor
                raw_score += q_boost * term_idf * ((tf * (k1 + 1.0)) / denom)
            if raw_score > 0.0:
                bounded_score = raw_score / (raw_score + 1.0)
                scored.append(
                    BM25SearchResult(
                        id=doc.id,
                        text=doc.text,
                        score=bounded_score,
                        raw_score=raw_score,
                        metadata=dict(doc.metadata),
                    )
                )

        scored.sort(key=lambda item: (-item.raw_score, item.id))
        return scored[:k]


def rrf_fuse(
    ranked_lists: Sequence[Sequence[Mapping[str, Any]]],
    *,
    k_rrf: int = 60,
    weights: Sequence[float] | None = None,
    top_k: int | None = None,
    id_key: str = "id",
    normalize_score: bool = False,
) -> list[dict[str, Any]]:
    """Fuse ranked retrieval lists using Reciprocal Rank Fusion.

    Tie-breaking is strictly deterministic: descending fused score, then
    ascending ``doc_id``.
    """
    if isinstance(k_rrf, bool) or not isinstance(k_rrf, int) or k_rrf < 1:
        raise HybridRetrievalError("rrf_k_invalid")
    if weights is None:
        resolved_weights = [1.0] * len(ranked_lists)
    else:
        if len(weights) != len(ranked_lists):
            raise HybridRetrievalError("rrf_weights_length_mismatch")
        resolved_weights = []
        for weight in weights:
            if (
                isinstance(weight, bool)
                or not isinstance(weight, (int, float))
                or not math.isfinite(weight)
                or weight < 0.0
            ):
                raise HybridRetrievalError("rrf_weight_invalid")
            resolved_weights.append(float(weight))

    if top_k is not None and (
        isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0
    ):
        return []

    max_possible = sum(weight / (k_rrf + 1) for weight in resolved_weights)
    fused_scores: dict[str, float] = {}
    fused_items: dict[str, dict[str, Any]] = {}
    fused_ranks: dict[str, dict[int, int]] = {}

    for list_idx, (items, weight) in enumerate(
        zip(ranked_lists, resolved_weights, strict=True)
    ):
        if weight == 0.0:
            continue
        seen_in_list: set[str] = set()
        rank = 0
        for item in items:
            if not isinstance(item, Mapping):
                continue
            raw_id = item.get(id_key)
            if raw_id is None:
                continue
            doc_id = str(raw_id).strip()
            if not doc_id or doc_id in seen_in_list:
                continue
            seen_in_list.add(doc_id)
            rank += 1
            fused_scores[doc_id] = fused_scores.get(doc_id, 0.0) + (
                weight / (k_rrf + rank)
            )
            fused_ranks.setdefault(doc_id, {})[list_idx] = rank
            if doc_id not in fused_items:
                fused_items[doc_id] = dict(item)
            else:
                existing = fused_items[doc_id]
                if not existing.get("text") and item.get("text"):
                    existing["text"] = item["text"]
                if not existing.get("citation") and item.get("citation"):
                    existing["citation"] = item["citation"]
                existing_meta = existing.get("metadata")
                new_meta = item.get("metadata")
                if isinstance(new_meta, Mapping):
                    merged_meta = (
                        dict(existing_meta)
                        if isinstance(existing_meta, Mapping)
                        else {}
                    )
                    for mkey, mval in new_meta.items():
                        merged_meta.setdefault(mkey, mval)
                    existing["metadata"] = merged_meta

    ordered_ids = sorted(
        fused_scores.keys(),
        key=lambda doc_id: (-fused_scores[doc_id], doc_id),
    )
    if top_k is not None:
        ordered_ids = ordered_ids[:top_k]

    results: list[dict[str, Any]] = []
    for doc_id in ordered_ids:
        entry = dict(fused_items[doc_id])
        rrf_score = fused_scores[doc_id]
        normalized = rrf_score / max_possible if max_possible > 0.0 else 0.0
        entry["rrf_score"] = rrf_score
        entry["normalized_rrf_score"] = normalized
        entry["fusion_ranks"] = dict(fused_ranks[doc_id])
        entry["score"] = normalized if normalize_score else rrf_score
        results.append(entry)
    return results


def _verify_file_sha256(path: Path, expected_sha256: str) -> str:
    cleaned_expected = str(expected_sha256 or "").strip().lower()
    if not _SHA256_HEX_RE.match(cleaned_expected):
        raise CrossEncoderRerankerError("cross_encoder_sha256_invalid")
    if not path.is_file():
        raise CrossEncoderRerankerError("cross_encoder_weights_missing")
    try:
        with path.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as exc:
        raise CrossEncoderRerankerError("cross_encoder_weights_unreadable") from exc
    if not hmac.compare_digest(actual, cleaned_expected):
        raise CrossEncoderRerankerError("cross_encoder_sha256_mismatch")
    return actual


ScorerFn = Callable[[str, Sequence[str]], Sequence[float]]
LoaderFn = Callable[[Path], ScorerFn]


class OfflineCrossEncoderReranker:
    """Optional offline cross-encoder reranker hook with SHA-256 verification.

    Disabled by default. When enabled, verifies the local weights file SHA-256
    digest before loading or scoring and fails closed on missing files, invalid
    digests, digest mismatches, or load failures. Never downloads models.
    """

    def __init__(
        self,
        weights_path: str | Path | None = None,
        *,
        expected_sha256: str | None = None,
        enabled: bool = False,
        top_n: int = 20,
        scorer: ScorerFn | None = None,
        loader: LoaderFn | None = None,
    ) -> None:
        if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n < 1:
            raise CrossEncoderRerankerError("cross_encoder_top_n_invalid")
        self.weights_path = Path(weights_path) if weights_path is not None else None
        self.expected_sha256 = (
            str(expected_sha256).strip().lower()
            if expected_sha256 is not None
            else None
        )
        self.enabled = bool(enabled)
        self.top_n = top_n
        self._supplied_scorer = scorer
        self._loader = loader
        self._loaded_scorer: ScorerFn | None = None
        self._verified_sha256: str | None = None
        self._lock = Lock()

    def verify_and_load(self) -> ScorerFn | None:
        """Verify local weights SHA-256 and load the offline scoring callable.

        Returns ``None`` only when ``enabled`` is False. When ``enabled`` is True,
        raises ``CrossEncoderRerankerError`` on any verification or load failure.
        """
        if not self.enabled:
            return None
        with self._lock:
            if self.weights_path is None:
                raise CrossEncoderRerankerError("cross_encoder_weights_missing")
            if self.expected_sha256 is None:
                raise CrossEncoderRerankerError("cross_encoder_sha256_invalid")
            digest = _verify_file_sha256(self.weights_path, self.expected_sha256)
            if self._loaded_scorer is not None and self._verified_sha256 == digest:
                return self._loaded_scorer
            if self._supplied_scorer is not None:
                self._loaded_scorer = self._supplied_scorer
                self._verified_sha256 = digest
                return self._loaded_scorer
            try:
                if self._loader is not None:
                    resolved_scorer = self._loader(self.weights_path.resolve())
                else:
                    from sentence_transformers import CrossEncoder

                    model = CrossEncoder(
                        str(self.weights_path.resolve()),
                        device="cpu",
                        local_files_only=True,
                        trust_remote_code=False,
                    )

                    def _score(query: str, texts: Sequence[str]) -> Sequence[float]:
                        pairs = [(query, text) for text in texts]
                        raw_scores = model.predict(pairs)
                        return [float(value) for value in raw_scores]

                    resolved_scorer = _score
            except CrossEncoderRerankerError:
                raise
            except Exception as exc:
                raise CrossEncoderRerankerError("cross_encoder_load_failed") from exc
            if not callable(resolved_scorer):
                raise CrossEncoderRerankerError("cross_encoder_load_failed")
            self._loaded_scorer = resolved_scorer
            self._verified_sha256 = digest
            return resolved_scorer

    def rerank(
        self,
        query: str,
        candidates: Sequence[Mapping[str, Any]],
        *,
        top_k: int | None = None,
    ) -> list[dict[str, Any]]:
        """Rerank the top ``top_n`` candidates when enabled; otherwise pass through."""
        copied = [dict(item) for item in candidates]
        if not self.enabled or not copied:
            return copied[:top_k] if top_k is not None else copied
        scorer = self.verify_and_load()
        if scorer is None:
            raise CrossEncoderRerankerError("cross_encoder_load_failed")
        head = copied[: self.top_n]
        tail = copied[self.top_n :]
        texts = [str(item.get("text") or "") for item in head]
        try:
            raw_scores = list(scorer(query, texts))
        except CrossEncoderRerankerError:
            raise
        except Exception as exc:
            raise CrossEncoderRerankerError("cross_encoder_scoring_failed") from exc
        if len(raw_scores) != len(head):
            raise CrossEncoderRerankerError("cross_encoder_score_count_mismatch")
        scored_head: list[tuple[float, str, dict[str, Any]]] = []
        for item, raw_score in zip(head, raw_scores, strict=True):
            if (
                isinstance(raw_score, bool)
                or not isinstance(raw_score, (int, float))
                or not math.isfinite(raw_score)
            ):
                raise CrossEncoderRerankerError("cross_encoder_score_invalid")
            score = float(raw_score)
            item["rerank_score"] = score
            scored_head.append((score, str(item.get("id") or ""), item))
        scored_head.sort(key=lambda row: (-row[0], row[1]))
        reranked = [row[2] for row in scored_head] + tail
        return reranked[:top_k] if top_k is not None else reranked


__all__ = [
    "BM25Document",
    "BM25Index",
    "BM25SearchResult",
    "CrossEncoderRerankerError",
    "HybridRetrievalError",
    "OfflineCrossEncoderReranker",
    "is_chunk_fresh",
    "is_chunk_screened_safe",
    "matches_where_filter",
    "rrf_fuse",
    "tokenize",
]
