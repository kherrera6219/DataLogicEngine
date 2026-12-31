"""Local OCR of bounded PNG/JPEG scans. No user-supplied paths enter the CLI."""

import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

# Apply the route's upload limit to direct calls too. Check dimensions before
# imdecode allocates storage for an uncompressed image, including 16-bit RGBA.
_MAX_BYTES = 10 * 1024 * 1024
_MAX_PIXELS = 25_000_000
_MAX_SIDE = 32_767
_OCR_TIMEOUT_SECONDS = 30
_PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"


class InvalidScan(ValueError):
    """Constant validation messages safe to expose to the document service."""


class OcrUnavailable(RuntimeError):
    """Engine failures without CLI output or user paths."""


def _jpeg_header(data: bytes) -> tuple[int, int, str]:
    """Read the frame dimensions, skipping length-delimited EXIF and other segments."""
    start = 2
    while start < len(data) and data[start] == 0xFF:
        while start < len(data) and data[start] == 0xFF:
            start += 1
        if start + 3 > len(data):
            break
        marker = data[start]
        if marker in (0xD9, 0xDA):  # End of image or start of scan before a frame.
            break
        start += 1
        length = int.from_bytes(data[start : start + 2], "big")
        if length < 2 or start + length > len(data):
            break
        if marker in (0xC0, 0xC1, 0xC2):  # Baseline, extended or progressive.
            if length < 8:
                break
            height, width, components = struct.unpack_from(">HHB", data, start + 3)
            mode = {1: "L", 3: "RGB", 4: "CMYK"}.get(components)
            if mode and length == 8 + 3 * components:
                return width, height, mode
            break
        start += length
    raise InvalidScan("Invalid JPEG frame")


def _image_header(data: bytes, expected_format: str) -> tuple[int, int, str]:
    if len(data) > _MAX_BYTES:
        raise InvalidScan("Image exceeds the 10 MiB upload limit")
    if expected_format == "PNG" and data.startswith(_PNG_HEADER) and len(data) >= 33:
        width, height, depth, color = struct.unpack_from(">IIBB", data, 16)
        mode = {0: "L", 2: "RGB", 3: "P", 4: "LA", 6: "RGBA"}.get(color)
        if mode is None:
            raise InvalidScan("Invalid PNG color type")
        if color == 0:
            mode = {1: "1", 16: "I;16"}.get(depth, mode)
    elif expected_format == "JPEG" and data.startswith(b"\xff\xd8\xff"):
        width, height, mode = _jpeg_header(data)
    else:
        raise InvalidScan("Unsupported image format or MIME type does not match")
    if (
        min(width, height) < 1
        or max(width, height) > _MAX_SIDE
        or width * height > _MAX_PIXELS
    ):
        raise InvalidScan("Image dimensions exceed the OCR limits")
    return width, height, mode


def _prepare_scan(data: bytes, image_format: str, width: int, height: int) -> bytes:
    try:
        pixels = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if pixels is None or pixels.shape[:2] != (height, width):
            raise InvalidScan("Invalid or incomplete image")
        if pixels.dtype == np.uint16:
            pixels = cv2.convertScaleAbs(pixels, alpha=255 / 65535)
        if pixels.ndim == 3 and pixels.shape[2] == 4:
            # Tesseract expects an opaque background. Composite over white using
            # 16-bit arithmetic so partially transparent text stays legible.
            alpha = pixels[:, :, 3].astype(np.uint16)
            opaque = np.empty((height, width, 3), dtype=np.uint8)
            for channel in range(3):
                shade = (255 - pixels[:, :, channel]) * alpha
                opaque[:, :, channel] = 255 - (shade + 127) // 255
            pixels = opaque
        # Pass only pixels re-encoded by our decoder. Embedded metadata, paths
        # and trailing data from the original upload never reach Tesseract.
        ok, encoded = cv2.imencode(".png" if image_format == "PNG" else ".jpg", pixels)
        if not ok:
            raise InvalidScan("Image encoding failed")
        return encoded.tobytes()
    except cv2.error as exc:
        raise InvalidScan("Image decoding or encoding failed") from exc


def _tesseract_command() -> list[str]:
    frozen = getattr(sys, "frozen", False)
    if frozen:
        directory = Path(sys.executable).resolve().parent / "ocr"
    else:
        directory = Path(__file__).resolve().parents[2] / ".build-tools" / "ocr"
    exe = directory / "tesseract.exe"
    if frozen or (sys.platform == "win32" and exe.is_file()):
        tessdata = directory / "tessdata"
        if not exe.is_file() or not (tessdata / "eng.traineddata").is_file():
            raise OcrUnavailable(
                "Local Tesseract engine or English language data is missing"
            )
        return [
            str(exe),
            "stdin",
            "stdout",
            "--tessdata-dir",
            str(tessdata),
            "-l",
            "eng",
        ]
    # Python 3.11's Windows bare-name search includes the current directory
    # and script extensions. Limit discovery to a native file in an absolute
    # PATH directory so a document's working directory cannot select a tool.
    name = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    for directory in map(Path, os.get_exec_path()):
        if directory.is_absolute() and shutil.which(str(directory / name)):
            return [str(directory / name), "stdin", "stdout", "-l", "eng"]
    raise OcrUnavailable("Local Tesseract executable is unavailable")


def _recognize(scan: bytes) -> str:
    command = _tesseract_command()
    try:
        result = subprocess.run(
            command,
            input=scan,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=_OCR_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrUnavailable("Local Tesseract timed out") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise OcrUnavailable("Local Tesseract execution failed") from exc
    return result.stdout.decode("utf-8")


def extract_image_text(data: bytes, image_format: str) -> dict[str, object]:
    width, height, mode = _image_header(data, image_format)
    scan = _prepare_scan(data, image_format, width, height)
    return {
        "text": _recognize(scan),
        "metadata": {
            "type": "image",
            "format": image_format,
            "size": (width, height),
            "mode": mode,
        },
    }
