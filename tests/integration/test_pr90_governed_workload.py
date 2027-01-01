"""PER-06. Exercise bounded in-process saturation and recovery."""

import asyncio
from collections import Counter, defaultdict
import ctypes
from functools import partial
import json
from pathlib import Path
from statistics import quantiles
import sys
from threading import Event, Lock
from time import perf_counter
from unittest.mock import Mock

from flask import Flask
from sqlalchemy import event

from backend.celery_app import (
    CELERY_CONFIG_ALLOWLIST,
    extract_celery_config,
    make_celery,
)
from backend.governed_execution import orchestrator
from backend.governed_execution.contracts import EvidenceRecord
from backend.llm_gateway import api, payload_cipher
from backend.llm_gateway.gateway import LLMGateway
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.observability.context import current_correlation_id
from extensions import db
from models import GatewayAsyncRun, LLMProviderUsage, TraceRun, TraceStage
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
    if not seconds:
        return {"n": 0, "p50": 0.0, "p95": 0.0, "p99": 0.0}
    if len(seconds) == 1:
        val = round(seconds[0] * 1000, 2)
        return {"n": 1, "p50": val, "p95": val, "p99": val}
    points = quantiles(seconds, n=100, method="inclusive")
    return {
        "n": len(seconds),
        **{f"p{p}": round(points[p - 1] * 1000, 2) for p in (50, 95, 99)},
    }


def _rss_bytes():
    """Return current and peak RSS in bytes without external dependencies."""
    if sys.platform == "win32":
        import ctypes.wintypes as wintypes

        class _ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.K32GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        kernel32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
        if not kernel32.K32GetProcessMemoryInfo(
            kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        ):
            raise OSError(ctypes.get_last_error(), "K32GetProcessMemoryInfo failed")
        return {
            "current": int(counters.WorkingSetSize),
            "peak": int(counters.PeakWorkingSetSize),
        }

    import resource

    max_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    scale = 1 if sys.platform == "darwin" else 1024
    value = int(max_rss * scale)
    return {"current": value, "peak": value}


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

    sql_lock = Lock()
    sql_query_count = 0

    def count_sql(*_args, **_kwargs):
        nonlocal sql_query_count
        with sql_lock:
            sql_query_count += 1

    monkeypatch.setattr(pool, "connect", checkout)
    event.listen(db.engine, "before_cursor_execute", count_sql)
    rss_before = _rss_bytes()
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
        rss_after = _rss_bytes()
        measured_checkouts = checkouts.copy()
        with sql_lock:
            measured_sql_queries = sql_query_count
    finally:
        event.remove(db.engine, "before_cursor_execute", count_sql)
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

    layer_seconds = defaultdict(list)
    trace_ids = [t.run_id for t in traces]
    for stage in TraceStage.query.filter(TraceStage.run_id.in_(trace_ids)).all():
        if stage.layer_index in range(1, 11) and stage.duration_ms is not None:
            layer_seconds[f"L{stage.layer_index}"].append(stage.duration_ms / 1000.0)
    layer_latency_ms = {
        f"L{idx}": _summarize_ms(layer_seconds[f"L{idx}"])
        for idx in range(1, 11)
        if layer_seconds[f"L{idx}"]
    }
    assert measured_sql_queries > 0
    assert rss_before["current"] > 0
    assert rss_after["current"] > 0

    post_to_readback_summary = _summarize_ms(durations)
    sql_checkout_summary = _summarize_ms(measured_checkouts)
    refusal_summary = _summarize_ms(refused)

    baseline_path = (
        Path(__file__).resolve().parents[1] / "benchmarks" / "perf_baseline.json"
    )
    baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    workload_limits = baseline["pr90_governed_workload"]
    for metric_name, observed in (
        ("post_to_readback_ms", post_to_readback_summary),
        ("sql_checkout_ms", sql_checkout_summary),
        ("refusal_ms", refusal_summary),
    ):
        thresholds = workload_limits[metric_name]["thresholds_ms"]
        for percentile in ("p50", "p95", "p99"):
            assert observed[percentile] <= thresholds[percentile], (
                f"PR90 {metric_name} {percentile} regression: "
                f"{observed[percentile]}ms > {thresholds[percentile]}ms"
            )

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
                "post_to_readback_ms": post_to_readback_summary,
                "post_to_readback_after_drain_ms": _summarize_ms(recovered),
                "executor_wait_ms": _summarize_ms(list(waits.values())),
                "sql_checkout_ms": sql_checkout_summary,
                "sql_query_count": measured_sql_queries,
                "sql_queries_per_answer": round(measured_sql_queries / count, 2),
                "rss_bytes": {
                    "before": rss_before["current"],
                    "after": rss_after["current"],
                    "delta": rss_after["current"] - rss_before["current"],
                    "peak": max(rss_before["peak"], rss_after["peak"]),
                },
                "layer_latency_ms": layer_latency_ms,
                "layers_observed": list(layer_latency_ms.keys()),
                "refusal_ms": refusal_summary,
            },
            sort_keys=True,
        ),
    )


