import os
import subprocess
import sys


def build():
    print("--- Starting DataLogic_Backend Build ---")

    version_gate = subprocess.run(
        [
            sys.executable,
            "scripts/verify_product_versions.py",
            "--report",
            "build/product-version-parity.json",
        ],
        check=False,
    )
    if version_gate.returncode != 0:
        print("Error: product version parity gate failed.")
        sys.exit(version_gate.returncode)

    # Check for pyinstaller
    try:
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--version"],
            check=True,
            capture_output=True,
        )
    except (subprocess.CalledProcessError, FileNotFoundError):
        print(
            "Error: PyInstaller not found. Please install it with 'pip install pyinstaller'"
        )
        sys.exit(1)

    # PyInstaller replaces only its own collection. Other dist subdirectories
    # may contain verified installers and rollback records.
    if sys.platform == "win32" and not os.path.isfile(".build-tools/ocr/tesseract.exe"):
        sys.exit("Stage the pinned runtime with scripts/windows/prepare_ocr.ps1 first.")

    version_info = subprocess.run(
        [sys.executable, "scripts/generate_windows_version_info.py"],
        check=False,
    )
    if version_info.returncode != 0:
        print("Error: Windows executable version metadata generation failed.")
        sys.exit(version_info.returncode)

    # Run PyInstaller
    print("Running PyInstaller...")
    try:
        # Use the spec file for configuration, run via python -m to avoid PATH issues
        subprocess.run(
            [sys.executable, "-m", "PyInstaller", "backend.spec", "--noconfirm"],
            check=True,
        )
        print("PyInstaller build completed successfully.")
    except subprocess.CalledProcessError as e:
        print(f"Error during PyInstaller build: {e}")
        sys.exit(1)

    # Verify output
    exe_path = os.path.join("dist", "DataLogic_Backend", "DataLogic_Backend.exe")
    if not os.path.isfile(exe_path):
        sys.exit("Executable not found in expected location.")
    if sys.platform == "win32":
        subprocess.run(
            [
                sys.executable,
                "scripts/stage_windows_ocr.py",
                "--backend",
                os.path.dirname(exe_path),
            ],
            check=True,
        )
        subprocess.run(
            [os.path.abspath(exe_path), "--verify-document-processing"],
            check=True,
            timeout=120,
        )
    print(f"SUCCESS: Backend executable created at {exe_path}")


if __name__ == "__main__":
    build()
