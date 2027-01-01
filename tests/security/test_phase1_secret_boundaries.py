"""Phase 1 DPAPI, ACL, redaction, and backup-exclusion checks."""

from __future__ import annotations

import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_provider_credentials_use_dpapi_at_rest(app, monkeypatch):
    from models import LLMProvider

    monkeypatch.setattr("backend.security.dpapi_store.is_available", lambda: True)
    monkeypatch.setattr(
        "backend.security.dpapi_store.encrypt_data",
        lambda value: f"protected::{value[::-1]}",
    )
    monkeypatch.setattr(
        "backend.security.dpapi_store.decrypt_data",
        lambda value: value.removeprefix("protected::")[::-1],
    )

    with app.app_context():
        provider = LLMProvider(name="OpenAI", provider_type="openai")
        provider.set_api_key("provider-secret-sentinel")
        stored = bytes(provider.api_key_encrypted)

        assert b"provider-secret-sentinel" not in stored
        assert stored.startswith(b"dpapi:v1:")
        assert provider.get_api_key() == "provider-secret-sentinel"


def test_runtime_storage_credentials_are_dpapi_protected(tmp_path, monkeypatch):
    from backend.storage import runtime_settings

    settings_path = tmp_path / "settings.json"
    monkeypatch.setenv("DATALOGIC_STORAGE_SETTINGS_PATH", str(settings_path))
    monkeypatch.setattr(
        runtime_settings, "encrypt_data", lambda value: f"cipher::{value[::-1]}"
    )
    monkeypatch.setattr(
        runtime_settings,
        "decrypt_data",
        lambda value: value.removeprefix("cipher::")[::-1],
    )
    monkeypatch.setattr(
        runtime_settings, "ensure_restricted_user_acl", lambda *_args, **_kwargs: True
    )

    runtime_settings.save_storage_settings(
        {
            "cloud_config": {
                "postgres_url": "postgresql://owner:secret-sentinel@127.0.0.1/db",
                "s3_secret_key": "s3-secret-sentinel",
                "s3_bucket": "documents",
            }
        }
    )

    raw = settings_path.read_text(encoding="utf-8")
    assert "secret-sentinel" not in raw
    assert raw.count("dpapi:v1:") == 2
    loaded = runtime_settings.load_storage_settings()["cloud_config"]
    assert loaded["s3_secret_key"] == "s3-secret-sentinel"
    assert loaded["s3_bucket"] == "documents"


LEGACY_BACKUP_PASSPHRASE = "legacy-backup-passphrase"


def _legacy_backup_app(tmp_path, monkeypatch):
    from app import create_app

    runtime_root = tmp_path / "runtime"
    memory_dir = runtime_root / "databases" / "memory"
    memory_dir.mkdir(parents=True)
    (memory_dir / "plaintext-sentinel.json").write_text(
        '{"secret_note": "legacy-plaintext-sentinel"}', encoding="utf-8"
    )
    monkeypatch.delenv("DATABASE_URL", raising=False)
    return create_app(
        "testing",
        {
            "DLE_RUNTIME_ROOT": str(runtime_root),
            "DLE_INITIALIZE_STORES": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{runtime_root / 'ukg_database.db'}",
        },
        start_runtime=False,
    )


def _decrypt_legacy_backup(result, tmp_path):
    from backend.storage.coordinated_backup import _decrypt_file

    decrypted = tmp_path / "decrypted-recovery-set.zip"
    _decrypt_file(Path(result["artifact_path"]), decrypted, LEGACY_BACKUP_PASSPHRASE)
    return decrypted


def test_legacy_backup_requires_recovery_passphrase(tmp_path, monkeypatch):
    from backend.routes.storage_routes import _create_backup

    application = _legacy_backup_app(tmp_path, monkeypatch)
    target = tmp_path / "backups"
    with application.app_context():
        with pytest.raises(RuntimeError, match="portable_recovery_secret_required"):
            _create_backup(str(target))
    assert not target.exists() or not any(target.iterdir())


