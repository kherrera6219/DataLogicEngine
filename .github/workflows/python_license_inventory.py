"""CR-E2. Match active Python pins to local wheel license evidence offline."""

from __future__ import annotations

import argparse
import base64
from collections import defaultdict
import csv
import hashlib
from importlib import metadata
import io
import json
from pathlib import Path, PureWindowsPath
import platform
import re
import sys

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from license_inventory import ROOT, python_pins


# A NOTICE, README or source file alone does not establish license-file coverage.
LICENSE_NAME = re.compile(
    r"(?:^|[._-])(?:licen[cs]e|copying|copyright)(?:$|[._-])", re.IGNORECASE
)
REVIEW = {"missing_license_file", "missing_license_metadata"}


def _license_files(dist, issues):
    """Read raw RECORD because a Windows wheel can use both slash conventions."""
    rows = defaultdict(set)
    for row in csv.reader(io.StringIO(dist.read_text("RECORD") or ""), strict=True):
        if len(row) != 3:
            raise ValueError("Malformed RECORD entry")
        path, digest, size = row
        path = path.replace("\\", "/")
        name = path.split("/")[-1]
        if LICENSE_NAME.search(name) and not name.lower().endswith(
            (".py", ".pyc", ".exe", ".dll", ".json")
        ):
            rows[path].add((digest, size))

    root = Path(dist.locate_file("")).resolve(strict=True)
    verified = {}
    for path, entries in sorted(rows.items()):
        if (
            PureWindowsPath(path).anchor
            or ":" in path
            or any(part in ("", ".", "..") for part in path.split("/"))
        ):
            issues.add("unsafe_license_path")
            continue
        target = root / path
        if target.resolve() != target:
            issues.add("unsafe_license_path")
            continue
        if not target.is_file() or not target.stat().st_size:
            issues.add("invalid_license_file")
            continue
        with target.open("rb") as stream:
            digest_bytes = hashlib.file_digest(stream, "sha256").digest()
        expected = "sha256=" + base64.urlsafe_b64encode(digest_bytes).decode().rstrip(
            "="
        )
        # An unhashed duplicate cannot override a conflicting size or digest.
        size = str(target.stat().st_size)
        if not any(d == expected for d, _ in entries) or any(
            (d and d != expected) or (s and s != size) for d, s in entries
        ):
            issues.add("invalid_license_file")
            continue
        verified[path] = digest_bytes.hex()
    return verified


def _inspect_pin(req, matches):
    version = next(iter(req.specifier)).version
    row = {
        "version": version,
        "installed_versions": sorted(d.version for d in matches),
        "verified_files": {},
        "declared_files": [],
        "classifiers": [],
        "license_expression": None,
        "license_field": None,
    }
    if not matches:
        return dict(row, issues=["missing_distribution"])
    if len(matches) != 1:
        return dict(row, issues=["ambiguous_distribution"])
    dist = matches[0]
    if dist.version not in req.specifier:
        return dict(row, issues=["version_mismatch"])

    info = dist.metadata
    issues = set()
    classifiers = sorted(
        item for item in info.get_all("Classifier", []) if item.startswith("License ::")
    )
    expression = (info.get("License-Expression") or "").strip()
    field = (info.get("License") or "").strip()
    if not classifiers and not any(
        v.upper() not in {"", "NONE", "UNKNOWN", "NOASSERTION", "N/A", "UNLICENSED"}
        for v in (field, expression)
    ):
        issues.add("missing_license_metadata")
    files = _license_files(dist, issues)
    if not files:
        issues.add("missing_license_file")
    # Some legacy License fields contain entire license texts.
    if len(field) > 256 or "\n" in field:
        field = "text_sha256:" + hashlib.sha256(field.encode()).hexdigest()
    row.update(
        verified_files=files,
        declared_files=sorted(info.get_all("License-File", [])),
        classifiers=classifiers,
        license_expression=expression or None,
        license_field=field or None,
        issues=sorted(issues),
    )
    return row


def inspect_environment(lock_text: str, distributions) -> dict:
    active = {}
    inactive = []
    for pin in python_pins(lock_text.replace("\r\n", "\n")):
        req = Requirement(pin)
        if req.marker and not req.marker.evaluate():
            inactive.append(pin)
            continue
        name = canonicalize_name(req.name)
        if name in active or len(req.specifier) != 1:
            raise ValueError(f"Expected one active pin for {name}")
        active[name] = req
    if not active:
        raise ValueError("No active Python pins for this platform")
    installed = defaultdict(list)
    for dist in distributions:
        if dist.name and (name := canonicalize_name(dist.name)) in active:
            installed[name].append(dist)
    packages = {
        name: _inspect_pin(req, installed[name]) for name, req in sorted(active.items())
    }
    issues = {issue for row in packages.values() for issue in row["issues"]}
    return {
        "status": "failed"
        if issues - REVIEW
        else "review_required"
        if issues
        else "collected",
        "platform": sys.platform,
        "python": platform.python_version(),
        "lock_sha256": hashlib.sha256(lock_text.encode()).hexdigest(),
        "active": len(active),
        "inactive": inactive,
        "verified": sum(bool(row["verified_files"]) for row in packages.values()),
        "packages": packages,
        "redistribution": "requires_separate_review",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-report", type=Path, required=True)
    args = parser.parse_args()
    try:
        report = inspect_environment(
            (ROOT / "requirements.lock").read_bytes().decode("utf-8"),
            metadata.distributions(),
        )
    except (OSError, ValueError, csv.Error) as exc:
        report = {"status": "failed", "error": type(exc).__name__}
        print(f"Python license inventory failed: {exc}", file=sys.stderr)
    else:
        print(
            f"Verified license files for {report['verified']}/{report['active']} active Python pins."
        )
        for name, row in report["packages"].items():
            if row["issues"]:
                print(f"{name}=={row['version']}: {', '.join(row['issues'])}")
    args.json_report.parent.mkdir(parents=True, exist_ok=True)
    args.json_report.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", "utf-8"
    )
    return int(report["status"] == "failed")


if __name__ == "__main__":
    raise SystemExit(main())
