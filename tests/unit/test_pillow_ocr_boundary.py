"""Verify local OCR boundaries, including no Pillow ImageMath (CVE-2026-137940)."""

import builtins
import struct
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from backend.services import image_ocr
from backend.services.document_processor import DocumentProcessor


def _image_bytes(image_format, mode):
    shape = {"RGBA": (6, 8, 4), "RGB": (6, 8, 3), "L": (6, 8), "I": (6, 8)}
    pixels = np.full(shape[mode], 7, dtype=np.int32 if mode == "I" else np.uint8)
    ok, encoded = cv2.imencode("." + image_format.lower(), pixels)
    assert ok
    return encoded.tobytes()


@pytest.fixture
def ocr_handoff(monkeypatch):
    """Check the actual image bytes handed to OCR and forbid the removed stack."""
    prepared = []
    original_import = builtins.__import__

    def reject_pillow(name, *args, **kwargs):
        if name.split(".")[0] in {"PIL", "pytesseract"}:
            pytest.fail(f"The OCR path imported {name}")
        return original_import(name, *args, **kwargs)

    def record_input(scan):
        if scan.startswith(b"\x89PNG\r\n\x1a\n"):
            image_format = "PNG"
        else:
            assert scan.startswith(b"\xff\xd8\xff")
            image_format = "JPEG"
        pixels = cv2.imdecode(np.frombuffer(scan, np.uint8), cv2.IMREAD_UNCHANGED)
        assert pixels.dtype == np.uint8
        assert pixels.ndim == 2 or pixels.shape[2] == 3
        mode = "L" if pixels.ndim == 2 else "RGB"
        prepared.append((image_format, mode, pixels.shape[1::-1]))
        return "OCR sample"

    monkeypatch.setattr(builtins, "__import__", reject_pillow)
    monkeypatch.setattr(image_ocr, "_recognize", record_input)
    return prepared


@pytest.mark.parametrize(
    ("filename", "mime", "image_format", "mode", "prepared_mode"),
    [
        ("scan.png", "image/png", "PNG", "RGBA", "RGB"),
        ("scan.jpeg", "image/jpeg", "JPEG", "RGB", "RGB"),
        ("scan.jpg", "image/jpg", "JPEG", "L", "L"),
    ],
)
def test_ocr_prepares_images_without_imagemath(
    ocr_handoff, filename, mime, image_format, mode, prepared_mode
):
    result = DocumentProcessor().process_file(
        _image_bytes(image_format, mode), filename, mime
    )

    assert ocr_handoff == [(image_format, prepared_mode, (8, 6))]
    assert result["text"] == "OCR sample"
    assert result["metadata"]["format"] == image_format
    assert result["metadata"]["mode"] == mode
    assert result["metadata"]["size"] == (8, 6)


def test_direct_mislabeled_tiff_cannot_reach_imagemath(ocr_handoff):
    """Enforce the PNG/JPEG boundary even outside the Flask upload policy."""
    data = _image_bytes("TIFF", "I")
    with pytest.raises(ValueError, match="Unsupported image format"):
        DocumentProcessor().process_file(data, "scan.png", "image/png")
    assert ocr_handoff == []


def test_declared_tiff_is_rejected_before_ocr(ocr_handoff):
    with pytest.raises(ValueError, match="Unsupported file type"):
        DocumentProcessor().process_file(
            _image_bytes("TIFF", "I"), "scan.tiff", "image/tiff"
        )
    assert ocr_handoff == []


def test_invalid_image_is_rejected_before_ocr(ocr_handoff):
    with pytest.raises(ValueError, match="Image OCR failed"):
        DocumentProcessor().process_file(b"plain text", "scan.png", "image/png")
    assert ocr_handoff == []


