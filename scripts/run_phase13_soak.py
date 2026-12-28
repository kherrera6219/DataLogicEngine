"""Run a real Phase 13 resource soak or an explicitly non-qualifying short observation."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.observability.soak import (  # noqa: E402
    SOAK_PROFILES,
    InstalledObserver,
    collect_resource_sample,
    continuous_installed_observation,
    evaluate_soak,
    read_load_counter,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=sorted(SOAK_PROFILES), required=True)
    parser.add_argument("--runtime-root", type=Path, default=Path.cwd())
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--installed-application", action="store_true")
    parser.add_argument(
        "--installed-root", type=Path, help="Verified Windows installation directory"
    )
    parser.add_argument(
        "--inventory", type=Path, help="Matching release-content-inventory.json"
    )
    parser.add_argument(
        "--load-counter",
        type=Path,
        help="Live stress-driver JSON with backend_pid, Unix timestamp and completed_requests",
    )
    parser.add_argument(
        "--engineering-duration-seconds",
        type=float,
        help="Shortens the run and forces a non-qualifying engineering result.",
    )
    parser.add_argument("--engineering-interval-seconds", type=float)
    args = parser.parse_args()

    profile = SOAK_PROFILES[args.profile]
    duration = float(profile.required_duration_seconds)
    interval = float(profile.sample_interval_seconds)
    engineering_override = args.engineering_duration_seconds is not None
    if engineering_override:
        if (
            not math.isfinite(args.engineering_duration_seconds)
            or args.engineering_duration_seconds <= 0
        ):
            parser.error("--engineering-duration-seconds must be positive")
        duration = args.engineering_duration_seconds
        interval = args.engineering_interval_seconds or min(1.0, duration / 2)
        if not math.isfinite(interval) or interval <= 0:
            parser.error("--engineering-interval-seconds must be positive")

    observer = None
    if args.installed_application:
        if os.name != "nt" or not args.installed_root or not args.inventory:
            parser.error(
                "Installed sampling requires Windows, --installed-root and --inventory"
            )
        if profile.name == "stress24" and not args.load_counter:
            parser.error("Installed stress sampling requires --load-counter")
        try:
            observer = InstalledObserver(
                args.runtime_root, args.installed_root, args.inventory
            )
        except (OSError, ValueError, KeyError, TypeError):
            parser.error("Unable to verify installed target and release inventory")

    def sample():
        if observer is None:
            return collect_resource_sample(args.runtime_root)
        try:
            row = observer.sample()
            if args.load_counter:
                row["workload_total"] = read_load_counter(
                    args.load_counter, row["process_id"], interval
                )
            return row
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            return {"sample_error": "installed_process_or_workload_observation_failed"}

    samples = [sample()]
    started = time.monotonic()
    samples[0]["elapsed_seconds"] = 0.0
    while (
        not samples[-1].get("sample_error")
        and samples[-1]["elapsed_seconds"] < duration
    ):
        remaining = duration - (time.monotonic() - started)
        time.sleep(min(interval, max(0.0, remaining)))
        current = sample()
        current["elapsed_seconds"] = time.monotonic() - started
        samples.append(current)
    observed_duration = time.monotonic() - started
    installed_proof = observer is not None and continuous_installed_observation(
        profile, samples
    )
    report = evaluate_soak(
        profile,
        samples,
        observed_duration_seconds=observed_duration,
        installed_application=installed_proof and not engineering_override,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "schema_version",
                    "profile",
                    "status",
                    "resource_checks_passed",
                    "qualifies_cp13_e",
                )
            },
            indent=2,
            sort_keys=True,
        )
    )
    if args.installed_application and not engineering_override:
        return 0 if report["qualifies_cp13_e"] else 1
    return 0 if report["resource_checks_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
