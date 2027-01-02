"""CR-E2 checks using only disposable, synthetic installed distributions."""

import base64
import csv
import hashlib
from importlib import invalidate_caches
import tempfile
import unittest
from importlib.metadata import distributions
from pathlib import Path

from python_license_inventory import inspect_environment


PIN = "demo-pkg==1.0"
TEXT = b"Synthetic license text\r\n"


def locked(pin):
    return f"{pin} --hash=sha256:{'a' * 64}\n"


DEFAULT_LOCK = locked(PIN)


def hashed(path, content=TEXT):
    digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest())
    return path, "sha256=" + digest.decode("ascii").rstrip("="), str(len(content))


class PythonLicenseInventoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.site = Path(temp.name) / "site-packages"
        self.site.mkdir()

    def install(self, *, name="Demo_Pkg", version="1.0", fields="License: MIT"):
        info = self.site / f"{name.lower()}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n{fields}\n\n",
            encoding="utf-8",
        )
        return info

    def record(self, info, *rows):
        with (info / "RECORD").open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows(rows)

    def inspect(self, lock=DEFAULT_LOCK):
        # Windows can retain the directory timestamp across fixture installs.
        invalidate_caches()
        return inspect_environment(lock, distributions(path=[str(self.site)]))

    def test_windows_duplicate_keeps_verified_record_and_all_declarations(self):
        info = self.install(
            fields=(
                "License-Expression: BSD-3-Clause\n"
                "License: BSD\n"
                "License-File: LICENSE\n"
                "Classifier: License :: OSI Approved :: BSD License\n"
                "Classifier: License :: Other/Proprietary License\n"
                "Classifier: Programming Language :: Python"
            )
        )
        path = info / "licenses" / "LICENSE"
        path.parent.mkdir()
        path.write_bytes(TEXT)
        rel = path.relative_to(self.site).as_posix()
        # Windows wheels can also include the same file without a digest.
        windows = hashed(rel.replace("/", "\\"))
        for rows in (((rel, "", ""), windows), (windows, (rel, "", ""))):
            with self.subTest(rows=rows):
                self.record(info, *rows)
                row = self.inspect()["packages"]["demo-pkg"]
                self.assertEqual(
                    row["verified_files"], {rel: hashlib.sha256(TEXT).hexdigest()}
                )
                self.assertNotIn("invalid_license_file", row["issues"])
                self.assertNotIn("missing_license_file", row["issues"])
                self.assertEqual(row["declared_files"], ["LICENSE"])
                self.assertEqual(row["license_expression"], "BSD-3-Clause")
                self.assertEqual(row["license_field"], "BSD")
                self.assertEqual(len(row["classifiers"]), 2)
                self.assertTrue(any("BSD" in c for c in row["classifiers"]))
                self.assertTrue(any("Proprietary" in c for c in row["classifiers"]))

    def test_verified_package_and_dist_info_files_survive_without_metadata(self):
        info = self.install(fields="")
        names = ["demo_pkg/LICENSE", f"{info.name}/mit.LICENSE", f"{info.name}/COPYING"]
        for name in names:
            path = self.site / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(TEXT)
        self.record(info, *(hashed(name) for name in names))
        row = self.inspect()["packages"]["demo-pkg"]
        self.assertEqual(
            row["verified_files"],
            {name: hashlib.sha256(TEXT).hexdigest() for name in names},
        )
        self.assertIn("missing_license_metadata", row["issues"])

    def test_declaration_alone_is_not_file_evidence(self):
        info = self.install(fields="License: MIT\nLicense-File: LICENSE")
        self.record(info, (f"{info.name}/RECORD", "", ""))
        row = self.inspect()["packages"]["demo-pkg"]
        self.assertEqual(row["verified_files"], {})
        self.assertIn("missing_license_file", row["issues"])

    def test_tampered_empty_and_unhashed_files_are_not_evidence(self):
        info = self.install()
        path = info / "LICENSE"
        rel = path.relative_to(self.site).as_posix()
        for case, content, entry in [
            ("same-size corruption", TEXT.swapcase(), hashed(rel)),
            ("empty", b"", hashed(rel, b"")),
            ("missing digest", TEXT, (rel, "", "")),
        ]:
            with self.subTest(case=case):
                path.write_bytes(content)
                self.record(info, entry)
                row = self.inspect()["packages"]["demo-pkg"]
                self.assertEqual(row["verified_files"], {})
                self.assertIn("invalid_license_file", row["issues"])

    def test_matching_digest_cannot_authorize_traversal(self):
        info = self.install()
        (self.site.parent / "LICENSE").write_bytes(TEXT)
        for name in ("../LICENSE", r"..\LICENSE"):
            with self.subTest(name=name):
                self.record(info, hashed(name))
                row = self.inspect()["packages"]["demo-pkg"]
                self.assertEqual(row["verified_files"], {})
                self.assertIn("unsafe_license_path", row["issues"])

    def test_unpinned_extras_and_inactive_pins_are_excluded(self):
        self.install(name="Extra")
        self.install(version="2.0")
        inactive = "demo-pkg==2.0 ; python_version < '3'"
        report = self.inspect(locked(PIN) + locked(inactive))
        self.assertEqual(report["active"], 1)
        self.assertEqual(report["inactive"], [inactive])
        self.assertEqual(set(report["packages"]), {"demo-pkg"})
        self.assertIn("version_mismatch", report["packages"]["demo-pkg"]["issues"])

    def test_missing_and_ambiguous_distributions_have_distinct_issues(self):
        row = self.inspect()["packages"]["demo-pkg"]
        self.assertIn("missing_distribution", row["issues"])
        self.install()
        self.install(version="2.0")
        row = self.inspect()["packages"]["demo-pkg"]
        self.assertIn("ambiguous_distribution", row["issues"])
        self.assertEqual(row["verified_files"], {})

    def test_review_gaps_are_distinct_from_an_inconsistent_environment(self):
        self.assertEqual(self.inspect()["status"], "failed")
        info = self.install()
        self.assertEqual(self.inspect()["status"], "review_required")
        rel = f"{info.name}/LICENSE"
        (self.site / rel).write_bytes(TEXT)
        self.record(info, hashed(rel))
        report = self.inspect()
        self.assertEqual(report["status"], "collected")
        self.assertEqual(report["verified"], 1)
        self.assertEqual(report["redistribution"], "requires_separate_review")

    def test_conflicting_record_digests_or_sizes_fail_even_with_one_valid_row(self):
        info = self.install()
        rel = f"{info.name}/LICENSE"
        (self.site / rel).write_bytes(TEXT)
        for conflict in (hashed(rel, b"other"), (rel, "", "2")):
            with self.subTest(conflict=conflict):
                self.record(info, hashed(rel), conflict)
                report = self.inspect()
                self.assertEqual(report["status"], "failed")
                self.assertEqual(report["verified"], 0)
                self.assertIn(
                    "invalid_license_file", report["packages"]["demo-pkg"]["issues"]
                )

    def test_multiline_windows_lock_preserves_the_hash_of_the_input_bytes(self):
        self.install()
        text = locked(PIN).replace(" --hash", " " + chr(92) + "\r\n    --hash")
        report = self.inspect(text)
        self.assertEqual(report["active"], 1)
        self.assertEqual(
            report["lock_sha256"], hashlib.sha256(text.encode()).hexdigest()
        )

    def test_malformed_or_duplicate_active_pins_are_rejected(self):
        for lock in (
            "demo-pkg==1.0\n",
            locked("demo-pkg>=1"),
            locked("demo-pkg==1.*"),
            locked(PIN) + locked("Demo_Pkg==2.0"),
        ):
            with self.subTest(lock=lock), self.assertRaises(ValueError):
                self.inspect(lock)


if __name__ == "__main__":
    unittest.main()
