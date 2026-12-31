"""Read-only authority checks for explicitly confirmed user profile removal."""

from __future__ import annotations

import re

from sqlalchemy import or_

from backend.storage.knowledge_ownership import ownership_matches
from backend.storage.object_store import LocalFileBackend, S3Backend, object_sha256
from backend.storage.retention import RetentionDeleteError

RESULT_BUCKET = "gateway-results"
RESULT_ENTITY = "gateway_async_run_result"
TERMINAL_STATES = ("completed", "failed", "cancelled", "expired")


def _references(session, owner):
    from models import ExternalAPIKey, GatewayAsyncRun as Job, User

    identity = session.query(User.id).filter_by(id=owner).scalar()
    if identity is None or str(identity) != owner:
        raise RetentionDeleteError("gateway_result_owner_unavailable")

    # Project identifiers only. Neither request nor result content belongs
    # in a deletion plan. A second job must never alias an owned object.
    rows = session.query(
        Job.id,
        Job.user_id,
        Job.status,
        Job.api_key_id,
        ExternalAPIKey.user_id.label("key_owner"),
        Job.response_storage,
        Job.response_object_bucket,
        Job.response_object_key,
        Job.response_sha256,
    ).outerjoin(ExternalAPIKey, ExternalAPIKey.id == Job.api_key_id)
    references = {}
    for row in rows.yield_per(500):
        owned = str(row.user_id) == owner
        if (
            row.api_key_id
            and (owned or str(row.key_owner) == owner)
            and row.key_owner != row.user_id
        ):
            raise RetentionDeleteError("gateway_result_principal_conflict")
        if owned and row.status not in TERMINAL_STATES:
            raise RetentionDeleteError("gateway_result_execution_unsettled")
        if (
            row.response_storage == "postgresql_ciphertext"
            and row.response_object_bucket is None
            and row.response_object_key is None
        ):
            continue
        key = f"jobs/{row.id}/result.enc"
        if (
            row.response_storage != "minio_ciphertext"
            or row.response_object_bucket != RESULT_BUCKET
            or row.response_object_key != key
            or not re.fullmatch(r"[0-9a-f]{64}", row.response_sha256 or "")
            or row.status not in {"completed", "failed", "cancelled"}
        ):
            raise RetentionDeleteError("gateway_result_reference_invalid")
        references[key] = (str(row.id), str(row.user_id), row.response_sha256)
    return references


def _check_deliveries(session, references, owner):
    from models import (
        CrossStoreOutboxEvent as Event,
        CrossStoreMaterializationState as State,
    )

    owned = {uid: digest for uid, user, digest in references.values() if user == owner}
    receipts = {}
    rows = session.query(
        Event.entity_type,
        Event.entity_id,
        Event.destination,
        Event.operation,
        Event.status,
        Event.source_revision,
        Event.payload_sha256,
        Event.payload["bucket"].as_string().label("bucket"),
        Event.payload["key"].as_string().label("object_key"),
        Event.payload["body_sha256"].as_string().label("digest"),
    ).filter(
        or_(
            Event.entity_type == RESULT_ENTITY,
            Event.destination == "minio",
        )
    )
    for row in rows.yield_per(500):
        # The dispatcher trims both fields. Look up the effective target,
        # then require its stored address to be canonical and unambiguous.
        bucket = str(row.bucket or "").strip()
        key = str(row.object_key or "").strip()
        if bucket != RESULT_BUCKET and row.entity_type != RESULT_ENTITY:
            continue
        reference = references.get(key)
        if reference is None and bucket == RESULT_BUCKET:
            raise RetentionDeleteError("gateway_result_delivery_unattributed")
        if row.entity_id not in owned and (not reference or reference[1] != owner):
            continue
        if (
            row.entity_type != RESULT_ENTITY
            or row.destination != "minio"
            or row.operation != "put_object"
            or row.bucket != RESULT_BUCKET
            or row.object_key != key
            or row.status != "succeeded"
            or reference != (row.entity_id, owner, row.digest)
            or row.source_revision != f"sha256:{row.digest}"
            or not re.fullmatch(r"[0-9a-f]{64}", row.payload_sha256 or "")
            or row.entity_id in receipts
        ):
            raise RetentionDeleteError("gateway_result_delivery_unverified")
        receipts[row.entity_id] = row.payload_sha256
    if receipts.keys() != owned.keys():
        raise RetentionDeleteError("gateway_result_delivery_missing")
    verified = {}
    states = session.query(State).filter_by(entity_type=RESULT_ENTITY)
    for state in states.yield_per(500):
        if state.entity_id not in owned:
            continue
        if (
            state.destination != "minio"
            or state.state != "succeeded"
            or state.source_revision != f"sha256:{owned[state.entity_id]}"
            or state.observed_revision != state.source_revision
            or receipts.pop(state.entity_id, None) != state.payload_sha256
        ):
            raise RetentionDeleteError("gateway_result_receipt_unverified")
        verified[state.entity_id] = state.payload_sha256
    if receipts:
        raise RetentionDeleteError("gateway_result_receipt_missing")
    return verified


def _confirm_absent(store, key):
    # get_info and exists also return empty results on I/O failures. A retry
    # needs a definite missing key from the same backend used for verification.
    from botocore.exceptions import ClientError

    backend = getattr(store, "_backend", store)
    try:
        object_sha256(store, RESULT_BUCKET, key)
    except FileNotFoundError as exc:
        if isinstance(backend, LocalFileBackend):
            return
        raise RetentionDeleteError("gateway_result_absence_unverified") from exc
    except ClientError as exc:
        if (
            isinstance(backend, S3Backend)
            and exc.response.get("Error", {}).get("Code") == "NoSuchKey"
            and exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404
        ):
            return
        raise RetentionDeleteError("gateway_result_absence_unverified") from exc
    raise RetentionDeleteError("gateway_result_inventory_inconsistent")


def verified_gateway_result_keys(session, store, subject):
    """Return only verified live keys. A completed retry can find none left."""
    references = _references(session, subject.subject_id)
    receipts = _check_deliveries(session, references, subject.subject_id)
    found = []
    seen = set()
    listing = store.list(RESULT_BUCKET)
    if not isinstance(listing, list):
        raise RetentionDeleteError("gateway_result_inventory_unavailable")
    for item in listing:
        reference = references.get(item.key)
        if reference is None or item.key in seen:
            raise RetentionDeleteError("gateway_result_ownership_unverified")
        seen.add(item.key)
        uid, owner, digest = reference
        info = store.get_info(RESULT_BUCKET, item.key)
        if info is None or info.key != item.key or not isinstance(info.metadata, dict):
            raise RetentionDeleteError("gateway_result_metadata_unavailable")
        owned = owner == subject.subject_id
        if ownership_matches(info.metadata, subject, authoritative=owned) != owned:
            raise RetentionDeleteError("gateway_result_ownership_conflict")
        if owned:
            if (
                info.metadata.get("payload_sha256") != receipts[uid]
                or info.metadata.get("source_revision") != f"sha256:{digest}"
            ):
                raise RetentionDeleteError("gateway_result_metadata_conflict")
            if object_sha256(store, RESULT_BUCKET, item.key) != digest:
                raise RetentionDeleteError("gateway_result_digest_mismatch")
            found.append(item.key)
    for key, (_, owner, _) in references.items():
        if owner == subject.subject_id and key not in seen:
            _confirm_absent(store, key)
    return found
