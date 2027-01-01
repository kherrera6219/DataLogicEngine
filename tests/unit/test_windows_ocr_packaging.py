"""Windows OCR uses verified local files and keeps Pillow out of every runtime."""

import hashlib
import json
import re
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import stage_windows_ocr as stage
from scripts.verify_release_payload import REQUIRED_BACKEND_FILES, verify_payload


def test_ocr_runtime_lock_covers_release_payload():
    files = stage.expected_files()
    assert {
        "tesseract.exe",
        "tessdata/eng.traineddata",
        "tesseract.spdx.json",
    } <= files.keys()
    assert all(f"ocr/{name}" in REQUIRED_BACKEND_FILES for name in files)
    assert "ocr/THIRD-PARTY-NOTICES.txt" in REQUIRED_BACKEND_FILES
    assert all(len(bytes.fromhex(digest)) == 32 for digest in files.values())
    assert (stage.ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt").is_file()


def test_native_binding_without_opencv_loader_fails_packaging(tmp_path):
    backend = tmp_path / "backend"
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "main.js").write_bytes(b"entry")
    for relative in REQUIRED_BACKEND_FILES:
        path = backend / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"fixture")
    loader = "_internal/cv2/__init__.py"
    (backend / loader).unlink()
    assert (backend / "_internal/cv2/cv2.pyd").exists()
    result = verify_payload(backend, frontend)
    assert result["status"] == "fail"
    assert any(
        item["path"] == loader and item["check"] == "required_runtime_asset"
        for item in result["issues"]
    )


@pytest.mark.parametrize("change", ["missing", "substituted", "extra"])
def test_staged_library_set_is_checked_before_packaging(tmp_path, monkeypatch, change):
    lib = tmp_path / "example.dll"
    lib.write_bytes(b"fixture")
    files = {lib.name: hashlib.sha256(lib.read_bytes()).hexdigest()}
    monkeypatch.setattr(stage, "expected_files", lambda: files)
    stage.verify_runtime(tmp_path)
    if change == "missing":
        lib.unlink()
    elif change == "substituted":
        lib.write_bytes(b"changed")
    else:
        (tmp_path / "other.dll").write_bytes(b"unlisted")
    with pytest.raises(ValueError, match="OCR"):
        stage.verify_runtime(tmp_path)


def test_bad_installer_never_reaches_extractor(tmp_path, monkeypatch):
    lock = json.loads(stage.LOCK.read_text(encoding="utf-8"))
    (tmp_path / lock["installer"]).write_bytes(b"bad installer")
    extract = Mock()
    monkeypatch.setattr(stage.subprocess, "run", extract)
    with pytest.raises(ValueError, match="checksum mismatch"):
        stage.stage(tmp_path, tmp_path / "7z.exe")
    extract.assert_not_called()


def test_retired_imaging_packages_stay_out_of_runtime_lock():
    lock = Path(stage.ROOT / "requirements.lock").read_text(encoding="utf-8")
    names = {
        line.split("==", 1)[0].lower() for line in lock.splitlines() if "==" in line
    }
    assert {"pillow", "pytesseract", "reportlab"}.isdisjoint(names)
    assert {"opencv-python-headless", "pypdf"} <= names


NETWORK_CAPABLE_OCR_DLLS = (
    "libcurl-4.dll",
    "libssh2-1.dll",
    "libidn2-0.dll",
    "libpsl-5.dll",
    "libintl-8.dll",
    "libunistring-5.dll",
    "libiconv-2.dll",
)


def test_network_capable_ocr_dlls_are_inventoried_and_noticed():
    lock = json.loads(stage.LOCK.read_text(encoding="utf-8"))
    files = lock["files"]
    notices = (stage.ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt").read_text(
        encoding="utf-8"
    )
    security_doc = (stage.ROOT / "docs/SECURITY_ARCHITECTURE.md").read_text(
        encoding="utf-8"
    )

    for dll_name in NETWORK_CAPABLE_OCR_DLLS:
        assert dll_name in files, f"{dll_name} missing from config/windows-ocr.json"
        digest = files[dll_name]
        assert re.fullmatch(r"[0-9a-f]{64}", digest), (
            f"{dll_name} has invalid SHA-256 digest: {digest!r}"
        )
        assert dll_name in notices, (
            f"{dll_name} missing from deploy/ocr/THIRD-PARTY-NOTICES.txt"
        )
        assert digest in notices, (
            f"SHA-256 for {dll_name} missing from deploy/ocr/THIRD-PARTY-NOTICES.txt"
        )
        assert dll_name in security_doc, (
            f"{dll_name} missing from docs/SECURITY_ARCHITECTURE.md"
        )
        assert digest in security_doc, (
            f"SHA-256 for {dll_name} missing from docs/SECURITY_ARCHITECTURE.md"
        )

    for document in (notices, security_doc):
        assert "NotSigned" in document
        assert "OG-05" in document
        assert "Windows.Media.Ocr" in document
