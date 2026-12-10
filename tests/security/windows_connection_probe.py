"""Synthetic loopback feasibility probe, not a product egress attestation."""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree


def generate_connections() -> dict[str, int]:
    """Make one local connection here and one in a separate Python process."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    listener.settimeout(10)
    port = listener.getsockname()[1]
    code = (
        "import os,socket,sys\n"
        "print(os.getpid(), flush=True)\n"
        "connection=socket.create_connection(('127.0.0.1',int(sys.argv[1])),timeout=5)\n"
        "connection.close()\n"
    )
    child = subprocess.Popen(
        [sys.executable, "-c", code, str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=5):
            pass
        for _ in range(2):
            connection, _address = listener.accept()
            connection.close()
        stdout, stderr = child.communicate(timeout=10)
        if child.returncode:
            raise RuntimeError(f"local child connection failed: {stderr[:200]}")
        return {
            "parent_pid": os.getpid(),
            "child_pid": int(stdout.strip()),
            "port": port,
        }
    finally:
        listener.close()
        if child.poll() is None:
            child.kill()
            child.communicate(timeout=5)


def observed_probe_processes(events: list[str], probe: dict[str, int]) -> set[int]:
    """Extract matching outbound 5156 events without exposing other event data."""
    expected = {probe["parent_pid"], probe["child_pid"]}
    if len(expected) != 2 or any(type(pid) is not int or pid <= 0 for pid in expected):
        raise ValueError("probe requires two distinct positive process IDs")
    if type(probe["port"]) is not int or not 0 < probe["port"] < 65536:
        raise ValueError("probe port is invalid")
    seen = set()
    for event_xml in events:
        root = ElementTree.fromstring(event_xml)
        event_id = root.findtext(".//{*}System/{*}EventID")
        if event_id != "5156":
            continue
        fields = {
            element.attrib.get("Name"): element.text or ""
            for element in root.findall(".//{*}EventData/{*}Data")
        }
        process = fields.get("ProcessID", "")
        try:
            pid = int(process, 16 if process.lower().startswith("0x") else 10)
            port = int(fields.get("DestPort", ""))
        except ValueError:
            continue
        if (
            pid in expected
            and port == probe["port"]
            and fields.get("DestAddress") == "127.0.0.1"
            and fields.get("Direction") == "%%14593"
        ):
            seen.add(pid)
    return seen


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("connect", "verify"))
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--events", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args()
    if args.mode == "connect":
        args.probe.write_text(json.dumps(generate_connections()), encoding="utf-8")
        return 0
    if args.events is None or args.result is None:
        parser.error("verify requires --events and --result")
    probe = json.loads(args.probe.read_text(encoding="utf-8"))
    events = json.loads(args.events.read_text(encoding="utf-8-sig"))
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, list):
        raise ValueError("event input must be a list")
    observed = observed_probe_processes(events, probe)
    expected = {probe["parent_pid"], probe["child_pid"]}
    if observed != expected:
        print(
            f"Observer missed {len(expected - observed)} synthetic process connection(s)"
        )
        return 1
    args.result.write_text(
        json.dumps(
            {
                "scope": "synthetic_loopback_only",
                "parent_seen": True,
                "child_seen": True,
                "product_attestation": False,
            }
        ),
        encoding="utf-8",
    )
    print(
        "Observed both synthetic loopback connections; product egress is not attested"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
