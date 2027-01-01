"""Phase 4 data classification and Windows at-rest protection verification."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Callable

from backend.child_environment import helper_environment


AT_REST_POLICY_VERSION = "2026.07.13-v1"
ACTIVE_DATA_PROTECTION_MODEL = "windows_volume_encryption_plus_dpapi_wrapped_secrets_plus_portable_backup_aes256gcm"
SECURE_DELETE_RESIDUAL_RISK = (
    "Secure deletion cannot be guaranteed on every SSD, virtual disk, snapshot, "
    "or retained backup; cryptographic erasure and retention expiry are used where applicable."
)

# Canonical v1 persisted storage identifiers are preserved for OG-06 compatibility
# (including `"minio"` and `"minio_ciphertext"` in persisted records/manifests).
OBJECT_STORE_ALIAS_MAP: dict[str, str] = {
    "minio": "seaweedfs",
    "minio_ciphertext": "seaweedfs_ciphertext",
}

_CONTENT_INSPECT_BYTES = 65_536
_PORTABLE_BACKUP_MAGIC = b"DLEBACKUP1\n"
_SQLITE_MAGIC = b"SQLite format 3\x00"
_ARCHIVE_MAGIC_PREFIXES: tuple[tuple[bytes, str], ...] = (
    (b"PK\x03\x04", "zip"),
    (b"PK\x05\x06", "zip"),
    (b"PK\x07\x08", "zip"),
    (b"\x1f\x8b", "gzip"),
    (b"BZh", "bzip2"),
    (b"\xfd7zXZ\x00", "xz"),
    (b"\x28\xb5\x2f\xfd", "zstd"),
    (b"PGDMP", "postgres_dump"),
    (_SQLITE_MAGIC, "sqlite"),
)
_SQL_DUMP_PREFIXES: tuple[bytes, ...] = (
    b"-- postgresql",
    b"create table ",
    b"insert into ",
    b"copy ",
    b"begin transaction",
    b"pragma ",
)
_PLAINTEXT_SECRET_PATTERNS: tuple[re.Pattern[bytes], ...] = (
    re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    re.compile(
        rb"(?<![A-Za-z0-9_-])sk-(?:proj-|ant-[A-Za-z0-9_-]+-)?[A-Za-z0-9_-]{20,}"
    ),
    re.compile(rb"(?<![A-Z0-9])(?:AKIA|ASIA)[0-9A-Z]{16}(?![A-Z0-9])"),
    re.compile(
        rb"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"
    ),
    re.compile(
        rb"(?im)^(?:export[ \t]+)?[A-Z0-9_]{0,64}"
        rb"(?:API_KEY|SECRET_KEY|ACCESS_KEY|PRIVATE_KEY|PASSWORD|AUTH_TOKEN|CLIENT_SECRET)"
        rb"[ \t]*=[ \t]*['\"]?(?!\[REDACTED|REPLACE_ME|CHANGE_ME|<)[^\s'\"#]{8,}"
    ),
)


@dataclass(frozen=True, slots=True)
class DataClassification:
    key: str
    sensitivity: str
    locations: tuple[str, ...]
    protection: tuple[str, ...]
    retention_class: str


@dataclass(frozen=True, slots=True)
class VolumeProtection:
    status: str
    encrypted: bool
    protection_enabled: bool
    provider: str


DATA_CLASSIFICATIONS = (
    DataClassification(
        "provider_credentials",
        "restricted",
        ("postgresql", "dpapi_vault"),
        ("dpapi", "bitlocker"),
        "installation_lifetime",
    ),
    DataClassification(
        "client_credentials",
        "restricted",
        ("postgresql",),
        ("field_encryption", "bitlocker"),
        "revocation_policy",
    ),
    DataClassification(
        "prompts_and_chats",
        "confidential",
        ("postgresql", "exports"),
        ("bitlocker", "encrypted_export"),
        "chat_policy",
    ),
    DataClassification(
        "external_client_requests_results",
        "confidential",
        ("postgresql", "minio"),
        ("bitlocker", "object_access_policy"),
        "gateway_policy",
    ),
    DataClassification(
        "traces_and_evidence",
        "confidential",
        ("postgresql", "minio"),
        ("bitlocker", "object_access_policy"),
        "trace_policy",
    ),
    DataClassification(
        "gateway_audit_and_usage",
        "confidential",
        ("postgresql", "minio", "logs"),
        ("bitlocker", "integrity_chain"),
        "audit_policy",
    ),
    DataClassification(
        "ingested_documents",
        "confidential",
        ("postgresql", "chroma", "neo4j"),
        ("bitlocker", "loopback_auth"),
        "ingestion_policy",
    ),
    DataClassification(
        "embeddings",
        "confidential",
        ("chroma",),
        ("bitlocker", "loopback_auth"),
        "source_policy",
    ),
    DataClassification(
        "graph_data",
        "confidential",
        ("neo4j", "postgresql"),
        ("bitlocker", "loopback_auth"),
        "graph_policy",
    ),
    DataClassification(
        "simulations",
        "confidential",
        ("postgresql", "minio"),
        ("bitlocker", "object_access_policy"),
        "simulation_policy",
    ),
    DataClassification(
        "exports",
        "confidential",
        ("user_selected_path",),
        ("owner_selected_encryption", "short_lived_staging"),
        "export_policy",
    ),
    DataClassification(
        "logs",
        "internal",
        ("runtime_logs",),
        ("bitlocker", "restricted_acl", "content_minimization"),
        "log_rotation_policy",
    ),
    DataClassification(
        "backups",
        "restricted",
        ("user_selected_path",),
        ("aes_256_gcm", "owner_recovery_secret", "signed_manifest"),
        "backup_policy",
    ),
    DataClassification(
        "support_bundles",
        "confidential",
        ("user_selected_path",),
        ("redaction", "owner_selected_encryption"),
        "support_policy",
    ),
    DataClassification(
        "retained_json_sqlite",
        "confidential",
        ("runtime_databases",),
        ("bitlocker", "restricted_acl", "versioned_format"),
        "retained_data_policy",
    ),
    DataClassification(
        "temporary_staging",
        "confidential",
        ("runtime_staging",),
        ("bitlocker", "restricted_acl", "immediate_cleanup"),
        "operation_lifetime",
    ),
)


def probe_windows_volume_encryption(path: str | Path) -> VolumeProtection:
    """Probe BitLocker/device-encryption state without changing the volume."""
    resolved = Path(path).expanduser().resolve()
    if os.name != "nt":
        return VolumeProtection("unsupported_platform", False, False, "none")
    return _probe_bitlocker(resolved.drive)


def _probe_bitlocker(drive: str) -> VolumeProtection:
    """Read numerical local WMI states independent of the display language."""
    source = "Win32_EncryptableVolume"
    if (
        len(drive) != 2
        or drive[1] != ":"
        or drive[0] not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
    ):
        return VolumeProtection("volume_unknown", False, False, source)
    shell = (
        Path(os.environ.get("SystemRoot", "C:/Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    command = (
        "$ErrorActionPreference='Stop'; "
        "Get-CimInstance -Namespace root/CIMV2/Security/MicrosoftVolumeEncryption "
        "-ClassName Win32_EncryptableVolume "
        f"-Filter \"DriveLetter='{drive}'\" | "
        "Select-Object ConversionStatus,ProtectionStatus | ConvertTo-Json -Compress"
    )
    try:
        result = subprocess.run(
            [
                str(shell),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                command,
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env=helper_environment(),
        )
        state = json.loads(result.stdout)
        if (
            not isinstance(state, dict)
            or type(state.get("ConversionStatus")) is not int
            or type(state.get("ProtectionStatus")) is not int
        ):
            raise ValueError("Volume status unavailable")
        encrypted = state["ConversionStatus"] == 1
        protected = state["ProtectionStatus"] == 1
    except (OSError, ValueError, subprocess.SubprocessError):
        return VolumeProtection("probe_failed", False, False, source)
    return VolumeProtection(
        "protected" if encrypted and protected else "not_protected",
        encrypted,
        protected,
        source,
    )


def resolve_storage_location_alias(location: str) -> str:
    """Map legacy v1 object-store identifiers to the active runtime backend."""
    return OBJECT_STORE_ALIAS_MAP.get(location, location)


def resolve_classification_locations(
    classification: DataClassification,
) -> tuple[str, ...]:
    """Return effective runtime storage locations while preserving v1 metadata."""
    return tuple(
        resolve_storage_location_alias(location)
        for location in classification.locations
    )


def _read_sample(path: Path, limit: int = _CONTENT_INSPECT_BYTES) -> bytes:
    """Read a bounded prefix from `path` for content/magic-byte inspection."""
    with path.open("rb") as handle:
        return handle.read(limit)


def _is_encrypted_portable_backup(sample: bytes) -> bool:
    """Return True when bytes start with the versioned AES-256-GCM backup envelope."""
    if not sample.startswith(_PORTABLE_BACKUP_MAGIC):
        return False
    newline_idx = sample.find(b"\n", len(_PORTABLE_BACKUP_MAGIC))
    if newline_idx == -1:
        return False
    header_bytes = sample[len(_PORTABLE_BACKUP_MAGIC) : newline_idx]
    try:
        header = json.loads(header_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False
    return (
        isinstance(header, dict)
        and header.get("cipher") == "AES-256-GCM"
        and isinstance(header.get("salt"), str)
        and bool(header["salt"])
        and isinstance(header.get("nonce"), str)
        and bool(header["nonce"])
    )


def _detect_unencrypted_artifact_kind(sample: bytes) -> str | None:
    """Inspect magic bytes and text prefixes for unencrypted archive/dump/JSON content."""
    if not sample or _is_encrypted_portable_backup(sample):
        return None
    for magic, kind in _ARCHIVE_MAGIC_PREFIXES:
        if sample.startswith(magic):
            return kind
    if len(sample) >= 262 and sample[257:262] == b"ustar":
        return "tar"

    prefix = sample[:512]
    if b"\x00" in prefix:
        return None
    stripped = prefix.removeprefix(b"\xef\xbb\xbf").lstrip()
    if not stripped:
        return None
    try:
        head_text = stripped.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if head_text[0] in "{[" and (
        len(head_text) == 1 or head_text[1] in " \t\r\n\"'{}[]-0123456789tfn"
    ):
        return "json"
    lowered = stripped.lower()
    if any(lowered.startswith(token) for token in _SQL_DUMP_PREFIXES):
        return "sql_dump"
    return None


def _contains_plaintext_secret(sample: bytes) -> bool:
    """Detect high-signal plaintext credential/key signatures in bounded file bytes."""
    if not sample or _is_encrypted_portable_backup(sample):
        return False
    return any(pattern.search(sample) for pattern in _PLAINTEXT_SECRET_PATTERNS)


def find_plaintext_artifact_violations(runtime_root: str | Path) -> list[str]:
    """Find plaintext secret and portable-artifact violations via names and content magic."""
    root = Path(runtime_root).expanduser().resolve()
    violations: set[str] = set()
    data_root = root / "databases"
    forbidden_names = {".env", "credentials.json", "secrets.json", "api-keys.json"}
    if data_root.exists():
        for path in data_root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if path.name.lower() in forbidden_names:
                violations.add(f"plaintext_secret_in_data_root:{rel}")
                continue
            try:
                sample = _read_sample(path)
            except OSError:
                violations.add(f"unreadable_artifact_in_data_root:{rel}")
                continue
            if _contains_plaintext_secret(sample):
                violations.add(f"plaintext_secret_in_data_root:{rel}")

    backups = root / "backups"
    forbidden_backup_suffixes = {".zip", ".tar", ".dump", ".json"}
    if backups.exists():
        for path in backups.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            suffix = path.suffix.lower()
            if suffix in forbidden_backup_suffixes:
                violations.add(f"unencrypted_portable_backup:{rel}")
                continue
            try:
                sample = _read_sample(path)
            except OSError:
                violations.add(f"unreadable_artifact_in_backups:{rel}")
                continue
            if _is_encrypted_portable_backup(sample):
                continue
            if (
                suffix == ".dlebackup"
                or _detect_unencrypted_artifact_kind(sample) is not None
                or _contains_plaintext_secret(sample)
            ):
                violations.add(f"unencrypted_portable_backup:{rel}")

    staging = root / "staging"
    if staging.exists():
        for path in staging.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if path.suffix.lower() == ".tmp":
                violations.add(f"plaintext_staging_residue:{rel}")
                continue
            try:
                sample = _read_sample(path)
            except OSError:
                violations.add(f"unreadable_artifact_in_staging:{rel}")
                continue
            if _contains_plaintext_secret(sample):
                violations.add(f"plaintext_secret_in_staging:{rel}")
            elif _detect_unencrypted_artifact_kind(sample) is not None:
                violations.add(f"plaintext_staging_residue:{rel}")

    return sorted(violations)


def build_at_rest_report(
    runtime_root: str | Path,
    *,
    volume_probe: Callable[
        [str | Path], VolumeProtection
    ] = probe_windows_volume_encryption,
    acl_probe: Callable[[str | Path], bool] | None = None,
) -> dict[str, object]:
    root = Path(runtime_root).expanduser().resolve()
    volume = volume_probe(root)
    acl_ok = bool(acl_probe(root)) if acl_probe is not None else False
    violations = find_plaintext_artifact_violations(root)
    if not volume.encrypted or not volume.protection_enabled:
        violations.append("active_data_volume_encryption_not_verified")
    if not acl_ok:
        violations.append("runtime_root_acl_not_verified")
    return {
        "policy_version": AT_REST_POLICY_VERSION,
        "protection_model": ACTIVE_DATA_PROTECTION_MODEL,
        "volume": asdict(volume),
        "restricted_acl_verified": acl_ok,
        "classifications": [asdict(item) for item in DATA_CLASSIFICATIONS],
        "storage_aliases": dict(OBJECT_STORE_ALIAS_MAP),
        "effective_storage_locations": {
            item.key: list(resolve_classification_locations(item))
            for item in DATA_CLASSIFICATIONS
        },
        "violations": sorted(set(violations)),
        "production_ready": not violations,
        "secure_delete_residual_risk": SECURE_DELETE_RESIDUAL_RISK,
        "key_separation": {
            "active_data": "runtime_root/databases",
            "machine_wrapping": "DPAPI current-user scope",
            "portable_recovery": "owner-controlled recovery secret not persisted in archive",
        },
    }
