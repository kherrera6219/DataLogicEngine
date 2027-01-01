"""Real Windows checks for connector process isolation and lifecycle."""

import asyncio
import os
from pathlib import Path
import shutil
import socket
import sys
import zipfile

import pytest

import core.mcp.isolated_process as isolated
from core.mcp.isolated_process import (
    _build_internal_runtime_path,
    connector_grants,
    launch_isolated_connector,
)
from core.mcp.process_containment import (
    STATUS_DLL_NOT_FOUND,
    ConnectorIsolationError,
    ConnectorPathGrant,
    _delete_appcontainer_profile,
    describe_connector_exit_code,
    validate_stdio_env,
)
from tests.fixtures.connector_acl import prepare_compatible_acl


@pytest.fixture(autouse=True)
def compatible_test_root(tmp_path):
    prepare_compatible_acl(tmp_path)


async def _launch(tmp_path, command):
    root = tmp_path / "approved"
    root.mkdir()
    return await launch_isolated_connector(
        command,
        env={"SystemRoot": os.environ.get("SystemRoot", "")},
        cwd=None,
        grants=[ConnectorPathGrant(root, read=True)],
        journal_dir=tmp_path / "journal",
        max_process_memory_mb=256,
        limit=65536,
    )


def _cleanup_test_profile(guard):
    profile = guard.lease.lease["profile"]
    guard.close()
    # Only this test-created profile is removed; no customer profile is touched.
    _delete_appcontainer_profile(profile)


def test_connector_grants_follow_approved_scopes(tmp_path):
    executable = tmp_path / "connector.exe"
    executable.write_bytes(b"fixture")
    root = tmp_path / "approved"
    root.mkdir()
    grants = connector_grants(
        [str(executable)],
        cwd=str(root),
        file_roots=[str(root)],
        approved_scopes=["connector:demo:read"],
    )
    assert grants[0] == ConnectorPathGrant(executable, read=True, execute=True)
    assert grants[1] == ConnectorPathGrant(root, read=True)


def test_connector_grants_reject_unapproved_working_directory(tmp_path):
    executable = tmp_path / "connector.exe"
    executable.write_bytes(b"fixture")
    root = tmp_path / "approved"
    root.mkdir()
    with pytest.raises(ConnectorIsolationError, match="outside approved roots"):
        connector_grants(
            [str(executable)],
            cwd=str(tmp_path),
            file_roots=[str(root)],
            approved_scopes=["connector:demo:read"],
        )


@pytest.mark.asyncio
async def test_isolated_process_can_use_stdio_and_terminate(tmp_path):
    if os.name != "nt":
        with pytest.raises(ConnectorIsolationError, match="Windows"):
            await _launch(tmp_path, ["fixture"])
        return
    executable = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
    process, guard = await _launch(
        tmp_path, [executable, "/d", "/c", "echo isolated-ok"]
    )
    try:
        assert (
            await asyncio.wait_for(process.stdout.read(), 10)
        ).strip() == b"isolated-ok"
        assert await asyncio.wait_for(process.wait(), 10) == 0
        assert guard.status == "windows_appcontainer_network_isolated"
    finally:
        _cleanup_test_profile(guard)


@pytest.mark.asyncio
async def test_isolated_process_cannot_connect_to_local_listener(tmp_path):
    if os.name != "nt":
        with pytest.raises(ConnectorIsolationError, match="Windows"):
            await _launch(tmp_path, ["fixture"])
        return
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.setblocking(False)
    executable = str(Path(os.environ["SystemRoot"]) / "System32" / "curl.exe")
    url = f"http://127.0.0.1:{listener.getsockname()[1]}/"
    guard = None
    try:
        process, guard = await _launch(
            tmp_path, [executable, "--noproxy", "*", "--connect-timeout", "2", url]
        )
        assert await asyncio.wait_for(process.wait(), 10) != 0
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                asyncio.get_running_loop().sock_accept(listener), 0.5
            )
    finally:
        listener.close()
        if guard is not None:
            _cleanup_test_profile(guard)


@pytest.mark.asyncio
async def test_failure_to_attach_job_revokes_grants_before_returning(
    tmp_path, monkeypatch
):
    if os.name != "nt":
        with pytest.raises(ConnectorIsolationError, match="Windows"):
            await _launch(tmp_path, ["fixture"])
        return

    def fail_attach(*_args, **_kwargs):
        raise ConnectorIsolationError("simulated job failure")

    monkeypatch.setattr(isolated, "attach_process_tree_guard", fail_attach)
    executable = str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe")
    with pytest.raises(ConnectorIsolationError, match="simulated job failure"):
        await _launch(tmp_path, [executable, "/d", "/c", "echo must-not-run"])
    assert not list((tmp_path / "journal").glob("*.json"))
    assert not (tmp_path / "journal" / "retained").exists()


@pytest.mark.asyncio
async def test_process_creation_failure_revokes_grants(tmp_path):
    if os.name != "nt":
        with pytest.raises(ConnectorIsolationError, match="Windows"):
            await _launch(tmp_path, ["fixture"])
        return
    with pytest.raises(OSError):
        await _launch(tmp_path, [str(tmp_path / "missing.exe")])
    assert not list((tmp_path / "journal").glob("*.json"))


