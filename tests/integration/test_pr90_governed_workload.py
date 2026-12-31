"""PER-06. Exercise bounded in-process saturation and recovery."""

import asyncio
from collections import Counter
from functools import partial
import json
from statistics import quantiles
from threading import Event
from time import perf_counter
from unittest.mock import Mock

from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import EvidenceRecord
from backend.llm_gateway import api, payload_cipher
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.observability.context import current_correlation_id
from extensions import db
from models import GatewayAsyncRun, LLMProviderUsage, TraceRun
from tests.conftest import seed_login_session
from tests.governed_execution.test_orchestrator import (
    _DMRF,
    _DSQP,
    _Gateway,
    _TruthCore,
)


_CORPUS = (
    "Summarize the inventory evidence.",
    "Check the reported count against the evidence.",
    "Identify the evidence source.",
    "Describe how the inventory was checked.",
    "Which observations support this count?",
    "What should the reviewer verify?",
)
_WORKERS, _CAPACITY, _WAVES = 2, 4, 3


def _summarize_ms(seconds):
    points = quantiles(seconds, n=100, method="inclusive")
    return {
        "n": len(seconds),
        **{f"p{p}": round(points[p - 1] * 1000, 2) for p in (50, 95, 99)},
    }


def _install_provider(monkeypatch, tmp_path, arrived, release, calls):
    # Real orchestration and SQL writers. No provider, native key, network,
    # corpus search, training or delivery service is needed.
    monkeypatch.setenv("DLE_MEMORY_GRAPH_PATH", str(tmp_path / "memory.json"))
    monkeypatch.setenv("PROVIDER_WEB_SEARCH_ENABLED", "false")
    monkeypatch.setenv("DSQP_DYNAMIC_PERSONAS", "false")
    monkeypatch.delenv("AI_PROVIDER_SPEND_USD_PER_MONTH", raising=False)
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "synthetic-workload-secret")
    monkeypatch.setattr(payload_cipher, "is_available", lambda: False)
    monkeypatch.setattr("backend.websocket.emit_trace_stage_update", Mock())
    monkeypatch.setattr(
        "backend.dataset_exporter.runtime_capture.maybe_stage_training_capture", Mock()
    )
    monkeypatch.setattr(api, "get_offline_queue_enabled", lambda: False)

    def evidence(*args, **kwargs):
        return [
            EvidenceRecord(
                source_id="fixture", citation_label="S1", text="alpha evidence"
            )
        ], []

    monkeypatch.setattr(orchestrator, "retrieve_evidence", evidence)
    monkeypatch.setattr(
        orchestrator,
        "GovernedExecutionOrchestrator",
        partial(
            orchestrator.GovernedExecutionOrchestrator,
            dmrf_factory=lambda **kw: _DMRF(ok=True),
            dsqp_factory=lambda **kw: _DSQP(),
            truthcore=_TruthCore(),
        ),
    )

    class LocalGateway(_Gateway, LLMGateway):
        _record_usage = LLMGateway._record_usage
        _create_trace_run = LLMGateway._create_trace_run

        def __init__(self, db_session):
            super().__init__()
            self.db = db_session

        @staticmethod
        def _provider_timeout_seconds(provider):
            return 45

        async def _direct_llm_call(self, *args, **kwargs):
            key = current_correlation_id()
            calls.append(key)
            arrived[key].set()
            if not await asyncio.to_thread(release[key].wait, 30):
                raise TimeoutError("synthetic dispatch was never released")
            return await super()._direct_llm_call(*args, **kwargs)

    monkeypatch.setattr(api, "LLMGateway", LocalGateway)


