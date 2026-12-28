"""CON-04 / ERR-01. Recover committed jobs after abrupt interpreter exit."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from unittest.mock import patch

from tests._restart import restart_environment


PRIVATE = "private-restart-fixture"
INTERRUPTED = 17


def _reserve_jobs(app):
    """Use the SQL reservation transaction, withholding the subsequent submit."""
    from flask import g

    from backend.llm_gateway import api
    from extensions import db
    from models import ExternalAPIKey, GatewayAsyncRun, User

    with app.test_request_context("/api/v1/gateway/runs", method="POST"):
        db.metadata.create_all(
            db.engine,
            tables=[
                User.__table__,
                ExternalAPIKey.__table__,
                GatewayAsyncRun.__table__,
            ],
        )
        owner = User(username="fixture", _email="fixture@example.invalid")
        db.session.add(owner)
        db.session.commit()
        g.user_id = owner.id
        g.api_key = None

        def reserve(name):
            return api._reserve_gateway_run(
                {
                    "request_id": name,
                    "idempotency_key": name,
                    "virtual_model": "dle-standard",
                    "messages": [{"role": "user", "content": PRIVATE}],
                }
            )

        reserve("unsubmitted")
        broken = reserve("unreadable")
        broken.request_ciphertext = PRIVATE
        db.session.commit()
        return str(reserve("claimed").id)


def _child(root, phase):
    from flask import Flask

    from backend.llm_gateway import api
    from backend.llm_gateway.jobs import GatewayJobRunner
    from backend.runtime import ApplicationRuntime, RuntimePhase
    from extensions import db

    app = Flask(__name__, instance_path=str(root))
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{(root / 'jobs.sqlite').as_posix()}",
    )
    db.init_app(app)
    runtime = ApplicationRuntime(app, runtime_root=root / "runtime")
    app.extensions["dle_runtime"] = runtime
    runtime.on_phase(RuntimePhase.RUNTIME_LOCK, lambda r: r.ownership.acquire())
    runner = GatewayJobRunner(app, max_workers=1)
    runtime.on_shutdown(lambda _: runner.stop())

    async def provider(payload, **kwargs):
        # Persist only the synthetic request ID before interrupting the worker.
        with (root / "calls").open("a", encoding="utf-8") as calls:
            print(payload["request_id"], file=calls, flush=True)
            os.fsync(calls.fileno())
        if phase == "interrupt":
            os._exit(INTERRUPTED)
        return {"response": "fixture"}, 200

    with patch.object(api, "execute_gateway_job_payload", provider):
        try:
            runtime.start()
            if phase == "interrupt":
                runner.submit(_reserve_jobs(app))
            else:
                runner.start()
            # One worker makes this a barrier behind every startup submission.
            runner._executor.submit(lambda: None).result(timeout=15)
        finally:
            try:
                result = runtime.shutdown()
                assert result.success
            finally:
                with app.app_context():
                    db.session.remove()
                    db.engine.dispose()


def _run_child(root, phase, expected_exit):
    env = restart_environment(root, root / "runtime")
    env["ENCRYPTION_KEK_SECRET"] = "disposable-restart-test-only-key"
    child = subprocess.run(
        [sys.executable, "-B", str(Path(__file__).resolve()), str(root), phase],
        cwd=root,
        env=env,
        capture_output=True,
        timeout=60,
    )
    assert PRIVATE.encode() not in child.stdout + child.stderr
    assert child.returncode == expected_exit, child.stderr
    with closing(
        sqlite3.connect((root / "jobs.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """SELECT request_id, status, attempt_count, error_code, started_at,
                      completed_at, error_message, id, response_sha256
               FROM gateway_async_runs ORDER BY request_id"""
        ).fetchall()
    assert all(PRIVATE not in (row["error_message"] or "") for row in rows)
    return rows, (root / "calls").read_text(encoding="utf-8").splitlines()


def test_restart_recovers_only_unclaimed_readable_work(tmp_path):
    before, calls = _run_child(tmp_path, "interrupt", INTERRUPTED)
    assert calls == ["claimed"]
    assert [row[:4] for row in before] == [
        ("claimed", "running", 1, None),
        ("unreadable", "queued", 0, None),
        ("unsubmitted", "queued", 0, None),
    ]
    assert before[0]["started_at"]
    assert all(row["started_at"] is None for row in before[1:])
    assert all(
        row["completed_at"] is None and row["response_sha256"] is None for row in before
    )

    recovered, calls = _run_child(tmp_path, "recover", 0)
    assert calls == ["claimed", "unsubmitted"]
    assert [row[:4] for row in recovered] == [
        ("claimed", "failed", 1, "JOB_INTERRUPTED_RETRY_UNSAFE"),
        ("unreadable", "failed", 0, "GATEWAY_JOB_REQUEST_UNREADABLE"),
        ("unsubmitted", "completed", 1, None),
    ]
    assert [row["id"] for row in recovered] == [row["id"] for row in before]
    assert all(row["completed_at"] for row in recovered)
    claimed, unreadable, unsubmitted = recovered
    assert claimed["started_at"] == before[0]["started_at"]
    assert unreadable["started_at"] is None
    assert all(
        row["error_message"] and row["response_sha256"] is None
        for row in (claimed, unreadable)
    )
    assert unsubmitted["started_at"] and unsubmitted["response_sha256"]
    assert _run_child(tmp_path, "restart", 0) == (recovered, calls)


if __name__ == "__main__":
    _child(Path(sys.argv[1]), sys.argv[2])
