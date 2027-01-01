import base64
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import backend.security.encryption_manager as em_module
from backend.security.encryption_manager import (
    AAD_PAYLOAD_MARKER,
    AES_256_GCM_ALGORITHM,
    AES_GCM_NONCE_BYTES,
    FERNET_ALGORITHM,
    CryptoProvider,
    EncryptionManager,
    _restrict_key_file_permissions,
    check_windows_cng_fips_mode,
)


def test_encryption_manager_writes_aes_256_gcm_payloads(tmp_path, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-aes-gcm")

    manager = EncryptionManager(key_dir=str(tmp_path / "keys"))

    encrypted = manager.encrypt("sensitive-value", field_name="secret")

    assert encrypted.startswith(f"v1:{AAD_PAYLOAD_MARKER}:")
    assert manager.decrypt(encrypted, field_name="secret") == "sensitive-value"
    assert manager.dek_registry["keys"][0]["algorithm"] == AES_256_GCM_ALGORITHM
    assert not manager.is_legacy_payload(encrypted)


def test_encryption_manager_rejects_aad_field_and_version_tampering(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-aad-tamper")

    manager = EncryptionManager(key_dir=str(tmp_path / "keys"))
    encrypted = manager.encrypt("123-45-6789", field_name="ssn")

    with pytest.raises(InvalidTag):
        manager.decrypt(encrypted, field_name="email")

    manager.force_rotation()
    forged_version = "v2:" + encrypted.split(":", 1)[1]
    with pytest.raises(InvalidTag):
        manager.decrypt(forged_version, field_name="ssn")


def test_encryption_manager_migrates_legacy_versioned_aes_gcm_without_aad(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-legacy-aes-no-aad")

    manager = EncryptionManager(key_dir=str(tmp_path / "keys"))
    nonce = b"\x01" * AES_GCM_NONCE_BYTES
    ciphertext = AESGCM(manager._current_dek).encrypt(nonce, b"legacy-gcm-value", None)
    legacy_blob = f"v1:{base64.b64encode(nonce + ciphertext).decode('utf-8')}"

    assert manager.is_legacy_payload(legacy_blob)
    assert manager.decrypt(legacy_blob, field_name="token") == "legacy-gcm-value"

    migrated = manager.migrate_ciphertext(legacy_blob, field_name="token")
    assert migrated.startswith(f"v1:{AAD_PAYLOAD_MARKER}:")
    assert not manager.is_legacy_payload(migrated)
    assert manager.decrypt(migrated, field_name="token") == "legacy-gcm-value"


def test_encryption_manager_decrypts_legacy_fernet_version(tmp_path, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-legacy-fernet")

    key_dir = tmp_path / "keys"
    manager = EncryptionManager(key_dir=str(key_dir))

    legacy_dek = Fernet.generate_key()
    manager.dek_registry["keys"][0]["algorithm"] = FERNET_ALGORITHM
    manager.dek_registry["keys"][0]["encrypted_key"] = base64.b64encode(
        manager._kek.encrypt(legacy_dek)
    ).decode("utf-8")
    manager._save_dek_registry()

    legacy_payload = Fernet(legacy_dek).encrypt(b"legacy-value")
    encrypted = f"v1:{base64.b64encode(legacy_payload).decode('utf-8')}"

    reloaded = EncryptionManager(key_dir=str(Path(key_dir)))

    assert reloaded.decrypt(encrypted, field_name="legacy") == "legacy-value"


def test_encryption_manager_decrypts_unversioned_legacy_fernet_after_aes_rotation(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-unversioned-legacy")

    key_dir = tmp_path / "keys"
    manager = EncryptionManager(key_dir=str(key_dir))

    legacy_dek = Fernet.generate_key()
    manager.dek_registry["keys"][0]["algorithm"] = FERNET_ALGORITHM
    manager.dek_registry["keys"][0]["encrypted_key"] = base64.b64encode(
        manager._kek.encrypt(legacy_dek)
    ).decode("utf-8")
    manager._save_dek_registry()

    legacy_payload = Fernet(legacy_dek).encrypt(b"legacy-email@example.com")
    unversioned_encrypted = base64.b64encode(legacy_payload).decode("utf-8")

    reloaded = EncryptionManager(key_dir=str(Path(key_dir)))
    reloaded.force_rotation()

    assert (
        reloaded.decrypt(unversioned_encrypted, field_name="email")
        == "legacy-email@example.com"
    )
    assert reloaded.dek_registry["keys"][-1]["algorithm"] == AES_256_GCM_ALGORITHM


def test_encryption_manager_preserves_plaintext_migration_errors(tmp_path, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-plaintext-migration")

    manager = EncryptionManager(key_dir=str(tmp_path / "keys"))

    with pytest.raises(ValueError):
        manager.decrypt("admin@test.com", field_name="email")

    with pytest.raises(InvalidToken):
        manager.decrypt(
            base64.b64encode(b"plaintext").decode("utf-8"), field_name="email"
        )


def test_restrict_key_file_permissions_uses_windows_acl_and_fails_loudly(
    tmp_path, monkeypatch
):
    target = tmp_path / "kek.salt"
    target.write_bytes(b"salt")

    calls = []

    def fake_acl(path, *, required=False):
        calls.append((path, required))
        return True

    monkeypatch.setattr(em_module.os, "name", "nt")
    monkeypatch.setattr(
        "backend.security.windows_acl.ensure_restricted_user_acl", fake_acl
    )
    _restrict_key_file_permissions(str(target))
    assert calls == [(str(target), True)]

    def fail_acl(_path, *, required=False):
        assert required is True
        return False

    monkeypatch.setattr(
        "backend.security.windows_acl.ensure_restricted_user_acl", fail_acl
    )
    with pytest.raises(RuntimeError, match="NTFS DACL"):
        _restrict_key_file_permissions(str(target))


def test_restrict_key_file_permissions_uses_chmod_on_posix(tmp_path, monkeypatch):
    target = tmp_path / "kek.salt"
    target.write_bytes(b"salt")
    chmod_calls = []

    monkeypatch.setattr(em_module.os, "name", "posix")
    monkeypatch.setattr(
        em_module.os, "chmod", lambda path, mode: chmod_calls.append((path, mode))
    )
    _restrict_key_file_permissions(str(target))
    assert chmod_calls == [(str(target), 0o600)]


class _FakeFipsProvider(CryptoProvider):
    def __init__(self, fips: bool = True):
        self._fips = fips
        self.calls: list[str] = []

    @property
    def name(self) -> str:
        return "fake-fips-provider"

    @property
    def fips_validated(self) -> bool:
        return self._fips

    def generate_key(self, bit_length: int = 256) -> bytes:
        self.calls.append("generate_key")
        return AESGCM.generate_key(bit_length=bit_length)

    def encrypt_aead(self, key, nonce, plaintext, associated_data):
        self.calls.append("encrypt_aead")
        return AESGCM(key).encrypt(nonce, plaintext, associated_data)

    def decrypt_aead(self, key, nonce, ciphertext, associated_data):
        self.calls.append("decrypt_aead")
        return AESGCM(key).decrypt(nonce, ciphertext, associated_data)


def test_pluggable_crypto_provider_and_honest_fips_self_check(tmp_path, monkeypatch):
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", "test-secret-for-fips-provider")
    provider = _FakeFipsProvider(fips=True)

    manager = EncryptionManager(
        key_dir=str(tmp_path / "keys"), crypto_provider=provider
    )
    token = manager.encrypt("payload", field_name="secret")
    assert manager.decrypt(token, field_name="secret") == "payload"
    assert provider.calls == ["generate_key", "encrypt_aead", "decrypt_aead"]
    assert manager.get_key_status()["crypto_provider"] == "fake-fips-provider"

    def fake_query(out_ptr):
        out_ptr._obj.value = 1
        return 0

    fake_fn = MagicMock(side_effect=fake_query)
    fake_windll = SimpleNamespace(
        bcrypt=SimpleNamespace(BCryptGetFipsAlgorithmMode=fake_fn)
    )
    monkeypatch.setattr(em_module.os, "name", "nt")
    monkeypatch.setattr(em_module.ctypes, "windll", fake_windll, raising=False)

    # Default bundled cryptography provider is honestly NOT FIPS-validated.
    default_status = check_windows_cng_fips_mode()
    assert default_status.mode_queried is True
    assert default_status.os_fips_mode_enabled is True
    assert default_status.provider_fips_validated is False
    assert default_status.effective_fips_compliant is False

    # Plugged-in validated provider on FIPS-enabled OS reports compliant.
    fips_status = check_windows_cng_fips_mode(provider)
    assert fips_status.effective_fips_compliant is True

    # Non-zero NTSTATUS reports honest query failure.
    fake_fn.side_effect = lambda _out: 0xC0000001
    err_status = check_windows_cng_fips_mode(provider)
    assert err_status.mode_queried is False
    assert err_status.effective_fips_compliant is False
    assert "0xc0000001" in err_status.detail.lower()

    # Non-Windows reports honest non-FIPS status.
    monkeypatch.setattr(em_module.os, "name", "posix")
    posix_status = check_windows_cng_fips_mode(provider)
    assert posix_status.mode_queried is False
    assert posix_status.effective_fips_compliant is False


def test_windows_cng_fips_self_check_handles_disabled_and_missing_windll(monkeypatch):
    monkeypatch.setattr(em_module.os, "name", "nt")
    monkeypatch.setattr(em_module.ctypes, "windll", None, raising=False)
    missing_status = check_windows_cng_fips_mode()
    assert missing_status.mode_queried is False
    assert missing_status.effective_fips_compliant is False

    def fake_disabled(out_ptr):
        out_ptr._obj.value = 0
        return 0

    fake_windll = SimpleNamespace(
        bcrypt=SimpleNamespace(
            BCryptGetFipsAlgorithmMode=MagicMock(side_effect=fake_disabled)
        )
    )
    monkeypatch.setattr(em_module.ctypes, "windll", fake_windll, raising=False)
    disabled_status = check_windows_cng_fips_mode()
    assert disabled_status.mode_queried is True
    assert disabled_status.os_fips_mode_enabled is False
    assert disabled_status.effective_fips_compliant is False

    def fake_os_error(_out_ptr):
        raise OSError("bcrypt unavailable")

    fake_err_windll = SimpleNamespace(
        bcrypt=SimpleNamespace(BCryptGetFipsAlgorithmMode=fake_os_error)
    )
    monkeypatch.setattr(em_module.ctypes, "windll", fake_err_windll, raising=False)
    err_status = check_windows_cng_fips_mode()
    assert err_status.mode_queried is False
    assert err_status.effective_fips_compliant is False
    assert "OSError" in err_status.detail


def test_dek_rotation_rewrap_drill_and_kek_rewrap(tmp_path, monkeypatch):
    old_secret = "old-kek-secret-for-rewrap-drill-012345"
    new_secret = "new-kek-secret-for-rewrap-drill-987654"
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", old_secret)

    key_dir = tmp_path / "keys"
    manager = EncryptionManager(key_dir=str(key_dir))
    historical = manager.encrypt("historical-record", field_name="notes")

    drill = manager.run_rotation_rewrap_drill(
        sample_plaintext="drill-canary-payload", field_name="canary"
    )
    assert drill["status"] == "pass"
    assert drill["old_version"] == 1
    assert drill["new_version"] == 2
    assert drill["old_ciphertext_readable"] is True
    assert drill["migrated_to_active"] is True
    assert drill["aad_tamper_rejected"] is True
    assert "drill-canary-payload" not in str(drill)

    with pytest.raises(ValueError, match="at least 16"):
        manager.rewrap_deks("too-short")

    rewrap = manager.rewrap_deks(new_secret)
    assert rewrap["status"] == "success"
    assert rewrap["rewrapped_versions"] == 2
    assert rewrap["active_version"] == 2

    # Reloading with old KEK must fail loudly rather than regenerating keys.
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", old_secret)
    with pytest.raises(RuntimeError, match="Unable to decrypt"):
        EncryptionManager(key_dir=str(key_dir))

    # Reloading with new KEK preserves both historical v1 and active v2 decryption.
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", new_secret)
    reloaded = EncryptionManager(key_dir=str(key_dir))
    assert reloaded.decrypt(historical, field_name="notes") == "historical-record"
    assert reloaded.self_check_fips().effective_fips_compliant is False


@pytest.mark.skipif(em_module.os.name != "nt", reason="NTFS DACL test requires Windows")
def test_negative_ntfs_dacl_detected_and_inherited_acls_restricted(tmp_path):
    import subprocess

    from backend.security.windows_acl import verify_restricted_user_acl

    # 1. Negative case: explicit Everyone Read (*S-1-1-0:(R)) must be rejected.
    weak_file = tmp_path / "weak_dek_registry.json"
    weak_file.write_text("{}", encoding="utf-8")
    grant = subprocess.run(
        ["icacls", str(weak_file), "/grant", "*S-1-1-0:(R)"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert grant.returncode == 0, grant.stderr
    assert verify_restricted_user_acl(weak_file) is False

    # 2. Hardening a file with a pre-existing explicit Everyone ACE must strip
    #    that explicit broad ACE and pass verify_restricted_user_acl().
    _restrict_key_file_permissions(str(weak_file))
    assert verify_restricted_user_acl(weak_file) is True

    # 3. Normal inherited ACL case: _restrict_key_file_permissions produces a
    #    DACL accepted by verify_restricted_user_acl (current user + SYSTEM).
    key_file = tmp_path / "dek_registry.json"
    key_file.write_text("{}", encoding="utf-8")
    _restrict_key_file_permissions(str(key_file))
    assert verify_restricted_user_acl(key_file) is True
