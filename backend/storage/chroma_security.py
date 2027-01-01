"""Fail-closed helpers for the restricted Chroma Rust HTTP contract."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any


class ChromaCollectionSecurityError(RuntimeError):
    """A collection attempted to supply executable embedding configuration."""


COSINE_COLLECTION_SUFFIX = "_v2_minilm_cosine"
COSINE_HNSW_CONFIGURATION: dict[str, dict[str, str]] = {"hnsw": {"space": "cosine"}}
_ALLOWED_SPACES = frozenset({"cosine", "l2", "ip"})


def is_cosine_collection_name(name: Any) -> bool:
    """Return True when a collection name targets the versioned cosine family."""
    return isinstance(name, str) and name.endswith(COSINE_COLLECTION_SUFFIX)


def versioned_cosine_collection_name(name: str) -> str:
    """Return the versioned cosine collection name without mutating legacy names."""
    if not isinstance(name, str) or not name.strip():
        raise ChromaCollectionSecurityError("chroma_collection_name_invalid")
    cleaned = name.strip()
    if is_cosine_collection_name(cleaned):
        return cleaned
    return f"{cleaned}{COSINE_COLLECTION_SUFFIX}"


def _extract_space_from_mapping(value: Any) -> str | None:
    if not isinstance(value, Mapping):
        return None
    hnsw = value.get("hnsw")
    if isinstance(hnsw, Mapping):
        space = hnsw.get("space")
        if isinstance(space, str) and space.strip():
            return space.strip().lower()
    defaults = value.get("defaults")
    if isinstance(defaults, Mapping):
        float_list = defaults.get("float_list")
        if isinstance(float_list, Mapping):
            vector_index = float_list.get("vector_index")
            if isinstance(vector_index, Mapping):
                config = vector_index.get("config")
                if isinstance(config, Mapping):
                    space = config.get("space")
                    if isinstance(space, str) and space.strip():
                        return space.strip().lower()
    space = value.get("space")
    if isinstance(space, str) and space.strip():
        return space.strip().lower()
    return None


def extract_collection_space(collection: Any) -> str | None:
    """Read the declared HNSW distance space without mutating the collection."""
    model = getattr(collection, "_model", None)
    if model is not None:
        space = _extract_space_from_mapping(getattr(model, "configuration_json", None))
        if space is not None:
            return space
        space = _extract_space_from_mapping(getattr(model, "serialized_schema", None))
        if space is not None:
            return space
    metadata = getattr(collection, "metadata", None)
    if isinstance(metadata, Mapping):
        for key in ("hnsw:space", "dle_distance_metric"):
            raw = metadata.get(key)
            if isinstance(raw, str) and raw.strip():
                return raw.strip().lower()
    return None


def validate_collection_distance_metric(collection: Any, *, expected_space: str) -> Any:
    """Reject any L2/cosine/ip distance metric mismatch loudly."""
    normalized_expected = str(expected_space or "").strip().lower()
    if normalized_expected not in _ALLOWED_SPACES:
        raise ChromaCollectionSecurityError("chroma_collection_distance_metric_invalid")
    actual_space = extract_collection_space(collection)
    model = getattr(collection, "_model", None)
    if actual_space is None:
        # Chroma Rust defaults unconfigured collections to L2; reject when cosine is required.
        if model is not None and normalized_expected != "l2":
            raise ChromaCollectionSecurityError(
                f"chroma_collection_distance_metric_mismatch:expected={normalized_expected}:actual=unspecified"
            )
        return collection
    if actual_space != normalized_expected:
        raise ChromaCollectionSecurityError(
            f"chroma_collection_distance_metric_mismatch:expected={normalized_expected}:actual={actual_space}"
        )
    return collection


def _resolve_creation_configuration(
    *,
    name: str,
    configuration: Mapping[str, Any] | None,
) -> tuple[dict[str, Any], str | None]:
    is_cosine = is_cosine_collection_name(name)
    if configuration is None:
        if is_cosine:
            return {"hnsw": {"space": "cosine"}}, "cosine"
        return {}, None
    if not isinstance(configuration, Mapping):
        raise ChromaCollectionSecurityError(
            "chroma_server_embedding_configuration_rejected"
        )
    _reject_embedding_configuration(configuration)
    config_dict = dict(configuration)
    if config_dict == {}:
        if is_cosine:
            raise ChromaCollectionSecurityError(
                "chroma_collection_distance_metric_mismatch:expected=cosine:actual=unspecified"
            )
        return {}, None
    if config_dict == COSINE_HNSW_CONFIGURATION:
        return {"hnsw": {"space": "cosine"}}, "cosine"
    hnsw = config_dict.get("hnsw")
    if isinstance(hnsw, Mapping) and set(config_dict.keys()) == {"hnsw"}:
        space = hnsw.get("space")
        if isinstance(space, str) and space.strip().lower() in _ALLOWED_SPACES:
            normalized_space = space.strip().lower()
            if is_cosine and normalized_space != "cosine":
                raise ChromaCollectionSecurityError(
                    f"chroma_collection_distance_metric_mismatch:expected=cosine:actual={normalized_space}"
                )
            if normalized_space == "cosine":
                return {"hnsw": {"space": "cosine"}}, "cosine"
    raise ChromaCollectionSecurityError(
        "chroma_server_embedding_configuration_rejected"
    )


def _reject_embedding_configuration(value: Any) -> None:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = re.sub(r"[^a-z0-9_]", "", str(key).lower())
            if normalized in {"embedding_function", "embeddingfunction"}:
                if nested not in (None, {}) and nested != {"type": "unknown"}:
                    raise ChromaCollectionSecurityError(
                        "chroma_server_embedding_configuration_rejected"
                    )
                continue
            if normalized in {"trust_remote_code", "trustremotecode"}:
                if nested not in (None, {}, False):
                    raise ChromaCollectionSecurityError(
                        "chroma_server_embedding_configuration_rejected"
                    )
                continue
            _reject_embedding_configuration(nested)
    elif isinstance(value, (list, tuple)):
        for nested in value:
            _reject_embedding_configuration(nested)
    elif isinstance(value, str):
        normalized = re.sub(r"[^a-z0-9_]", "", value.lower())
        if "trust_remote_code" in normalized or "trustremotecode" in normalized:
            raise ChromaCollectionSecurityError(
                "chroma_server_embedding_configuration_rejected"
            )


def validate_collection_configuration(
    collection: Any, *, expected_space: str | None = None
) -> Any:
    """Inspect raw transport fields without deserializing embedding functions."""

    model = getattr(collection, "_model", None)
    if model is not None:
        _reject_embedding_configuration(getattr(model, "configuration_json", None))
        _reject_embedding_configuration(getattr(model, "serialized_schema", None))
    required_space = expected_space
    if required_space is None and is_cosine_collection_name(
        getattr(collection, "name", None)
    ):
        required_space = "cosine"
    if required_space is not None:
        validate_collection_distance_metric(collection, expected_space=required_space)
    return collection


def safe_get_collection(
    client: Any, *, name: str, expected_space: str | None = None
) -> Any:
    """Open a collection without accepting its persisted embedding function."""

    collection = client.get_collection(name=name, embedding_function=None)
    resolved_space = expected_space
    if resolved_space is None and is_cosine_collection_name(name):
        resolved_space = "cosine"
    return validate_collection_configuration(collection, expected_space=resolved_space)


def safe_get_or_create_collection(
    client: Any,
    *,
    name: str,
    metadata: Mapping[str, Any] | None = None,
    configuration: Mapping[str, Any] | None = None,
) -> Any:
    """Open/create a collection that only accepts caller-supplied vectors."""

    resolved_config, expected_space = _resolve_creation_configuration(
        name=name, configuration=configuration
    )
    arguments: dict[str, Any] = {
        "name": name,
        "configuration": resolved_config,
        "embedding_function": None,
    }
    if metadata:
        arguments["metadata"] = dict(metadata)
    elif expected_space == "cosine":
        arguments["metadata"] = {"dle_distance_metric": "cosine"}
    collection = client.get_or_create_collection(**arguments)
    return validate_collection_configuration(collection, expected_space=expected_space)


def safe_create_collection(
    client: Any,
    *,
    name: str,
    metadata: Mapping[str, Any] | None = None,
    configuration: Mapping[str, Any] | None = None,
) -> Any:
    """Create a collection with no server-persisted embedding implementation."""

    resolved_config, expected_space = _resolve_creation_configuration(
        name=name, configuration=configuration
    )
    arguments: dict[str, Any] = {
        "name": name,
        "configuration": resolved_config,
        "embedding_function": None,
    }
    if metadata:
        arguments["metadata"] = dict(metadata)
    elif expected_space == "cosine":
        arguments["metadata"] = {"dle_distance_metric": "cosine"}
    collection = client.create_collection(**arguments)
    return validate_collection_configuration(collection, expected_space=expected_space)
