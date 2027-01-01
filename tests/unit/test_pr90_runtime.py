"""Disposable shutdown, service, readiness and maintenance regressions."""

import json
import logging
import subprocess
import sys
import threading
from concurrent.futures import Future
from types import SimpleNamespace

import pytest
from flask import Flask

from backend.runtime import APP_SERVICE_KEYS, ApplicationRuntime, RuntimePhase
from backend.runtime.podman_data_plane import PodmanDataPlaneManager
from backend.runtime.startup_contract import normalize_required_services
from backend.worker_registry import DurableWorkerRegistry


def _runtime(tmp_path):
    app = Flask(__name__)
    app.config.update(DLE_DRAIN_TIMEOUT_SECONDS=0.1, TESTING=True)
    runtime = ApplicationRuntime(app, runtime_root=tmp_path)
    app.extensions["dle_runtime"] = runtime
    return runtime


def test_maintenance_cannot_enter_a_stopped_runtime(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.start()
    runtime.shutdown()
    with pytest.raises(RuntimeError, match="lifecycle_shutdown_in_progress"):
        with runtime.exclusive_operation("backup"):
            pytest.fail("An archive must not start after shutdown")
    assert runtime.phase == RuntimePhase.STOPPED
    runtime.start()
    try:
        with runtime.exclusive_operation("backup"):
            assert runtime.active_operation == "backup"
    finally:
        runtime.shutdown()


@pytest.mark.parametrize(
    "selection",
    [
        "",
        " ",
        "redis",
        "mongo",
        "redis,redis",
        (*APP_SERVICE_KEYS, "redis"),
        (*APP_SERVICE_KEYS, "mongo"),
    ],
)
def test_packaged_profile_requires_exactly_the_mandatory_stores(selection):
    with pytest.raises(RuntimeError, match="required_services"):
        normalize_required_services(selection, production=True)
    assert normalize_required_services(None, production=True) == APP_SERVICE_KEYS
    assert (
        normalize_required_services(
            ", ".join(APP_SERVICE_KEYS).upper(), production=True
        )
        == APP_SERVICE_KEYS
    )
    assert normalize_required_services("redis", production=False) == ("redis",)


def test_failure_receipt_survives_and_healthy_start_reconciles(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.on_phase(RuntimePhase.RUNTIME_LOCK, lambda r: r.ownership.acquire())
    runtime.start()
    cleaned = []
    runtime.on_shutdown(lambda r: cleaned.append(True))

    def fail(_runtime):
        raise ValueError("private-value")

    runtime.on_shutdown(fail)
    runtime.supervisor.register("redis", start=lambda: True, stop=lambda: False)
    runtime.supervisor.start("redis")
    result = runtime.shutdown()
    assert not result.success and result.failures == (
        "callback_failed",
        "service_stop_failed:redis",
    )
    assert runtime.shutdown() == result
    assert runtime.phase == RuntimePhase.FAILED and cleaned == [True]
    receipt = tmp_path / "shutdown-pending.json"
    assert "private-value" not in receipt.read_text(encoding="utf-8")
    assert not runtime.ownership.lock.acquired
    other = _runtime(tmp_path)
    other.on_phase(RuntimePhase.RUNTIME_LOCK, lambda r: r.ownership.acquire())
    other.start()
    try:
        assert not receipt.exists()
        assert (tmp_path / "shutdown-interrupted.json").exists()
    finally:
        other.shutdown()


def test_backup_does_not_export_across_a_writer(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.start()
    runtime.metrics.begin_request()
    with pytest.raises(RuntimeError, match="drain_timeout"):
        with runtime.exclusive_operation("backup"):
            pytest.fail("operation started with an active writer")
    assert runtime.phase == RuntimePhase.READY
    runtime.metrics.record_request("POST", "/", 200, 1)
    with runtime.exclusive_operation("backup"):
        assert not runtime.admits_request("POST", "/write")
    runtime.shutdown()


def test_backup_requires_idle_workers_and_releases_pauses_on_abort(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.start()
    one = DurableWorkerRegistry()
    two = DurableWorkerRegistry()
    runtime.app.extensions.update(dle_gateway_job_runner=one, dle_ka_product_runner=two)
    pending = Future()
    two._futures["fixture"] = pending
    try:
        with pytest.raises(RuntimeError, match="jobs_active"):
            with runtime.exclusive_operation("backup"):
                pytest.fail("backup admitted during an active job")
        one._check_admission()
        pending.set_result(None)
        with runtime.exclusive_operation("backup"):
            for worker in (one, two):
                with pytest.raises(RuntimeError, match="paused"):
                    worker._check_admission()
        one._check_admission()
        two._check_admission()
    finally:
        pending.cancel()
        runtime.shutdown()


def test_service_monitor_rechecks_stores_and_stops_with_runtime(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.app.config["DLE_PRODUCTION_MODE"] = True
    refreshed = threading.Event()

    def lose_store():
        refreshed.set()
        return False, None

    runtime.supervisor.register(
        "redis", required=True, start=lambda: True, probe=lose_store
    )
    runtime.supervisor.start("redis")
    runtime.start()
    try:
        assert refreshed.wait(10)
        assert runtime.readiness()[1] == 503
        assert not runtime.admits_request("POST", "/write")
    finally:
        runtime.shutdown()
    assert not runtime.started_threads


def test_shutdown_still_runs_all_callbacks_after_failed_stop(tmp_path):
    runtime = _runtime(tmp_path)
    runtime.start()
    called = []
    runtime.supervisor.register("redis", start=lambda: True, stop=lambda: False)
    runtime.supervisor.register(
        "chroma", start=lambda: True, stop=lambda: called.append("chroma")
    )
    runtime.supervisor.start_all()
    with pytest.raises(RuntimeError, match="shutdown_incomplete"):
        runtime.handle_system_event("shutdown")
    assert called == ["chroma"]
    assert runtime.phase == RuntimePhase.FAILED
    assert runtime.failure_reason == "service_stop_failed:redis"


@pytest.mark.parametrize("service", ["redis", "minio", "chroma", "neo4j"])
def test_required_service_expires_and_must_recover_twice(tmp_path, service):
    runtime = _runtime(tmp_path)
    supervisor = runtime.supervisor
    healthy = True
    supervisor.register(service, required=True, probe=lambda: (healthy, "verified"))
    supervisor.probe(service)
    runtime.start()
    supervisor.enable_freshness(30)
    try:
        assert runtime.readiness()[1] == 200
        healthy = False
        supervisor.probe(service)
        assert runtime.readiness()[1] == 503
        assert runtime.admits_request("GET", "/live")
        assert not runtime.admits_request("POST", "/write")
        healthy = True
        supervisor.probe(service)
        assert runtime.readiness()[1] == 503
        supervisor.probe(service)
        assert runtime.readiness()[1] == 200
        supervisor.expire_stale(now=float("inf"))
        assert (
            runtime.readiness()[0]["blocker_details"][service] == "health_probe_expired"
        )
    finally:
        runtime.shutdown()


def test_stop_command_uses_remaining_stop_budget(tmp_path, monkeypatch):
    manager = PodmanDataPlaneManager(
        runtime_root=tmp_path,
        installation_id="89abcdef0123456789abcdef01234567",
        profile="qualification",
        lock_path="deploy/internal-data-plane.candidate-lock.json",
        command_timeout_seconds=73,
        require_dpapi=False,
        defer_credential_write=True,
    )
    spec = manager._specs["redis"]
    inspected = {
        "State": {"Running": True},
        "Config": {
            "Image": manager.artifacts[spec.lock_key].image,
            "Labels": {
                "com.datalogicengine.installation": manager.installation_id,
                "com.datalogicengine.identity": spec.identity,
            },
        },
    }
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs["timeout"]))
        return SimpleNamespace(returncode=0, stdout=json.dumps([inspected]), stderr="")

    monkeypatch.setattr("backend.runtime.podman_data_plane.subprocess.run", run)
    assert manager.stop_service("redis", timeout_seconds=4)
    assert len(calls) == 2
    assert 0 < calls[1][1] <= calls[0][1] <= 4
    assert calls[1][0][1:3] == ["stop", "--time"]
    assert int(calls[1][0][3]) <= 4


def test_diagnostics_follow_runtime_and_formatter(
    app, authenticated_client, monkeypatch
):
    runtime = app.extensions["dle_runtime"]
    monkeypatch.setitem(app.config, "LOG_FORMAT", "text")
    runtime.supervisor.register(
        "probe_fixture", required=True, probe=lambda: (False, None)
    )
    runtime.supervisor.probe("probe_fixture")
    try:
        payload = authenticated_client.get(
            "/api/v1/system/diagnostics/health"
        ).get_json()
        assert payload["status"] == "degraded"
        assert payload["logging"]["format"] == "text"
        assert payload["runtime"]["ready"] is False
    finally:
        runtime.supervisor.register("probe_fixture", required=False)


@pytest.mark.parametrize("style", ["json", "text"])
def test_diagnostics_match_written_log_and_service_recovery(
    app, authenticated_client, tmp_path, monkeypatch, style
):
    from backend.logging_config import configure_structured_logging

    monkeypatch.delenv("LOG_AGGREGATION_HOST", raising=False)
    monkeypatch.setenv("FLASK_ENV", "testing")
    monkeypatch.setitem(app.config, "LOG_FORMAT", style)
    for key in ("LOG_FILE", "AUDIT_LOG_FILE", "SECURITY_LOG_FILE"):
        monkeypatch.setitem(app.config, key, str(tmp_path / key))

    # Exercise the installed formatters without replacing process-wide handlers.
    loggers = {
        name: logging.Logger(name or "fixture") for name in (None, "audit", "security")
    }
    get_logger = logging.getLogger
    try:
        with monkeypatch.context() as local:
            local.setattr(
                logging,
                "getLogger",
                lambda name=None: loggers.get(name) or get_logger(name),
            )
            configure_structured_logging(app)
        loggers[None].error("synthetic service event")
    finally:
        for logger in loggers.values():
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
                handler.close()
    line = (tmp_path / "LOG_FILE").read_text(encoding="utf-8").splitlines()[-1]
    if style == "json":
        assert json.loads(line)["message"] == "synthetic service event"
    else:
        assert " - ERROR - " in line and line.endswith(" - synthetic service event")

    runtime = _runtime(tmp_path / "services")
    monkeypatch.setitem(app.extensions, "dle_runtime", runtime)
    supervisor = runtime.supervisor
    probe_state = {"healthy": True}
    supervisor.register(
        "redis", required=True, probe=lambda: (probe_state["healthy"], "fixture")
    )
    supervisor.probe("redis")
    runtime.start()
    supervisor.enable_freshness(60)
    try:
        for is_healthy, expected in [
            (True, True),
            (False, False),
            (True, False),
            (True, True),
        ]:
            probe_state["healthy"] = is_healthy
            supervisor.probe("redis")
            with authenticated_client.get("/ready") as reply:
                assert reply.status_code == (200 if expected else 503)
            with authenticated_client.get("/api/v1/system/diagnostics/health") as reply:
                assert reply.status_code == 200
                diagnostic = reply.get_json()
            assert diagnostic["status"] == ("ok" if expected else "degraded")
            assert diagnostic["runtime"]["ready"] is expected
            assert diagnostic["logging"]["format"] == style
    finally:
        runtime.shutdown()


def test_slow_stop_command_is_terminated_with_only_the_remaining_time(
    tmp_path, monkeypatch
):
    from backend.runtime import podman_data_plane as plane

    manager = PodmanDataPlaneManager(
        runtime_root=tmp_path,
        installation_id="89abcdef0123456789abcdef01234567",
        profile="qualification",
        lock_path="deploy/internal-data-plane.candidate-lock.json",
        command_timeout_seconds=73,
        require_dpapi=False,
        defer_credential_write=True,
    )
    spec = manager._specs["redis"]
    clock = SimpleNamespace(now=100.0)
    monkeypatch.setattr(plane, "time", SimpleNamespace(monotonic=lambda: clock.now))
    launch = subprocess.run
    calls = []

    def fixture(command, **kwargs):
        calls.append((command[1:], kwargs["timeout"]))
        if command[1] == "inspect":
            clock.now += 3.75
            config = {
                "Image": manager.artifacts[spec.lock_key].image,
                "Labels": {
                    "com.datalogicengine.installation": manager.installation_id,
                    "com.datalogicengine.identity": spec.identity,
                },
            }
            record = {"State": {"Running": True}, "Config": config}
            return subprocess.CompletedProcess(command, 0, json.dumps([record]), "")
        assert command[1] == "stop" and kwargs["timeout"] == 0.25
        # A child process that cannot finish in the remaining stop interval.
        return launch(
            [sys.executable, "-I", "-c", "import time; time.sleep(30)"],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            **kwargs,
        )

    monkeypatch.setattr(plane.subprocess, "run", fixture)
    with pytest.raises(
        plane.PodmanDataPlaneError, match="container_runtime_execution_failed"
    ) as failed:
        manager.stop_service("redis", timeout_seconds=4)
    assert isinstance(failed.value.__cause__, subprocess.TimeoutExpired)
    assert calls == [
        (["inspect", spec.container_name], 4),
        (["stop", "--time", "0", spec.container_name], 0.25),
    ]


def test_missing_gateway_routes_fail_before_readiness(monkeypatch, tmp_path):
    from importlib import import_module
    from unittest.mock import Mock

    import backend.llm_gateway as gateway_package
    from app import create_app

    gateway_api = import_module("backend.llm_gateway.api")
    assert gateway_package.api is gateway_api
    register = Mock(return_value=None)
    monkeypatch.setattr(gateway_api, "register_gateway_routes", register)
    with pytest.raises(RuntimeError, match="required_api_unavailable:gateway"):
        create_app("testing", {"DLE_RUNTIME_ROOT": str(tmp_path)})
    register.assert_called_once()


def test_packaged_origin_and_mixed_session_require_controls(app, monkeypatch):
    from app import csrf_for_forms_only, validate_desktop_origin

    monkeypatch.setitem(app.config, "DLE_PRODUCTION_MODE", True)
    monkeypatch.setitem(app.config, "DLE_DESKTOP_MODE", True)
    monkeypatch.setitem(app.config, "TESTING", False)
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("ENFORCE_API_CSRF_TOKENS", "true")
    monkeypatch.setattr("app._request_uses_signed_desktop_auth", lambda: False)
    with app.test_request_context(
        "/api/v1/settings/ai",
        method="POST",
        headers={"Origin": "http://localhost:3000"},
    ):
        assert validate_desktop_origin()[1] == 403
    with app.test_request_context(
        "/api/v1/settings/ai",
        method="POST",
        headers={
            "Origin": "app://-",
            "Cookie": "session=synthetic",
            "Authorization": "Bearer unrelated",
        },
    ):
        assert validate_desktop_origin() is None
        response, status = csrf_for_forms_only()
        assert (
            status == 403 and response.get_json()["code"] == "CSRF_TOKEN_CHECK_FAILED"
        )
