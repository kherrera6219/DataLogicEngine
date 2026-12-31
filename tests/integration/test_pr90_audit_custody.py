"""PRV-03. Exercise custody controls on disposable primary and replica records."""

import csv
from datetime import UTC, datetime, timedelta
import hashlib
import io
import json
import mimetypes
from pathlib import Path
import shutil

import pytest

from backend.routes import compliance_routes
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
        return audit.export_to_csv(*args, **kwargs)

    # Keep the middleware's request events separate from the empty export.
    monkeypatch.setattr(app.extensions["dle_audit_logger"], "export_to_csv", open_audit)
    for headers in ({}, bearer):
        with app.app_context(), reader.get(destination, headers=headers) as denied:
            assert denied.status_code == 401
            assert "Content-Disposition" not in denied.headers
    assert not opened
    with app.app_context(), authenticated_client.get(destination) as owner:
        assert owner.status_code == 200 and owner.get_json()["count"] == 0
    assert opened == [True]
    assert not list(tmp_path.rglob("*.csv"))
    assert not (tmp_path / "logs").exists()


def test_owner_receives_verified_application_events_with_inclusive_utc_bounds(
    app, client, monkeypatch, tmp_path, audit_clock
):
    seed_login_session(client, app)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(compliance_routes, "datetime", audit_clock)
    end = audit_clock.instant
    start = end - timedelta(days=1)
    tick = timedelta(microseconds=1)
    audit_clock.instant = start - tick
    audit = _logger(tmp_path / "application")
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    ids = []
    for instant in (start - tick, start, end, end + tick):
        audit_clock.instant = instant
        ids.append(audit.log_audit_event("data_access", action="synthetic-read"))
    audit_clock.instant = end
    assert list(audit.verify_replica_chain().values()) == ids
    with client.get("/api/v1/compliance/audit/export?days=1") as response:
        assert response.status_code == 200
        # Preserve Flask's filename-based CSV type, which varies by OS.
        assert response.mimetype == mimetypes.guess_type("audit_export.csv")[0]
        assert response.headers["Content-Disposition"] == (
            "attachment; filename=audit_export_20261212120000.csv"
        )
        assert not list(tmp_path.rglob("*.csv"))
        rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
        assert [row["id"] for row in rows] == ids[1:3]
        assert [row["timestamp"] for row in rows] == [
            start.isoformat(),
            end.isoformat(),
        ]
    assert not (tmp_path / "logs").exists()


def test_csv_limit_never_overwrites_a_prior_export(tmp_path, audit_clock, monkeypatch):
    audit = _logger(tmp_path)
    audit.log_audit_event("data_access", action="read")
    # Exercise the actual limit without generating 100,000 replica records in CI.
    rows = audit.get_audit_events() * 100_000
    monkeypatch.setattr(audit, "_verified_day_events", lambda day: rows)
    destination = tmp_path / "review.csv"
    assert audit.export_to_csv(str(destination)) == 100_000
    with destination.open(newline="", encoding="utf-8") as stream:
        assert sum(1 for _ in csv.reader(stream)) == 100_001  # includes the header
    destination.write_bytes(b"preserve earlier export")
    rows.append(rows[0])
    with pytest.raises(audit_logger.AuditExportLimitExceeded):
        audit.export_to_csv(str(destination))
    assert destination.read_bytes() == b"preserve earlier export"


def test_owner_export_counts_only_matching_rows_and_verifies_after_overflow(
    app, client, tmp_path, monkeypatch, audit_clock
):
    seed_login_session(client, app)
    monkeypatch.setattr(compliance_routes, "datetime", audit_clock)
    monkeypatch.setattr(audit_logger, "AUDIT_CSV_MAX_EVENTS", 2)
    audit = _logger(tmp_path)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    end = audit_clock.instant
    audit_clock.instant = end - timedelta(days=1, microseconds=1)
    audit.log_audit_event("data_access", action="excluded")
    audit_clock.instant = end - timedelta(days=1)
    first = audit.log_audit_event("data_access", action="first")
    audit_clock.instant = end
    last = audit.log_audit_event("data_access", action="last")
    url = "/api/v1/compliance/audit/export?days=1"
    with client.get(url) as response:
        assert response.status_code == 200
        rows = csv.DictReader(io.StringIO(response.get_data(as_text=True)))
        assert [row["id"] for row in rows] == [first, last]

    audit.log_audit_event("data_access", action="one more")
    with client.get(url) as response:
        assert response.status_code == 422
        assert response.get_json() == {
            "status": "error",
            "message": "More than 100,000 audit events match. Choose a shorter date range.",
        }
        assert "Content-Disposition" not in response.headers
    assert not list(tmp_path.rglob("*.csv"))

    # An overflow must never mask a later integrity failure.
    (Path(audit.log_dir) / "audit_20261213.jsonl").write_bytes(b"broken\n")
    with client.get(url) as response:
        assert response.status_code == 500
        assert response.get_json()["status"] == "error"
        assert "Content-Disposition" not in response.headers
    assert not list(tmp_path.rglob("*.csv"))


