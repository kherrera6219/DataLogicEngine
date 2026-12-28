"""OBS-06. Check the local signals an operator can sample after recovery."""

import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

from app import owned_audit_logger_config
from backend.llm_gateway import api
from backend.llm_gateway.job_coordination import GatewayJobCoordinatorUnavailable
from backend.llm_gateway.jobs import GatewayJobRunner
from backend.security.audit_logger import AuditLogger
from extensions import db
from tests._restart import restart_environment
from tests.conftest import authenticate_client_session, create_test_user


PRIVATE = "fixture-private-content"
RUNS = "/api/v1/gateway/runs"


def test_queued_job_samples_identify_blocked_work_and_clear_on_recovery(
    app, monkeypatch, caplog
):
    client = authenticate_client_session(
        app.test_client(), create_test_user(password=None)
    )
    db.session.remove()
    runner = GatewayJobRunner(app, max_workers=1)
    leases = Mock()
    leases.acquire.side_effect = GatewayJobCoordinatorUnavailable()
    leases.is_cancel_requested.return_value = False
    runner._coordinator = leases
    provider = AsyncMock(return_value=({"response": PRIVATE}, 200))
    monkeypatch.setattr(api, "execute_gateway_job_payload", provider)
    monkeypatch.setattr(api, "get_gateway_job_runner", lambda _: runner)

    def sample(status):
        # The single worker finishes the prior batch before each fresh HTTP read.
        runner._executor.submit(lambda: None).result(timeout=15)
        with app.app_context():
            response = client.get(RUNS, query_string={"status": status})
        assert response.status_code == 200
        assert PRIVATE not in response.get_data(as_text=True)
        data = response.get_json()
        assert data["next_cursor"] is None
        rows = data["jobs"]
        assert all(row["status"] == status and row["created_at"] for row in rows)
        if status == "queued":
            assert all(
                row["started_at"] is None and row["attempt_count"] == 0 for row in rows
            )
        else:
            assert all(
                row["completed_at"] and row["attempt_count"] == 1 for row in rows
            )
        return {row["job_id"]: row["request_id"] for row in rows}

    try:
        pending = {}
        for index in range(3):
            request_id = f"fixture-request-{index}"
            with app.app_context():
                response = client.post(
                    RUNS,
                    json={
                        "request_id": request_id,
                        "idempotency_key": f"fixture-queue-{index}",
                        "virtual_model": "dle-standard",
                        "messages": [{"role": "user", "content": PRIVATE}],
                    },
                )
            assert response.status_code == 202
            job_id = response.get_json()["job_id"]
            pending[job_id] = request_id
            assert sample("queued") == pending
            assert f"Gateway job lease unavailable for {job_id}" in caplog.text
        assert len(pending) == 3
        runner._reconcile_queued_once()
        assert sample("queued") == pending
        provider.assert_not_awaited()
        leases.acquire.side_effect = None
        leases.acquire.return_value = True
        runner._reconcile_queued_once()
        remaining = sample("queued")
        assert len(remaining) == 1
        assert sample("completed") == {
            key: value for key, value in pending.items() if key not in remaining
        }
        runner._reconcile_queued_once()
        assert sample("queued") == {}
        assert sample("completed") == pending
        assert sorted(
            call.args[0]["request_id"] for call in provider.await_args_list
        ) == sorted(pending.values())
    finally:
        db.session.remove()
        runner.stop()


def test_audit_command_identifies_replica_lag_and_verifies_complete_copy(
    tmp_path, monkeypatch
):
    complete = tmp_path / "complete"
    lagging = tmp_path / "lagging"
    secret = "synthetic-replica-test-only"
    monkeypatch.setenv("DLE_EXPERIMENTAL_EGRESS_AUDIT", "1")
    audit = AuditLogger(
        {**owned_audit_logger_config(complete), "immutable_hmac_secret": secret},
        auto_start=False,
    )
    audit.log_audit_event("data_access", action="first")
    replica = Path(audit._immutable_log_file_path())
    older = replica.read_bytes()
    missing = audit.log_audit_event("data_access", action=PRIVATE)
    ordinary = Path(audit.current_log_file)
    # Take different snapshots of the two streams without changing the writer.
    snapshot = {
        lagging / replica.relative_to(complete): older,
        lagging / ordinary.relative_to(complete): ordinary.read_bytes(),
    }
    for path, data in snapshot.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def verify(root, expected):
        env = restart_environment(tmp_path, root)
        env.update(
            DLE_EXPERIMENTAL_EGRESS_AUDIT="1",
            AUDIT_IMMUTABLE_HMAC_SECRET=secret,
            DATABASE_URL="sqlite:///:memory:",
        )
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                str(Path(__file__).resolve().parents[2] / "main.py"),
                "--verify-audit-log",
            ],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            timeout=60,
        )
        assert PRIVATE.encode() not in result.stdout + result.stderr
        assert result.returncode == expected, result.stderr
        return json.loads(result.stdout)

    broken = verify(lagging, 1)
    assert broken["verified"] is False
    assert broken["event_id"] == missing and broken["line"] == 2
    assert broken["reason"] == "event_not_in_verified_chain"
    assert Path(broken["file"]) == lagging / ordinary.relative_to(complete)
    healthy = verify(complete, 0)
    assert healthy["verified"] is True and healthy["replica_enabled"] is True
    assert healthy["records_verified"] == healthy["replica_entries_verified"] == 2
    assert all(path.read_bytes() == data for path, data in snapshot.items())