@pytest.mark.parametrize(
    ("filename", "mime", "error"),
    [
        ("scan.tiff", "image/tiff", "Unsupported file type"),
        ("scan.png", "image/png", "File content does not match an allowed type"),
        ("scan.jpg", "image/jpeg", "File content does not match an allowed type"),
    ],
)
def test_authenticated_upload_rejects_tiff_before_ocr(
    authenticated_client, monkeypatch, ocr_handoff, filename, mime, error
):
    def reject_processing(*args, **kwargs):
        pytest.fail("A TIFF upload reached document processing")

    monkeypatch.setattr(DocumentProcessor, "process_file", reject_processing)
    with BytesIO(_image_bytes("TIFF", "I")) as stream:
        response = authenticated_client.post(
            "/api/v1/multimodal/document/process",
            data={"file": (stream, filename, mime)},
            content_type="multipart/form-data",
        )
    assert response.status_code == 415
    assert response.get_json()["error"] == error
    assert ocr_handoff == []


def test_authenticated_upload_prepares_png_without_imagemath(
    authenticated_client, ocr_handoff
):
    with BytesIO(_image_bytes("PNG", "RGBA")) as stream:
        response = authenticated_client.post(
            "/api/v1/multimodal/document/process",
            data={"file": (stream, "scan.png", "image/png")},
            content_type="multipart/form-data",
        )
    assert response.status_code == 200
    assert response.get_json()["result"]["text"] == "OCR sample"
    assert ocr_handoff == [("PNG", "RGB", (8, 6))]


def test_scan_flattens_alpha_and_strips_trailing_data(monkeypatch):
    pixels = np.zeros((1, 3, 4), dtype=np.uint8)
    pixels[0, :, 3] = [0, 128, 255]
    ok, encoded = cv2.imencode(".png", pixels)
    assert ok

    def inspect_scan(scan):
        assert b"private trailer" not in scan
        rgb = cv2.imdecode(np.frombuffer(scan, np.uint8), cv2.IMREAD_UNCHANGED)
        assert rgb.tolist() == [[[255] * 3, [127] * 3, [0] * 3]]
        return "Sample"

    monkeypatch.setattr(image_ocr, "_recognize", inspect_scan)
    result = DocumentProcessor().process_file(
        encoded.tobytes() + b"private trailer", "scan.png", "image/png"
    )
    assert result["metadata"]["mode"] == "RGBA"


@pytest.mark.parametrize("mode", ["PNG", "JPEG"])
def test_oversized_scan_is_blocked_before_decoding(mode, monkeypatch, ocr_handoff):
    data = bytearray(_image_bytes(mode, "RGB"))
    if mode == "PNG":
        struct.pack_into(">II", data, 16, 8000, 8000)
    else:
        struct.pack_into(">HH", data, data.index(b"\xff\xc0") + 5, 8000, 8000)
    decode = Mock(side_effect=AssertionError("Unbounded decode"))
    monkeypatch.setattr(cv2, "imdecode", decode)
    with pytest.raises(ValueError, match="dimensions"):
        DocumentProcessor().process_file(bytes(data), "scan", "image/" + mode.lower())
    decode.assert_not_called()
    assert ocr_handoff == []


def test_direct_processor_checks_encoded_size_before_ocr(ocr_handoff):
    data = _image_bytes("PNG", "L") + b"x" * (10 * 1024 * 1024)
    with pytest.raises(ValueError, match="10 MiB"):
        DocumentProcessor().process_file(data, "scan.png", "image/png")
    assert not ocr_handoff


def test_high_depth_scan_preserves_original_metadata(ocr_handoff):
    ok, encoded = cv2.imencode(".png", np.full((6, 8), 35000, dtype=np.uint16))
    assert ok
    result = DocumentProcessor().process_file(
        encoded.tobytes(), "scan.png", "image/png"
    )
    assert result["metadata"]["mode"] == "I;16"
    assert ocr_handoff == [("PNG", "L", (8, 6))]


def test_source_ocr_cannot_select_executables_from_the_working_directory(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    monkeypatch.setenv("SystemRoot", str(tmp_path / "missing-windows"))
    for name in ("powershell.exe", "tesseract.exe", "tesseract", "tesseract.cmd"):
        (tmp_path / name).touch(mode=0o755)
    run = Mock(side_effect=AssertionError("Executed an untrusted program"))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="missing|unavailable"):
        DocumentProcessor().process_file(
            _image_bytes("PNG", "L"), "scan.png", "image/png"
        )
    run.assert_not_called()


