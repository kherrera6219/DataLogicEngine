"""ARC-03. Exercise five mandatory stores with offline service adapters."""

from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
from threading import Event
from unittest.mock import Mock

import pytest

import app as application
from backend.product_version import PRODUCT_VERSION
from backend.runtime import APP_SERVICE_KEYS, ApplicationRuntime, RuntimePhase
from backend.storage import migration_coordinator, runtime_migrations
from backend.storage.migration_coordinator import (
    MigrationCoordinator,
    StoreMigrationAdapter,
)
from models import GatewayAsyncRun


RUNS = "/api/v1/gateway/runs"
TARGETS = runtime_migrations.MANAGED_STORE_TARGETS


@pytest.mark.parametrize(
    "lost",
    [pytest.param((key,), id=key) for key in APP_SERVICE_KEYS]
    + [pytest.param(APP_SERVICE_KEYS, id="all-stores")],
)
def test_requests_wait_for_every_store_to_recover(
    app, authenticated_client, monkeypatch, tmp_path, lost
):
    runtime = ApplicationRuntime(app, runtime_root=tmp_path)
    monkeypatch.setitem(app.extensions, "dle_runtime", runtime)
    # A healthy lightweight SQL check alone must never clear a service blocker.
    monkeypatch.setattr(application, "_database_health", lambda: {"status": "ok"})
    runner = Mock()
    monkeypatch.setattr(
        "backend.llm_gateway.api.get_gateway_job_runner", lambda _: runner
    )
    probes = {}
    supervisor = runtime.supervisor
    for name in APP_SERVICE_KEYS:
        probes[name] = Mock(return_value=(True, name))
        supervisor.register(
            name, required=True, probe=probes[name], expected_identity=name
        )
        supervisor.probe(name)
    assert set(supervisor.monitored_services()) == {
        "postgresql",
        "redis",
        "neo4j",
        "chroma",
        "minio",
    }
    supervisor.enable_freshness(45)
    request = {
        "messages": [{"role": "user", "content": "fixture"}],
        "virtual_model": "dle-standard",
        "request_id": "dependency-loss-fixture",
        "idempotency_key": "dependency-loss-request",
    }

    def assert_blocked(reasons):
        assert authenticated_client.get("/live").status_code == 200
        ready = authenticated_client.get("/ready")
        assert ready.status_code == 503
        assert ready.get_json()["blocker_details"] == reasons
        response = authenticated_client.post(RUNS, json=request)
        assert response.status_code == 503
        assert response.get_json()["code"] == "RUNTIME_NOT_ACCEPTING_WORK"
        assert GatewayAsyncRun.query.count() == 0
        runner.submit.assert_not_called()

    try:
        runtime.start()
        assert authenticated_client.get("/ready").status_code == 200
        reasons = {}
        for name in lost:
            probes[name].side_effect = OSError("private-store-error")
            supervisor.probe(name)
            reasons[name] = "health_probe_failed"
        assert_blocked(reasons)
        for name in lost:
            probes[name].side_effect = None
            probes[name].return_value = (True, "other-installation")
            supervisor.probe(name)
            reasons[name] = "foreign_service_identity"
            assert_blocked(reasons)
            probes[name].return_value = (True, name)
            supervisor.probe(name)
            reasons[name] = "health_probe_recovering"
            assert_blocked(reasons)
            supervisor.probe(name)
            del reasons[name]
            if reasons:
                assert_blocked(reasons)
        assert authenticated_client.get("/ready").status_code == 200
        accepted = authenticated_client.post(RUNS, json=request)
        assert accepted.status_code == 202
        job_id = accepted.get_json()["job_id"]
        assert str(GatewayAsyncRun.query.one().id) == job_id
        runner.submit.assert_called_once_with(job_id)
    finally:
        runtime.shutdown()


