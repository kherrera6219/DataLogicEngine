"""ARC-04. SQL evidence access must release the writer before usage admission."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import SingletonThreadPool, StaticPool

from backend.governed_execution.retrieval import retrieve_evidence
from extensions import db
from models import IngestionFile, IngestionJob, LLMProviderUsage, User
from tests.conftest import create_test_user
from tests.governed_execution.test_orchestrator import _orchestrator
from tests.governed_execution.test_phase9_retrieval_authority import (
    IngestionRag,
    _authority,
)
from tests.governed_execution.test_pr90_decision_order import (
    _ObservedGateway,
    _standard,
)
from tests.governed_execution.test_stage3_interruption import _reserve


def _retrieve(item, trace_id, owner=None, tenant=None):
    request = _standard(_trace_id=trace_id, tenant_id=tenant)
    request.user_id = owner
    request.constraints["use_graph_context"] = False
    return retrieve_evidence(request, "policy", rag_service=IngestionRag(item))


@pytest.mark.asyncio
async def test_durable_access_and_budget_hold_precede_dispatch(
    app, tmp_path, monkeypatch
):
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(tmp_path / "memory.json"))
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", Mock()
    )
    owner = create_test_user(password=None)
    job, source, _, item = _authority(app, "alpha evidence")
    job.user_id = owner
    source_id = source.id
    db.session.commit()
    at_dispatch = []

    class Metered(_ObservedGateway):
        async def _direct_llm_call(self, *args, **kwargs):
            with Session(db.engine) as reader:
                file = reader.get(IngestionFile, source_id)
                at_dispatch.append(
                    (file.last_retrieval_trace_id, file.last_retrieved_at)
                )
            return await super()._direct_llm_call(*args, **kwargs)

    gateway = Metered()
    runner = _orchestrator(gateway)
    runner.rag_service = IngestionRag(item)
    request = _standard(use_rag=True)
    request.user_id = owner
    request.constraints["use_graph_context"] = False
    result = await runner.execute(request)
    assert result.ok and gateway.provider_calls == 1, result.failure
    assert [row.source_id for row in result.evidence] == [item["id"]]
    assert "dispatch:reserved" in gateway.events
    [(trace_id, accessed_at)] = at_dispatch
    assert trace_id == result.trace_id and accessed_at is not None
    with Session(db.engine) as reader:
        receipt = reader.query(LLMProviderUsage).one()
        assert (receipt.run_id, receipt.user_id) == (UUID(trace_id), owner)
        assert receipt.status == "completed" and receipt.success
        assert (receipt.tokens_in, receipt.tokens_out) == (10, 5)


def test_access_does_not_flush_or_commit_caller_work(app):
    _, source, _, item = _authority(app)
    source_id = source.id
    pending = User(username="unrelated", _email="unrelated@example.invalid")
    db.session.add(pending)
    trace_id = str(uuid4())
    evidence, warnings = _retrieve(item, trace_id)
    assert evidence and not warnings
    assert pending in db.session.new
    db.session.rollback()
    with Session(db.engine) as reader:
        assert reader.query(User).filter_by(username="unrelated").count() == 0
        assert reader.get(IngestionFile, source_id).last_retrieval_trace_id == trace_id


@pytest.mark.parametrize("pool", [StaticPool, SingletonThreadPool])
@pytest.mark.parametrize("external", [False, True])
def test_shared_sqlite_connection_never_commits_an_active_caller(
    app, monkeypatch, pool, external
):
    db.session.remove()
    engine = create_engine("sqlite://", poolclass=pool)
    with monkeypatch.context() as patch:
        patch.setitem(db.engines, None, engine)
        try:
            db.create_all()
            _, source, _, item = _authority(app)
            source_id = source.id
            db.session.remove()
            with Session(engine) if external else db.session() as writer:
                writer.add(User(username="pending", _email="pending@example.invalid"))
                writer.flush()
                evidence, warnings = _retrieve(item, str(uuid4()))
                assert not evidence
                assert warnings == [
                    f"ingestion_source_rejected:{item['id']}:postgresql_authority_unavailable"
                ]
                if external:
                    assert not db.session().in_transaction()
                assert writer.query(User).filter_by(username="pending").count() == 1
                writer.rollback()
                assert writer.query(User).filter_by(username="pending").count() == 0
                assert writer.get(IngestionFile, source_id).last_retrieved_at is None
            evidence, warnings = _retrieve(item, str(uuid4()))
            assert evidence and not warnings
        finally:
            db.session.remove()
            engine.dispose()


def test_owner_or_tenant_change_does_not_overwrite_the_last_authorized_access(app):
    owner = create_test_user(password=None)
    job, source, _, item = _authority(app)
    job_id, source_id = job.id, source.id
    trace_id = str(uuid4())
    evidence, warnings = _retrieve(item, trace_id, owner, "original")
    assert evidence and not warnings
    with Session(db.engine) as writer, writer.begin():
        row = writer.get(IngestionJob, job_id)
        row.user_id = owner
        row.tenant_id = "restricted"
    for user, tenant, reason in (
        (None, "restricted", "owner_permission_denied"),
        (owner, "original", "tenant_permission_denied"),
    ):
        evidence, warnings = _retrieve(item, str(uuid4()), user, tenant)
        assert not evidence
        assert warnings == [f"ingestion_source_rejected:{item['id']}:{reason}"]
    with Session(db.engine) as reader:
        assert reader.get(IngestionFile, source_id).last_retrieval_trace_id == trace_id


def test_access_write_failure_rejects_evidence_without_poisoning_the_caller(app):
    _, source, _, item = _authority(app)
    source_id = source.id

    def fail_write(*_args):
        raise OSError("private storage path")

    event.listen(IngestionFile, "before_update", fail_write)
    try:
        evidence, warnings = _retrieve(item, str(uuid4()))
    finally:
        event.remove(IngestionFile, "before_update", fail_write)
    assert not evidence
    assert warnings == [
        f"ingestion_source_rejected:{item['id']}:postgresql_authority_unavailable"
    ]
    db.session.expire_all()
    assert db.session.get(IngestionFile, source_id).last_retrieved_at is None


def test_parallel_retrieval_preserves_the_last_budget_slot(app, monkeypatch):
    monkeypatch.setenv("AI_PROVIDER_CALLS_PER_SESSION", "1")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    _, _, _, item = _authority(app)
    ready = Barrier(2)

    def compete():
        with app.app_context():
            evidence, warnings = _retrieve(item, str(uuid4()))
            assert evidence and not warnings
            ready.wait(timeout=10)
            return _reserve(db.session)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(compete) for _ in range(2)]
        outcomes = [future.result(timeout=20) for future in futures]
    assert sorted(result.code for result, _ in outcomes) == [
        "BUDGET_OK",
        "SESSION_CALLS_HARD_LIMIT",
    ]
    with Session(db.engine) as reader:
        hold = reader.query(LLMProviderUsage).one()
        assert hold.status == "reserved" and not hold.success
        assert [ids for result, ids in outcomes if result.allowed] == [[hold.id]]
