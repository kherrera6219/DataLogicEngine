"""Credential setup commands may disclose synthetic values only on a real terminal."""

from contextlib import nullcontext
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
import os
from pathlib import Path
import stat
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import generate_secrets


SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
MARKERS = tuple(f"synthetic-output-{index}" for index in range(7))
COMMANDS = ("secrets", "admin", "key", "--all")


def _load_script(name):
    spec = spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec and spec.loader
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _prepare(monkeypatch, command, mode):
    out = StringIO()
    out.isatty = lambda: mode != "pipe"
    out.fileno = lambda: 2 if mode == "wrong-fd" else 1
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "__stdout__", StringIO() if mode == "replaced" else out)
    monkeypatch.setattr(sys, "stderr", StringIO())
    # argparse uses shutil.get_terminal_size to wrap help text before the
    # command runs. Keep its layout query separate from the console check.
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "24")

    def terminal_size(fd):
        assert fd == 1
        if mode == "device":
            raise OSError("Not a console")
        return os.terminal_size((80, 24))

    console = StringIO()
    console.active = set()

    def open_console(path, flags):
        assert path == ("CONOUT$" if os.name == "nt" else "/dev/tty")
        assert not flags & (os.O_CREAT | os.O_TRUNC)
        if mode == "no-console":
            raise OSError("No controlling terminal")
        assert not console.active
        console.active.add(101)
        return 101

    def write_console(fd, data):
        assert fd in console.active
        if mode == "write-error":
            raise OSError(MARKERS[0])
        if mode == "no-progress":
            return 0
        if mode == "short-write":
            data = data[:3]
        return console.write(data.decode("ascii"))

    # Keep the simulated device local to the setup scripts. Other processes
    # and pytest retain their real OS descriptors.
    device_type = stat.S_IFREG if mode == "regular-file" else stat.S_IFCHR
    terminal_os = SimpleNamespace(
        name=os.name,
        linesep=os.linesep,
        O_WRONLY=os.O_WRONLY,
        O_NOCTTY=getattr(os, "O_NOCTTY", 0),
        O_BINARY=getattr(os, "O_BINARY", 0),
        get_terminal_size=terminal_size,
        open=open_console,
        isatty=lambda fd: fd in console.active and mode != "non-terminal-device",
        fstat=lambda fd: SimpleNamespace(st_mode=device_type),
        write=write_console,
        close=console.active.remove,
    )
    monkeypatch.setattr(generate_secrets, "os", terminal_os)
    generate = Mock(side_effect=MARKERS)
    db, user, key, provider = Mock(), Mock(), Mock(), Mock()
    user.query.first.return_value = (
        None if command == "admin" else SimpleNamespace(id=1)
    )
    user.query.filter_by.return_value.first.return_value = None
    key.query.filter_by.return_value.first.return_value = None
    key.generate_key.side_effect = lambda: (generate(), "prefix", "digest")
    provider.query.count.return_value = 0
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-provider")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(sys, "argv", ["setup_gateway.py", command])
    answers = iter(["owner_fixture", "owner@example.test", "yes", ""])
    monkeypatch.setattr("builtins.input", lambda *_: next(answers))

    # Both bootstrap modules import their dependencies at module scope.
    with monkeypatch.context() as imports:
        imports.setattr(sys, "path", sys.path.copy())
        for name, stub in {
            "app": SimpleNamespace(app=SimpleNamespace(app_context=nullcontext), db=db),
            "extensions": SimpleNamespace(db=db),
            "models": SimpleNamespace(
                User=user, ExternalAPIKey=key, LLMProvider=provider
            ),
            "dotenv": SimpleNamespace(load_dotenv=Mock()),
            "backend.security.password_security": SimpleNamespace(
                PasswordSecurity=Mock()
            ),
            "backend.llm_gateway.model_defaults": SimpleNamespace(
                GOOGLE_PRIMARY_MODEL="model", OPENAI_STANDARD_MODEL="model"
            ),
        }.items():
            imports.setitem(sys.modules, name, stub)
        admin = _load_script("create_admin_user")
        gateway = _load_script("setup_gateway")
    admin.generate_secure_password = generate
    monkeypatch.setattr(
        generate_secrets,
        "secrets",
        SimpleNamespace(token_hex=generate, token_urlsafe=generate),
    )
    run = {
        "secrets": generate_secrets.main,
        "admin": admin.create_admin_user,
        "key": gateway.create_test_api_key,
    }.get(command, gateway.main)
    return run, generate, db.session, out, console


