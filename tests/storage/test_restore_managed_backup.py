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


def _repack_encrypted_archive(
    archive: Path,
    destination: Path,
    *,
    secret: str,
    mutate_manifest,
) -> None:
    import zipfile
    from backend.storage.coordinated_backup import _decrypt_file, _encrypt_file

    work = destination.parent / f".repack-{destination.stem}"
    work.mkdir(parents=True, exist_ok=True)
    plain_in = work / "in.zip"
    plain_out = work / "out.zip"
    extracted = work / "extracted"
    _decrypt_file(archive, plain_in, secret)
    with zipfile.ZipFile(plain_in, "r") as zf:
        zf.extractall(extracted)
    manifest_path = extracted / "manifest.json"
    mutate_manifest(manifest_path)
    with zipfile.ZipFile(plain_out, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(extracted.rglob("*")):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(extracted).as_posix())
    _encrypt_file(plain_out, destination, secret)


@pytest.mark.parametrize(
    "exc_factory",
    [
        lambda: RuntimeError("simulated power loss mid-export"),
        lambda: KeyboardInterrupt("simulated kill mid-export"),
    ],
    ids=["runtime-error", "keyboard-interrupt"],
)
def test_dr_chaos_kill_mid_backup_leaves_no_partial_archive(
    tmp_path: Path, exc_factory
) -> None:
    backup_dir = tmp_path / "chaos-backups"
    coordinator = _coordinator()
    original_export = coordinator.adapters["neo4j"].export

    def crash_export(destination: Path):
        original_export(destination)
        raise exc_factory()

    coordinator.adapters["neo4j"].export = crash_export

    expected_exc = (
        CoordinatedBackupError
        if isinstance(exc_factory(), Exception)
        else KeyboardInterrupt
    )
    with pytest.raises(expected_exc):
        coordinator.create_backup(backup_dir, recovery_secret=RECOVERY_SECRET)

    assert not list(backup_dir.glob("*.dlebackup"))
    assert not list(backup_dir.glob(".dle-backup-*"))


@pytest.mark.parametrize(
    "mode,expected_match",
    [
        ("invalid-json", "backup_manifest_invalid"),
        ("stale-signature", "backup_manifest_signature_invalid"),
    ],
)
def test_dr_chaos_corrupt_manifest_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mode: str,
    expected_match: str,
) -> None:
    backup = _coordinator().create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    bad_archive = tmp_path / f"bad-{mode}.dlebackup"

    def mutate(manifest_path: Path) -> None:
        if mode == "invalid-json":
            manifest_path.write_text("{corrupt manifest", encoding="utf-8")
        else:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            data["product_version"] = "9.9.9"
            manifest_path.write_text(json.dumps(data), encoding="utf-8")

    _repack_encrypted_archive(
        Path(backup["artifact_path"]),
        bad_archive,
        secret=RECOVERY_SECRET,
        mutate_manifest=mutate,
    )

    target = tmp_path / f"target-{mode}"
    target.mkdir()
    (target / "sentinel.txt").write_text("untouched", encoding="utf-8")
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
            str(bad_archive),
            str(target),
            "--product-version",
            "0.1.1",
        ],
    )

    with pytest.raises(CoordinatedBackupError, match=expected_match):
        restore_cli.main()
    assert (target / "sentinel.txt").read_text(encoding="utf-8") == "untouched"
    assert environment.closed_with is False


@pytest.mark.parametrize(
    "tamper_kind,expected_match",
    [
        ("bit-flip", "portable_backup_authentication_failed"),
        ("truncated", "portable_backup_truncated"),
        ("bad-header", "portable_backup_header_invalid"),
    ],
)
def test_dr_chaos_tampered_archive_fails_closed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    tamper_kind: str,
    expected_match: str,
) -> None:
    backup = _coordinator().create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    raw = bytearray(Path(backup["artifact_path"]).read_bytes())
    tampered = tmp_path / f"tampered-{tamper_kind}.dlebackup"
    if tamper_kind == "bit-flip":
        raw[len(raw) // 2] ^= 0xFF
        tampered.write_bytes(raw)
    elif tamper_kind == "truncated":
        header_end = raw.index(b"\n", raw.index(b"\n") + 1) + 1
        tampered.write_bytes(bytes(raw[: header_end + 4]))
    else:
        tampered.write_bytes(b"NOTABACKUP\n" + bytes(raw))

    target = tmp_path / f"tampered-target-{tamper_kind}"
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
            str(tampered),
            str(target),
            "--product-version",
            "0.1.1",
        ],
    )

    with pytest.raises(CoordinatedBackupError, match=expected_match):
        restore_cli.main()
    assert not target.exists()
    assert environment.closed_with is False


def test_dr_chaos_interrupted_restore_recovers_prior_root_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import os
    import uuid
    from backend.storage.coordinated_backup import _activate_restore, restore_marker

    backup = _coordinator().create_backup(
        tmp_path / "backups", recovery_secret=RECOVERY_SECRET
    )
    target = tmp_path / "active-root"
    incoming = tmp_path / "incoming-root"
    target.mkdir()
    incoming.mkdir()
    InstallationIdentity.load_or_create(target / "installation.json", version="0.1.1")
    (target / "prior.txt").write_text("known-good", encoding="utf-8")
    (incoming / "prior.txt").write_text("interrupted-partial", encoding="utf-8")

    token = uuid.uuid4().hex
    marker = restore_marker(target)
    stat = target.stat()
    prior = target.with_name(f".{target.name}.previous-{token}")
    os.replace(target, prior)
    os.replace(incoming, target)
    marker.write_text(
        json.dumps(
            {
                "id": token,
                "had_prior": True,
                "prior_identity": [stat.st_dev, stat.st_ino],
                "phase": "validate",
            }
        ),
        encoding="utf-8",
    )

    # New restore attempts must fail closed while the marker exists.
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
            str(backup["artifact_path"]),
            str(target),
            "--product-version",
            "0.1.1",
        ],
    )
    with pytest.raises(CoordinatedBackupError, match="restore_recovery_required"):
        restore_cli.main()
    assert marker.exists()

    # Recover via CLI --recover-pending; verify prior root restored and idempotent.
    monkeypatch.setattr(
        sys,
        "argv",
        ["restore_managed_backup.py", "--recover-pending", str(target)],
    )
    assert restore_cli.main() == 0
    assert json.loads(capsys.readouterr().out) == {"recovered": True}
    assert not marker.exists()
    assert (target / "prior.txt").read_text(encoding="utf-8") == "known-good"

    assert restore_cli.main() == 0
    assert json.loads(capsys.readouterr().out) == {"recovered": False}
    assert callable(_activate_restore)
