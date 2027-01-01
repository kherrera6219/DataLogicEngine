"""Local OCR of bounded PNG/JPEG scans via native Windows.Media.Ocr (WinRT).

No user-supplied paths, temp files, or secrets reach the OCR subprocess.
On Windows, recognition runs in-process inside the built-in OS PowerShell host
using Windows.Media.Ocr with zero bundled OCR binaries or copyleft DLLs.
"""

from __future__ import annotations

import base64
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

from backend.child_environment import helper_environment

# Apply the route's upload limit to direct calls too. Check dimensions before
# imdecode allocates storage for an uncompressed image, including 16-bit RGBA.
_MAX_BYTES = 10 * 1024 * 1024
_MAX_PIXELS = 25_000_000
_MAX_SIDE = 32_767
_OCR_TIMEOUT_SECONDS = 30
_PNG_HEADER = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

_WINRT_OCR_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
function Await-WinRT($WinRtTask, $ResultType) {
    $netTask = $asTaskGeneric.MakeGenericMethod($ResultType).Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    return $netTask.Result
}
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Media.Ocr.OcrResult, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapInterpolationMode, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapPixelFormat, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapTransform, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.ExifOrientationMode, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.ColorManagementMode, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Graphics.Imaging.SoftwareBitmap, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.InMemoryRandomAccessStream, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Storage.Streams.DataWriter, Windows.Foundation, ContentType=WindowsRuntime]
[void][Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime]

$b64 = [Console]::In.ReadToEnd().Trim()
if (-not $b64) {
    throw 'Empty OCR image payload'
}
$bytes = [Convert]::FromBase64String($b64)
$stream = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
$writer = New-Object Windows.Storage.Streams.DataWriter($stream.GetOutputStreamAt(0))
try {
    $writer.WriteBytes($bytes)
    $null = Await-WinRT ($writer.StoreAsync()) ([uint32])
    $stream.Seek(0)
    $decoder = Await-WinRT ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $maxDim = [uint32][Windows.Media.Ocr.OcrEngine]::MaxImageDimension
    if ($decoder.PixelWidth -gt $maxDim -or $decoder.PixelHeight -gt $maxDim) {
        $scale = [Math]::Min($maxDim / [double]$decoder.PixelWidth, $maxDim / [double]$decoder.PixelHeight)
        $transform = New-Object Windows.Graphics.Imaging.BitmapTransform
        $transform.ScaledWidth = [uint32][Math]::Max(1, [Math]::Floor($decoder.PixelWidth * $scale))
        $transform.ScaledHeight = [uint32][Math]::Max(1, [Math]::Floor($decoder.PixelHeight * $scale))
        $transform.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Linear
        $bitmap = Await-WinRT (
            $decoder.GetSoftwareBitmapAsync(
                [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8,
                [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied,
                $transform,
                [Windows.Graphics.Imaging.ExifOrientationMode]::RespectExifOrientation,
                [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage
            )
        ) ([Windows.Graphics.Imaging.SoftwareBitmap])
    } else {
        $bitmap = Await-WinRT ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    }
    if (
        $bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8 -and
        $bitmap.BitmapPixelFormat -ne [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8
    ) {
        $converted = [Windows.Graphics.Imaging.SoftwareBitmap]::Convert(
            $bitmap,
            [Windows.Graphics.Imaging.BitmapPixelFormat]::Gray8
        )
        $bitmap.Dispose()
        $bitmap = $converted
    }
    try {
        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage(
            [Windows.Globalization.Language]::new('en')
        )
        if ($null -eq $engine) {
            $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        }
        if ($null -eq $engine) {
            throw 'No Windows.Media.Ocr language pack available'
        }
        $result = Await-WinRT ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
        [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
        [Console]::Out.Write($result.Text)
    } finally {
        if ($null -ne $bitmap) {
            $bitmap.Dispose()
        }
    }
} finally {
    if ($null -ne $writer) {
        $writer.Dispose()
    }
    if ($null -ne $stream) {
        $stream.Dispose()
    }
}
"""

_WINRT_ENCODED_COMMAND = base64.b64encode(_WINRT_OCR_SCRIPT.encode("utf-16-le")).decode(
    "ascii"
)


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
            # OCR expects an opaque background. Composite over white using
            # 16-bit arithmetic so partially transparent text stays legible.
            alpha = pixels[:, :, 3].astype(np.uint16)
            opaque = np.empty((height, width, 3), dtype=np.uint8)
            for channel in range(3):
                shade = (255 - pixels[:, :, channel]) * alpha
                opaque[:, :, channel] = 255 - (shade + 127) // 255
            pixels = opaque
        # Pass only pixels re-encoded by our decoder. Embedded metadata, paths
        # and trailing data from the original upload never reach the OCR host.
        ok, encoded = cv2.imencode(".png" if image_format == "PNG" else ".jpg", pixels)
        if not ok:
            raise InvalidScan("Image encoding failed")
        return encoded.tobytes()
    except cv2.error as exc:
        raise InvalidScan("Image decoding or encoding failed") from exc


def _winrt_ocr_command() -> list[str]:
    """Return the fixed OS PowerShell WinRT command (never searches CWD/PATH)."""
    system_root = os.environ.get("SystemRoot", "").strip()
    if not system_root:
        raise OcrUnavailable("Windows SystemRoot is unavailable for native OCR")
    root_path = Path(system_root)
    if not root_path.is_absolute():
        raise OcrUnavailable("Windows SystemRoot must be an absolute path")
    exe = root_path / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    if not exe.is_file() or exe.is_symlink():
        raise OcrUnavailable("Windows PowerShell host for native OCR is missing")
    return [
        str(exe),
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        _WINRT_ENCODED_COMMAND,
    ]


def _linux_ocr_command() -> list[str]:
    """Discover a native tesseract binary strictly inside absolute PATH entries."""
    for directory in map(Path, os.get_exec_path()):
        if directory.is_absolute() and shutil.which(str(directory / "tesseract")):
            return [str(directory / "tesseract"), "stdin", "stdout", "-l", "eng"]
    raise OcrUnavailable("Local OCR executable is unavailable")


def _is_windows_platform() -> bool:
    return sys.platform == "win32"


def _recognize(scan: bytes) -> str:
    env = helper_environment()
    if _is_windows_platform():
        command = _winrt_ocr_command()
        payload = base64.b64encode(scan)
        label = "Windows OCR"
    else:
        command = _linux_ocr_command()
        payload = scan
        label = "Local OCR"
    try:
        result = subprocess.run(
            command,
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            shell=False,
            check=True,
            timeout=_OCR_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise OcrUnavailable(f"{label} timed out") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise OcrUnavailable(f"{label} execution failed") from exc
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
