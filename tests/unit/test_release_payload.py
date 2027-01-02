from base64 import urlsafe_b64encode
from hashlib import sha256
from importlib import metadata
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts.verify_release_payload import REQUIRED_BACKEND_FILES, verify_payload


def _write_required_payload(root):
    for relative in REQUIRED_BACKEND_FILES:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"runtime")


def test_runtime_only_payload_passes(tmp_path):
    backend = tmp_path / "backend"
    electron = tmp_path / "dist-electron"
    _write_required_payload(backend)
    electron.mkdir()
    (electron / "main.js").write_text("runtime", encoding="utf-8")

    result = verify_payload(backend, electron)

    assert result["status"] == "pass"
    assert result["summary"]["issue_count"] == 0


def _windows_spec_data(root, monkeypatch):
    """Run the spec against isolated metadata without invoking PyInstaller."""
    distributions = metadata.distributions

    def analysis(*args, datas, **kwargs):
        # PyInstaller expands each file into a destination, source and type.
        return Mock(
            datas=[
                (f"{destination}/{Path(source).name}", source, "DATA")
                for source, destination in datas
            ]
        )

    hooks = SimpleNamespace(
        collect_data_files=lambda *_: [], collect_submodules=lambda *_, **__: []
    )
    with monkeypatch.context() as isolated:
        isolated.setattr(sys, "path", sys.path.copy())
        isolated.setattr(sys, "platform", "win32")
        isolated.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)
        isolated.setattr(
            metadata,
            "distributions",
            lambda *, name: distributions(name=name, path=[str(root)]),
        )
        spec = runpy.run_path(
            str(Path(__file__).resolve().parents[2] / "backend.spec"),
            init_globals={
                "SPECPATH": str(root),
                "Analysis": analysis,
                "PYZ": Mock(),
                "EXE": Mock(),
                "COLLECT": Mock(),
            },
        )
    return spec["a"].datas


def _opencv_wheel(root, problem=None):
    (root / "requirements.lock").write_text(
        "opencv-python-headless==4.13.0.92\n", encoding="utf-8"
    )
    if problem == "absent":
        return
    version = "4.13.0.91" if problem == "wrong-version" else "4.13.0.92"
    info = root / f"opencv_python_headless-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        f"Name: opencv-python-headless\nVersion: {version}\n", encoding="utf-8"
    )
    rows = []
    for name in ("LICENSE-3RD-PARTY.txt", "LICENSE.txt"):
        data = f"fixture {name}\r\n".encode()
        if name == "LICENSE-3RD-PARTY.txt" and problem == "empty":
            data = b""
        (info / name).write_bytes(data)
        if name == "LICENSE.txt" and problem == "unrecorded":
            continue
        digest = urlsafe_b64encode(sha256(data).digest()).rstrip(b"=").decode()
        rows.append(f"{info.name}/{name},sha256={digest},{len(data)}\n")
        if name == "LICENSE.txt" and problem == "changed":
            (info / name).write_bytes(b"X" * len(data))
    (info / "RECORD").write_text("".join(rows), encoding="utf-8")
    if problem == "missing":
        # An unrelated copy under the shared cv2 namespace must not be used.
        (root / "cv2").mkdir()
        name = "LICENSE-3RD-PARTY.txt"
        (info / name).rename(root / "cv2" / name)


def test_windows_backend_includes_both_pinned_opencv_notices(tmp_path, monkeypatch):
    _opencv_wheel(tmp_path)
    backend, electron = tmp_path / "backend", tmp_path / "electron"
    _write_required_payload(backend)
    electron.mkdir()
    notices = []
    for destination, source, _ in _windows_spec_data(tmp_path, monkeypatch):
        if destination.startswith("notices/"):
            target = backend / "_internal" / destination
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(source).read_bytes())
            notices.append((destination, target.read_bytes()))
    assert notices == [
        ("notices/opencv-python-headless/LICENSE.txt", b"fixture LICENSE.txt\r\n"),
        (
            "notices/opencv-python-headless/LICENSE-3RD-PARTY.txt",
            b"fixture LICENSE-3RD-PARTY.txt\r\n",
        ),
    ]
    assert verify_payload(backend, electron)["status"] == "pass"


