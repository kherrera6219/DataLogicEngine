"""DAT-06: only a confirmed user wipe can remove verified gateway results."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest

from backend import storage
from backend.storage import user_deletion
from backend.storage.artifact_materialization import persist_object_artifact
from backend.storage.materialization_dispatcher import (
    CrossStoreMaterializationDispatcher,
)
from backend.storage.object_store import LocalFileBackend, ObjectStore
from backend.storage.retention import DeletionSubject, RetentionDeleteError
from extensions import db
from models import (
    CrossStoreMaterializationState,
    CrossStoreOutboxEvent,
    DataDeletionTombstone,
    ExternalAPIKey,
    GatewayAsyncRun,
    User,
)
from tests.conftest import create_test_user, seed_login_session

BUCKET = "gateway-results"
PATH = "/api/v1/user/data/delete"


def _result(owner, *, api_key=None):
    ref = uuid4()
    key = f"jobs/{ref}/result.enc"
    body = b"x" * 100_000
    artifact = persist_object_artifact(
        commit=False,
        entity_type="gateway_async_run_result",
        entity_id=str(ref),
        bucket=BUCKET,
        key=key,
        body=body,
        schema_version="gateway-job-result.v1",
        content_type="application/octet-stream",
        metadata={"encryption": "fixture", "request_id": "same-request"},
    )
    job = GatewayAsyncRun(
        id=ref,
        request_id="same-request",
        idempotency_key=str(ref),
        request_sha256="a" * 64,
        user_id=owner,
        api_key_id=api_key,
        status="completed",
        virtual_model="fixture",
        request_encryption="fixture",
        request_ciphertext="fixture",
        response_storage="minio_ciphertext",
        response_object_bucket=BUCKET,
        response_object_key=key,
        response_sha256=artifact["body_sha256"],
        response_size_bytes=len(body),
        expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    db.session.add(job)
    db.session.commit()
    return ref, key


@pytest.fixture
def profile(app, client, tmp_path, monkeypatch):
    owner = seed_login_session(client, app, username="owner")
    other = create_test_user(
        username="other", email="other@invalid.example", password=""
    )
    token = ExternalAPIKey(
        user_id=owner, name="fixture", key_prefix="test", key_hash="fixture"
    )
    db.session.add(token)
    db.session.commit()
    token_id = token.id
    store = ObjectStore(LocalFileBackend(str(tmp_path / "objects")))
    monkeypatch.setattr(storage, "get_object_store", lambda: store)
    monkeypatch.setattr(storage.object_store, "get_object_store", lambda: store)
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "podman")
    uid, key = _result(owner, api_key=token_id)
    second_uid, second_key = _result(other)
    assert CrossStoreMaterializationDispatcher(db.session).run_once()["succeeded"] == 2
    assert "user_id" not in store.get_info(BUCKET, key).metadata
    settings = dict(
        object_buckets=[BUCKET],
        redis_url="fixture",
        neo4j_uri="fixture",
        neo4j_user="fixture",
        neo4j_password="fixture",
        chroma_host="fixture",
        chroma_port=1,
    )
    monkeypatch.setitem(
        app.extensions,
        "dle_data_plane_manager",
        SimpleNamespace(connection_settings=lambda: settings),
    )
    monkeypatch.setattr("redis.Redis.from_url", Mock())
    monkeypatch.setattr("neo4j.GraphDatabase.driver", Mock())
    monkeypatch.setattr("backend.storage.chroma_http.ChromaHttpClient", Mock())
    for name in (
        "RedisUserDeletionAdapter",
        "Neo4jUserDeletionAdapter",
        "ChromaUserDeletionAdapter",
        "LogUserDeletionAdapter",
        "LocalJsonUserDeletionAdapter",
    ):
        monkeypatch.setattr(
            user_deletion, name, Mock(return_value=user_deletion.NoOpDeletionAdapter())
        )
    return SimpleNamespace(
        owner=owner,
        subject=DeletionSubject("user", str(owner)),
        other=other,
        token=token_id,
        uid=uid,
        key=key,
        other_uid=second_uid,
        other_key=second_key,
        store=store,
    )


def test_expired_result_survives_until_confirmed_wipe(client, profile):
    p = profile
    assert client.post(PATH, json={"confirm": "NO"}).status_code == 400
    assert p.store.exists(BUCKET, p.key)
    assert db.session.get(GatewayAsyncRun, p.uid) is not None
    response = client.post(PATH, json={"confirm": "DELETE"})
    assert response.status_code == 200
    assert response.get_json()["data"]["store_status"]["minio"]["deleted_count"] == 1
    assert not p.store.exists(BUCKET, p.key)
    db.session.remove()
    assert db.session.get(User, p.owner) is None
    assert db.session.get(ExternalAPIKey, p.token) is None
    assert db.session.get(GatewayAsyncRun, p.uid) is None
    assert db.session.get(User, p.other) is not None
    assert db.session.get(GatewayAsyncRun, p.other_uid) is not None
    assert CrossStoreOutboxEvent.query.one().entity_id == str(p.other_uid)
    assert CrossStoreMaterializationState.query.one().entity_id == str(p.other_uid)
    assert p.store.get(BUCKET, p.other_key) == b"x" * 100_000


@pytest.mark.parametrize(
    "problem",
    [
        "shared_key",
        "other_api_key",
        "wrong_key",
        "wrong_bucket",
        "wrong_digest",
        "missing_digest",
        "bad_metadata",
        "foreign_metadata",
        "orphan",
        "pending",
        "failed",
        "processing",
        "stale_state",
        "shared_delivery",
        "padded_pending_alias",
        "foreign_receipt",
        "missing_live_receipt",
        "wrong_revision",
        "listing_failed",
        "running",
    ],
)
def test_uncertain_authority_preserves_results_and_sql(
    app, profile, monkeypatch, problem
):
    p = profile
    job = db.session.get(GatewayAsyncRun, p.uid)
    other = db.session.get(GatewayAsyncRun, p.other_uid)
    event = CrossStoreOutboxEvent.query.filter_by(entity_id=str(p.uid)).one()
    if problem == "shared_key":
        other.response_object_key = p.key
    elif problem == "other_api_key":
        other.api_key_id = p.token
    elif problem == "wrong_key":
        job.response_object_key = p.other_key
    elif problem == "wrong_bucket":
        job.response_object_bucket = "deliverables"
    elif problem == "wrong_digest":
        p.store.put(BUCKET, p.key, b"changed")
    elif problem == "missing_digest":
        job.response_sha256 = None
    elif problem == "bad_metadata":
        monkeypatch.setattr(p.store, "get_info", Mock(return_value=None))
    elif problem == "foreign_metadata":
        p.store.put(BUCKET, p.key, b"x" * 100_000, metadata={"user_id": str(p.other)})
    elif problem == "orphan":
        p.store.put(BUCKET, "jobs/unidentified/result.enc", b"unrelated")
    elif problem in ("pending", "processing", "failed"):
        event.status = problem
    elif problem == "stale_state":
        CrossStoreMaterializationState.query.filter_by(
            entity_id=str(p.uid)
        ).one().observed_revision = "different"
    elif problem == "shared_delivery":
        second = CrossStoreOutboxEvent.query.filter_by(entity_id=str(p.other_uid)).one()
        second.payload = {**second.payload, "key": p.key}
    elif problem == "padded_pending_alias":
        second = CrossStoreOutboxEvent.query.filter_by(entity_id=str(p.other_uid)).one()
        second.entity_type = "ingestion_file_source"
        second.status = "pending"
        second.payload = {
            **second.payload,
            "bucket": f" {BUCKET} ",
            "key": f" {p.key}\t",
        }
    elif problem in {"foreign_receipt", "missing_live_receipt", "wrong_revision"}:
        metadata = dict(p.store.get_info(BUCKET, p.key).metadata)
        if problem == "foreign_receipt":
            foreign = p.store.get_info(BUCKET, p.other_key).metadata
            assert metadata["payload_sha256"] != foreign["payload_sha256"]
            metadata = dict(foreign)
        elif problem == "missing_live_receipt":
            del metadata["payload_sha256"]
        else:
            metadata["source_revision"] = "sha256:" + "0" * 64
        p.store.put(BUCKET, p.key, p.store.get(BUCKET, p.key), metadata=metadata)
    elif problem == "listing_failed":
        monkeypatch.setattr(p.store, "list", Mock(side_effect=OSError("fixture")))
    elif problem == "running":
        job.status = "running"
    db.session.commit()
    with pytest.raises(RetentionDeleteError):
        user_deletion.run_user_deletion(app, p.subject)
    db.session.remove()
    assert db.session.get(User, p.owner) is not None
    assert db.session.get(GatewayAsyncRun, p.uid) is not None
    assert db.session.get(GatewayAsyncRun, p.other_uid) is not None
    assert CrossStoreOutboxEvent.query.count() == 2
    assert p.store.exists(BUCKET, p.key) and p.store.exists(BUCKET, p.other_key)
    assert DataDeletionTombstone.query.filter_by(status="completed").count() == 0


def test_confirmed_retry_after_object_deletion_never_replays_it(
    app, profile, monkeypatch
):
    p = profile
    delete = Mock(wraps=p.store.delete)
    monkeypatch.setattr(p.store, "delete", delete)
    with monkeypatch.context() as interrupted:
        interrupted.setattr(
            user_deletion.PostgreSQLUserDeletionAdapter,
            "delete",
            Mock(side_effect=RuntimeError("fixture")),
        )
        with pytest.raises(RetentionDeleteError, match="incomplete"):
            user_deletion.run_user_deletion(app, p.subject)
    db.session.remove()
    assert db.session.get(GatewayAsyncRun, p.uid) is not None
    assert not p.store.exists(BUCKET, p.key)
    first = DataDeletionTombstone.query.one()
    assert first.status == "partial_failure"
    previous = first.deletion_id
    receipt = user_deletion.run_user_deletion(app, p.subject)
    assert receipt.status == "completed" and receipt.deletion_id == previous
    assert receipt.store_status["minio"]["deleted_count"] == 1
    delete.assert_called_once_with(BUCKET, p.key)
    assert p.store.exists(BUCKET, p.other_key)


def test_missing_delivery_and_receipt_blocks_the_confirmed_request(client, profile):
    p = profile
    for model in (CrossStoreOutboxEvent, CrossStoreMaterializationState):
        model.query.filter_by(entity_id=str(p.uid)).delete()
    db.session.commit()
    response = client.post(PATH, json={"confirm": "DELETE"})
    assert response.status_code == 500
    assert response.get_json()["success"] is False
    db.session.remove()
    assert p.store.exists(BUCKET, p.key)
    assert db.session.get(GatewayAsyncRun, p.uid) is not None
    assert db.session.get(User, p.owner) is not None
    assert CrossStoreOutboxEvent.query.one().entity_id == str(p.other_uid)


def test_listing_omission_is_not_proof_of_removal(app, profile, monkeypatch):
    monkeypatch.setattr(profile.store, "list", Mock(return_value=[]))
    monkeypatch.setattr(profile.store, "get_info", Mock(return_value=None))
    with pytest.raises(RetentionDeleteError, match="inventory_inconsistent"):
        user_deletion.run_user_deletion(app, profile.subject)
    db.session.remove()
    assert profile.store.exists(BUCKET, profile.key)
    assert db.session.get(GatewayAsyncRun, profile.uid) is not None


def test_unavailable_store_cannot_discard_sql_ownership(app, profile, monkeypatch):
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", "local")
    monkeypatch.setattr(
        "backend.storage.connection_manager.get_connection_manager", Mock()
    )
    with pytest.raises(RetentionDeleteError, match="incomplete"):
        user_deletion.run_user_deletion(app, profile.subject)
    db.session.remove()
    assert db.session.get(GatewayAsyncRun, profile.uid) is not None
    assert db.session.get(User, profile.owner) is not None
    assert profile.store.exists(BUCKET, profile.key)
    assert DataDeletionTombstone.query.one().status == "partial_failure"


@pytest.mark.parametrize("status", ["queued", "running", "unknown"])
@pytest.mark.parametrize("driver", ["local", "podman"])
def test_sql_only_unsettled_request_preserves_owner(
    app, profile, monkeypatch, status, driver
):
    monkeypatch.setitem(app.config, "DLE_DATA_PLANE_DRIVER", driver)
    monkeypatch.setattr(
        "backend.storage.connection_manager.get_connection_manager", Mock()
    )
    owner = create_test_user(
        username="pending", email="pending@invalid.example", password=""
    )
    uid = uuid4()
    job = GatewayAsyncRun(
        id=uid,
        request_id="fixture",
        idempotency_key=str(uid),
        request_sha256="a" * 64,
        user_id=owner,
        status=status,
        virtual_model="fixture",
        request_encryption="fixture",
        request_ciphertext="fixture",
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    db.session.add(job)
    db.session.commit()
    assert job.response_storage == "postgresql_ciphertext"
    expected = (
        "incomplete" if driver == "local" else "gateway_result_execution_unsettled"
    )
    with pytest.raises(RetentionDeleteError, match=expected):
        user_deletion.run_user_deletion(app, DeletionSubject("user", str(owner)))
    db.session.remove()
    assert db.session.get(GatewayAsyncRun, uid).status == status
    assert db.session.get(User, owner) is not None
    assert profile.store.exists(BUCKET, profile.key)
    if driver == "local":
        assert DataDeletionTombstone.query.one().status == "partial_failure"
    else:
        assert DataDeletionTombstone.query.count() == 0


@pytest.mark.parametrize(
    "code,status",
    [
        ("AccessDenied", 403),
        ("NoSuchBucket", 404),
        ("NoSuchKey", 500),
        ("NoSuchKey", 404),
    ],
)
def test_managed_absence_requires_explicit_object_not_found(profile, code, status):
    from botocore.exceptions import ClientError
    from backend.storage.object_store import S3Backend

    backend = S3Backend(None, "fixture", "fixture")
    client = Mock()
    backend._client = client
    client.get_paginator.return_value.paginate.return_value = [{}]
    client.get_object.side_effect = ClientError(
        {"Error": {"Code": code}, "ResponseMetadata": {"HTTPStatusCode": status}},
        "GetObject",
    )
    adapter = user_deletion.MinIOUserDeletionAdapter(
        ObjectStore(backend), [BUCKET], session=db.session
    )
    if code == "NoSuchKey" and status == 404:
        assert adapter.remnant_count(profile.subject) == 0
    else:
        with pytest.raises(RetentionDeleteError, match="absence_unverified"):
            adapter.remnant_count(profile.subject)
    client.get_object.assert_called_once_with(Bucket=BUCKET, Key=profile.key)
    client.delete_object.assert_not_called()
    assert db.session.get(GatewayAsyncRun, profile.uid) is not None


def test_parent_failure_rolls_back_children_then_resumes_without_object_replay(
    app, profile, monkeypatch
):
    from sqlalchemy import event

    p = profile
    mutations = []

    def interrupt(connection, cursor, query, params, context, many):
        if query.startswith("DELETE FROM "):
            mutations.append(query.split()[2])
            if mutations[-1] == "users":
                raise RuntimeError("simulated late interruption")

    delete = Mock(wraps=p.store.delete)
    monkeypatch.setattr(p.store, "delete", delete)
    engine = db.engine
    event.listen(engine, "before_cursor_execute", interrupt)
    try:
        with pytest.raises(RetentionDeleteError, match="incomplete"):
            user_deletion.run_user_deletion(app, p.subject)
    finally:
        event.remove(engine, "before_cursor_execute", interrupt)
    assert mutations.index("gateway_async_runs") < mutations.index("users")
    assert mutations.index("external_api_keys") < mutations.index("users")
    db.session.remove()
    assert db.session.get(User, p.owner) is not None
    assert db.session.get(GatewayAsyncRun, p.uid) is not None
    assert db.session.get(ExternalAPIKey, p.token) is not None
    assert CrossStoreOutboxEvent.query.count() == 2
    assert not p.store.exists(BUCKET, p.key)
    assert DataDeletionTombstone.query.one().status == "partial_failure"
    receipt = user_deletion.run_user_deletion(app, p.subject)
    assert receipt.status == "completed" and receipt.attempts == 2
    delete.assert_called_once_with(BUCKET, p.key)
    assert p.store.exists(BUCKET, p.other_key)
