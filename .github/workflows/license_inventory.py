"""CR-E2 offline license inventory. Metadata does not grant redistribution rights."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[2]
SERVICE_ROLES = {"postgresql", "redis", "neo4j", "chromadb", "object_store_candidate"}
SHA256 = r"[0-9a-f]{64}"
# Owner/legal approval is required before adding any copyleft identifier here.
APPROVED_COPYLEFT_LICENSES: frozenset[str] = frozenset()
_COPYLEFT_TOKEN_RE = re.compile(
    r"\b(?:AGPL|GPL|LGPL|SSPL|BSL|CDDL|CPL|EPL|EUPL|OSL|RPL)(?:-[0-9.]+(?:-(?:only|or-later))?)?\b",
    re.IGNORECASE,
)

# Reproduce from npm tarballs matching these lock integrities. Check package/package.json
# name and version, then SHA-256 the unmodified package/LICENSE member. CI compares
# the recorded package identities offline and never fetches or extracts archives.
LICENSE_FILES = {
    "node_modules/browser-assert": {
        "version": "1.2.1",
        "integrity": "sha512-nfulgvOR6S4gt9UKCeGJOuSGBPGiFT6oQ/2UBnvTY/5aQ1PnksW72fhZkM30DzoRRv2WpwZf1vHHEr3mtuXIWQ==",
        "sha256": "69861e91ccd3b3ed6410c971e2f94cfc1e7e618fba81723399b64f9e136e6de8",
        "source": "package/LICENSE heading",
        "declaration": "The MIT License (MIT)",
    },
    "node_modules/xmlhttprequest-ssl": {
        "version": "2.1.2",
        "integrity": "sha512-TEU+nJVUUnA4CYJFLvK5X9AOeH4KvDvhIfm0vV1GaQRtchnG0hgK5p8hw/xjv8cunWYCsiPCSDzObPyhEwq3KQ==",
        "sha256": "a5f35901ee8b2039a7431144c23dd10bd47c1d07bcee0cd3a536421d86412214",
        "source": "package/package.json licenses[0].type",
        "declaration": "MIT",
    },
}


def record(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    return value


def read_lock(path: Path) -> dict[str, Any]:
    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError(f"Duplicate key in {path.name}")
        return result

    return record(
        json.loads(path.read_text("utf-8"), object_pairs_hook=unique_keys), path.name
    )


def field(item: dict[str, Any], key: str, label: str) -> str:
    value = item.get(key)
    if (
        not isinstance(value, str)
        or not value.strip()
        or value.strip().upper()
        in {"NONE", "UNKNOWN", "NOASSERTION", "N/A", "UNLICENSED"}
    ):
        raise ValueError(f"{label}: missing or unusable {key}")
    return value


def service_inventory(lock: dict[str, Any]) -> dict[str, Any]:
    runtime = record(lock.get("runtime"), "runtime")
    services = record(lock.get("services"), "services")
    if runtime.get("name") != "podman" or not SERVICE_ROLES.issubset(services):
        raise ValueError("Expected Podman and all five service roles")
    if not re.fullmatch(SHA256, field(runtime, "windows_x64_msi_sha256", "podman")):
        raise ValueError("Invalid Podman installer digest")
    assets = {
        "runtime": {
            "name": "podman",
            "version": field(runtime, "version", "podman"),
            "license": field(runtime, "license", "podman"),
            "sha256": runtime["windows_x64_msi_sha256"],
        }
    }
    for role, data in services.items():
        item = record(data, role)
        if not role.strip() or role in assets:
            raise ValueError("Invalid service role")
        image = field(item, "image", role)
        platform_digest = field(item, "linux_amd64_digest", role)
        if not re.fullmatch(r"[^@\s]+@sha256:" + SHA256, image) or not re.fullmatch(
            "sha256:" + SHA256, platform_digest
        ):
            raise ValueError(f"{role}: missing or invalid image digest")
        assets[role] = {
            "name": field(item, "product", role)
            if "product" in item or role == "object_store_candidate"
            else role,
            "version": field(item, "version", role),
            "license": field(item, "license", role),
            "image": image,
            "linux_amd64_digest": platform_digest,
        }
    return assets


def frontend_inventory(lock: dict[str, Any]) -> dict[str, Any]:
    packages = record(lock.get("packages"), "packages")
    root = record(packages.get(""), "package-lock root")
    if lock.get("lockfileVersion") != 3 or len(packages) < 2:
        raise ValueError("Expected a nonempty npm v3 lock")
    for group in ("dependencies", "devDependencies", "optionalDependencies"):
        for name in record(root.get(group, {}), group):
            if f"node_modules/{name}" not in packages:
                raise ValueError(f"Missing direct npm dependency: {name}")
    inventory = {}
    for path, data in packages.items():
        if path == "":
            continue
        item = record(data, path)
        if not path.startswith("node_modules/") or item.get("link"):
            raise ValueError(f"Unsupported package path or link: {path}")
        version = field(item, "version", path)
        row: dict[str, Any] = {"version": version}
        evidence = LICENSE_FILES.get(path)
        if "license" not in item and evidence:
            name = path.removeprefix("node_modules/")
            if (
                version != evidence["version"]
                or item.get("name", name) != name
                or item.get("integrity") != evidence["integrity"]
            ):
                raise ValueError(
                    f"{path}: license file evidence no longer matches lock"
                )
            row.update(
                license=None, license_file={"path": "package/LICENSE", **evidence}
            )
        else:
            row["license"] = field(item, "license", path)
        inventory[path] = row
    return inventory


def python_pins(text: str) -> list[str]:
    """Preserve each marker-specific requirement. The lock contains no license data."""
    pins = []
    for line in text.replace("\\\n", " ").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        pin, _, hashes = line.partition("--hash=")
        if not re.fullmatch(
            r"[\w.-]+==[^;\s*]+(?:\s*;\s*.+)?", pin.strip()
        ) or not re.fullmatch(
            rf"sha256:{SHA256}(?:\s+--hash=sha256:{SHA256})*", hashes.strip()
        ):
            raise ValueError("Expected exact hashed pins in requirements.lock")
        pins.append(pin.strip())
    if not pins:
        raise ValueError("Empty requirements.lock")
    return pins


NATIVE_WINRT_OCR_MARKER = (
    "OCR runtime mode  native-os-winrt (zero bundled third-party OCR packages)"
)


def ocr_notices_inventory(text: str) -> dict[str, Any]:
    """Validate explicit package license declarations in deploy/ocr/THIRD-PARTY-NOTICES.txt."""
    lines = text.splitlines()
    has_native_marker = any(line.strip() == NATIVE_WINRT_OCR_MARKER for line in lines)
    packages: dict[str, dict[str, str]] = {}
    for index, line in enumerate(lines):
        if not line.startswith("Package license  "):
            continue
        if (
            index < 4
            or not lines[index - 1].startswith("Included files   ")
            or not lines[index - 2].strip() == ""
            or not lines[index - 3].startswith("====")
        ):
            raise ValueError(f"OCR notices line {index + 1}: malformed package header")
        package_name = lines[index - 4].strip()
        if not package_name:
            raise ValueError(f"OCR notices line {index + 1}: missing package name")
        if package_name in packages:
            raise ValueError(f"OCR notices: duplicate package {package_name}")
        included_files = lines[index - 1][len("Included files   ") :].strip()
        declared = line[len("Package license  ") :].strip()
        entry: dict[str, str] = {
            "included_files": field(
                {"included_files": included_files}, "included_files", package_name
            ),
            "license": field({"license": declared}, "license", package_name),
        }
        for cursor in range(index + 1, min(index + 5, len(lines))):
            candidate = lines[cursor]
            if candidate.startswith("Upstream SPDX    "):
                entry["upstream_spdx"] = candidate[len("Upstream SPDX    ") :].strip()
            elif candidate.startswith("Package URL      "):
                entry["package_url"] = candidate[len("Package URL      ") :].strip()
            elif candidate.startswith("--- ") or not candidate.strip():
                break
        packages[package_name] = entry
    if not packages:
        if has_native_marker:
            return {"mode": "native_os_winrt", "package_count": 0, "packages": {}}
        raise ValueError("OCR notices: no package license entries found")
    return {"package_count": len(packages), "packages": packages}


def _check_strict_license_value(
    scope: str,
    name: str,
    value: str,
    violations: list[str],
    *,
    label: str = "license",
) -> None:
    if "NOASSERTION" in value.upper():
        violations.append(f"noassertion:{scope}:{name}:{label}={value}")
        return
    if value.strip() in APPROVED_COPYLEFT_LICENSES:
        return
    if _COPYLEFT_TOKEN_RE.search(value):
        violations.append(f"unapproved_copyleft:{scope}:{name}:{label}={value}")


def strict_violations(report: dict[str, Any], root: Path = ROOT) -> list[str]:
    """Return strict-mode license compliance violations (UP-7.6).

    Flags any ``NOASSERTION`` marker (including OCR ``upstream_spdx``), any
    missing license file / notice file, and any unapproved copyleft identifier.
    """
    violations: list[str] = []
    if not (root / "THIRD-PARTY-NOTICES.txt").is_file():
        violations.append("missing_license_file:repo:THIRD-PARTY-NOTICES.txt")
    if not (root / "deploy/ocr/THIRD-PARTY-NOTICES.txt").is_file():
        violations.append(
            "missing_license_file:repo:deploy/ocr/THIRD-PARTY-NOTICES.txt"
        )
    for role, row in sorted((report.get("services") or {}).items()):
        lic = row.get("license")
        if not isinstance(lic, str) or not lic.strip():
            violations.append(f"missing_license_file:services:{role}")
        else:
            _check_strict_license_value("services", role, lic, violations)
    for path, row in sorted((report.get("frontend") or {}).items()):
        lic = row.get("license")
        if lic is None:
            evidence = row.get("license_file")
            if (
                not isinstance(evidence, dict)
                or not evidence.get("path")
                or not evidence.get("sha256")
                or not evidence.get("declaration")
            ):
                violations.append(f"missing_license_file:frontend:{path}")
            else:
                _check_strict_license_value(
                    "frontend",
                    path,
                    str(evidence["declaration"]),
                    violations,
                    label="license_file.declaration",
                )
        elif isinstance(lic, str):
            _check_strict_license_value("frontend", path, lic, violations)
        else:
            violations.append(f"missing_license_file:frontend:{path}")
    ocr_packages = (report.get("ocr_notices") or {}).get("packages") or {}
    for pkg_name, row in sorted(ocr_packages.items()):
        lic = row.get("license")
        if not isinstance(lic, str) or not lic.strip():
            violations.append(f"missing_license_file:ocr:{pkg_name}")
        else:
            _check_strict_license_value("ocr", pkg_name, lic, violations)
        upstream = row.get("upstream_spdx")
        if isinstance(upstream, str) and upstream.strip():
            _check_strict_license_value(
                "ocr",
                pkg_name,
                upstream,
                violations,
                label="upstream_spdx",
            )
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json-report", type=Path, required=True)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail on any NOASSERTION, missing license file, or unapproved copyleft license",
    )
    args = parser.parse_args(argv)
    report: dict[str, Any]
    try:
        assets = service_inventory(
            read_lock(ROOT / "deploy/internal-data-plane.candidate-lock.json")
        )
        frontend = frontend_inventory(read_lock(ROOT / "frontend/package-lock.json"))
        pins = python_pins((ROOT / "requirements.lock").read_text("utf-8"))
        ocr_notices = ocr_notices_inventory(
            (ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt").read_text("utf-8")
        )
    except (OSError, ValueError) as exc:
        report = {"status": "failed", "error": str(exc)}
        print("License inventory failed:", json.dumps(str(exc)))
    else:
        gaps = [path for path, row in frontend.items() if row["license"] is None]
        report = {
            "status": "inventory_complete_for_services_and_frontend",
            "services": assets,
            "frontend": frontend,
            "frontend_missing_license_field": gaps,
            "ocr_notices": ocr_notices,
            "python": {"license_metadata": "unavailable_in_lock", "pins": pins},
            "redistribution": "requires_separate_review",
        }
        print(
            f"License inventory: {len(assets)} service assets, {len(frontend)} npm entries, "
            f"{ocr_notices['package_count']} OCR notice packages."
        )
        print(
            f"Missing npm license fields covered by recorded file evidence: {json.dumps(gaps)}"
        )
        print(
            f"Python: {len(pins)} pins without license metadata. Redistribution review remains open."
        )
        if args.strict:
            violations = strict_violations(report, ROOT)
            report["strict"] = True
            report["strict_violations"] = violations
            if violations:
                report["status"] = "failed_strict"
                print(
                    f"Strict license gate failed with {len(violations)} violation(s)."
                )
    args.json_report.parent.mkdir(parents=True, exist_ok=True)
    args.json_report.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return int(report["status"] in {"failed", "failed_strict"})


if __name__ == "__main__":
    raise SystemExit(main())
