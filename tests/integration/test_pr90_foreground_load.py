"""PER-01 / CON-05. Exercise foreground delivery and job pressure offline."""

import asyncio
from statistics import quantiles
from threading import Event, current_thread
from time import perf_counter
from unittest.mock import Mock
from uuid import uuid4

from sqlalchemy import event

from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.llm_gateway import api
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.storage import materialization_dispatcher as delivery
from backend.storage.outbox import CrossStoreOutbox
from extensions import db
from models import GatewayAsyncRun, IngestionChunk, IngestionFile, IngestionJob


DESTINATIONS = {"chroma": "upsert_knowledge_node", "neo4j": "merge_knowledge_node"}


def _enqueue(chunk, *, delivered):
    outbox = CrossStoreOutbox(db.session)
    for target, operation in DESTINATIONS.items():
        item = outbox.enqueue(
            entity_type="knowledge_graph_node",
            entity_id=chunk.node_uid,
            destination=target,
            operation=operation,
            schema_version="knowledge-node.v1",
            source_revision=chunk.source_revision,
            payload={"node_uid": chunk.node_uid},
            correlation_id=str(chunk.job_id),
        )
        if delivered:
            outbox.mark_succeeded(item, observed_revision=chunk.source_revision)


def _completed_job():
    job = IngestionJob(
        id=uuid4(),
        source_path="fixture",
        source_digest="a" * 64,
        chunk_size=50,
        max_file_bytes=1000,
        max_total_bytes=1000,
        max_files=1,
        status="completed",
        chunks_created=1,
        chunks_indexed=1,
    )
    db.session.add(job)
    db.session.flush()
    source = IngestionFile(
        job_id=job.id,
        relative_path="fixture",
        source_path="fixture",
        status="ready",
        object_bucket="original",
        object_key=str(job.id),
        object_status="ready",
        normalized_object_bucket="text",
        normalized_object_key=str(job.id),
        normalized_object_status="ready",
    )
    db.session.add(source)
    db.session.flush()
    chunk = IngestionChunk(
        job_id=job.id,
        file_id=source.id,
        node_uid=str(job.id),
        content_sha256="a" * 64,
        chunk_sha256="a" * 64,
        chunk_index=0,
        chunk_count=1,
        source_revision="initial",
        materialization_state="ready",
    )
    db.session.add(chunk)
    _enqueue(chunk, delivered=True)
    return job.id


def _p95_ms(values):
    return round(1000 * quantiles(values, n=20, method="inclusive")[-1], 2)


def test_delivery_work_stays_fixed_with_tenfold_completed_history(app, monkeypatch):
    # Keep the separate periodic background sweep outside the foreground sample.
    monkeypatch.setattr(delivery, "monotonic", lambda: 0.0)
    worker = delivery.CrossStoreMaterializationWorker(app, batch_size=2)
    active = _completed_job()
    sql_counts = set()
    durations, lags = [], []

    def acknowledge(item):
        lags.append(perf_counter() - committed)
        return item.source_revision

    monkeypatch.setattr(
        delivery,
        "default_delivery_handlers",
        lambda: dict.fromkeys(DESTINATIONS, acknowledge),
    )
    engine = db.engine
    for history, extra in [(20, 20), (200, 180)]:
        for _ in range(extra):
            _completed_job()
        db.session.commit()
        durations.clear()
        lags.clear()
        for sample in range(20):
            job = db.session.get(IngestionJob, active)
            chunk = IngestionChunk.query.filter_by(job_id=active).one()
            job.status = "materialization_pending"
            job.materializations_pending = 2
            job.chunks_indexed = 0
            chunk.source_revision = f"{history}-{sample}"
            chunk.materialization_state = "pending"
            _enqueue(chunk, delivered=False)
            db.session.commit()
            committed = perf_counter()
            db.session.remove()

            statements, loaded = [], []

            def count_sql(*args, _statements=statements):
                _statements.append(1)

            def track_job(session, row, _loaded=loaded):
                if isinstance(row, IngestionJob):
                    _loaded.append(row.id)

            session = db.session()
            event.listen(engine, "before_cursor_execute", count_sql)
            event.listen(session, "loaded_as_persistent", track_job)
            try:
                start = perf_counter()
                worker._run_cycle(session)
                durations.append(perf_counter() - start)
            finally:
                event.remove(session, "loaded_as_persistent", track_job)
                event.remove(engine, "before_cursor_execute", count_sql)
                db.session.remove()
            assert loaded == [active]
            sql_counts.add(len(statements))
            saved = db.session.get(IngestionJob, active)
            assert saved.status == "completed" and saved.chunks_indexed == 1
            assert saved.materializations_pending == 0
        assert len(lags) == 40
        assert IngestionJob.query.filter_by(status="completed").count() == history + 1
        print(
            f"history={history} cycles={len(durations)} SQL/cycle={sql_counts} "
            f"p95_cycle_ms={_p95_ms(durations)} p95_commit_to_handler_ms={_p95_ms(lags)}"
        )
    assert len(sql_counts) == 1 and 0 not in sql_counts