def test_linux_ocr_cannot_select_executables_from_the_working_directory(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", ".")
    (tmp_path / "tesseract").touch(mode=0o755)
    run = Mock(side_effect=AssertionError("Executed an untrusted program"))
    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="executable is unavailable"):
        DocumentProcessor().process_file(
            _image_bytes("PNG", "L"), "scan.png", "image/png"
        )
    run.assert_not_called()


@pytest.mark.parametrize(
    ("data", "mime", "message"),
    [
        (b"\xff\xd8\xff\xe0\x00\x01", "image/jpeg", "Invalid JPEG"),
        (b"\xff\xd8\xff\xc0\x00\xff", "image/jpeg", "Invalid JPEG"),
        (_image_bytes("PNG", "RGB"), "image/jpeg", "does not match"),
        (_image_bytes("JPEG", "RGB"), "image/png", "does not match"),
        (_image_bytes("PNG", "RGB")[:33], "image/png", "Image OCR failed"),
    ],
)
def test_rejects_malformed_or_mismatched_scan(data, mime, message, ocr_handoff):
    with pytest.raises(ValueError, match=message):
        DocumentProcessor().process_file(data, "scan", mime)
    assert ocr_handoff == []


@pytest.fixture
def fake_winrt_host(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "platform", "win32")
    ps_exe = tmp_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    ps_exe.parent.mkdir(parents=True)
    ps_exe.touch()
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setenv("OPENAI_API_KEY", "should-not-leak-to-ocr")
    return ps_exe


@pytest.mark.parametrize("system_root", ["", "relative/windows"])
def test_winrt_ocr_fails_closed_on_invalid_system_root(monkeypatch, system_root):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", system_root)
    with pytest.raises(image_ocr.OcrUnavailable, match="SystemRoot"):
        image_ocr._winrt_ocr_command()


def test_winrt_ocr_accepts_only_base64_scan_bytes_on_stdin(
    fake_winrt_host, monkeypatch
):
    import base64

    run = Mock(
        return_value=subprocess.CompletedProcess([], 0, stdout="Sample €".encode())
    )
    monkeypatch.setattr(subprocess, "run", run)
    result = DocumentProcessor().process_file(
        _image_bytes("PNG", "L"), "private path & name.png", "image/png"
    )
    assert result["text"] == "Sample €"
    run.assert_called_once()
    args, options = run.call_args
    command = args[0]
    assert Path(command[0]) == fake_winrt_host
    assert "-NoProfile" in command
    assert "-NonInteractive" in command
    assert "-EncodedCommand" in command
    assert "private" not in repr(command)
    assert base64.b64decode(options["input"]).startswith(b"\x89PNG")
    assert "OPENAI_API_KEY" not in options["env"]
    assert not options.get("shell")
    assert 0 < options["timeout"] <= 60
    assert options["check"]


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (subprocess.TimeoutExpired("ocr", 30), "timed out"),
        (subprocess.CalledProcessError(1, "ocr"), "execution failed"),
        (OSError("launch failed"), "execution failed"),
    ],
)
def test_ocr_engine_failure_is_not_returned_as_text(
    fake_winrt_host, monkeypatch, failure, message
):
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=failure))
    with pytest.raises(ValueError, match=message):
        DocumentProcessor().process_file(
            _image_bytes("PNG", "L"), "scan.png", "image/png"
        )


@pytest.mark.skipif(sys.platform != "win32", reason="Requires native Windows.Media.Ocr")
def test_live_windows_media_ocr_document_smoke():
    processor = DocumentProcessor()
    image = np.full((180, 960, 3), 255, dtype=np.uint8)
    phrase = "SAMPLE DOCUMENT 2026"
    cv2.putText(image, phrase, (30, 110), cv2.FONT_HERSHEY_SIMPLEX, 2, (0, 0, 0), 4)
    for ext, mime in ((".png", "image/png"), (".jpg", "image/jpeg")):
        ok, encoded = cv2.imencode(ext, image)
        assert ok
        result = processor.process_file(encoded.tobytes(), "sample" + ext, mime)
        assert result["text"].strip() == phrase
        assert result["metadata"]["size"] == (960, 180)
