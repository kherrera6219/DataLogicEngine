"""Local, content-free coverage report. Never writes labels or authorizes a run."""

import argparse
import json
from pathlib import Path
import sys

from .loader import DatasetError, manifest, verify_manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--snapshot",
        type=Path,
        help="Create a new private snapshot without overwriting any file",
    )
    group.add_argument(
        "--verify", type=Path, help="Require an exact match to a saved snapshot"
    )
    args = parser.parse_args(argv)
    try:
        report = (
            verify_manifest(args.input, args.verify)
            if args.verify
            else manifest(args.input)
        )
        output = json.dumps(report, indent=2, sort_keys=True)
        if args.snapshot:
            with args.snapshot.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(output + "\n")
    except DatasetError as exc:
        print(f"Validation failed on {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"File operation failed ({type(exc).__name__})", file=sys.stderr)
        return 1
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