def test_celery_config_excludes_flask_secrets(app, monkeypatch):
    """UP-4.12: Flask secrets must never be copied into celery.conf."""
    # Clear process env override so Celery's broker_url property reflects conf.
    monkeypatch.delenv("CELERY_BROKER_URL", raising=False)
    monkeypatch.delenv("CELERY_RESULT_BACKEND", raising=False)
    secret_values = {
        "SECRET_KEY": "super-secret-flask-key-up412",
        "SQLALCHEMY_DATABASE_URI": "postgresql://user:db-pass-up412@localhost/dle",
        "ENCRYPTION_KEK_SECRET": "kek-secret-up412",
        "OPENAI_API_KEY": "sk-test-secret-up412",
        "DLE_NEO4J_PASSWORD": "test-neo4j-password",
    }

    isolated_app = Flask(__name__)
    isolated_app.config.update(secret_values)
    isolated_app.config.update(
        CELERY_BROKER_URL="memory://",
        CELERY_RESULT_BACKEND="cache+memory://",
        CELERY_TASK_ALWAYS_EAGER=True,
        CELERY_TASK_SERIALIZER="json",
        CELERY_RESULT_SERIALIZER="json",
        CELERY_ACCEPT_CONTENT=["json"],
        CELERY_TIMEZONE="UTC",
        CELERY_ENABLE_UTC=True,
        CELERY_TASK_TRACK_STARTED=True,
        # Explicit lowercase Celery 5 key overrides legacy uppercase key.
        task_track_started=False,
    )

    filtered = extract_celery_config(isolated_app.config)
    assert set(filtered).issubset(CELERY_CONFIG_ALLOWLIST)
    assert all(not key.startswith("CELERY_") for key in filtered)

    celery_instance = make_celery(isolated_app)
    changes = dict(celery_instance.conf.changes)

    for key, value in secret_values.items():
        assert key not in changes
        assert key not in celery_instance.conf
        assert value not in changes.values()

    assert all(not key.startswith("CELERY_") for key in changes)
    assert changes.get("deprecated_settings") in (None, set())
    assert celery_instance.conf.broker_url == "memory://"
    assert celery_instance.conf.result_backend == "cache+memory://"
    assert celery_instance.conf.task_always_eager is True
    assert celery_instance.conf.task_serializer == "json"
    assert celery_instance.conf.result_serializer == "json"
    assert celery_instance.conf.accept_content == ["json"]
    assert celery_instance.conf.timezone == "UTC"
    assert celery_instance.conf.enable_utc is True
    assert celery_instance.conf.task_track_started is False

    app_celery = app.extensions["dle_celery"]
    app_changes = dict(app_celery.conf.changes)
    app_filtered = extract_celery_config(app.config)
    assert set(app_filtered).issubset(CELERY_CONFIG_ALLOWLIST)
    for forbidden_key in (
        "SECRET_KEY",
        "SQLALCHEMY_DATABASE_URI",
        "ENCRYPTION_KEK_SECRET",
        "DLE_NEO4J_PASSWORD",
    ):
        assert forbidden_key not in app_changes
        assert forbidden_key not in app_celery.conf
    assert all(not key.startswith("CELERY_") for key in app_changes)
    assert app_changes.get("deprecated_settings") in (None, set())
