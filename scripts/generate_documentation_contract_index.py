#!/usr/bin/env python3
"""Generate the Phase 17 product/build contract parity index."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROUTE_REPORT = (
    ROOT
    / "reports"
    / "production-readiness"
    / "2026"
    / "phase-17"
    / "route-manifest.json"
)
DEFAULT_OUTPUT = ROOT / "docs" / "generated" / "PRODUCTION_CONTRACT_INDEX.md"
ENV_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")


def _json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _environment_keys(path: Path) -> list[str]:
    keys: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ENV_KEY.match(line.strip())
        if match:
            keys.append(match.group(1))
    return sorted(set(keys))


def _artifact_name(builder_path: Path) -> str:
    match = re.search(
        r"""(?m)^\s*artifactName:\s*["']?([^"'\r\n]+)""",
        builder_path.read_text(encoding="utf-8"),
    )
    if not match:
        raise ValueError("electron-builder artifactName is missing")
    return match.group(1).strip()


def _candidate(root: Path) -> dict[str, Any] | None:
    policy = _json(root / "docs" / "document-register.json")["policy"]
    return policy.get("current_engineering_candidate")


def verify_installer(path: Path, *, root: Path = ROOT) -> str:
    """Match a supplied file to the registered build without launching it."""
    candidate = _candidate(root)
    if not candidate:
        raise ValueError("No engineering candidate is registered")
    version = candidate["product_version"]
    source = candidate["source_commit"]
    if not re.fullmatch(r"[0-9a-f]{40}", source):
        raise ValueError("Expected a full build commit in the register")
    if path.name != candidate["installer"] or not path.is_file():
        raise ValueError(f"Expected the registered installer {candidate['installer']}")
    if path.stat().st_size != candidate["size_bytes"]:
        raise ValueError("Installer size differs from the registered build")
    with path.open("rb") as installer:
        digest = hashlib.file_digest(installer, "sha256").hexdigest()
    if digest != candidate["sha256"]:
        raise ValueError("Installer SHA-256 differs from the registered build")
    return (
        f"Matched registered {version} installer built from {source}. "
        f"SHA-256 {digest}. Signature and release approval require separate review."
    )


