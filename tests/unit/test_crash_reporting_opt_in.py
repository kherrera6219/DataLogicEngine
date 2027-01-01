import threading

from backend.dmrf.observability import DMRFObservability
from backend.observability.crash_reporting import (
    capture_exception_with_fallback,
    crash_reporting_prometheus_lines,
    crash_reporting_state,
    initialize_crash_reporting,
)


def test_external_crash_reporting_requires_explicit_opt_in():
    state = initialize_crash_reporting(
        enabled=False,
        dsn="https://public@example.invalid/1",
        environment="testing",
        release="test",
    )

    assert state["initialized"] is True
    assert state["enabled"] is False
    assert state["provider"] == "none"
    assert state["init_error"] == "external_telemetry_opt_in_required"


def test_local_crash_ids_need_no_external_provider():
    state = initialize_crash_reporting(
        enabled=False,
        dsn=None,
        environment="testing",
        release="test",
    )

    assert state["enabled"] is False
    assert state["provider"] == "none"
    assert state["init_error"] is None


def test_capture_exception_with_fallback_counters_are_thread_safe():
    before = crash_reporting_state()
    workers = 8
    per_worker = 50
    barrier = threading.Barrier(workers)
    ids: list[str] = []
    ids_lock = threading.Lock()

    def _run() -> None:
        barrier.wait()
        local_ids = [
            capture_exception_with_fallback(RuntimeError("boom"))
            for _ in range(per_worker)
        ]
        with ids_lock:
            ids.extend(local_ids)

    threads = [threading.Thread(target=_run) for _ in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    after = crash_reporting_state()
    expected = workers * per_worker
    assert len(ids) == expected
    assert len(set(ids)) == expected
    assert all(crash_id.startswith("crash_") for crash_id in ids)
    assert after["captured_total"] - before["captured_total"] == expected
    assert after["fallback_total"] - before["fallback_total"] == expected

    metrics = "\n".join(crash_reporting_prometheus_lines())
    assert f"datalogicengine_crash_events_captured_total {after['captured_total']}" in (
        metrics
    )
    assert f"datalogicengine_crash_events_fallback_total {after['fallback_total']}" in (
        metrics
    )


def test_dmrf_observability_concurrent_record_and_snapshot_safety():
    obs = DMRFObservability()
    workers = 8
    per_worker = 50
    stop_reader = threading.Event()
    reader_errors: list[Exception] = []
    barrier = threading.Barrier(workers)

    def _writer(idx: int) -> None:
        barrier.wait()
        for step in range(per_worker):
            obs.record(
                tier=f"tier-{idx % 3}",
                frost_depth=step,
                run_id=f"run-{idx}-{step}",
            )

    def _reader() -> None:
        try:
            while not stop_reader.is_set():
                snap = obs.status()
                if "tier_counts" in snap:
                    snap["tier_counts"]["mutated"] = 999
                lines = obs.prometheus_lines()
                assert any(
                    line.startswith("datalogicengine_dmrf_frost_depth ")
                    for line in lines
                )
        except Exception as exc:
            reader_errors.append(exc)

    reader = threading.Thread(target=_reader)
    reader.start()
    writers = [threading.Thread(target=_writer, args=(i,)) for i in range(workers)]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    stop_reader.set()
    reader.join()

    assert reader_errors == []
    final = obs.status()
    assert sum(final["tier_counts"].values()) == workers * per_worker
    assert "mutated" not in final["tier_counts"]
    lines = "\n".join(obs.prometheus_lines())
    assert "mutated" not in lines