def test_governed_queue_recovers_with_one_trace_and_receipt_per_answer(
    app, monkeypatch, tmp_path, record_testsuite_property
):
    # Keep the login cookie but give each request an independent database
    # session, as the local server would. Do not preserve a Flask user object.
    client = app.test_client()
    seed_login_session(
        client, app, username="workload", email="workload@example.invalid"
    )
    monkeypatch.setitem(app.config, "DLE_GATEWAY_JOB_QUEUE_LIMIT", _CAPACITY)
    monkeypatch.setitem(app.config, "DLE_GATEWAY_OBJECT_RESULT_THRESHOLD", 1_048_576)
    arrived, release, calls = {}, {}, []
    _install_provider(monkeypatch, tmp_path, arrived, release, calls)

    futures, waits = {}, {}
    submitted, results = {}, {}
    refused, recovered = [], []
    runner = GatewayJobRunner(app, max_workers=_WORKERS)
    monkeypatch.setitem(app.extensions, "dle_gateway_job_runner", runner)
    enqueue = runner._executor.submit

    def observe(work, job_id):
        enqueued = perf_counter()

        def run():
            waits[job_id] = perf_counter() - enqueued
            return work(job_id)

        future = enqueue(run)
        futures[job_id] = future
        return future

    monkeypatch.setattr(runner._executor, "submit", observe)

    def post(key, message, *, full=False):
        body = {
            "request_id": key,
            "idempotency_key": key,
            "virtual_model": "dle-standard",
            "messages": [{"role": "user", "content": message}],
            "max_tokens": 128,
        }
        start = perf_counter()
        with (
            app.app_context(),
            client.post("/api/v1/gateway/runs", json=body) as response,
        ):
            data = response.get_json()
            if full:
                refused.append(perf_counter() - start)
                assert (
                    response.status_code == 429
                    and data["code"] == "CLIENT_JOB_QUEUE_FULL"
                )
                assert int(response.headers["Retry-After"]) > 0
            else:
                assert response.status_code == 202, data
                assert "Idempotent-Replay" not in response.headers
                submitted[key] = start
                results[key] = data

    def finish(key):
        release[key].set()
        job = results[key]
        futures[job["job_id"]].result(timeout=30)
        with app.app_context(), client.get(job["result_url"]) as response:
            body = response.get_json()
            assert response.status_code == 200, body
            assert body["request_id"] == key
            assert body["response"] == "Answer from alpha evidence [S1]"
            assert body["job"]["status"] == "completed"
            assert body["job"]["attempt_count"] == 1
            assert body["run_id"] == body["job"]["run_id"]
        return perf_counter() - submitted[key]

    durations = []
    db.session.remove()
    pool = db.engine.pool
    baseline = pool.checkedout()
    connect = pool.connect
    checkouts = []

    def checkout(*args, **kwargs):
        # Includes connection creation, validation and any time in the pool queue.
        before = perf_counter()
        connection = connect(*args, **kwargs)
        checkouts.append(perf_counter() - before)
        return connection

    monkeypatch.setattr(pool, "connect", checkout)
    start = perf_counter()
    try:
        for wave in range(_WAVES):
            batch = {
                f"fixture-batch-{wave}-{i}": text for i, text in enumerate(_CORPUS)
            }
            keys = list(batch)
            for key in keys:
                arrived[key], release[key] = Event(), Event()

            # One submitter, two active providers and two waiting jobs.
            # Events set the load shape. Timeouts only guard against deadlocks.
            for key in keys[:_WORKERS]:
                post(key, batch[key])
                assert arrived[key].wait(30)
            for key in keys[_WORKERS:_CAPACITY]:
                post(key, batch[key])
            for key in keys[_CAPACITY:]:
                post(key, batch[key], full=True)
            active = GatewayAsyncRun.query.filter(
                GatewayAsyncRun.status.in_(("running", "queued"))
            ).all()
            assert {job.request_id: job.status for job in active} == {
                key: "running" if i < _WORKERS else "queued"
                for i, key in enumerate(keys[:_CAPACITY])
            }
            assert (
                LLMProviderUsage.query.filter_by(status="reserved").count() == _WORKERS
            )
            db.session.remove()

            for i, key in enumerate(keys[:_CAPACITY]):
                durations.append(finish(key))
                if i + _WORKERS < _CAPACITY:
                    assert arrived[keys[i + _WORKERS]].wait(30)

            # Use the same refused inputs immediately after drain to check
            # readmission independently of any client retry schedule.
            for key in keys[_CAPACITY:]:
                post(key, batch[key])
                assert arrived[key].wait(30)
            for key in keys[_CAPACITY:]:
                recovered.append(finish(key))
                durations.append(recovered[-1])
        elapsed = perf_counter() - start
        measured_checkouts = checkouts.copy()
    finally:
        for gate in release.values():
            gate.set()
        db.session.remove()
        runner.stop()

    assert pool.checkedout() == baseline
    assert Counter(calls) == Counter(submitted.keys())
    count = _WAVES * len(_CORPUS)
    assert len(durations) == len(waits) == len(calls) == count
    assert len(refused) == len(recovered) == _WAVES * (len(_CORPUS) - _CAPACITY)
    jobs = GatewayAsyncRun.query.all()
    assert len(jobs) == len({job.run_id for job in jobs}) == count
    runs = {job.run_id for job in jobs}
    traces = TraceRun.query.all()
    receipts = LLMProviderUsage.query.all()
    assert len(traces) == len(receipts) == count
    assert {str(t.run_id) for t in traces if t.status == "completed"} == runs
    assert {t.correlation_id: str(t.run_id) for t in traces} == {
        j.request_id: j.run_id for j in jobs
    }
    assert {
        str(r.run_id) for r in receipts if r.success and r.status == "completed"
    } == runs

    record_testsuite_property(
        "pr90_per06_governed_fixture",
        json.dumps(
            {
                "waves": _WAVES,
                "workers": _WORKERS,
                "active_limit": _CAPACITY,
                "elapsed_seconds": round(elapsed, 3),
                "answers_per_second": round(count / elapsed, 2),
                "first_answer_ms": round(1000 * durations[0], 2),
                "post_to_readback_ms": _summarize_ms(durations),
                "post_to_readback_after_drain_ms": _summarize_ms(recovered),
                "executor_wait_ms": _summarize_ms(list(waits.values())),
                "sql_checkout_ms": _summarize_ms(measured_checkouts),
                "refusal_ms": _summarize_ms(refused),
            },
            sort_keys=True,
        ),
    )
