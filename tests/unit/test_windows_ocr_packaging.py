"""Windows OCR uses verified local files and keeps Pillow out of every runtime."""

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import stage_windows_ocr as stage
from scripts.verify_release_payload import REQUIRED_BACKEND_FILES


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
