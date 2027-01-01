"""Opt-in local sentence embedding with no implicit model download.

This is a preparation component, not a switch of the active retrieval index.
The embedding revision and all packaged model files must be qualified before
the resulting vectors are used by the application.
"""

from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path
from threading import Lock
from typing import Any, Callable


class LocalEmbeddingError(RuntimeError):
    """An explicitly supplied local embedding model cannot be used safely."""


def _validate_sha256_hex(value: str, error_code: str) -> str:
    cleaned = str(value or "").strip().lower()
    if len(cleaned) != 64 or any(ch not in "0123456789abcdef" for ch in cleaned):
        raise LocalEmbeddingError(error_code)
    return cleaned


def load_local_embedding_from_env() -> LocalSentenceEmbedding | None:
    """Return a SHA-256-verified LocalSentenceEmbedding when offline env vars are set.

    Returns ``None`` when no local embedding env vars are configured so tests
    and unconfigured workstations keep safe offline behavior. Raises loudly if
    configuration is partial or invalid (never falls back silently).
    """
    model_path = (os.environ.get("DLE_LOCAL_EMBEDDING_MODEL_PATH") or "").strip()
    weights_sha = (os.environ.get("DLE_LOCAL_EMBEDDING_WEIGHTS_SHA256") or "").strip()
    manifest_sha = (os.environ.get("DLE_LOCAL_EMBEDDING_MANIFEST_SHA256") or "").strip()
    if not any((model_path, weights_sha, manifest_sha)):
        return None
    if not all((model_path, weights_sha, manifest_sha)):
        raise LocalEmbeddingError("local_embedding_configuration_incomplete")
    raw_dimensions = (os.environ.get("DLE_LOCAL_EMBEDDING_DIMENSIONS") or "384").strip()
    try:
        dimensions = int(raw_dimensions)
    except ValueError as exc:
        raise LocalEmbeddingError("local_embedding_dimensions_invalid") from exc
    if dimensions < 1:
        raise LocalEmbeddingError("local_embedding_dimensions_invalid")
    return LocalSentenceEmbedding(
        Path(model_path),
        expected_weights_sha256=_validate_sha256_hex(
            weights_sha, "local_embedding_fingerprint_invalid"
        ),
        expected_manifest_sha256=_validate_sha256_hex(
            manifest_sha, "local_embedding_manifest_invalid"
        ),
        dimensions=dimensions,
    )


def model_manifest_sha256(path: Path) -> str:
    """Fingerprint every local model file and its relative path, without file contents in logs."""
    root = Path(path)
    if not root.is_dir():
        raise LocalEmbeddingError("local_embedding_model_missing")
    files = sorted(
        (item for item in root.rglob("*") if item.is_file()),
        key=lambda item: item.relative_to(root).as_posix(),
    )
    if not files or len(files) > 1_000:
        raise LocalEmbeddingError("local_embedding_file_inventory_invalid")
    inventory = hashlib.sha256()
    try:
        for item in files:
            with item.open("rb") as stream:
                file_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            inventory.update(item.relative_to(root).as_posix().encode("utf-8"))
            inventory.update(b"\0")
            inventory.update(file_digest.encode("ascii"))
            inventory.update(b"\n")
    except OSError as exc:
        raise LocalEmbeddingError("local_embedding_files_unreadable") from exc
    return inventory.hexdigest()