def test_job_pressure_preserves_replay_readiness_cancellation_and_shutdown(
    app, authenticated_client, monkeypatch
):
    monkeypatch.setitem(app.config, "DLE_GATEWAY_JOB_QUEUE_LIMIT", 2)
    entered = Event()
    cancelled = Event()
    calls = []
    url = "/api/v1/gateway/runs"

    async def slow_provider(payload, **kwargs):
        request_id = payload["request_id"]
        calls.append((request_id, current_thread()))
        entry = CANCELLATION_REGISTRY.register(request_id, str(uuid4()))
        try:
            entered.set()
            await asyncio.wait_for(entry.event.wait(), timeout=30)
            cancelled.set()
            return {"code": "REQUEST_CANCELLED"}, 409
        finally:
            CANCELLATION_REGISTRY.unregister(entry)

    def submit(name):
        payload = {
            "request_id": name,
            "idempotency_key": name,
            "virtual_model": "dle-standard",
            "messages": [{"role": "user", "content": "fixture"}],
        }
        with authenticated_client.post(url, json=payload) as reply:
            return reply.status_code, reply.get_json(), reply.headers

    monkeypatch.setattr(api, "execute_gateway_job_payload", slow_provider)
    runner = GatewayJobRunner(app, max_workers=1)
    dispatch = Mock(wraps=runner._executor.submit)
    monkeypatch.setattr(runner._executor, "submit", dispatch)
    monkeypatch.setitem(app.extensions, "dle_gateway_job_runner", runner)
    db.session.remove()
    pool = db.engine.pool
    baseline = pool.checkedout()
    try:
        runner.start()
        status, first, _ = submit("fixture-running")
        assert status == 202 and entered.wait(timeout=15)
        status, second, _ = submit("fixture-queued")
        assert status == 202 and second["status"] == "queued"
        refused = []
        for index in range(20):
            start = perf_counter()
            status, body, headers = submit(f"fixture-refused-{index}")
            refused.append(perf_counter() - start)
            assert status == 429 and body["code"] == "CLIENT_JOB_QUEUE_FULL"
            assert body["error"] and int(headers["Retry-After"]) > 0
        status, replay, headers = submit("fixture-running")
        assert status == 202 and headers["Idempotent-Replay"] == "true"
        assert replay["job_id"] == first["job_id"] and replay["status"] == "running"
        with authenticated_client.get("/ready") as ready:
            assert ready.status_code == 200
        with authenticated_client.post(second["cancel_url"]) as result:
            assert (
                result.status_code == 202 and result.get_json()["status"] == "cancelled"
            )
        status, replacement, _ = submit("fixture-refused-0")
        assert status == 202 and replacement["status"] == "queued"
        with authenticated_client.post(replacement["cancel_url"]) as result:
            assert (
                result.status_code == 202 and result.get_json()["status"] == "cancelled"
            )
        # The provider remains blocked. SQL accepted the replacement, but
        # the cancelled work item has not yet drained from the executor.
        assert dispatch.call_count == 2
        assert not cancelled.is_set()
    finally:
        db.session.remove()
        runner.stop()

    assert cancelled.is_set()
    assert len(calls) == 1 and calls[0][0] == "fixture-running"
    assert not calls[0][1].is_alive()
    assert pool.checkedout() == baseline
    jobs = GatewayAsyncRun.query.all()
    assert len(jobs) == 3 and all(job.status == "cancelled" for job in jobs)
    assert sorted(job.attempt_count for job in jobs) == [0, 0, 1]
    print(
        f"refusals={len(refused)} p95_refusal_ms={_p95_ms(refused)} SQL_leases={baseline}"
    )