def test_owner_csv_holds_slot_through_delivery_and_releases_on_close(
    app, tmp_path, monkeypatch, audit_clock
):
    owner = app.test_client()
    other = app.test_client()
    seed_login_session(owner, app)
    seed_login_session(other, app)

    class ReviewWindow(audit_clock):
        instant = audit_clock.instant

    monkeypatch.setattr(compliance_routes, "datetime", ReviewWindow)
    audit = _logger(tmp_path)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    ids = [
        audit.log_audit_event("data_access", action="read", details={"item": "x" * 512})
        for _ in range(36)
    ]
    # Each GET itself writes an audit record. Keep those new events after
    # the inclusive review cutoff until the requested window advances.
    audit_clock.instant += timedelta(microseconds=1)
    url = "/api/v1/compliance/audit/export?days=1"
    with owner.get(url, buffered=False) as download:
        assert download.status_code == 200
        assert download.content_length > 16_384
        with other.get(url) as refused:
            assert refused.status_code == 429
            assert refused.get_json()["code"] == "OWNER_BUSY"
            assert refused.headers["Retry-After"] == "2"
            assert refused.headers["Cache-Control"] == (
                "no-store, no-cache, must-revalidate, private"
            )
            assert "Content-Disposition" not in refused.headers
        data = download.get_data()
        tag = f'"{hashlib.sha256(data).hexdigest()}"'
        assert download.headers["ETag"] == tag
        assert [r["id"] for r in csv.DictReader(io.StringIO(data.decode()))] == ids
        with other.get(url, headers={"If-None-Match": tag}) as unchanged:
            assert unchanged.status_code == 304 and not unchanged.data
    with other.get(url, buffered=False) as interrupted:
        assert interrupted.status_code == 200
    with owner.get(url) as retry:
        assert retry.status_code == 200 and retry.get_data() == data
    ReviewWindow.instant = audit_clock.instant
    with owner.get(url, headers={"If-None-Match": tag}) as changed:
        assert changed.status_code == 200 and changed.headers["ETag"] != tag
        rows = list(csv.DictReader(io.StringIO(changed.get_data(as_text=True))))
        assert any(r["event_type"] == "api_request" for r in rows[len(ids) :])
    assert not list(tmp_path.rglob("*.csv"))


def test_owner_export_refuses_a_broken_replica(app, client, tmp_path, monkeypatch):
    seed_login_session(client, app)
    audit = _logger(tmp_path)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    marker = audit.log_audit_event("data_access", action="synthetic-read")
    replica = Path(audit._immutable_log_file_path())
    replica.write_bytes(b"")
    with client.get("/api/v1/compliance/audit/export") as response:
        assert response.status_code == 500
        assert response.get_json()["status"] == "error"
        assert marker not in response.get_data(as_text=True)
        assert "Content-Disposition" not in response.headers
    assert not list(tmp_path.rglob("*.csv"))


def test_owner_export_removes_partial_csv_on_write_error(
    app, client, tmp_path, monkeypatch
):
    seed_login_session(client, app)
    audit = _logger(tmp_path)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    partial = []

    def interrupted_write(filepath, **kwargs):
        path = Path(filepath)
        path.write_bytes(b"private-partial-output")
        partial.append(path)
        raise OSError("synthetic write failure")

    monkeypatch.setattr(audit, "export_to_csv", interrupted_write)
    with client.get("/api/v1/compliance/audit/export") as response:
        assert response.status_code == 500
        assert response.get_json()["status"] == "error"
        assert "Content-Disposition" not in response.headers
        assert b"private-partial-output" not in response.data
    assert len(partial) == 1
    assert partial[0].is_relative_to(Path(audit.log_dir))
    assert not partial[0].parent.exists()


@pytest.mark.parametrize(
    ("local_offset", "end_hour", "at_start", "partition"),
    [(-8, 1, True, "20261211"), (10, 19, False, "20261214"), (0, 0, True, "20261211")],
)
def test_owner_export_filters_utc_across_local_rotation(
    app, client, monkeypatch, tmp_path, local_offset, end_hour, at_start, partition
):
    seed_login_session(client, app)
    end = datetime(2026, 12, 13, end_hour, 20, tzinfo=UTC)
    start = end - timedelta(days=1)
    included = start if at_start else end
    outside = timedelta(microseconds=-1 if at_start else 1)

    class Clock(datetime):
        # The writer can still be on yesterday's file until its hourly rotation.
        instant = included - timedelta(minutes=30)

        @classmethod
        def now(cls, tz=None):
            if tz is not None:
                return cls.instant.astimezone(tz)
            return (cls.instant + timedelta(hours=local_offset)).replace(tzinfo=None)

    monkeypatch.setattr(audit_logger, "datetime", Clock)
    monkeypatch.setattr(compliance_routes, "datetime", Clock)
    audit = _logger(tmp_path)
    monkeypatch.setitem(app.extensions, "dle_audit_logger", audit)
    assert audit.current_date == partition
    Clock.instant = included
    wanted = audit.log_audit_event("data_access", action="included")
    Clock.instant = included + outside
    audit.log_audit_event("data_access", action="excluded")
    Clock.instant = end
    with client.get("/api/v1/compliance/audit/export?days=1") as response:
        assert response.status_code == 200
        assert "attachment" in response.headers.get("Content-Disposition", "")
        rows = list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))
    assert [row["id"] for row in rows] == [wanted]
    assert not list(tmp_path.rglob("*.csv"))
