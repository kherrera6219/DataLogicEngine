"""Tests for the synthetic Windows connection-observer feasibility probe."""

from __future__ import annotations

import json
import sys

import pytest

from tests.security.windows_connection_probe import (
    generate_connections,
    main,
    observed_probe_processes,
)


def _event(
    pid: str,
    port: str,
    *,
    address: str = "127.0.0.1",
    direction: str = "%%14593",
    event_id: str = "5156",
) -> str:
    return f"""<Event xmlns="http://schemas.microsoft.com/win/2004/08/events/event">
      <System><EventID>{event_id}</EventID></System><EventData>
      <Data Name="ProcessID">{pid}</Data><Data Name="DestPort">{port}</Data>
      <Data Name="DestAddress">{address}</Data><Data Name="Direction">{direction}</Data>
      </EventData></Event>"""


def test_matching_requires_both_processes_and_exact_loopback_destination():
    probe = {"parent_pid": 1234, "child_pid": 5678, "port": 45555}
    records = [
        _event("1234", "45555"),
        _event("0x162e", "45555"),
        _event("9999", "45555"),
        _event("5678", "45556"),
        _event("5678", "45555", address="127.0.0.2"),
        _event("5678", "45555", direction="%%14592"),
        _event("5678", "45555", event_id="5157"),
    ]
    assert observed_probe_processes(records, probe) == {1234, 5678}
    assert observed_probe_processes(records[0:1], probe) == {1234}


def test_probe_creates_only_two_local_connections():
    result = generate_connections()
    assert result["parent_pid"] > 0
    assert result["child_pid"] > 0
    assert result["parent_pid"] != result["child_pid"]
    assert 0 < result["port"] < 65536


def test_probe_cannot_claim_child_observation_with_one_process():
    with pytest.raises(ValueError, match="distinct"):
        observed_probe_processes(
            [_event("1234", "45555")],
            {"parent_pid": 1234, "child_pid": 1234, "port": 45555},
        )


def test_probe_result_is_explicitly_not_a_product_attestation(tmp_path, monkeypatch):
    probe_path = tmp_path / "probe.json"
    events_path = tmp_path / "events.json"
    result_path = tmp_path / "result.json"
    probe_path.write_text(
        json.dumps({"parent_pid": 1234, "child_pid": 5678, "port": 45555}),
        encoding="utf-8",
    )
    events_path.write_text(
        json.dumps([_event("1234", "45555"), _event("5678", "45555")]), encoding="utf-8"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "verify",
            "--probe",
            str(probe_path),
            "--events",
            str(events_path),
            "--result",
            str(result_path),
        ],
    )
    assert main() == 0
    assert json.loads(result_path.read_text(encoding="utf-8")) == {
        "scope": "synthetic_loopback_only",
        "parent_seen": True,
        "child_seen": True,
        "product_attestation": False,
    }


def test_missing_child_cannot_write_success_result(tmp_path, monkeypatch):
    probe_path = tmp_path / "probe.json"
    events_path = tmp_path / "events.json"
    result_path = tmp_path / "result.json"
    probe_path.write_text(
        json.dumps({"parent_pid": 1234, "child_pid": 5678, "port": 45555}),
        encoding="utf-8",
    )
    events_path.write_text(json.dumps([_event("1234", "45555")]), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "verify",
            "--probe",
            str(probe_path),
            "--events",
            str(events_path),
            "--result",
            str(result_path),
        ],
    )
    assert main() == 1
    assert not result_path.exists()
