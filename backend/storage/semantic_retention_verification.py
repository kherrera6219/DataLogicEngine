"""Read-only R-3 retention checks for explicitly supplied disposable profiles.

The caller supplies complete targets captured from SQL before removal and all
inactive profiles on a quiescent fixture. This neither discovers stores nor
authorizes mutations, and is not evidence for undeclared profiles.
"""

from uuid import UUID

from backend.storage.chroma_http import ChromaCollection, ChromaHttpClient
from backend.storage.knowledge_ownership import ownership_ids
from backend.storage.retention import (
    DeletionSubject,
    RetentionDeleteError,
    scoped_deletion_subject,
)
from backend.storage.semantic_family_verification import (
    _INVENTORY_PAGE_SIZE,
    _CheckedCollectionReads,
    _inventory_ids,
)
from backend.storage.semantic_index_profile import (
    ProfiledChromaBackend,
    SemanticIndexProfile,
)


class SemanticRetentionError(RetentionDeleteError):
    """A disposable index cannot be certified clear of the supplied targets."""


def _valid_id(value, *, knowledge=False):
    if not isinstance(value, str) or value != value.strip() or ":chunk:" in value:
        return False
    if knowledge:
        return value.startswith("ki_") and len(value) > 3
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


def _targets(values, *, knowledge=False):
    if not isinstance(values, (tuple, list, set, frozenset)) or not all(
        _valid_id(value, knowledge=knowledge) for value in values
    ):
        raise SemanticRetentionError("semantic_retention_scope_invalid")
    return frozenset(values)


def _fixture_reader(collection, logical, profile):
    def check_binding():
        if (
            isinstance(collection, ChromaCollection)
            or collection.metadata.get("dle_disposable_test_data") is not True
        ):
            raise SemanticRetentionError("semantic_disposable_test_data_required")
        profile.validate_collection(logical, collection)

    check_binding()
    return _CheckedCollectionReads(collection, check_binding)


def _disposable_collections(stores):
    # Validate all destinations before inspecting any stored rows.
    if not isinstance(stores, (list, tuple)) or not stores:
        raise SemanticRetentionError("semantic_retention_profiles_invalid")
    profiles = set()
    collections = []
    for store in stores:
        if (
            not isinstance(store, ProfiledChromaBackend)
            or store._client is None
            or isinstance(store._client, ChromaHttpClient)
            or not isinstance(store.profile, SemanticIndexProfile)
            or store.profile.profile_id in profiles
        ):
            raise SemanticRetentionError("semantic_retention_profiles_invalid")
        profiles.add(store.profile.profile_id)
        for logical in ("chat_history", "knowledge_nodes"):
            collection = store._get_collection(logical)
            reader = _fixture_reader(collection, logical, store.profile)
            collections.append((logical, reader, store.profile.record_metadata))
    return collections


def _metadata_rows(collection):
    inventory = _inventory_ids(collection)
    ordered = sorted(inventory)
    for start in range(0, len(ordered), _INVENTORY_PAGE_SIZE):
        batch = ordered[start : start + _INVENTORY_PAGE_SIZE]
        page = collection.get(ids=batch, include=["metadatas"])
        ids, metadata = page.get("ids"), page.get("metadatas")
        if (
            not isinstance(ids, list)
            or sorted(ids) != batch
            or not isinstance(metadata, list)
            or len(metadata) != len(ids)
        ):
            raise SemanticRetentionError("semantic_retention_metadata_incomplete")
        yield from zip(ids, metadata, strict=True)
    if _inventory_ids(collection) != inventory:
        raise SemanticRetentionError("semantic_retention_inventory_changed")


def verify_inactive_semantic_retention(
    stores,
    *,
    subject: DeletionSubject | None = None,
    session_ids=(),
    message_ids=(),
    knowledge_uids=(),
) -> int:
    """Return the number of verified collections, or fail without changing any row."""
    try:
        sessions = _targets(session_ids)
        messages = _targets(message_ids)
        nodes = _targets(knowledge_uids, knowledge=True)
        if subject is not None:
            subject = scoped_deletion_subject(subject)
        if not (subject or sessions or messages or nodes):
            raise SemanticRetentionError("semantic_retention_scope_invalid")
        collections = _disposable_collections(stores)
        for logical, collection, proof in collections:
            for item_id, meta in _metadata_rows(collection):
                parent = item_id.partition(":chunk:")[0]
                if not isinstance(meta, dict) or any(
                    meta.get(k) != v for k, v in proof.items()
                ):
                    raise SemanticRetentionError(
                        "semantic_retention_provenance_invalid"
                    )
                owners, tenants = ownership_ids(meta)
                if (
                    len(owners) > 1
                    or len(tenants) > 1
                    or not (owners or tenants)
                    or any(value != value.strip() for value in owners | tenants)
                ):
                    raise SemanticRetentionError("semantic_retention_ownership_invalid")
                if subject and subject.subject_id in (
                    owners if subject.subject_type == "user" else tenants
                ):
                    raise SemanticRetentionError("semantic_retention_remnant")
                if logical == "chat_history":
                    session_id = meta.get("session_id")
                    if not owners or not _valid_id(session_id):
                        raise SemanticRetentionError("semantic_retention_chat_invalid")
                    if session_id in sessions or parent in messages:
                        raise SemanticRetentionError("semantic_retention_remnant")
                elif (
                    parent in nodes
                    or meta.get("node_uid") in nodes
                    or meta.get("node_id") in nodes
                ):
                    raise SemanticRetentionError("semantic_retention_remnant")
                if (
                    not _valid_id(parent, knowledge=logical == "knowledge_nodes")
                    or meta.get("vector_parent_id") != parent
                ):
                    raise SemanticRetentionError("semantic_retention_parent_invalid")
        return len(collections)
    except SemanticRetentionError:
        raise
    except Exception:
        # Backend exceptions can contain raw row identifiers or metadata.
        raise SemanticRetentionError("semantic_retention_unverified") from None
