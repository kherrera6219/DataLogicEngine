"""Report only the pinned, staged Windows OCR subset. No installation or network I/O."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

if __package__:
    from scripts import stage_windows_ocr as stage
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import stage_windows_ocr as stage


def _package(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "spdx_id": record["SPDXID"],
        "name": record["name"],
        "version": record.get("versionInfo") or "unknown",
        "declared_license": record.get("licenseDeclared") or "NOASSERTION",
        "concluded_license": record.get("licenseConcluded") or "NOASSERTION",
        "download_location": record.get("downloadLocation") or "NOASSERTION",
        "purl": [
            ref["referenceLocator"]
            for ref in record.get("externalRefs", [])
            if ref["referenceType"] == "purl"
        ],
    }


def _membership(edge: dict[str, Any]) -> bool:
    # This upstream SPDX document uses OTHER with an explicit membership
    # statement. Build tools and other installer dependencies are not shipped files.
    return edge["relationshipType"] == "CONTAINS" or (
        edge["relationshipType"] == "OTHER"
        and edge.get("comment")
        == "The file is part of the package and included in the installer."
    )


def inspect_runtime(directory: Path) -> dict[str, Any]:
    lock_bytes = stage.LOCK.read_bytes()
    lock = json.loads(lock_bytes)
    if stage.is_native_winrt_lock(lock):
        stage.verify_native_runtime()
        if not directory.is_dir() or directory.resolve() != directory.absolute():
            raise ValueError(f"Missing or linked OCR directory: {directory}")
        notice = stage.NOTICES_PATH
        # WinRT is supplied by the OS. The only staged file is the notice,
        # and unexpected subdirectories could contain legacy binaries too.
        if {entry.name for entry in directory.iterdir()} != {notice.name}:
            raise ValueError("Expected only the native OCR notice in the payload")
        digest = hashlib.sha256(notice.read_bytes()).hexdigest()
        stage.check_file(directory / notice.name, digest)
        return {
            "scope": "staged native Windows OCR payload (notice only)",
            "engine": lock["engine"],
            "provider": lock["provider"],
            "bundled_binaries": False,
            "runtime_hashes_verified": True,
            "pin": "config/windows-ocr.json",
            "pin_sha256": hashlib.sha256(lock_bytes).hexdigest(),
            "file_count": 1,
            "binary_count": 0,
            "mapped_package_count": 0,
            "unresolved_binaries": [],
            "network_capable_dlls": [],
            "copyleft_dlls": [],
            "binaries": [],
            "supplemental": [
                {
                    "path": notice.name,
                    "sha256": digest,
                    "origin": "deploy/ocr/THIRD-PARTY-NOTICES.txt",
                }
            ],
            "upstream_static_links": [],
            "license_review": "native_os_component",
            "release_authorized": False,
        }
    stage.verify_runtime(directory)
    files = stage.expected_files()
    inventory = (directory / "tesseract.spdx.json").read_bytes()
    if (
        hashlib.sha256(inventory).hexdigest()
        != lock["source_sha256"][lock["inventory"]]
    ):
        raise ValueError("OCR inventory no longer matches the pin")
    spdx = json.loads(inventory)
    packages = {entry["SPDXID"]: entry for entry in spdx["packages"]}
    by_name = {entry["fileName"].removeprefix("./"): entry for entry in spdx["files"]}
    ids = [item["SPDXID"] for item in [*spdx["packages"], *spdx["files"]]]
    if len(ids) != len(set(ids)) or len(by_name) != len(spdx["files"]):
        raise ValueError("Ambiguous SPDX identifiers or paths")

    binaries = []
    supplemental = []
    mapped: set[str] = set()
    unresolved = []
    for name, digest in sorted(files.items()):
        if not name.lower().endswith((".dll", ".exe")):
            origin = {
                "tesseract.spdx.json": lock["inventory"],
                "tessdata/eng.traineddata": "model revision " + lock["model_revision"],
                "LICENSE": "installer doc/LICENSE",
                "tessdata/LICENSE": "installer doc/LICENSE",
            }.get(name, "unknown")
            supplemental.append({"path": name, "sha256": digest, "origin": origin})
            continue
        record = by_name.get(name)
        owners: set[str] = set()
        if record is not None:
            checksums = {
                item["checksumValue"].lower()
                for item in record["checksums"]
                if item["algorithm"] == "SHA256"
            }
            if checksums != {digest}:
                raise ValueError(f"SPDX SHA256 mismatch for {name}")
            owners = {
                edge["spdxElementId"]
                for edge in spdx["relationships"]
                if edge["relatedSpdxElement"] == record["SPDXID"] and _membership(edge)
            }
        owner = next(iter(owners)) if len(owners) == 1 else None
        if owner and owner in packages:
            mapped.add(owner)
            package = _package(packages[owner])
        else:
            unresolved.append(name)
            package = None
        binaries.append(
            {
                "path": name,
                "sha256": digest,
                "spdx_file_id": record["SPDXID"] if record else "unknown",
                "file_license_concluded": (record or {}).get("licenseConcluded")
                or "NOASSERTION",
                "package": package,
            }
        )
    static_links = [
        {
            "from": edge["spdxElementId"],
            "to": _package(packages[edge["relatedSpdxElement"]]),
        }
        for edge in spdx["relationships"]
        if edge["relationshipType"] == "STATIC_LINK" and edge["spdxElementId"] in mapped
    ]
    return {
        "scope": "staged Windows OCR subset",
        "runtime_hashes_verified": True,
        "pin": "config/windows-ocr.json",
        "pin_sha256": hashlib.sha256(lock_bytes).hexdigest(),
        "release": lock["release"],
        "pinned_source_sha256": lock["source_sha256"],
        "spdx_version": spdx["spdxVersion"],
        "file_count": len(files),
        "binary_count": len(binaries),
        "mapped_package_count": len(mapped),
        "unresolved_binaries": unresolved,
        "binaries": binaries,
        "supplemental": supplemental,
        "upstream_static_links": static_links,
        "license_review": "owner_review_pending",
        "release_authorized": False,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    try:
        runtime = args.runtime
        if runtime is None:
            runtime = (
                stage.ROOT / "dist" / "DataLogic_Backend" / "ocr"
                if stage.is_native_winrt_lock()
                else stage.STAGED
            )
        report = inspect_runtime(runtime)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"OCR inventory verification failed: {exc}")
    print(json.dumps(report, indent=2, sort_keys=True))
    return int(bool(report["unresolved_binaries"]))


if __name__ == "__main__":
    raise SystemExit(main())