def test_describe_connector_exit_code_reports_dll_not_found():
    message = describe_connector_exit_code(STATUS_DLL_NOT_FOUND)
    assert message is not None
    assert "0xc0000135" in message.lower()
    assert "STATUS_DLL_NOT_FOUND" in message
    assert describe_connector_exit_code(0) is None


def test_connector_grants_include_python_runtime_and_pyvenv_files(tmp_path):
    base_dir = tmp_path / "base_py"
    base_dir.mkdir()
    (base_dir / "python.exe").write_bytes(b"fixture")
    (base_dir / "python313.dll").write_bytes(b"fixture")
    (base_dir / "vcruntime140.dll").write_bytes(b"fixture")
    (base_dir / "python313.zip").write_bytes(b"fixture")
    (base_dir / "DLLs").mkdir()

    venv_dir = tmp_path / "venv"
    scripts_dir = venv_dir / "Scripts"
    scripts_dir.mkdir(parents=True)
    venv_python = scripts_dir / "python.exe"
    venv_python.write_bytes(b"fixture")
    pyvenv_cfg = venv_dir / "pyvenv.cfg"
    pyvenv_cfg.write_text(f"home = {base_dir}\n", encoding="utf-8")

    root = tmp_path / "approved"
    root.mkdir()
    grants = connector_grants(
        [str(venv_python)],
        cwd=str(root),
        file_roots=[str(root)],
        approved_scopes=["connector:demo:read"],
    )
    granted_paths = {grant.path for grant in grants}
    assert venv_python.resolve() in granted_paths
    assert pyvenv_cfg.resolve() in granted_paths
    assert (base_dir / "python313.dll").resolve() in granted_paths
    assert (base_dir / "vcruntime140.dll").resolve() in granted_paths
    assert (base_dir / "python313.zip").resolve() in granted_paths
    assert (base_dir / "DLLs").resolve() in granted_paths
    assert root.resolve() in granted_paths

    # Caller-supplied PATH remains blocked while internal runtime PATH includes trusted dirs.
    with pytest.raises(ConnectorIsolationError, match="PATH"):
        validate_stdio_env({"PATH": str(tmp_path)})
    internal_path = _build_internal_runtime_path(
        venv_python, {"SystemRoot": os.environ.get("SystemRoot", "")}
    )
    assert str(base_dir.resolve()).lower() in internal_path.lower()


@pytest.mark.asyncio
async def test_bundled_python_runtime_launches_in_appcontainer_without_dll_error(
    tmp_path,
):
    if os.name != "nt":
        with pytest.raises(ConnectorIsolationError, match="Windows"):
            await _launch(tmp_path, ["fixture"])
        return

    base_prefix = Path(sys.base_prefix)
    runtime = tmp_path / "py_runtime"
    runtime.mkdir()
    for name in (
        "python.exe",
        "python3.dll",
        f"python{sys.version_info.major}{sys.version_info.minor}.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll",
    ):
        src = base_prefix / name
        if src.is_file():
            shutil.copy2(src, runtime / name)
    shutil.copytree(base_prefix / "DLLs", runtime / "DLLs")

    zip_name = f"python{sys.version_info.major}{sys.version_info.minor}.zip"
    zip_path = runtime / zip_name
    skip_dirs = {
        "test",
        "site-packages",
        "idlelib",
        "tkinter",
        "turtledemo",
        "__pycache__",
    }
    lib_dir = base_prefix / "Lib"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for dirpath, dirnames, filenames in os.walk(lib_dir):
            rel_dir = Path(dirpath).relative_to(lib_dir)
            dirnames[:] = [d for d in dirnames if d not in skip_dirs]
            for filename in filenames:
                if filename.endswith(".pyc"):
                    continue
                src_file = Path(dirpath) / filename
                arcname = (rel_dir / filename).as_posix()
                archive.write(src_file, arcname)

    pth_name = f"python{sys.version_info.major}{sys.version_info.minor}._pth"
    (runtime / pth_name).write_text(f"{zip_name}\nDLLs\n.\n", encoding="utf-8")

    root = tmp_path / "approved"
    root.mkdir()
    exe = runtime / "python.exe"
    prepare_compatible_acl(tmp_path)
    grants = connector_grants(
        [str(exe)],
        cwd=str(root),
        file_roots=[str(root)],
        approved_scopes=["connector:demo:read"],
    )
    process, guard = await launch_isolated_connector(
        [str(exe), "-S", "-c", "print('python-isolated-ok')"],
        env={"SystemRoot": os.environ.get("SystemRoot", "")},
        cwd=str(root),
        grants=grants,
        journal_dir=tmp_path / "journal",
        max_process_memory_mb=256,
        limit=65536,
    )
    try:
        stdout = await asyncio.wait_for(process.stdout.read(), 15)
        stderr = await asyncio.wait_for(process.stderr.read(), 15)
        exit_code = await asyncio.wait_for(process.wait(), 15)
        assert exit_code == 0, f"stderr={stderr!r}"
        assert stdout.strip() == b"python-isolated-ok"
    finally:
        _cleanup_test_profile(guard)
