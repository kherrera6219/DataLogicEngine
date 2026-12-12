"""The workers and api_gateway services report real state to Diagnostics.

Both are registered with the runtime supervisor without start or probe
callbacks, so before this fix their state never left "stopped" and the
Diagnostics page showed a running backend as stopped.
"""

from pathlib import Path

from app import create_app


def _runtime_app(runtime_root: Path, **overrides):
    config = {
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{(runtime_root / 'app.sqlite').as_posix()}",
        "DLE_RUNTIME_ROOT": str(runtime_root),
        "DLE_REQUIRED_SERVICES": "",
        "DLE_INITIALIZE_SCHEMA": False,
        "DLE_INITIALIZE_STORES": False,
        "DLE_START_MANAGED_SERVICES": False,
        "DLE_START_BACKGROUND_WORKERS": False,
        "DLE_CONFIGURE_LOGGING": False,
    }
    config.update(overrides)
    return create_app("testing", config)


def test_api_gateway_reports_ready_once_it_has_served_a_request(tmp_path):
    app = _runtime_app(tmp_path / "gateway")
    runtime = app.extensions["dle_runtime"]
    runtime.start()
    try:
        assert runtime.supervisor.snapshot()["api_gateway"]["state"] == "stopped"

        app.test_client().get("/live")

        gateway = runtime.supervisor.snapshot()["api_gateway"]
        assert gateway["state"] == "ready"
        assert (
            gateway["observed_identity"]
            == f"datalogicengine:api_gateway:{runtime.instance_id}"
        )
    finally:
        runtime.shutdown()


def test_disabled_background_workers_say_why_they_are_stopped(tmp_path):
    app = _runtime_app(tmp_path / "workers")
    runtime = app.extensions["dle_runtime"]
    runtime.start()
    try:
        workers = runtime.supervisor.snapshot()["workers"]
        assert workers["state"] == "stopped"
        assert workers["safe_reason"] == "background_workers_disabled"
    finally:
        runtime.shutdown()
