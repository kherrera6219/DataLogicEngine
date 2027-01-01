"""Data-classification, volume-encryption, artifact, and key-separation tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.storage.coordinated_backup import (
    PORTABLE_ARCHIVE_MAGIC,
    CoordinatedBackupCoordinator,
)
from backend.storage.data_at_rest import (
    ACTIVE_DATA_PROTECTION_MODEL,
    DATA_CLASSIFICATIONS,
    OBJECT_STORE_ALIAS_MAP,
    SECURE_DELETE_RESIDUAL_RISK,
    VolumeProtection,
    _PORTABLE_BACKUP_MAGIC,
    build_at_rest_report,
    find_plaintext_artifact_violations,
    resolve_classification_locations,
    resolve_storage_location_alias,
)
from tests.storage.test_coordinated_backup_restore import RECOVERY_SECRET, _coordinator


def test_every_required_sensitive_data_class_has_protection_and_retention():
    required = {
        "provider_credentials",
        "client_credentials",
        "prompts_and_chats",
        "external_client_requests_results",
        "traces_and_evidence",
        "gateway_audit_and_usage",
        "ingested_documents",
        "embeddings",
        "graph_data",
        "simulations",
        "exports",
        "logs",
        "backups",
        "support_bundles",
        "retained_json_sqlite",
        "temporary_staging",
    }
    registry = {item.key: item for item in DATA_CLASSIFICATIONS}

    assert required == set(registry)
    assert all(item.protection and item.retention_class for item in registry.values())
    assert "volume_encryption" in ACTIVE_DATA_PROTECTION_MODEL


def test_production_report_requires_both_volume_encryption_and_restricted_acl(tmp_path):
    def protected(_path):
        return VolumeProtection("protected", True, True, "test")

    report = build_at_rest_report(
        tmp_path,
        volume_probe=protected,
        acl_probe=lambda _path: True,
    )
    assert report["production_ready"] is True
    assert report["violations"] == []

    unprotected = build_at_rest_report(
        tmp_path,
        volume_probe=lambda _path: VolumeProtection(
            "not_protected", False, False, "test"
        ),
        acl_probe=lambda _path: True,
    )
    assert unprotected["production_ready"] is False
    assert "active_data_volume_encryption_not_verified" in unprotected["violations"]


def test_plaintext_secret_backup_and_staging_residue_fail_closed(tmp_path):
    (tmp_path / "databases").mkdir()
    (tmp_path / "backups").mkdir()
    (tmp_path / "staging").mkdir()
    (tmp_path / "databases" / "credentials.json").write_text("secret", encoding="utf-8")
    (tmp_path / "backups" / "portable.zip").write_bytes(b"plaintext")
    (tmp_path / "staging" / "export.tmp").write_bytes(b"plaintext")

    report = build_at_rest_report(
        tmp_path,
        volume_probe=lambda _path: VolumeProtection("protected", True, True, "test"),
        acl_probe=lambda _path: True,
    )

    assert report["production_ready"] is False
    assert any("plaintext_secret_in_data_root" in item for item in report["violations"])
    assert any("unencrypted_portable_backup" in item for item in report["violations"])
    assert any("plaintext_staging_residue" in item for item in report["violations"])


def test_portable_backup_does_not_depend_on_machine_bound_key(tmp_path):
    coordinator: CoordinatedBackupCoordinator = _coordinator()
    result = coordinator.create_backup(tmp_path, recovery_secret=RECOVERY_SECRET)
    archive = Path(result["artifact_path"])
    manifest = coordinator.inspect_archive(archive, recovery_secret=RECOVERY_SECRET)

    assert manifest["portable_encryption"] is True
    assert manifest["machine_bound_key_required"] is False
    assert b"sensitive postgres value" not in archive.read_bytes()


def test_secure_delete_limit_is_disclosed_truthfully():
    lowered = SECURE_DELETE_RESIDUAL_RISK.lower()
    assert "cannot be guaranteed" in lowered
    assert "ssd" in lowered
    assert "snapshot" in lowered


def test_windows_acl_verification_requires_owner_and_system_without_broad_access(
    monkeypatch,
    tmp_path,
):
    from backend.security import windows_acl

    monkeypatch.setattr(windows_acl.platform, "system", lambda: "Windows")
    monkeypatch.setattr(windows_acl, "_current_user_sid", lambda: "S-1-5-21-42")

    def restricted(command, **_kwargs):
        if command == ["whoami"]:
            return SimpleNamespace(stdout="desktop\\kevin\n")
        return SimpleNamespace(
            stdout=(
                f"{tmp_path} DESKTOP\\kevin:(OI)(CI)(F)\n"
                "          NT AUTHORITY\\SYSTEM:(OI)(CI)(F)\n"
            )
        )

    monkeypatch.setattr(windows_acl.subprocess, "run", restricted)
    assert windows_acl.verify_restricted_user_acl(tmp_path) is True

    def broad(command, **_kwargs):
        if command == ["whoami"]:
            return SimpleNamespace(stdout="desktop\\kevin\n")
        return SimpleNamespace(
            stdout=(
                f"{tmp_path} DESKTOP\\kevin:(F)\n"
                "          NT AUTHORITY\\SYSTEM:(F)\n"
                "          BUILTIN\\Users:(RX)\n"
            )
        )

    monkeypatch.setattr(windows_acl.subprocess, "run", broad)
    assert windows_acl.verify_restricted_user_acl(tmp_path) is False


def test_minio_v1_keys_preserved_with_seaweedfs_alias_mapping(tmp_path: Path):
    assert OBJECT_STORE_ALIAS_MAP["minio"] == "seaweedfs"
    assert OBJECT_STORE_ALIAS_MAP["minio_ciphertext"] == "seaweedfs_ciphertext"
    assert resolve_storage_location_alias("minio") == "seaweedfs"
    assert resolve_storage_location_alias("minio_ciphertext") == "seaweedfs_ciphertext"
    assert resolve_storage_location_alias("postgresql") == "postgresql"

    registry = {item.key: item for item in DATA_CLASSIFICATIONS}
    for key in (
        "external_client_requests_results",
        "traces_and_evidence",
        "gateway_audit_and_usage",
        "simulations",
    ):
        assert "minio" in registry[key].locations
        assert "seaweedfs" in resolve_classification_locations(registry[key])

    report = build_at_rest_report(
        tmp_path,
        volume_probe=lambda _path: VolumeProtection("protected", True, True, "test"),
        acl_probe=lambda _path: True,
    )
    assert report["storage_aliases"] == OBJECT_STORE_ALIAS_MAP
    classifications = {item["key"]: item for item in report["classifications"]}
    assert "minio" in classifications["traces_and_evidence"]["locations"]
    assert "seaweedfs" in report["effective_storage_locations"]["traces_and_evidence"]
    assert _PORTABLE_BACKUP_MAGIC == PORTABLE_ARCHIVE_MAGIC


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("notes.dat", ("sk-" + "proj-" + "AbCdEfGhIjKlMnOpQrStUvWx123456").encode()),
        ("config.bak", b"OPENAI_API_KEY=real-secret-value-12345"),
        (
            "key.bin",
            (
                "-----BEGIN "
                + "PRIVATE KEY-----\nMIGHAgEAMBMGByqGSM49\n-----END "
                + "PRIVATE KEY-----"
            ).encode(),
        ),
        ("aws.txt", ("id=" + "AK" + "IA" + "IOSFODNN7EXAMPLE").encode()),
        ("tok.dat", ("gh" + "p_" + "1234567890abcdefghijklmnopqrstuvwx").encode()),
    ],
)
def test_content_scan_catches_renamed_plaintext_secrets_in_data_root(
    tmp_path: Path, filename: str, payload: bytes
):
    data_dir = tmp_path / "databases"
    data_dir.mkdir()
    (data_dir / filename).write_bytes(payload)

    violations = find_plaintext_artifact_violations(tmp_path)
    assert f"plaintext_secret_in_data_root:databases/{filename}" in violations


def test_data_root_allows_benign_sqlite_and_redacted_placeholders(tmp_path: Path):
    data_dir = tmp_path / "databases"
    data_dir.mkdir()
    (data_dir / "state.db").write_bytes(b"SQLite format 3\x00" + (b"\x00" * 64))
    (data_dir / "template.cfg").write_bytes(b"OPENAI_API_KEY=[REDACTED]\n")

    assert find_plaintext_artifact_violations(tmp_path) == []


@pytest.mark.parametrize(
    ("filename", "payload"),
    [
        ("renamed_zip.dlebackup", b"PK\x03\x04\x14\x00\x00\x00"),
        ("renamed_gz.bin", b"\x1f\x8b\x08\x00\x00\x00\x00\x00"),
        ("renamed_bz2.bin", b"BZh91AY&SY"),
        ("renamed_xz.bin", b"\xfd7zXZ\x00\x00"),
        ("renamed_zstd.bin", b"\x28\xb5\x2f\xfd\x00\x00"),
        ("renamed_tar.bin", (b"\x00" * 257) + b"ustar\x00" + (b"\x00" * 16)),
        ("renamed_pg.bin", b"PGDMP\x01\x0e\x00"),
        ("renamed_sqlite.bin", b"SQLite format 3\x00\x10\x00"),
        ("renamed_json.dat", b'{"backup": "unencrypted"}'),
        ("renamed_sql.dat", b"-- PostgreSQL database dump\nSELECT 1;\n"),
        ("spoofed.dlebackup", b"not-actually-encrypted"),
    ],
)
def test_backup_scan_catches_magic_byte_and_spoofed_unencrypted_artifacts(
    tmp_path: Path, filename: str, payload: bytes
):
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    (backups_dir / filename).write_bytes(payload)

    violations = find_plaintext_artifact_violations(tmp_path)
    assert f"unencrypted_portable_backup:backups/{filename}" in violations


def test_real_encrypted_portable_backup_passes_content_scan(tmp_path: Path):
    coordinator: CoordinatedBackupCoordinator = _coordinator()
    backups_dir = tmp_path / "backups"
    backups_dir.mkdir()
    coordinator.create_backup(backups_dir, recovery_secret=RECOVERY_SECRET)

    assert find_plaintext_artifact_violations(tmp_path) == []


def test_staging_scan_catches_renamed_residue_and_secrets(tmp_path: Path):
    staging_dir = tmp_path / "staging"
    staging_dir.mkdir()
    (staging_dir / "payload.bin").write_bytes(b"PK\x03\x04\x14\x00\x00\x00")
    (staging_dir / "env.dat").write_bytes(b"SECRET_KEY=top-secret-value-99999")

    violations = find_plaintext_artifact_violations(tmp_path)
    assert "plaintext_staging_residue:staging/payload.bin" in violations
    assert "plaintext_secret_in_staging:staging/env.dat" in violations


def test_unreadable_artifacts_fail_closed(tmp_path: Path, monkeypatch):
    (tmp_path / "databases").mkdir()
    (tmp_path / "backups").mkdir()
    (tmp_path / "staging").mkdir()
    (tmp_path / "databases" / "locked.bin").write_bytes(b"ok")
    (tmp_path / "backups" / "locked.dlebackup").write_bytes(b"ok")
    (tmp_path / "staging" / "locked.bin").write_bytes(b"ok")

    def _boom(_path: Path, _limit: int = 0) -> bytes:
        raise OSError("permission denied")

    monkeypatch.setattr("backend.storage.data_at_rest._read_sample", _boom)
    violations = find_plaintext_artifact_violations(tmp_path)
    assert "unreadable_artifact_in_data_root:databases/locked.bin" in violations
    assert "unreadable_artifact_in_backups:backups/locked.dlebackup" in violations
    assert "unreadable_artifact_in_staging:staging/locked.bin" in violations