def render(*, root: Path = ROOT, route_report: Path = DEFAULT_ROUTE_REPORT) -> str:
    versions = _json(root / "config" / "product-versions.json")
    providers = _json(root / "config" / "provider_manifest.v1.json")
    services = _json(root / "deploy" / "internal-data-plane.candidate-lock.json")
    routes = _json(route_report)
    installer_report = _json(root / "reports" / "installer_integrity_report.json")
    packaging_report = _json(root / "reports" / "packaging_smoke_report.json")
    candidate = _candidate(root)
    openapi = yaml.safe_load(
        (root / "docs" / "openapi.yaml").read_text(encoding="utf-8")
    )
    environment = _environment_keys(root / ".env.template")
    product = versions["product"]
    if openapi["info"]["version"] != product["version"]:
        raise ValueError(
            f"OpenAPI info.version {openapi['info']['version']} does not match "
            f"product version {product['version']}"
        )
    route_summary = routes["summary"]
    installers = installer_report.get("results", {}).get("installers", [])
    installer = installers[0] if installers else {}
    installer_size = installer.get("size_bytes", "not_evaluated")
    installer_hash = installer.get("sha256", "not_evaluated")
    packaging_matches = packaging_report.get("installer_sha256") == installer_hash
    backend_readiness = packaging_report.get("backend_readiness", {})
    if candidate:
        artifact_name = candidate["installer"]
        installer_size = candidate["size_bytes"]
        installer_hash = candidate["sha256"]
        build_commit = candidate["source_commit"]
        signature = candidate["signature"]
        portable_readiness = candidate["portable_smoke"]
        portable_owner = candidate["portable_smoke"]
        installed_smoke = candidate["installed_acceptance"]
    else:
        artifact_name = installer.get("artifact", "not_evaluated")
        build_commit = installer_report.get("results", {}).get(
            "source_commit", "not_evaluated"
        )
        signature = (
            packaging_report.get("installer_signature_status", "not_evaluated")
            if packaging_matches
            else "not_evaluated"
        )
        portable_readiness = (
            str(backend_readiness.get("ready", False)).lower()
            if packaging_matches
            else "not_evaluated"
        )
        portable_owner = (
            str(
                backend_readiness.get("owner_verified_as_launch_descendant", False)
            ).lower()
            if packaging_matches
            else "not_evaluated"
        )
        installed_smoke = (
            str(
                packaging_report.get("installer_mode", {}).get("install_success", False)
            ).lower()
            if packaging_matches
            else "not_evaluated"
        )
    lines = [
        "# Generated production contract index",
        "",
        "> Generated by `scripts/generate_documentation_contract_index.py` from",
        "> repository authorities and live route inventory. Do not hand-edit.",
        "",
        "## Product and installer",
        "",
        "| Field | Authority value |",
        "|---|---|",
        f"| Product | `{product['name']}` |",
        f"| Product version | `{product['version']}` |",
        f"| Windows file version | `{product['windows_file_version']}` |",
        f"| Release channel | `{product['release_channel']}` |",
        f"| Installer artifact pattern | `{_artifact_name(root / 'frontend' / 'electron-builder.yml')}` |",
        f"| Package evidence version | `{candidate['product_version'] if candidate else 'not_evaluated'}` |",
        f"| Package and source version strings match | `{str(bool(candidate and candidate['product_version'] == product['version'])).lower()}` |",
        f"| Production authorized for registered artifact | `{str(bool(candidate and candidate.get('production_authorized') is True and candidate['product_version'] == product['version'])).lower()}` |",
        f"| Current local artifact | `{artifact_name}` |",
        f"| Current local artifact size | `{installer_size}` bytes |",
        f"| Current local artifact SHA-256 | `{installer_hash}` |",
        f"| Current build source commit | `{build_commit}` |",
        f"| Current artifact signature | `{signature}` |",
        f"| Packaged payload check | `{candidate['packaged_payload_check'] if candidate else 'not_evaluated'}` |",
        f"| Portable backend readiness | `{portable_readiness}` |",
        f"| Portable readiness listener owned by package | `{portable_owner}` |",
        f"| Installed-mode smoke accepted | `{installed_smoke}` |",
        f"| Live provider acceptance | `{candidate['live_provider_acceptance'] if candidate else 'not_evaluated'}` |",
        "",
        "Package evidence applies only to the build commit and SHA-256 above.",
        "Compare the commit with `git rev-parse HEAD` before testing a checkout.",
        "A later revision can retain the same product version.",
        "Review the [release decision](../RELEASE_READINESS_RECORD.md) and",
        "[open gates](../../TODO.md#pr90-follow-up) before any installation.",
        "",
        "From the repository root, supply the path to the installer for a read-only check.",
        "",
        "```text",
        'python scripts/generate_documentation_contract_index.py --check --verify-installer "<path-to-installer>"',
        "```",
        "",
        "## Provider and model allowlist",
        "",
        "| Provider ID | Label | Models | Request API | Key environment | Pricing |",
        "|---|---|---|---|---|---|",
    ]
    for provider in providers["providers"]:
        models = ", ".join(f"`{item['id']}`" for item in provider["models"])
        keys = ", ".join(f"`{item}`" for item in provider["api_key_environment"])
        lines.append(
            f"| `{provider['id']}` | {provider['label']} | {models} | "
            f"`{provider['request_api']}` | {keys} | `{provider['pricing']['status']}` |"
        )
    lines.extend(
        [
            "",
            "## Internal service candidate lock",
            "",
            (
                f"Status: `{services['status']}`. Runtime: `{services['runtime']['name']} {services['runtime']['version']}`. "
                f"Production provisioning authorized: `{str(services['production_provisioning_authorized']).lower()}`."
            ),
            "",
            "| Service key | Product | Version | Production approved | Candidate identity |",
            "|---|---|---|---|---|",
        ]
    )
    for key, service in services["services"].items():
        product_name = service.get("product", key)
        identity = service.get(
            "image", service.get("linux_amd64_digest", "not recorded")
        )
        lines.append(
            f"| `{key}` | `{product_name}` | `{service['version']}` | "
            f"`{str(service.get('production_approved', False)).lower()}` | `{identity}` |"
        )
    lines.extend(
        [
            "",
            "## API and live route inventory",
            "",
            "| Field | Value |",
            "|---|---|",
            f"| OpenAPI format | `{openapi['openapi']}` |",
            f"| OpenAPI title | `{openapi['info']['title']}` |",
            f"| OpenAPI document version | `{openapi['info']['version']}` |",
            f"| OpenAPI path count | `{len(openapi.get('paths', {}))}` |",
            f"| Live Flask route count | `{route_summary['routes']}` |",
            f"| Unclassified live routes | `{route_summary['unclassified']}` |",
            f"| GraphQL operations | `{route_summary['graphql_operations']}` |",
            f"| Electron IPC channels | `{route_summary['ipc_channels']}` |",
            "",
            "## Environment contract",
            "",
            (
                f"The tracked `.env.template` declares `{len(environment)}` unique keys. "
                "Presence in this generated list is configuration discoverability, not permission"
            ),
            "to use an unsupported deployment or bypass production validation.",
            "",
            "| Environment key |",
            "|---|",
            *[f"| `{key}` |" for key in environment],
            "",
            "## Generation authorities",
            "",
            "- `config/product-versions.json`",
            "- `config/provider_manifest.v1.json`",
            "- `docs/document-register.json`",
            "- `deploy/internal-data-plane.candidate-lock.json`",
            "- `reports/production-readiness/2026/phase-17/route-manifest.json`",
            "- `docs/openapi.yaml`",
            "- `.env.template`",
            "- `frontend/electron-builder.yml`",
            "- `reports/installer_integrity_report.json`",
            "- `reports/packaging_smoke_report.json`",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route-report", type=Path, default=DEFAULT_ROUTE_REPORT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--check", action="store_true")
    parser.add_argument(
        "--verify-installer",
        type=Path,
        help="With --check, also compare a local installer to the registered build",
    )
    args = parser.parse_args(argv)
    if args.verify_installer and not args.check:
        parser.error("--verify-installer requires --check")
    expected = render(route_report=args.route_report)
    if args.check:
        if (
            not args.output.is_file()
            or args.output.read_text(encoding="utf-8") != expected
        ):
            print(f"Generated documentation contract index is stale: {args.output}")
            return 1
        print("Generated documentation contract index matches authorities")
        if args.verify_installer:
            try:
                print(verify_installer(args.verify_installer))
            except (OSError, ValueError) as error:
                print(f"Installer check failed. {error}")
                return 1
        return 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(expected, encoding="utf-8")
    print(f"Generated documentation contract index: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
