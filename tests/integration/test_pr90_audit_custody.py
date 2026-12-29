"""PRV-03. Exercise custody controls on disposable primary and replica records."""

import csv
from datetime import UTC, datetime, timedelta
import io
import json
from pathlib import Path
import shutil

import pytest

from backend.security import audit_logger, audit_verify_cli
from tests.conftest import seed_login_session
from tests.security.test_audit_chain_verification import _logger


@pytest.fixture
def audit_clock(monkeypatch):
    # Keep writers and reopened readers on one deterministic audit day.
    class Clock(datetime):
        instant = datetime(2026, 12, 12, 12, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return (
                cls.instant.astimezone(tz) if tz else cls.instant.replace(tzinfo=None)
            )

    monkeypatch.setattr(audit_logger, "datetime", Clock)
    return Clock


def _records(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*.jsonl")}


def _verify(root, expected):
    out, err = io.StringIO(), io.StringIO()
    result = audit_verify_cli.run(
        [audit_verify_cli.FLAG],
        logger_factory=lambda: _logger(root),
        stdout=out,
        stderr=err,
    )
    assert result == expected, err.getvalue()
    return json.loads(out.getvalue())


@pytest.mark.usefixtures("audit_clock")
def test_missing_replica_interval_stops_review_without_altering_either_copy(tmp_path):
    original, incident = tmp_path / "original", tmp_path / "incident"
    audit = _logger(original)
    ids = [audit.log_audit_event("data_access", action=f"read-{i}") for i in range(4)]
    archived = _records(original)
    shutil.copytree(original, incident)
    replica = incident / Path(audit._immutable_log_file_path()).relative_to(original)
    lines = replica.read_bytes().splitlines(keepends=True)
    replica.write_bytes(lines[0] + lines[3])
    preserved = _records(incident)

    summary = _verify(incident, audit_verify_cli.EXIT_BROKEN)
    assert summary["verified"] is False
    assert summary["event_id"] == ids[3] and summary["line"] == 2
    assert summary["reason"] == "previous_hash_mismatch"
    assert Path(summary["file"]) == replica
    destination = tmp_path / "review.csv"
    with pytest.raises(audit_logger.AuditChainError) as broken:
        _logger(incident).export_to_csv(str(destination))
    assert broken.value.event_id == ids[3]
    assert not destination.exists()
    intact = _verify(original, audit_verify_cli.EXIT_VERIFIED)
    assert intact["records_verified"] == intact["replica_entries_verified"] == 4
    assert _records(original) == archived and _records(incident) == preserved


def test_replica_write_outage_keeps_a_content_free_receipt_across_restart(
    tmp_path, monkeypatch, caplog, audit_clock
):
    audit = _logger(tmp_path)
    first = audit.log_audit_event("data_access", action="first")
    replica = Path(audit._immutable_log_file_path()).resolve()
    original_open = Path.open
    private = "PRV03-private-marker"

    def deny_append(path, mode="r", *args, **kwargs):
        if path == replica and mode == "a":
            raise PermissionError(private)
        return original_open(path, mode, *args, **kwargs)

    with monkeypatch.context() as local:
        local.setattr(Path, "open", deny_append)
        degraded = audit.log_audit_event(
            "data_access", details={"input": private}, request_id="a" * 32
        )
    assert degraded.degraded
    restarted = _logger(tmp_path)
    last = restarted.log_audit_event("data_access", action="last")
    assert list(restarted.verify_replica_chain().values()) == [first, last]
    primary = [
        json.loads(line)
        for line in Path(audit.current_log_file)
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [row["id"] for row in primary] == [first, degraded, last]
    receipt = Path(audit.log_dir) / "pending-reconciliation.jsonl"
    raw = receipt.read_text(encoding="utf-8")
    assert private not in raw + caplog.text
    record = json.loads(raw)
    assert record["time"] == audit_clock.instant.isoformat()
    assert record["failed_sinks"] == ["replica"]
    assert record["request_id"] == "a" * 32 and record["event_id"] == degraded
    assert record["event_hash"] == primary[1]["hash"]
    preserved = _records(tmp_path)
    broken = _verify(tmp_path, audit_verify_cli.EXIT_BROKEN)
    assert broken["event_id"] == degraded and broken["line"] == 2
    assert broken["reason"] == "event_not_in_verified_chain"
    assert _records(tmp_path) == preserved


def test_verified_export_keeps_append_order_across_clock_rollback(
    tmp_path, audit_clock
):
    # Compare against a known event sequence. Integrity alone cannot certify time.
    start = audit_clock.instant
    instants = [start + timedelta(minutes=delta) for delta in (0, -15, 1)]
    audit = _logger(tmp_path)
    ids = []
    for instant in instants:
        audit_clock.instant = instant
        ids.append(audit.log_audit_event("data_access", action="read"))
    preserved = _records(tmp_path)
    review = _logger(tmp_path)
    assert list(review.verify_replica_chain().values()) == ids
    csv_path = tmp_path / "review.csv"
    assert review.export_to_csv(str(csv_path), min(instants), max(instants)) == 3
    with csv_path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["id"] for row in rows] == ids
    assert [datetime.fromisoformat(row["timestamp"]) for row in rows] == instants
    assert _records(tmp_path) == preserved


def test_gateway_reader_and_anonymous_client_cannot_export_owner_audit(
    app, monkeypatch, tmp_path
):
    authenticated_client = app.test_client()
    seed_login_session(authenticated_client, app)
    issued = authenticated_client.post(
        "/api/v1/admin/gateway/api-keys",
        json={"name": "audit-boundary", "scopes": ["run:read"]},
    )
    assert issued.status_code == 201
    bearer = {"Authorization": "Bearer " + issued.get_json()["api_key"]}
    reader = app.test_client(use_cookies=False)
    with app.app_context(), reader.get("/api/v1/gateway/runs", headers=bearer) as runs:
        assert runs.status_code == 200

    monkeypatch.chdir(tmp_path)
    destination = "/api/v1/compliance/audit/export"
    audit = _logger(tmp_path)
    opened = []

    def open_audit(*args, **kwargs):
        opened.append(True)
        return audit

    monkeypatch.setattr(audit_logger, "AuditLogger", open_audit)
    for headers in ({}, bearer):
        with app.app_context(), reader.get(destination, headers=headers) as denied:
            assert denied.status_code == 401
            assert "Content-Disposition" not in denied.headers
    assert not opened
    with app.app_context(), authenticated_client.get(destination) as owner:
        assert owner.status_code == 200 and owner.get_json()["count"] == 0
    assert opened == [True]
    assert not list(tmp_path.rglob("*.csv"))
