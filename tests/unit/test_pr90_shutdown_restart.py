"""ERR-05 / OPS-03. Only a healthy boot may archive an interrupted shutdown."""

import json
import os
from pathlib import Path
import subprocess
import sys

from flask import Flask

from backend.runtime import ApplicationRuntime, RuntimePhase
from tests._restart import restart_environment


def _boot(root, stage):
    runtime = ApplicationRuntime(Flask(__name__), runtime_root=root)
    runtime.on_phase(RuntimePhase.RUNTIME_LOCK, lambda r: r.ownership.acquire())
    runtime.supervisor.register(
        "redis", required=True, probe=lambda: (stage != "blocked", "fixture")
    )
    runtime.on_phase(
        RuntimePhase.SERVICE_VERIFICATION, lambda r: r.supervisor.probe("redis")
    )
    if stage == "blocked":
        try:
            runtime.start()
        except RuntimeError as exc:
            assert str(exc) == "startup_failed:readiness"
            assert runtime.failure_detail == "shutdown_reconciliation_incomplete"
            assert runtime.readiness()[1] == 503
            assert not runtime.ownership.lock.acquired
            return
        raise AssertionError("Unhealthy restart reached readiness")

    def interrupt(owner):
        pending = json.loads((root / "shutdown-pending.json").read_bytes())
        assert pending["instance_id"] == owner.instance_id
        assert owner.phase == RuntimePhase.DRAINING and owner.ownership.lock.acquired
        os._exit(19)

    runtime.start()
    try:
        assert runtime.readiness()[1] == 200
        if stage == "interrupt":
            runtime.on_shutdown(interrupt)
        else:
            assert (root / "shutdown-interrupted.json").is_file()
            assert not (root / "shutdown-pending.json").exists()
    finally:
        result = runtime.shutdown()
    assert result.success and not runtime.ownership.lock.acquired


def test_interrupted_shutdown_preserved_until_healthy_restart(tmp_path):
    root = tmp_path / "runtime"
    env = restart_environment(tmp_path, root)

    def boot(stage, expected_exit=0):
        child = subprocess.run(
            [sys.executable, "-B", str(Path(__file__).resolve()), str(root), stage],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert child.returncode == expected_exit, child.stderr

    pending = root / "shutdown-pending.json"
    archived = root / "shutdown-interrupted.json"
    boot("interrupt", 19)
    original = pending.read_bytes()
    assert not archived.exists()
    boot("blocked")
    assert pending.read_bytes() == original and not archived.exists()
    boot("healthy")
    assert archived.read_bytes() == original and not pending.exists()


if __name__ == "__main__":
    _boot(Path(sys.argv[1]), sys.argv[2])