def test_legacy_backup_leaves_only_an_encrypted_archive(tmp_path, monkeypatch):
    from backend.routes.storage_routes import _create_backup

    application = _legacy_backup_app(tmp_path, monkeypatch)
    target = tmp_path / "backups"
    with application.app_context():
        result = _create_backup(str(target), recovery_secret=LEGACY_BACKUP_PASSPHRASE)

    artifact = Path(result["artifact_path"])
    assert [entry.name for entry in target.iterdir()] == [artifact.name]
    assert result["manifest"]["encrypted"] is True
    raw = artifact.read_bytes()
    assert raw.startswith(b"DLEBACKUP1\n")
    assert not zipfile.is_zipfile(artifact)
    assert b"legacy-plaintext-sentinel" not in raw

    with zipfile.ZipFile(_decrypt_legacy_backup(result, tmp_path)) as archive:
        assert "memory/plaintext-sentinel.json" in archive.namelist()


def test_backup_excludes_secret_and_settings_files(tmp_path, monkeypatch):
    from app import create_app
    from backend.routes.storage_routes import _create_backup

    runtime_root = tmp_path / "runtime"
    settings_path = runtime_root / "settings.json"
    settings_path.parent.mkdir(parents=True)
    settings_path.write_text("backup-secret-sentinel", encoding="utf-8")
    (runtime_root / ".env").write_text(
        "API_KEY=backup-secret-sentinel", encoding="utf-8"
    )
    instance_dir = runtime_root / "instance"
    instance_dir.mkdir()
    (instance_dir / "desktop_install_secret.dpapi").write_text(
        "backup-secret-sentinel",
        encoding="utf-8",
    )
    memory_dir = runtime_root / "databases" / "memory"
    memory_dir.mkdir(parents=True)
    (memory_dir / "safe-data.json").write_text('{"ok": true}', encoding="utf-8")

    monkeypatch.setenv("DATALOGIC_STORAGE_SETTINGS_PATH", str(settings_path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    application = create_app(
        "testing",
        {
            "DLE_RUNTIME_ROOT": str(runtime_root),
            "DLE_INITIALIZE_STORES": False,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{runtime_root / 'ukg_database.db'}",
        },
        start_runtime=False,
    )
    with application.app_context():
        result = _create_backup(
            str(tmp_path / "backups"), recovery_secret=LEGACY_BACKUP_PASSPHRASE
        )

    with zipfile.ZipFile(_decrypt_legacy_backup(result, tmp_path)) as archive:
        names = set(archive.namelist())
        payloads = b"\n".join(
            archive.read(name) for name in names if not name.endswith("/")
        )

    assert "memory/safe-data.json" in names
    assert not any(
        ".env" in name or "settings.json" == name or "secret" in name for name in names
    )
    assert b"backup-secret-sentinel" not in payloads


def test_structured_logging_redacts_credentials():
    from backend.logging_config import (
        _redact_text_for_logging,
        _redact_value_for_logging,
    )

    sentinel = "sk-abcdefghijklmnopqrstuvwxyz012345"
    assert sentinel not in _redact_text_for_logging(f"api_key={sentinel}")
    assert _redact_value_for_logging({"authorization": f"Bearer {sentinel}"}) == {
        "authorization": "[REDACTED_SECRET]"
    }


def test_windows_acl_helper_uses_current_user_and_system(tmp_path, monkeypatch):
    from backend.security import windows_acl

    target = tmp_path / "protected.secret"
    target.write_text("ciphertext", encoding="utf-8")
    calls: list[list[str]] = []
    fake_acl_stdout = (
        f"{target} AW1\\owner:(F)\n"
        "         NT AUTHORITY\\SYSTEM:(F)\n"
        "Successfully processed 1 files; Failed processing 0 files\n"
    )

    def fake_run(args, **_kwargs):
        calls.append(args)
        if args[0] == "whoami":
            return SimpleNamespace(returncode=0, stdout="AW1\\owner\n")
        return SimpleNamespace(returncode=0, stdout=fake_acl_stdout)

    monkeypatch.setattr(windows_acl.platform, "system", lambda: "Windows")
    monkeypatch.setattr(windows_acl, "_current_user_sid", lambda: "S-1-5-21-1234")
    monkeypatch.setattr(windows_acl.subprocess, "run", fake_run)

    assert windows_acl.ensure_restricted_user_acl(target, required=True) is True
    command = calls[0]
    assert "/inheritance:r" in command
    for sid in ("*S-1-1-0", "*S-1-5-11", "*S-1-5-32-545"):
        assert sid in command
    assert "/remove:g" in command
    assert "*S-1-5-21-1234:F" in command
    assert "*S-1-5-18:F" in command

    # Post-apply verification must fail closed if a broad-access ACE persists.
    fake_acl_stdout = (
        f"{target} Everyone:(R)\n"
        "         AW1\\owner:(F)\n"
        "         NT AUTHORITY\\SYSTEM:(F)\n"
    )
    with pytest.raises(RuntimeError, match="broad-access|restrictive Windows ACL"):
        windows_acl.ensure_restricted_user_acl(target, required=True)


def test_wrong_kek_fails_without_overwriting_dek_registry(tmp_path, monkeypatch):
    from backend.security.encryption_manager import EncryptionManager

    key_dir = tmp_path / "keys"
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "phase1-correct-kek-secret-32-bytes")
    EncryptionManager(key_dir=str(key_dir))
    registry_path = key_dir / "dek_registry.json"
    original_registry = registry_path.read_bytes()

    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "phase1-wrong-kek-secret-32-bytes-xx")
    with pytest.raises(RuntimeError, match="restore the correct"):
        EncryptionManager(key_dir=str(key_dir))

    assert registry_path.read_bytes() == original_registry


