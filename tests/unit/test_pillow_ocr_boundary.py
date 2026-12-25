"""Check the OCR path for use of Pillow ImageMath (CVE-2026-137940)."""

import tempfile
from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image, ImageMath
from pytesseract import pytesseract

from backend.services.document_processor import DocumentProcessor


def _image_bytes(image_format, mode):
    with Image.new(mode, (8, 6), color=7) as image, BytesIO() as buffer:
        image.save(buffer, format=image_format)
        return buffer.getvalue()


@pytest.fixture
def ocr_handoff(monkeypatch, tmp_path):
    """Keep real decoding and pytesseract preparation, stopping before native OCR."""
    prepared = []

    def reject_math(*args, **kwargs):
        pytest.fail("The OCR path entered a Pillow ImageMath evaluator")

    def record_input(*, input_filename, output_filename_base, extension, **kwargs):
        with Image.open(input_filename) as image:
            image.load()
            prepared.append((image.format, image.mode, image.size))
        Path(f"{output_filename_base}.{extension}").write_text("OCR sample", "utf-8")

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(ImageMath, "lambda_eval", reject_math)
    monkeypatch.setattr(ImageMath, "unsafe_eval", reject_math)
    monkeypatch.setattr(pytesseract, "run_tesseract", record_input)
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


def test_direct_mislabeled_tiff_cannot_reach_imagemath(ocr_handoff):
    """A direct caller can omit the Flask upload policy. Allow stricter validation."""
    data = _image_bytes("TIFF", "I")
    try:
        result = DocumentProcessor().process_file(data, "scan.png", "image/png")
    except ValueError as exc:
        assert ocr_handoff == []
        assert any(
            phrase in str(exc).lower()
            for phrase in (
                "unsupported file type",
                "unsupported image format",
                "does not match",
                "format mismatch",
            )
        )
    else:
        assert ocr_handoff == [("TIFF", "I", (8, 6))]
        assert result["text"] == "OCR sample"
        assert result["metadata"]["format"] == "TIFF"
        assert result["metadata"]["mode"] == "I"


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
