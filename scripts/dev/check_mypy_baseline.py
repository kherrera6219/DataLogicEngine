"""Ratchet gate for mypy: no file may gain type errors.

Runs mypy (configured in pyproject.toml) and compares the error count of every
file with config/mypy-baseline.json.

* A file whose count rises above its baseline, or a new file with errors,
  fails the gate.
* A file whose count falls below its baseline also fails the gate until the
  baseline is lowered with ``--update``, so fixed errors stay fixed.

Usage:
    python scripts/dev/check_mypy_baseline.py            # check
    python scripts/dev/check_mypy_baseline.py --update   # rewrite the baseline
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BASELINE_PATH = REPO_ROOT / "config" / "mypy-baseline.json"
ERROR_LINE = re.compile(r"^(?P<path>[^:\n]+\.pyi?):\d+(?::\d+)?: error: ")


class MypyRunError(RuntimeError):
    """mypy did not produce a usable result."""


def run_mypy() -> tuple[Counter[str], str]:
    completed = subprocess.run(
        [sys.executable, "-m", "mypy", "--no-error-summary", "--show-error-codes"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    # Exit code 0 = clean, 1 = type errors found; anything else is a crash or
    # a usage error and must not be read as a count.
    if completed.returncode not in (0, 1):
        raise MypyRunError(
            f"mypy exited with status {completed.returncode}:\n"
            f"{completed.stdout}{completed.stderr}"
        )
    counts: Counter[str] = Counter()
    for line in completed.stdout.splitlines():
        match = ERROR_LINE.match(line)
        if match:
            counts[match.group("path").replace("\\", "/")] += 1
    if completed.returncode == 1 and not counts:
        raise MypyRunError(
            "mypy reported failure but no error lines were parsed:\n"
            f"{completed.stdout}{completed.stderr}"
        )
    return counts, completed.stdout


def load_baseline() -> dict[str, int]:
    data = json.loads(BASELINE_PATH.read_text(encoding="utf-8"))
    return {str(path): int(count) for path, count in data["files"].items()}


def write_baseline(counts: Counter[str]) -> None:
    payload = {
        "description": (
            "Per-file mypy error counts allowed by scripts/dev/check_mypy_baseline.py. "
            "Counts may only go down. Regenerate with --update after fixing errors."
        ),
        "total": sum(counts.values()),
        "files": dict(sorted(counts.items())),
    }
    BASELINE_PATH.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def compare(
    baseline: dict[str, int], actual: Counter[str]
) -> tuple[list[str], list[str]]:
    regressions: list[str] = []
    improvements: list[str] = []
    for path in sorted(set(baseline) | set(actual)):
        allowed = baseline.get(path, 0)
        found = actual.get(path, 0)
        if found > allowed:
            regressions.append(f"{path}: {found} errors (baseline {allowed})")
        elif found < allowed:
            improvements.append(f"{path}: {found} errors (baseline {allowed})")
    return regressions, improvements


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--update", action="store_true", help="rewrite the baseline")
    args = parser.parse_args(argv)

    counts, output = run_mypy()
    total = sum(counts.values())

    if args.update:
        write_baseline(counts)
        print(f"[OK] Baseline written: {total} errors in {len(counts)} files.")
        return 0

    baseline = load_baseline()
    regressions, improvements = compare(baseline, counts)
    if regressions:
        print(output)
        print("[FAIL] mypy errors increased:")
        print("\n".join(f"  {line}" for line in regressions))
        return 1
    if improvements:
        print("[FAIL] mypy errors decreased; lower the baseline with --update:")
        print("\n".join(f"  {line}" for line in improvements))
        return 1
    print(f"[OK] mypy matches the baseline: {total} errors in {len(counts)} files.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