def test_legacy_recovery_parity_and_rejection(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing
    from backend.routes.storage_routes import _create_backup
    from backend.storage.coordinated_backup import _decrypt_file, CoordinatedBackupError

    application = _legacy_backup_app(tmp_path, monkeypatch)
    with closing(sqlite3.connect(tmp_path / "runtime" / "ukg_database.db")) as db:
        db.executescript(
            "CREATE TABLE fixture(n INTEGER); INSERT INTO fixture VALUES (42);"
        )
    target = tmp_path / "backups"
    with application.app_context():
        result = _create_backup(str(target), recovery_secret=LEGACY_BACKUP_PASSPHRASE)
    with zipfile.ZipFile(_decrypt_legacy_backup(result, tmp_path)) as archive:
        restored = archive.extract("ukg_database.db", tmp_path / "isolated")
        assert any(
            b"legacy-plaintext-sentinel" in archive.read(name)
            for name in archive.namelist()
            if name.endswith(".json")
        )
    with closing(sqlite3.connect(restored)) as db:
        assert db.execute("SELECT n FROM fixture").fetchall() == [(42,)]
    artifact = Path(result["artifact_path"])
    dest = tmp_path / "bad.zip"
    for secret in ["incorrect-recovery-secret", LEGACY_BACKUP_PASSPHRASE]:
        if secret == LEGACY_BACKUP_PASSPHRASE:
            artifact.write_bytes(artifact.read_bytes()[:-1])
        with pytest.raises(CoordinatedBackupError):
            _decrypt_file(artifact, dest, secret)
        assert not dest.exists() and not dest.with_suffix(".zip.tmp").exists()


def test_interrupted_legacy_archive_cleans_staging(tmp_path, monkeypatch):
    import shutil
    from backend.routes.storage_routes import _create_backup

    application = _legacy_backup_app(tmp_path, monkeypatch)
    target = tmp_path / "backups"

    def interrupt(base, *args):
        Path(base + ".zip").write_bytes(b"partial")
        raise OSError("interrupted")

    monkeypatch.setattr(shutil, "make_archive", interrupt)
    with application.app_context(), pytest.raises(OSError, match="interrupted"):
        _create_backup(str(target), recovery_secret=LEGACY_BACKUP_PASSPHRASE)
    assert not list(target.iterdir())


def test_backup_metrics_release_database_before_return(tmp_path, monkeypatch):
    """A retained connection must not keep the Windows database file open."""
    import sqlite3
    from contextlib import closing
    from backend.routes import storage_routes

    path = tmp_path / "metrics.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            "CREATE TABLE fixture(n INTEGER); INSERT INTO fixture VALUES (42);"
        )
    monkeypatch.setattr(storage_routes, "_sqlite_path_from_database_url", lambda: path)
    with closing(sqlite3.connect(path)) as reader:
        monkeypatch.setattr(storage_routes.sqlite3, "connect", lambda *a, **kw: reader)
        metrics = storage_routes._sqlite_metrics()
        assert metrics["available"] and metrics["rows"] == 1
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            reader.execute("SELECT 1")