@pytest.mark.parametrize(
    "problem", ["absent", "wrong-version", "missing", "empty", "unrecorded", "changed"]
)
def test_windows_backend_refuses_incomplete_opencv_evidence(
    tmp_path, monkeypatch, problem
):
    _opencv_wheel(tmp_path, problem)
    with pytest.raises(RuntimeError, match="opencv-python-headless"):
        _windows_spec_data(tmp_path, monkeypatch)


def test_source_tests_and_compiled_electron_tests_fail(tmp_path):
    backend = tmp_path / "backend"
    electron = tmp_path / "dist-electron"
    _write_required_payload(backend)
    leaked_source = backend / "_internal" / "backend" / "routes.py"
    leaked_source.parent.mkdir(parents=True, exist_ok=True)
    leaked_source.write_text("source", encoding="utf-8")
    leaked_test = backend / "_internal" / "chromadb" / "tests" / "test_api.py"
    leaked_test.parent.mkdir(parents=True, exist_ok=True)
    leaked_test.write_text("test", encoding="utf-8")
    electron.mkdir()
    (electron / "lifecycle.test.js").write_text("test", encoding="utf-8")

    result = verify_payload(backend, electron)

    assert result["status"] == "fail"
    assert {issue["check"] for issue in result["issues"]} == {
        "application_source",
        "development_tree",
        "electron_test_bundle",
    }


def test_release_workflow_separates_candidate_builds_from_production_signing():
    workflow = (
        Path(__file__).resolve().parents[2]
        / ".github"
        / "workflows"
        / "release-installer-signing.yml"
    ).read_text(encoding="utf-8")

    assert "release_mode:" in workflow
    assert "python scripts/verify_release_payload.py" in workflow
    assert "if: needs.build-installer.outputs.release_mode == 'production'" in workflow
    assert "if ($env:DLE_RELEASE_MODE -eq 'production')" in workflow
    assert "config/release-channel.json" in workflow


def test_backend_spec_does_not_force_unused_local_ml_stack_into_payload():
    spec = (Path(__file__).resolve().parents[2] / "backend.spec").read_text(
        encoding="utf-8"
    )

    assert "collect_dynamic_libs('onnxruntime')" not in spec
    assert "collect_submodules('tokenizers'" not in spec
    assert "'sentence_transformers'," in spec
    assert "'transformers'," in spec
    assert "'torch'," in spec
    assert "'onnxruntime'," in spec
    assert "'tokenizers'," in spec


def test_backend_spec_includes_dynamic_alembic_runtime_imports():
    spec = (Path(__file__).resolve().parents[2] / "backend.spec").read_text(
        encoding="utf-8"
    )

    assert "'logging.config'," in spec


def test_backend_spec_and_payload_include_generated_ka_manifest():
    spec = (Path(__file__).resolve().parents[2] / "backend.spec").read_text(
        encoding="utf-8"
    )

    assert (
        "('backend/knowledge_algorithms/ka_manifest.v1.generated.json', 'backend/knowledge_algorithms')"
        in spec
    )
    assert (
        "_internal/backend/knowledge_algorithms/ka_manifest.v1.generated.json"
        in REQUIRED_BACKEND_FILES
    )
    assert (
        "collect_submodules('backend.knowledge_algorithms', filter=runtime_submodule)"
        in spec
    )


def test_electron_main_ignores_closed_parent_console_pipes():
    source = (
        Path(__file__).resolve().parents[2] / "frontend" / "electron" / "main.ts"
    ).read_text(encoding="utf-8")

    assert "error.code !== 'EPIPE'" in source
    assert "console.log(`[Backend] ${log}`)" not in source
    assert "console.error(`[Backend Error] ${log}`)" not in source


def test_packaged_candidate_uses_only_the_qualification_data_plane_profile():
    root = Path(__file__).resolve().parents[2]
    policy = json.loads(
        (root / "config" / "release-channel.json").read_text(encoding="utf-8")
    )
    builder = (root / "frontend" / "electron-builder.yml").read_text(encoding="utf-8")
    electron = (root / "frontend" / "electron" / "main.ts").read_text(encoding="utf-8")

    assert policy == {
        "schema_version": "dle.release-channel.v1",
        "channel": "candidate",
        "data_plane_profile": "qualification",
        "production_authorized": False,
    }
    assert "config/release-channel.json" in builder
    assert "DLE_DATA_PLANE_PROFILE: resolveDataPlaneProfile(isDev)" in electron