@pytest.fixture
def offline_startup(tmp_path, monkeypatch):
    starts = {key: Mock(return_value=True) for key in APP_SERVICE_KEYS}

    def register_services(app, runtime):
        app.config["DLE_MANAGED_DATA_SERVICES"] = APP_SERVICE_KEYS
        for name, start in starts.items():
            runtime.supervisor.register(
                name,
                required=name in app.config["DLE_REQUIRED_SERVICES"],
                start=start,
                probe=lambda: (True, None),
            )
        runtime.supervisor.register("workers", depends_on=APP_SERVICE_KEYS)

    adapters = {}
    for name, target in TARGETS.items():
        adapter = Mock(spec=StoreMigrationAdapter)
        adapter.probe_version.return_value = target
        adapter.is_empty.return_value = False
        adapters[name] = adapter
    coordinator = MigrationCoordinator(
        adapters=adapters,
        target_versions=TARGETS,
        ledger_path=tmp_path / "migrations" / "migration-ledger.json",
        product_version=PRODUCT_VERSION,
        supported_paths=runtime_migrations.SUPPORTED_RUNTIME_MIGRATION_PATHS,
        backup_required_paths=runtime_migrations.BACKUP_REQUIRED_RUNTIME_MIGRATION_PATHS,
    )
    monkeypatch.setattr(application, "_configure_runtime_services", register_services)
    monkeypatch.setattr(
        runtime_migrations,
        "run_managed_data_plane_migrations",
        lambda *_: coordinator.run(),
    )
    app = application.create_app(
        "testing",
        {
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "DLE_RUNTIME_ROOT": str(tmp_path),
            "DLE_DATA_PLANE_DRIVER": "podman",
            "DLE_REQUIRED_SERVICES": APP_SERVICE_KEYS,
            "DLE_DESKTOP_MODE": False,
            "DLE_START_MANAGED_SERVICES": True,
            "DLE_INITIALIZE_STORES": False,
            "DLE_START_BACKGROUND_WORKERS": False,
            "DLE_EXTERNAL_TELEMETRY_ENABLED": False,
        },
        start_runtime=False,
    )
    runtime = app.extensions["dle_runtime"]
    workers = Mock()
    runtime.on_phase(RuntimePhase.ROUTES_AND_WORKERS, workers)
    try:
        yield runtime, starts, coordinator, workers
    finally:
        runtime.shutdown()


@pytest.mark.parametrize("service", APP_SERVICE_KEYS)
def test_delayed_start_and_schema_drift_prevent_partial_boot(offline_startup, service):
    runtime, starts, coordinator, workers = offline_startup
    entered, release = Event(), Event()

    def delayed_start():
        entered.set()
        return release.wait(30)

    starts[service].side_effect = delayed_start
    coordinator.adapters[service].probe_version.return_value = "unknown-revision"
    # Another store is eligible for bootstrap. A blocker must prevent even that write.
    fresh = coordinator.adapters["local_json_memory"]
    fresh.probe_version.return_value = None
    fresh.is_empty.return_value = True
    fresh.bootstrap.side_effect = lambda target: setattr(
        fresh.probe_version, "return_value", target
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        startup = pool.submit(runtime.start)
        try:
            assert entered.wait(15)
            assert runtime.readiness()[1] == 503
            assert not runtime.admits_request("POST", RUNS)
            fresh.probe_version.assert_not_called()
            workers.assert_not_called()
        finally:
            release.set()
        with pytest.raises(RuntimeError, match="startup_failed:migrations"):
            startup.result(timeout=15)

    assert runtime.failure_detail == f"unsupported_data_version:{service}"
    assert runtime.readiness()[1] == 503
    assert not runtime.admits_request("POST", RUNS)
    assert not runtime.ownership.lock.acquired
    assert not coordinator.ledger_path.exists()
    workers.assert_not_called()
    for adapter in coordinator.adapters.values():
        adapter.bootstrap.assert_not_called()
        adapter.migrate.assert_not_called()

    coordinator.adapters[service].probe_version.return_value = TARGETS[service]
    runtime.start()
    fresh.bootstrap.assert_called_once_with(TARGETS["local_json_memory"])
    assert runtime.readiness()[1] == 200
    assert runtime.admits_request("POST", RUNS)
    workers.assert_called_once()


def test_disk_full_during_ledger_publication_blocks_workers(
    offline_startup, monkeypatch
):
    runtime, _, coordinator, workers = offline_startup
    ledger = coordinator.ledger_path
    ledger.parent.mkdir(parents=True, exist_ok=True)
    previous = b'{"status":"ready","product_version":"previous"}'
    ledger.write_bytes(previous)
    disk = Mock(wraps=os)
    disk.replace.side_effect = OSError(errno.ENOSPC, "private-ledger-path")
    with monkeypatch.context() as pressure:
        pressure.setattr(migration_coordinator, "os", disk)
        with pytest.raises(RuntimeError, match="startup_failed:migrations"):
            runtime.start()
    disk.replace.assert_called_once()
    assert ledger.read_bytes() == previous
    assert not ledger.with_suffix(".json.tmp").exists()
    assert runtime.readiness()[1] == 503
    assert runtime.failure_detail == "startup_phase_failed"
    assert not runtime.admits_request("POST", RUNS)
    workers.assert_not_called()

    runtime.start()
    persisted = json.loads(ledger.read_text(encoding="utf-8"))
    assert persisted["product_version"] == PRODUCT_VERSION
    assert {
        name: item["observed_version"] for name, item in persisted["stores"].items()
    } == TARGETS
    assert runtime.readiness()[1] == 200
    workers.assert_called_once()