@pytest.mark.parametrize("command", COMMANDS)
@pytest.mark.parametrize(
    "mode",
    [
        "pipe",
        "replaced",
        "wrong-fd",
        "device",
        "no-console",
        "non-terminal-device",
        "regular-file",
    ],
)
def test_reject_before_generation_or_any_write(monkeypatch, command, mode):
    run, generate, session, out, console = _prepare(monkeypatch, command, mode)
    with pytest.raises(SystemExit, match="terminal") as stopped:
        run()
    generate.assert_not_called()
    session.add.assert_not_called()
    session.commit.assert_not_called()
    assert not console.getvalue()
    assert not console.active
    output = out.getvalue() + sys.stderr.getvalue() + str(stopped.value)
    assert "synthetic-output-" not in output
    assert "fixture-provider" not in output


@pytest.mark.parametrize("command", COMMANDS)
def test_console_displays_each_generated_value_once(monkeypatch, command):
    run, generate, session, out, console = _prepare(monkeypatch, command, "console")
    run()
    count = len(MARKERS) if command == "secrets" else 1
    assert generate.call_count == count
    assert not console.active
    for marker in MARKERS[:count]:
        assert console.getvalue().count(marker) == 1
    assert "synthetic-output-" not in out.getvalue()
    assert "synthetic-output-" not in sys.stderr.getvalue()
    assert "fixture-provider" not in out.getvalue() + console.getvalue()
    writes = {"secrets": 0, "--all": 2}.get(command, 1)
    assert session.add.call_count == session.commit.call_count == writes


@pytest.mark.parametrize("mode", ["write-error", "no-progress"])
def test_terminal_failure_closes_device_without_logging_data(monkeypatch, mode):
    _, _, _, out, console = _prepare(monkeypatch, "secrets", mode)
    with pytest.raises(SystemExit, match="terminal") as stopped:
        generate_secrets.display_credential(MARKERS[0])
    assert not console.active
    assert not console.getvalue()
    assert MARKERS[0] not in out.getvalue() + sys.stderr.getvalue() + str(stopped.value)


def test_short_writes_complete_the_line_once_on_the_same_device(monkeypatch):
    _, _, _, out, console = _prepare(monkeypatch, "secrets", "short-write")
    generate_secrets.display_credential(MARKERS[0])
    assert console.getvalue() == MARKERS[0] + os.linesep
    assert not console.active
    assert not out.getvalue() + sys.stderr.getvalue()


def test_provider_only_setup_still_works_with_redirected_output(monkeypatch):
    run, generate, session, out, console = _prepare(monkeypatch, "--providers", "pipe")
    run()
    generate.assert_not_called()
    session.add.assert_called_once()
    session.commit.assert_called_once()
    assert not console.getvalue()
    assert "fixture-provider" not in out.getvalue() + sys.stderr.getvalue()


@pytest.mark.parametrize("command", ["admin", "key"])
def test_stream_replacement_after_generation_blocks_display(monkeypatch, command):
    run, generate, session, out, console = _prepare(monkeypatch, command, "console")
    replacement = StringIO()

    def switch_stream():
        monkeypatch.setattr(sys, "stdout", replacement)
        return MARKERS[0]

    generate.side_effect = switch_stream
    with pytest.raises(SystemExit, match="terminal"):
        run()
    generate.assert_called_once()
    session.add.assert_not_called()
    session.commit.assert_not_called()
    assert not console.getvalue()
    assert (
        MARKERS[0]
        not in out.getvalue() + replacement.getvalue() + sys.stderr.getvalue()
    )


def test_generator_rejects_subprocess_pipe(tmp_path):
    result = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-X",
            "utf8",
            "-c",
            "import runpy, secrets, sys; "
            "secrets.token_hex = secrets.token_urlsafe = lambda *_: 'synthetic-output'; "
            "runpy.run_path(sys.argv[1], run_name='__main__')",
            str(SCRIPTS / "generate_secrets.py"),
        ],
        cwd=tmp_path,
        env={
            key: os.environ[key]
            for key in ("SYSTEMROOT", "WINDIR")
            if key in os.environ
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        check=False,
    )
    assert result.returncode != 0
    assert "terminal" in result.stderr
    assert "synthetic-output" not in result.stdout + result.stderr
