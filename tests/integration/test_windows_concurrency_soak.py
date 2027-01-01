"""UP-7.11: Windows concurrency, cancellation, isolation, and soak ratchet tests."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import gc
import threading
import time
from typing import cast

from flask import Flask
import pytest

from backend.governed_execution.cancellation import CANCELLATION_REGISTRY
from backend.llm_gateway.api import BoundedPrincipalTTLCache
from backend.llm_gateway.job_coordination import (
    GatewayJobCoordinatorUnavailable,
    LeaseRenewalHeartbeat,
    RedisGatewayJobCoordinator,
)
from backend.middleware.resource_governor import configure_resource_governor
from backend.observability.context import (
    bound_observation_context,
    current_correlation_id,
    current_job_id,
    current_run_id,
)
from backend.observability.soak import (
    EventLoopLagWatchdog,
    SoakProfile,
    collect_resource_sample,
    evaluate_soak,
)


def _make_failing_app():
    app = Flask(__name__)
    app.config["TESTING"] = False
    governor = configure_resource_governor(app)
    governor.enabled = True
    governor.default_limit = 64

    @app.get("/api/v1/fail-storm")
    def fail_storm():
        raise RuntimeError("synthetic storm failure")

    return app, governor


def test_1000_failing_requests_storm_leaves_inflight_zero():
    app, governor = _make_failing_app()
    total_requests = 1000
    statuses: list[int] = []
    status_lock = threading.Lock()

    def send_one(idx: int) -> None:
        with app.test_client() as client:
            response = client.get(
                "/api/v1/fail-storm",
                headers={"X-API-Key": f"storm-key-{idx % 20}"},
            )
            with status_lock:
                statuses.append(response.status_code)

    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(send_one, idx) for idx in range(total_requests)]
        for future in futures:
            future.result(timeout=30)

    assert len(statuses) == total_requests
    assert all(code in {429, 500} for code in statuses)
    with governor._lock:
        assert sum(governor._inflight.values()) == 0
        assert dict(governor._inflight) == {}


@pytest.mark.asyncio
async def test_mid_flight_abort_and_lease_loss_cancellation_storm_zero_zombies():
    storm_size = 40
    half = storm_size // 2
    lease_threads_before = {
        t.name for t in threading.enumerate() if t.name.startswith("dle-job-lease-")
    }
    aborted: list[str] = []
    heartbeats: list[LeaseRenewalHeartbeat] = []

    class _FakeCoordinator:
        def __init__(self, mode: str) -> None:
            self._mode = mode

        def renew(self, _job_id: str, *, worker_id: str, lease_seconds: int) -> bool:
            if self._mode == "unavailable":
                raise GatewayJobCoordinatorUnavailable("simulated outage")
            return False

    async def worker(idx: int) -> str:
        req_id = f"storm-req-{idx}"
        trace_id = f"storm-trace-{idx}"
        entry = CANCELLATION_REGISTRY.register(req_id, trace_id)
        try:
            await entry.event.wait()
            aborted.append(req_id)
            return "cancelled"
        finally:
            CANCELLATION_REGISTRY.unregister(entry)

    tasks = [asyncio.create_task(worker(i)) for i in range(storm_size)]
    await asyncio.sleep(0.01)

    for i in range(half):
        assert CANCELLATION_REGISTRY.cancel(f"storm-req-{i}") is True

    for i in range(half, storm_size):
        req_id = f"storm-req-{i}"
        mode = "cas_mismatch" if i % 2 == 0 else "unavailable"
        coordinator = cast(RedisGatewayJobCoordinator, _FakeCoordinator(mode))
        hb = LeaseRenewalHeartbeat(
            coordinator,
            job_id=req_id,
            worker_id=f"worker-{i}",
            lease_seconds=10,
            interval_seconds=0.01,
            on_lease_lost=lambda rid=req_id: CANCELLATION_REGISTRY.cancel(rid),
        ).start()
        heartbeats.append(hb)

    results = await asyncio.wait_for(asyncio.gather(*tasks), timeout=10.0)
    for hb in heartbeats:
        hb.stop(timeout=5.0)
        assert hb.lost.is_set()
        assert hb._thread is None

    assert results == ["cancelled"] * storm_size
    assert len(aborted) == storm_size
    with CANCELLATION_REGISTRY._lock:
        assert CANCELLATION_REGISTRY._entries == {}

    lease_threads_after = {
        t.name for t in threading.enumerate() if t.name.startswith("dle-job-lease-")
    }
    assert lease_threads_after - lease_threads_before == set()

    current = asyncio.current_task()
    leftover = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    assert leftover == []


@pytest.mark.asyncio
async def test_200_concurrent_requests_contextvar_isolation_zero_bleeds():
    concurrency = 200
    cache = BoundedPrincipalTTLCache(max_entries=256, ttl_seconds=30.0)
    bleeds: list[str] = []

    async def handle(idx: int) -> None:
        corr = f"corr-{idx:04d}"
        run = f"run-{idx:04d}"
        job = f"job-{idx:04d}"
        principal = f"principal-{idx:04d}"
        with bound_observation_context(corr, run_id=run, job_id=job):
            cache.set(principal, "token", f"val-{idx:04d}")
            for step in range(4):
                if (
                    current_correlation_id() != corr
                    or current_run_id() != run
                    or current_job_id() != job
                ):
                    bleeds.append(f"{idx}:step={step}:ctx")
                if cache.get(principal, "token") != f"val-{idx:04d}":
                    bleeds.append(f"{idx}:step={step}:cache")
                await asyncio.sleep(0.001 * ((idx + step) % 3))

    await asyncio.gather(*(handle(i) for i in range(concurrency)))

    assert bleeds == []
    assert cache.size() <= 256
    assert current_correlation_id() == "startup"
    assert current_run_id() is None
    assert current_job_id() is None


@pytest.mark.asyncio
async def test_post_warmup_rss_and_handle_soak_ratchet(tmp_path):
    app, governor = _make_failing_app()
    cache = BoundedPrincipalTTLCache(max_entries=128, ttl_seconds=10.0)

    async def run_batch(iterations: int, offset: int) -> None:
        for i in range(iterations):
            idx = offset + i
            with bound_observation_context(f"soak-{idx}", run_id=f"r-{idx}"):
                cache.set(f"p-{idx % 16}", "k", f"v-{idx}")
                with app.test_client() as client:
                    response = client.get(
                        "/api/v1/fail-storm",
                        headers={"X-API-Key": f"soak-key-{idx % 8}"},
                    )
                    assert response.status_code in {429, 500}
            if i % 10 == 0:
                await asyncio.sleep(0.0)

    # Warmup to stabilize allocator pools before ratcheting.
    await run_batch(40, 0)
    gc.collect()
    started = time.monotonic()
    baseline_sample = collect_resource_sample(tmp_path)
    baseline_sample["elapsed_seconds"] = 0.0

    async with EventLoopLagWatchdog(threshold_ms=50.0, interval_seconds=0.02) as wd:
        await run_batch(200, 1000)

    gc.collect()
    end_sample = collect_resource_sample(tmp_path)
    elapsed = max(0.001, time.monotonic() - started)
    end_sample["elapsed_seconds"] = elapsed

    profile = SoakProfile(
        name="windows_concurrency_ratchet",
        required_duration_seconds=0,
        sample_interval_seconds=1,
        max_rss_growth_bytes=64 * 1024 * 1024,
        max_thread_growth=4,
        max_handle_growth=64,
        max_child_process_growth=0,
        max_log_growth_bytes=16 * 1024 * 1024,
    )
    report = evaluate_soak(
        profile,
        [baseline_sample, end_sample],
        observed_duration_seconds=elapsed,
        installed_application=False,
    )
    assert report["checks"]["sample_integrity"]["passed"] is True
    assert report["checks"]["rss_bytes_growth"]["passed"] is True, report["checks"]
    assert report["checks"]["thread_count_growth"]["passed"] is True, report["checks"]
    assert report["checks"]["handle_count_growth"]["passed"] is True, report["checks"]
    assert report["checks"]["child_process_count_growth"]["passed"] is True, report[
        "checks"
    ]
    with governor._lock:
        assert sum(governor._inflight.values()) == 0
    assert cache.size() <= 128
    assert wd._task is None
    assert wd.snapshot()["sample_count"] >= 1
    current = asyncio.current_task()
    leftover = [t for t in asyncio.all_tasks() if t is not current and not t.done()]
    assert leftover == []
