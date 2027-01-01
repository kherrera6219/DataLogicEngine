"""Isolated encrypted 6-component backup and restore CLI tests (UP-6.2)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

import scripts.restore_managed_backup as restore_cli
from backend.runtime.ownership import InstallationIdentity
from backend.storage.coordinated_backup import CoordinatedBackupError
from tests.storage.test_coordinated_backup_restore import (
    RECOVERY_SECRET,
    _coordinator,
)
from tests.storage.test_managed_restore_offline import FakeRestoreEnvironment


def test_encrypted_six_component_archive_receipt_and_cli_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    backup = _coordinator().create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    archive = Path(backup["artifact_path"])

    assert backup["component_count"] == 6
    assert backup["encrypted"] is True
    assert backup["integrity_verified"] is True

    raw_bytes = archive.read_bytes()
    assert b"sensitive postgres value" not in raw_bytes
    assert b"sensitive object value" not in raw_bytes

    target = tmp_path / "clean-drill-root"
    original = InstallationIdentity.load_or_create(
        target / "installation.json",
        version="0.1.1",
    )
    environment = FakeRestoreEnvironment()

    monkeypatch.setattr(
        "backend.storage.managed_restore.ManagedRestoreEnvironment",
        lambda **_kwargs: environment,
    )
    monkeypatch.setattr(
        restore_cli.getpass, "getpass", lambda _prompt="": RECOVERY_SECRET
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "restore_managed_backup.py",
            str(archive),
            str(target),
            "--product-version",
            "0.1.1",
            "--profile",
            "qualification",
        ],
    )

    exit_code = restore_cli.main()
    assert exit_code == 0

    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "restored"
    assert result["backup_id"] == backup["backup_id"]
    assert result["activation"] == "restart_application"
    assert result["profile"] == "qualification"
    assert result["installation_id"] != original.installation_id
    assert result["cross_store"]["status"] == "pass"
    assert set(result["component_checks"]) == {
        "postgresql",
        "redis",
        "neo4j",
        "chroma",
        "minio",
        "retained",
    }
    assert all(
        check["status"] == "pass" for check in result["component_checks"].values()
    )
    assert environment.closed_with is True


def test_cli_restore_rejects_wrong_recovery_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backup = _coordinator().create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    target = tmp_path / "wrong-secret-root"
    environment = FakeRestoreEnvironment()

    monkeypatch.setattr(
        "backend.storage.managed_restore.ManagedRestoreEnvironment",
        lambda **_kwargs: environment,
    )
    monkeypatch.setattr(
        restore_cli.getpass, "getpass", lambda _prompt="": "wrong-owner-secret"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "restore_managed_backup.py",
            str(backup["artifact_path"]),
            str(target),
            "--product-version",
            "0.1.1",
        ],
    )

    with pytest.raises(
        CoordinatedBackupError, match="portable_backup_authentication_failed"
    ):
        restore_cli.main()
    assert environment.closed_with is False


def test_cli_recover_pending_reports_false_for_clean_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    clean_root = tmp_path / "clean-root"
    clean_root.mkdir()
    monkeypatch.setattr(
        sys,
        "argv",
        ["restore_managed_backup.py", "--recover-pending", str(clean_root)],
    )

    exit_code = restore_cli.main()
    assert exit_code == 0
    assert json.loads(capsys.readouterr().out) == {"recovered": False}


def test_cli_help_exits_zero(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["restore_managed_backup.py", "--help"])
    with pytest.raises(SystemExit) as exc_info:
        restore_cli.main()
    assert exc_info.value.code == 0
    help_text = capsys.readouterr().out
    assert "archive" in help_text
    assert "target_root" in help_text
