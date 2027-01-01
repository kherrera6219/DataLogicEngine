"""Windows OCR uses native Windows.Media.Ocr with zero bundled OCR binaries (OG-05)."""

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import stage_windows_ocr as stage
from scripts.verify_release_payload import REQUIRED_BACKEND_FILES, verify_payload


def test_native_winrt_ocr_lock_has_zero_bundled_binaries():
    lock_text = stage.LOCK.read_text(encoding="utf-8")
    lock = json.loads(lock_text)
    assert lock["schema_version"] == "dle.windows-ocr.v2"
    assert lock["engine"] == "windows_media_ocr"
    assert lock["provider"] == "Windows.Media.Ocr"
    assert lock["bundled_binaries"] is False
    assert lock["files"] == {}
    assert lock["source_sha256"] == {}
    assert lock["network_capable_dlls"] == []
    assert lock["copyleft_dlls"] == []
    for forbidden in ("libcurl", "libssh2", "tesseract", "libiconv"):
        assert forbidden not in lock_text.lower()
    assert stage.expected_files() == {}
    stage.verify_native_runtime()
    assert "ocr/THIRD-PARTY-NOTICES.txt" in REQUIRED_BACKEND_FILES
    assert not any(
        item.startswith("ocr/")
        and Path(item).suffix.lower() in {".dll", ".exe", ".traineddata"}
        for item in REQUIRED_BACKEND_FILES
    )
    assert (stage.ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt").is_file()


def _create_minimal_payload(tmp_path: Path) -> tuple[Path, Path]:
    backend = tmp_path / "backend"
    frontend = tmp_path / "frontend"
    frontend.mkdir()
    (frontend / "main.js").write_bytes(b"entry")
    for relative in REQUIRED_BACKEND_FILES:
        path = backend / relative
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"fixture")
    return backend, frontend


def test_native_ocr_payload_passes_and_rejects_legacy_binaries(tmp_path):
    backend, frontend = _create_minimal_payload(tmp_path)
    ok_result = verify_payload(backend, frontend)
    assert ok_result["status"] == "pass", ok_result["issues"]

    for name in ("tesseract.exe", "libcurl-4.dll", "tessdata/eng.traineddata"):
        bad_path = backend / "ocr" / name
        bad_path.parent.mkdir(parents=True, exist_ok=True)
        bad_path.write_bytes(b"legacy")
        result = verify_payload(backend, frontend)
        assert result["status"] == "fail"
        assert any(
            item["check"] == "forbidden_ocr_binary" and item["path"] == f"ocr/{name}"
            for item in result["issues"]
        )
        bad_path.unlink()


def test_native_binding_without_opencv_loader_fails_packaging(tmp_path):
    backend, frontend = _create_minimal_payload(tmp_path)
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
    legacy_lock = {
        "installer": "fixture.exe",
        "inventory": "fixture.spdx.json",
        "source_sha256": {
            "fixture.exe": "0" * 64,
            "fixture.spdx.json": "1" * 64,
        },
        "files": {"tessdata/eng.traineddata": "2" * 64},
    }
    lock_path = tmp_path / "legacy-lock.json"
    lock_path.write_text(json.dumps(legacy_lock), encoding="utf-8")
    monkeypatch.setattr(stage, "LOCK", lock_path)
    (tmp_path / legacy_lock["installer"]).write_bytes(b"bad installer")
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


def test_og05_notices_and_security_doc_record_cutover_complete():
    notices = (stage.ROOT / "deploy/ocr/THIRD-PARTY-NOTICES.txt").read_text(
        encoding="utf-8"
    )
    security_doc = (stage.ROOT / "docs/SECURITY_ARCHITECTURE.md").read_text(
        encoding="utf-8"
    )
    for document in (notices, security_doc):
        assert "OG-05" in document
        assert "Windows.Media.Ocr" in document
    assert "native-os-winrt (zero bundled third-party OCR packages)" in notices
    assert "forbidden_ocr_binary" in security_doc
