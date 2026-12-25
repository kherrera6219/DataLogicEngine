"""Offline entry point for a clean-root managed recovery drill."""

from __future__ import annotations

import argparse
import getpass
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.storage.managed_restore import restore_managed_backup_offline  # noqa: E402
from backend.product_version import PRODUCT_VERSION  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("target_root", type=Path)
    parser.add_argument(
        "--lock",
        type=Path,
        default=ROOT / "deploy" / "internal-data-plane.candidate-lock.json",
    )
    parser.add_argument("--product-version", default=PRODUCT_VERSION)
    parser.add_argument(
        "--profile", choices=("qualification", "production"), default="qualification"
    )
    parser.add_argument("--runtime", default="podman")
    if sys.argv[1:2] == ["--recover-pending"]:
        from backend.storage.managed_restore import recover_managed_restore_offline

        recovery = argparse.ArgumentParser(
            description="Recover an interrupted offline restore"
        )
        recovery.add_argument("--recover-pending", type=Path, required=True)
        root = recovery.parse_args().recover_pending
        print(json.dumps({"recovered": recover_managed_restore_offline(root)}))
        return 0
    args = parser.parse_args()
    secret = getpass.getpass("Portable recovery secret: ")
    result = restore_managed_backup_offline(
        args.archive,
        args.target_root,
        recovery_secret=secret,
        product_version=args.product_version,
        lock_path=args.lock,
        profile=args.profile,
        runtime_binary=args.runtime,
    )
    print(json.dumps(result, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
