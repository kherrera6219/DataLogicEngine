"""Synthetic, offline OCR inventories exercise the actual staging verifier."""

import hashlib
import json
import sys

import pytest

from scripts import inspect_native_ocr as ocr


@pytest.fixture
def staged(tmp_path, monkeypatch):
    directory = tmp_path / "runtime"
    directory.mkdir()
    (directory / "library.dll").write_bytes(b"fixture")
    digest = hashlib.sha256(b"fixture").hexdigest()
    (directory / "LICENSE").write_text("license", encoding="utf-8")

    def write(*, checksum=digest, relation="OTHER", duplicate=False):
        binary = {
            "fileName": "./library.dll",
            "SPDXID": "file1",
            "checksums": [{"algorithm": "SHA256", "checksumValue": checksum}],
        }
        inventory = {
            "spdxVersion": "SPDX-2.3",
            "files": [binary, binary] if duplicate else [binary],
            "packages": [
                {
                    "SPDXID": "pkg1",
                    "name": "library",
                    "versionInfo": "1",
                    "licenseDeclared": "MIT",
                },
                {"SPDXID": "pkg2", "name": "runtime"},
                {"SPDXID": "pkg3", "name": "unused"},
            ],
            "relationships": [
                {
                    "spdxElementId": "pkg1",
                    "relatedSpdxElement": "file1",
                    "relationshipType": relation,
                    "comment": "The file is part of the package and included in the installer.",
                },
                {
                    "spdxElementId": "pkg1",
                    "relatedSpdxElement": "pkg2",
                    "relationshipType": "STATIC_LINK",
                },
            ],
        }
        payload = json.dumps(inventory).encode()
        (directory / "tesseract.spdx.json").write_bytes(payload)
        pin = {
            "release": "fixture",
            "inventory": "upstream.spdx.json",
            "model_revision": "model",
            "source_sha256": {
                "upstream.spdx.json": hashlib.sha256(payload).hexdigest()
            },
            "files": {
                "library.dll": digest,
                "LICENSE": hashlib.sha256(b"license").hexdigest(),
            },
        }
        lock = tmp_path / "lock.json"
        lock.write_text(json.dumps(pin), encoding="utf-8")
        monkeypatch.setattr(ocr.stage, "LOCK", lock)
        return directory

    return write


@pytest.mark.parametrize("relation", ["OTHER", "CONTAINS"])
def test_verified_subset_distinguishes_declared_and_concluded_licenses(
    staged, relation
):
    directory = staged(relation=relation)
    result = ocr.inspect_runtime(directory)
    assert result == ocr.inspect_runtime(directory)
    assert result["file_count"] == 3 and result["mapped_package_count"] == 1
    assert result["runtime_hashes_verified"] and not result["release_authorized"]
    assert result["license_review"] == "owner_review_pending"
    package = result["binaries"][0]["package"]
    assert package["name"] == "library" and package["version"] == "1"
    assert package["declared_license"] == "MIT"
    assert package["concluded_license"] == "NOASSERTION"
    assert package["download_location"] == "NOASSERTION"
    assert result["binaries"][0]["file_license_concluded"] == "NOASSERTION"
    assert result["upstream_static_links"][0]["to"]["version"] == "unknown"
    assert "unused" not in json.dumps(result)
    assert {item["path"] for item in result["supplemental"]} == {
        "LICENSE",
        "tesseract.spdx.json",
    }


def test_mismatching_native_hash_with_matching_pin_is_refused(staged):
    with pytest.raises(ValueError, match="SPDX SHA256 mismatch"):
        ocr.inspect_runtime(staged(checksum="0" * 64))


def test_staged_content_is_verified_before_spdx_use(staged):
    directory = staged()
    (directory / "library.dll").write_bytes(b"changed")
    with pytest.raises(ValueError, match="OCR checksum mismatch"):
        ocr.inspect_runtime(directory)


def test_duplicate_file_identity_fails_without_choosing_one(staged):
    with pytest.raises(ValueError, match="Ambiguous"):
        ocr.inspect_runtime(staged(duplicate=True))


def test_unrelated_package_does_not_inherit_file_membership(
    staged, monkeypatch, capsys
):
    directory = staged(relation="BUILD_TOOL_OF")
    monkeypatch.setattr(
        sys, "argv", ["inspect_native_ocr.py", "--runtime", str(directory)]
    )
    assert ocr.main() == 1
    report = json.loads(capsys.readouterr().out)
    assert report["unresolved_binaries"] == ["library.dll"]
    assert report["binaries"][0]["package"] is None
    assert not report["upstream_static_links"]


def test_winrt_inventory_verifies_staged_notice(tmp_path):
    notice = ocr.stage.NOTICES_PATH
    content = notice.read_bytes()
    staged_notice = tmp_path / notice.name
    staged_notice.write_bytes(content)
    report = ocr.inspect_runtime(tmp_path)
    assert report["file_count"] == 1
    assert report["binary_count"] == 0
    assert report["runtime_hashes_verified"] and not report["release_authorized"]
    assert report["supplemental"][0]["path"] == notice.name
    assert report["supplemental"][0]["sha256"] == hashlib.sha256(content).hexdigest()
    staged_notice.write_bytes(b"substituted")
    with pytest.raises(ValueError, match="OCR checksum mismatch"):
        ocr.inspect_runtime(tmp_path)


@pytest.mark.parametrize(
    "extra", ["library.dll", "tesseract.exe", "tessdata/eng.traineddata"]
)
def test_winrt_inventory_rejects_legacy_payload(tmp_path, extra):
    notice = ocr.stage.NOTICES_PATH
    (tmp_path / notice.name).write_bytes(notice.read_bytes())
    legacy = tmp_path / extra
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_bytes(b"legacy")
    with pytest.raises(ValueError, match="only the native OCR notice"):
        ocr.inspect_runtime(tmp_path)


def test_winrt_inventory_requires_actual_payload(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ocr.stage, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["inspect_native_ocr.py"])
    with pytest.raises(SystemExit) as error:
        ocr.main()
    assert error.value.code == 2
    assert "Missing or linked OCR directory" in capsys.readouterr().err
    with pytest.raises(ValueError, match="only the native OCR notice"):
        ocr.inspect_runtime(tmp_path)
