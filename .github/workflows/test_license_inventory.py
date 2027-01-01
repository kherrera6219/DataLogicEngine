"""Synthetic regression checks for the standalone CR-E2 inventory command."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import license_inventory as inventory


HASH = "a" * 64


def service_lock():
    return {
        "runtime": {
            "name": "podman",
            "version": "1",
            "windows_x64_msi_sha256": HASH,
            "license": "Apache-2.0",
        },
        "services": {
            name: {
                "product": name,
                "version": "1",
                "license": "GPL-3.0",
                "image": f"sample/{name}@sha256:{HASH}",
                "linux_amd64_digest": f"sha256:{HASH}",
            }
            for name in (
                "postgresql",
                "redis",
                "neo4j",
                "chromadb",
                "object_store_candidate",
            )
        },
    }


def npm_lock(path="node_modules/example", **fields):
    return {
        "lockfileVersion": 3,
        "packages": {"": {}, path: {"version": "1.0.0", **fields}},
    }


def ocr_notice_block(name="example 1.0-1", files="example.dll", lic="MIT"):
    return (
        "==========================================================================\n"
        f"{name}\n"
        "==========================================================================\n"
        "\n"
        f"Included files   {files}\n"
        f"Package license  {lic}\n"
        "Package URL      https://example.invalid/example.pkg.tar.zst\n"
    )


class LicenseInventoryTests(unittest.TestCase):
    def test_all_services_including_additional_roles_are_checked(self):
        lock = service_lock()
        lock["services"]["additional"] = dict(lock["services"]["neo4j"])
        assets = inventory.service_inventory(lock)
        self.assertEqual(len(assets), 7)
        self.assertEqual(assets["additional"]["license"], "GPL-3.0")
        del lock["services"]["additional"]["license"]
        with self.assertRaisesRegex(ValueError, "additional.*license"):
            inventory.service_inventory(lock)

    def test_missing_role_and_invalid_runtime_are_blocking(self):
        lock = service_lock()
        del lock["services"]["neo4j"]
        with self.assertRaisesRegex(ValueError, "roles"):
            inventory.service_inventory(lock)
        for field in ("license", "name", "version", "windows_x64_msi_sha256"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                lock = service_lock()
                del lock["runtime"][field]
                inventory.service_inventory(lock)

    def test_missing_service_identity_or_digest_is_blocking(self):
        for field in ("product", "version", "image", "linux_amd64_digest"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                lock = service_lock()
                lock["services"]["object_store_candidate"][field] = " "
                inventory.service_inventory(lock)

    def test_bundled_development_dependencies_are_in_scope(self):
        path = "node_modules/foo/node_modules/bar"
        lock = npm_lock(path, license="MIT OR ISC", dev=True, inBundle=True)
        self.assertEqual(
            inventory.frontend_inventory(lock)[path]["license"], "MIT OR ISC"
        )
        for value in (None, " ", [], "unknown", "NOASSERTION", "UNLICENSED"):
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "license"),
            ):
                lock["packages"][path]["license"] = value
                inventory.frontend_inventory(lock)

    def test_missing_or_unsupported_npm_records_are_blocking(self):
        lock = npm_lock(license="MIT")
        lock["packages"][""]["dependencies"] = {"absent": "1.0.0"}
        for invalid in (
            lock,
            npm_lock(),
            npm_lock(link=True),
            {"lockfileVersion": 3, "packages": {"": {}}},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                inventory.frontend_inventory(invalid)

    def test_license_file_evidence_requires_exact_archive_and_identity(self):
        for path, evidence in inventory.LICENSE_FILES.items():
            pin = {"version": evidence["version"], "integrity": evidence["integrity"]}
            row = inventory.frontend_inventory(npm_lock(path, **pin))[path]
            self.assertIsNone(row["license"])
            self.assertRegex(row["license_file"]["sha256"], "^[a-f0-9]{64}$")
            self.assertEqual(row["license_file"]["path"], "package/LICENSE")
            for change in (
                {"version": "2"},
                {"integrity": "sha512-other"},
                {"name": "other"},
                {"license": " "},
            ):
                with (
                    self.subTest(path=path, change=change),
                    self.assertRaises(ValueError),
                ):
                    inventory.frontend_inventory(npm_lock(path, **(pin | change)))
            with self.assertRaisesRegex(ValueError, "license"):
                inventory.frontend_inventory(npm_lock(path + "-other", **pin))

    def test_conditional_python_versions_preserved(self):
        pins = [
            "example==1 ; python_version < '3.12'",
            "example==2 ; python_version >= '3.12'",
        ]
        text = "".join(
            f"{pin} \\\n    --hash=sha256:{HASH}\n    # via example\n" for pin in pins
        )
        self.assertEqual(inventory.python_pins(text), pins)
        for invalid in (
            "",
            "example==1",
            f"example>=1 --hash=sha256:{HASH}",
            "example==1 --hash=sha256:bad",
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                inventory.python_pins(invalid)

    def test_cli_reports_partial_coverage_and_replaces_stale_success_on_failure(self):
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.object(inventory, "ROOT", Path(temp)),
            redirect_stdout(io.StringIO()) as console,
        ):
            root = Path(temp)
            output = root / "report.json"
            args = ["--json-report", str(output)]
            (root / "deploy").mkdir()
            (root / "deploy/internal-data-plane.candidate-lock.json").write_text(
                json.dumps(service_lock())
            )
            (root / "deploy/ocr").mkdir()
            (root / "deploy/ocr/THIRD-PARTY-NOTICES.txt").write_text(ocr_notice_block())
            (root / "requirements.lock").write_text(f"example==1 --hash=sha256:{HASH}")
            (root / "frontend").mkdir()
            lock = root / "frontend/package-lock.json"
            lock.write_text(json.dumps(npm_lock(license="MIT")))
            self.assertEqual(inventory.main(args), 0)
            self.assertIn("without license metadata", console.getvalue())
            report = json.loads(output.read_text())
            self.assertEqual(
                report["python"]["license_metadata"], "unavailable_in_lock"
            )
            self.assertEqual(report["redistribution"], "requires_separate_review")
            lock.write_text('{"packages": {}, "packages": {}}')
            self.assertEqual(inventory.main(args), 1)
            self.assertIn("Duplicate key", console.getvalue())
            self.assertIn("Duplicate key", json.loads(output.read_text())["error"])
            lock.unlink()
            self.assertEqual(inventory.main(args), 1)

    def test_ocr_notices_inventory_rejects_noassertion_and_invalid_entries(self):
        parsed = inventory.ocr_notices_inventory(ocr_notice_block())
        self.assertEqual(parsed["package_count"], 1)
        self.assertEqual(parsed["packages"]["example 1.0-1"]["license"], "MIT")
        for invalid_lic in ("NOASSERTION", "UNKNOWN", "NONE", "N/A", "UNLICENSED", " "):
            with (
                self.subTest(license=invalid_lic),
                self.assertRaisesRegex(ValueError, "license"),
            ):
                inventory.ocr_notices_inventory(ocr_notice_block(lic=invalid_lic))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            inventory.ocr_notices_inventory(
                ocr_notice_block() + "\n" + ocr_notice_block()
            )
        with self.assertRaisesRegex(ValueError, "no package license"):
            inventory.ocr_notices_inventory("empty notices")
        with self.assertRaisesRegex(ValueError, "malformed"):
            inventory.ocr_notices_inventory("Package license  MIT\n")

    def test_repo_ocr_notices_have_no_unresolved_noassertion(self):
        notices_path = inventory.ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt"
        result = inventory.ocr_notices_inventory(notices_path.read_text("utf-8"))
        self.assertEqual(result["package_count"], 26)
        expected = {
            "bzip2 1.0.8-4": "bzip2-1.0.6",
            "libb2 0.98.1-3": "CC0-1.0",
            "libiconv 1.19.1-1": "GPL-3.0-or-later AND LGPL-2.1-or-later",
            "libjpeg-turbo 3.2.2-1": "IJG AND BSD-3-Clause AND Zlib",
            "libpng 1.6.59-2": "libpng-2.0",
        }
        for pkg, expected_license in expected.items():
            with self.subTest(package=pkg):
                self.assertEqual(result["packages"][pkg]["license"], expected_license)
                self.assertIn("NOASSERTION", result["packages"][pkg]["upstream_spdx"])
        root_notices = (inventory.ROOT / "THIRD-PARTY-NOTICES.txt").read_text("utf-8")
        self.assertIn("OG-05", root_notices)
        self.assertIn("libiconv-2.dll", root_notices)
        self.assertIn("three (3) years", root_notices)


if __name__ == "__main__":
    unittest.main()