class LocalSentenceEmbedding:
    """Lazy-load a caller-supplied, fingerprinted model on the local CPU."""

    def __init__(
        self,
        model_path: Path,
        *,
        expected_weights_sha256: str,
        expected_manifest_sha256: str,
        dimensions: int = 384,
        loader: Callable[..., Any] | None = None,
    ) -> None:
        self.path = Path(model_path)
        self.expected_weights_sha256 = expected_weights_sha256.lower()
        self.expected_manifest_sha256 = expected_manifest_sha256.lower()
        self.dimensions = dimensions
        self._loader = loader
        self._model: Any = None
        self._lock = Lock()

    def _load(self) -> Any:
        with self._lock:
            if self._model is not None:
                return self._model
            weights = self.path / "model.safetensors"
            if not self.path.is_dir() or not weights.is_file():
                raise LocalEmbeddingError("local_embedding_model_missing")
            if len(self.expected_weights_sha256) != 64 or any(
                ch not in "0123456789abcdef" for ch in self.expected_weights_sha256
            ):
                raise LocalEmbeddingError("local_embedding_fingerprint_invalid")
            try:
                with weights.open("rb") as stream:
                    actual = hashlib.file_digest(stream, "sha256").hexdigest()
            except OSError as exc:
                raise LocalEmbeddingError("local_embedding_weights_unreadable") from exc
            if actual != self.expected_weights_sha256:
                raise LocalEmbeddingError("local_embedding_fingerprint_mismatch")
            if model_manifest_sha256(self.path) != self.expected_manifest_sha256:
                raise LocalEmbeddingError("local_embedding_manifest_mismatch")
            try:
                if self._loader is None:
                    from sentence_transformers import SentenceTransformer

                    self._loader = SentenceTransformer
                model = self._loader(
                    str(self.path.resolve()),
                    device="cpu",
                    local_files_only=True,
                    trust_remote_code=False,
                )
            except Exception as exc:
                raise LocalEmbeddingError("local_embedding_model_unavailable") from exc
            self._model = model
            return model

    def __call__(self, text: str) -> list[float]:
        if not isinstance(text, str) or not text.strip():
            raise LocalEmbeddingError("local_embedding_text_empty")
        try:
            model = self._load()
            limit = model.max_seq_length
            tokens = model.tokenizer(
                text,
                add_special_tokens=True,
                truncation=False,
                verbose=False,  # [R-3] Capacity is explicitly checked before inference.
            )["input_ids"]
            if (
                not isinstance(limit, int)
                or isinstance(limit, bool)
                or limit < 1
                or not isinstance(tokens, (list, tuple))
            ):
                raise LocalEmbeddingError("local_embedding_input_budget_invalid")
            if len(tokens) > limit:
                raise LocalEmbeddingError("local_embedding_input_exceeds_model_limit")
            vector = model.encode(
                text, normalize_embeddings=True, show_progress_bar=False
            )
            result = [float(value) for value in vector]
        except LocalEmbeddingError:
            raise
        except Exception as exc:
            raise LocalEmbeddingError("local_embedding_inference_failed") from exc
        if len(result) != self.dimensions or not all(
            math.isfinite(value) for value in result
        ):
            raise LocalEmbeddingError("local_embedding_vector_invalid")
        return result

    def chunk_text(
        self,
        text: str,
        *,
        max_tokens: int | None = None,
        overlap_tokens: int | None = None,
    ) -> list[str]:
        """Fit exact source spans to the loaded model's actual input limit."""
        return [
            chunk
            for chunk, _, _ in self.chunk_spans(
                text, max_tokens=max_tokens, overlap_tokens=overlap_tokens
            )
        ]

    def chunk_spans(
        self,
        text: str,
        *,
        max_tokens: int | None = None,
        overlap_tokens: int | None = None,
    ) -> list[tuple[str, int, int]]:
        """Return exact zero-based character spans in the original text."""
        from backend.services.model_text_chunking import (
            ModelChunkingError,
            model_text_spans,
        )

        model = self._load()
        try:
            limit = model.max_seq_length
            if not isinstance(limit, int) or isinstance(limit, bool):
                raise ModelChunkingError("model_chunk_budget_invalid")
            if max_tokens is not None:
                if not isinstance(max_tokens, int) or isinstance(max_tokens, bool):
                    raise ModelChunkingError("model_chunk_budget_invalid")
                limit = min(limit, max_tokens)
            budget = limit - model.tokenizer.num_special_tokens_to_add(pair=False)
            overlap = (
                min(32, max(0, budget // 5))
                if overlap_tokens is None
                else overlap_tokens
            )
            return model_text_spans(
                text, model.tokenizer, limit, overlap_tokens=overlap
            )
        except (ModelChunkingError, AttributeError, TypeError, ValueError) as exc:
            raise LocalEmbeddingError("local_embedding_chunking_failed") from exc
