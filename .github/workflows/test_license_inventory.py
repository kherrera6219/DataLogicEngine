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


if __name__ == "__main__":
    unittest.main()
