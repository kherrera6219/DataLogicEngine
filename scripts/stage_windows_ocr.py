"""Prepare an offline, hash-locked Tesseract runtime without executing the installer."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "config" / "windows-ocr.json"
STAGED = ROOT / ".build-tools" / "ocr"


def check_file(path: Path, expected: str) -> None:
    if not path.is_file() or path.is_symlink():
        raise ValueError(f"Missing or linked OCR file: {path.name}")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected:
        raise ValueError(f"OCR checksum mismatch: {path.name}")


def expected_files() -> dict[str, str]:
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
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
    mode.add_argument("--inputs", type=Path)
    mode.add_argument("--backend", type=Path)
    parser.add_argument("--seven-zip", type=Path)
    args = parser.parse_args()
    if args.inputs:
        if not args.seven_zip:
            parser.error("Staging requires --seven-zip")
        stage(args.inputs.resolve(strict=True), args.seven_zip)
    else:
        verify_runtime(STAGED)
        dest = args.backend.resolve(strict=True) / "ocr"
        shutil.copytree(STAGED, dest)
        verify_runtime(dest)
        shutil.copyfile(
            ROOT / "deploy" / "ocr" / "THIRD-PARTY-NOTICES.txt",
            dest / "THIRD-PARTY-NOTICES.txt",
        )
    print(
        "Verified Windows OCR engine, libraries, licenses, inventory and English model."
    )


if __name__ == "__main__":
    main()
