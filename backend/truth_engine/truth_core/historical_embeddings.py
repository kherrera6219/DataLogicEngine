"""Local deterministic embeddings for historical TruthSession comparisons."""

from __future__ import annotations

import hashlib
import json
import math
import re
from typing import Any, Iterable, List

_DIMENSIONS = 32
_TOKEN_PATTERN = re.compile(r"[A-Za-z0-9_]+")

COLLECTION_NAME = "historical_truth_sessions_v2_minilm_cosine"
COLLECTION_CONFIGURATION: dict[str, dict[str, str]] = {"hnsw": {"space": "cosine"}}
EMBEDDING_FAMILY = "minilm_cosine_v2"
DISTANCE_METRIC = "cosine"


def semantic_embedding_metadata(
    *, embedding_revision: str | None = None
) -> dict[str, str]:
    """Return metadata binding historical embeddings to the cosine MiniLM family."""
    metadata = {
        "collection_name": COLLECTION_NAME,
        "embedding_family": EMBEDDING_FAMILY,
        "distance_metric": DISTANCE_METRIC,
    }
    if embedding_revision:
        metadata["embedding_revision"] = str(embedding_revision)
    return metadata


def embed_text_semantic(
    text: str, *, embedding_provider: Any | None = None
) -> tuple[List[float], dict[str, str]]:
    """Compute a normalized semantic vector using the offline SHA-256-verified model.

    Never falls back silently to the 32-dimension hashing vector and never
    downloads model files at runtime.
    """
    from backend.services.local_sentence_embedding import (
        LocalEmbeddingError,
        load_local_embedding_from_env,
    )

    provider = embedding_provider
    if provider is None:
        provider = load_local_embedding_from_env()
    if provider is None:
        raise LocalEmbeddingError("local_embedding_model_not_configured")
    vector = [float(value) for value in provider(text)]
    if not vector or not all(math.isfinite(value) for value in vector):
        raise LocalEmbeddingError("local_embedding_vector_invalid")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0.0:
        raise LocalEmbeddingError("local_embedding_vector_invalid")
    revision = getattr(provider, "expected_manifest_sha256", None)
    return (
        [value / norm for value in vector],
        semantic_embedding_metadata(embedding_revision=revision),
    )


def text_to_embedding(text: str, dimensions: int = _DIMENSIONS) -> List[float]:
    """Convert text into a stable normalized hashing-vector embedding."""
    vector = [0.0] * dimensions
    for token in _TOKEN_PATTERN.findall((text or "").lower()):
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:2], "big") % dimensions
        weight = 1.0 + (digest[2] / 255.0)
        vector[index] += weight

    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [round(value / norm, 6) for value in vector]


def serialize_embedding(text: str) -> str:
    """Serialize a local embedding as JSON text for SQLite/PostgreSQL TEXT storage."""
    return json.dumps(text_to_embedding(text), separators=(",", ":"))


def parse_embedding(raw_embedding: str | Iterable[float] | None) -> List[float]:
    if raw_embedding is None:
        return []
    if isinstance(raw_embedding, str):
        try:
            values = json.loads(raw_embedding)
        except json.JSONDecodeError:
            return []
    else:
        values = list(raw_embedding)
    if not isinstance(values, list):
        return []
    parsed = []
    for value in values:
        try:
            parsed.append(float(value))
        except (TypeError, ValueError):
            return []
    return parsed


def cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    left_values = list(left)
    right_values = list(right)
    if not left_values or not right_values or len(left_values) != len(right_values):
        return 0.0
    numerator = sum(a * b for a, b in zip(left_values, right_values, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left_values))
    right_norm = math.sqrt(sum(b * b for b in right_values))
    if left_norm == 0 or right_norm == 0:
        return 0.0
    return max(0.0, min(1.0, numerator / (left_norm * right_norm)))
