"""Prove retry after abrupt interruption without persisting subject identifiers."""

import json
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from backend.storage.retention import (
    DeleteResult,
    DeletionSubject,
    RetentionDeleteCoordinator,
    RetentionDeleteError,
)
from backend.storage.user_deletion import (
    REQUIRED_DELETE_STORES,
    MinIOUserDeletionAdapter,
    PostgreSQLUserDeletionAdapter,
)
from extensions import db
from models import DataDeletionTombstone, User
from tests.conftest import create_test_user


class Interrupted(BaseException):
    """Simulate process death before a delivery receipt can be written."""


class Store:
    def __init__(self):
        self.values = {"fixture-owner", "other-owner"}
        self.interrupt = False
        self.writes = 0

    def delete(self, subject):
        self.writes += 1
        self.values.remove(subject.subject_id)
        if self.interrupt:
            raise Interrupted
        return DeleteResult(1)

    def remnant_count(self, subject):
        return int(subject.subject_id in self.values)


def coordinator(stores):
    return RetentionDeleteCoordinator(
        session=db.session,
        adapters=stores,
        required_stores=tuple(stores),
        digest_key="disposable-receipt-key",
    )


@pytest.mark.parametrize("interrupted_store", REQUIRED_DELETE_STORES)
def test_resume_after_each_store_without_repeating_completed_deletes(
    app, interrupted_store
):
    stores = {name: Store() for name in REQUIRED_DELETE_STORES}
    stores[interrupted_store].interrupt = True
    subject = DeletionSubject("user", "fixture-owner")
    with pytest.raises(Interrupted):
        coordinator(stores).run(subject)
    db.session.remove()
    pending = DataDeletionTombstone.query.one()
    deletion_id = pending.deletion_id
    assert pending.status == "processing"
    assert pending.safe_reason == "deletion_reconciliation_required"
    assert pending.store_status[interrupted_store]["status"] == "processing"
    assert (
        "fixture-owner" not in json.dumps(pending.store_status) + pending.subject_digest
    )
    stores[interrupted_store].interrupt = False
    db.session.remove()
    done = coordinator(stores).run(subject)
    assert done.attempts == 2 and done.deletion_id == deletion_id
    assert done.status == "completed" and done.safe_reason is None
    assert DataDeletionTombstone.query.count() == 1
    assert all(s.values == {"other-owner"} and s.writes == 1 for s in stores.values())


def test_failed_sql_adapter_rolls_back_before_persisting_failure(app):
    owner = create_test_user()
    subject = DeletionSubject("user", str(owner))

    class FailingSQL(PostgreSQLUserDeletionAdapter):
        def delete(self, subject):
            super().delete(subject)
            raise RuntimeError("sensitive details")

    with pytest.raises(RetentionDeleteError, match="cross_store_deletion_incomplete"):
        coordinator({"postgresql": FailingSQL(db.session, db.metadata)}).run(subject)
    db.session.remove()
    assert db.session.get(User, owner) is not None
    failed = DataDeletionTombstone.query.one()
    assert failed.status == "partial_failure"
    assert "sensitive details" not in json.dumps(failed.store_status)
    retry = coordinator(
        {"postgresql": PostgreSQLUserDeletionAdapter(db.session, db.metadata)}
    )
    done = retry.run(subject)
    assert done.attempts == 2 and done.status == "completed"
    db.session.remove()
    assert db.session.get(User, owner) is None
    assert DataDeletionTombstone.query.one().status == "completed"


def test_unreadable_owner_metadata_never_counts_as_verified_empty():
    store = Mock()
    store.list.return_value = [SimpleNamespace(key="opaque-key")]
    store.get_info.return_value = None
    adapter = MinIOUserDeletionAdapter(store, ["objects"])
    with pytest.raises(
        RetentionDeleteError, match="object_deletion_metadata_unavailable"
    ):
        adapter.remnant_count(DeletionSubject("user", "fixture-owner"))
    store.delete.assert_not_called()
