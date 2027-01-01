"""Verify native Windows.Media.Ocr configuration or legacy hash-locked staging."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "config" / "windows-ocr.json"
STAGED = ROOT / ".build-tools" / "ocr"
NATIVE_WINRT_ENGINE = "windows_media_ocr"
NOTICES_PATH = ROOT / "deploy" / "ocr" / "THIRD-PARTY-NOTICES.txt"


def is_native_winrt_lock(lock: dict[str, Any] | None = None) -> bool:
    """Return True when config/windows-ocr.json targets built-in Windows.Media.Ocr."""
    data = json.loads(LOCK.read_text(encoding="utf-8")) if lock is None else lock
    return data.get("engine") == NATIVE_WINRT_ENGINE


def verify_native_runtime() -> None:
    """Assert zero bundled OCR binaries, network DLLs, or copyleft DLLs."""
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    if lock.get("engine") != NATIVE_WINRT_ENGINE:
        raise ValueError(f"Expected engine={NATIVE_WINRT_ENGINE!r}")
    if lock.get("bundled_binaries") is not False:
        raise ValueError(
            "Native Windows.Media.Ocr lock must set bundled_binaries=false"
        )
    for field in ("files", "source_sha256"):
        if lock.get(field) != {}:
            raise ValueError(f"Native Windows.Media.Ocr lock must keep {field} empty")
    for field in ("network_capable_dlls", "copyleft_dlls"):
        if lock.get(field) != []:
            raise ValueError(f"Native Windows.Media.Ocr lock must keep {field} empty")
    if not NOTICES_PATH.is_file():
        raise ValueError("Missing deploy/ocr/THIRD-PARTY-NOTICES.txt")


def check_file(path: Path, expected: str) -> None:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or linked OCR file: {path.name}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise ValueError(f"OCR checksum mismatch: {path.name}")


def expected_files() -> dict[str, str]:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    if is_native_winrt_lock(lock):
        return {}
    files = dict(lock["files"])
    files["tesseract.spdx.json"] = lock["source_sha256"][lock["inventory"]]
    return files


def verify_runtime(directory: Path) -> None:
    files = expected_files()
    if not directory.is_dir() or directory.resolve() != directory.absolute():
        raise ValueError(f"Missing or linked OCR directory: {directory}")
    actual = {
        p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file()
    }
    if actual != set(files):
        raise ValueError(f"Unexpected OCR file set: {sorted(actual ^ set(files))}")
    for name, digest in files.items():
        path = directory / name
        if not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError("OCR path outside runtime directory")
        check_file(path, digest)


def stage(inputs: Path, seven_zip: Path) -> None:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    if is_native_winrt_lock(lock):
        verify_native_runtime()
        return
    for name, digest in lock["source_sha256"].items():
        check_file(inputs / name, digest)
    model = inputs / "eng.traineddata"
    check_file(model, lock["files"]["tessdata/eng.traineddata"])
    STAGED.parent.mkdir(exist_ok=True)
    if STAGED.exists():
        verify_runtime(STAGED)
        return
    with tempfile.TemporaryDirectory(dir=STAGED.parent) as tmp:
        extracted = Path(tmp) / "extracted"
        subprocess.run(
            [
                str(seven_zip.resolve(strict=True)),
                "x",
                "-y",
                f"-o{extracted}",
                str(inputs / lock["installer"]),
                "tesseract.exe",
                "*.dll",
                "doc/LICENSE",
            ],
            check=True,
            timeout=120,
            stdout=subprocess.DEVNULL,
        )
        runtime = Path(tmp) / "runtime"
        sources = {
            "LICENSE": extracted / "doc" / "LICENSE",
            "tessdata/LICENSE": extracted / "doc" / "LICENSE",
            "tessdata/eng.traineddata": model,
            "tesseract.spdx.json": inputs / lock["inventory"],
        }
        for name, digest in expected_files().items():
            dest = runtime / name
            if not dest.resolve().is_relative_to(runtime.resolve()):
                raise ValueError("Invalid OCR runtime path")
            source = sources.get(name, extracted / name)
            check_file(source, digest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, dest)
        verify_runtime(runtime)
        runtime.rename(STAGED)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--verify-native", action="store_true")
    mode.add_argument("--inputs", type=Path)
    mode.add_argument("--backend", type=Path)
    parser.add_argument("--seven-zip", type=Path)
    args = parser.parse_args()

    if is_native_winrt_lock():
        verify_native_runtime()
        if args.backend is not None:
            dest = args.backend.resolve(strict=True) / "ocr"
            dest.mkdir(parents=True, exist_ok=True)
            forbidden = [
                p.relative_to(dest).as_posix()
                for p in dest.rglob("*")
                if p.is_file() and p.suffix.lower() in {".dll", ".exe", ".traineddata"}
            ]
            if forbidden:
                raise ValueError(
                    f"Forbidden legacy OCR binaries present in payload: {sorted(forbidden)}"
                )
            shutil.copyfile(NOTICES_PATH, dest / "THIRD-PARTY-NOTICES.txt")
            print(
                "Verified native Windows.Media.Ocr payload (notices only, zero bundled OCR binaries)."
            )
            return
        print(
            "Verified native Windows.Media.Ocr configuration (zero bundled OCR binaries)."
        )
        return

    if args.verify_native:
        raise ValueError("config/windows-ocr.json does not target windows_media_ocr")
    if args.inputs:
        if not args.seven_zip:
            parser.error("Staging requires --seven-zip")
        stage(args.inputs.resolve(strict=True), args.seven_zip)
    else:
        verify_runtime(STAGED)
        dest = args.backend.resolve(strict=True) / "ocr"
        shutil.copytree(STAGED, dest)
        verify_runtime(dest)
        shutil.copyfile(NOTICES_PATH, dest / "THIRD-PARTY-NOTICES.txt")
    print(
        "Verified Windows OCR engine, libraries, licenses, inventory and English model."
    )


if __name__ == "__main__":
    main()
