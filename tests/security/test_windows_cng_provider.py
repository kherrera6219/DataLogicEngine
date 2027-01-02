"""CR-E6. Interoperate across providers using only disposable key directories."""

import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import secrets

import pytest
from cryptography.exceptions import InvalidTag

from backend.security.encryption_manager import (
    CryptographyAESGCMProvider,
    EncryptionManager,
    WindowsCngAESGCMProvider,
)


@pytest.fixture
def key_dir(tmp_path, monkeypatch):
    monkeypatch.delenv("DLE_CRYPTO_PROVIDER", raising=False)
    monkeypatch.delenv("DLE_REQUIRE_FIPS", raising=False)
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", secrets.token_hex(32))
    return tmp_path / "disposable-keys"


def _key_file_digests(key_dir):
    """Check file preservation without exposing any key material on failure."""
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in key_dir.iterdir()
        if path.name == "dek_registry.json" or path.name.startswith("kek.salt")
    }


def _exit_before_salt_promotion(key_dir, new_secret):
    manager = EncryptionManager(key_dir=str(key_dir))
    replace = os.replace

    def interrupt(source, destination, **kwargs):
        if Path(destination).name == "kek.salt":
            os._exit(73)
        return replace(source, destination, **kwargs)

    os.replace = interrupt
    manager.rewrap_deks(new_secret)


def test_failed_registry_replace_preserves_live_and_reopened_keys(key_dir, monkeypatch):
    manager = EncryptionManager(key_dir=str(key_dir))
    historical = manager.encrypt("historical", field_name="record")
    manager.force_rotation()
    before = _key_file_digests(key_dir)
    replace = os.replace
    attempted = []

    def fail_commit(source, destination, **kwargs):
        if Path(destination).name == "dek_registry.json":
            attempted.append(True)
            raise OSError("synthetic registry replacement failure")
        return replace(source, destination, **kwargs)

    with monkeypatch.context() as fault:
        fault.setattr(os, "replace", fail_commit)
        with pytest.raises((OSError, RuntimeError)):
            manager.rewrap_deks(secrets.token_hex(32))
    assert attempted
    after = _key_file_digests(key_dir)
    for name in ("kek.salt", "dek_registry.json"):
        assert after[name] == before[name]
    assert manager.decrypt(historical, field_name="record") == "historical"
    current = manager.encrypt("current", field_name="record")
    reopened = EncryptionManager(key_dir=str(key_dir))
    assert reopened.decrypt(historical, field_name="record") == "historical"
    assert reopened.decrypt(current, field_name="record") == "current"


@pytest.mark.parametrize("damage_pending_salt", [False, True])
def test_recover_after_registry_commit_before_salt_promotion(
    key_dir, monkeypatch, damage_pending_salt
):
    manager = EncryptionManager(key_dir=str(key_dir))
    historical = manager.encrypt("historical", field_name="record")
    manager.force_rotation()
    current = manager.encrypt("current", field_name="record")
    before = _key_file_digests(key_dir)
    new_secret = secrets.token_hex(32)
    if os.name == "nt":
        monkeypatch.setenv("DLE_CRYPTO_PROVIDER", "windows-cng")
    child = multiprocessing.get_context("spawn").Process(
        target=_exit_before_salt_promotion, args=(key_dir, new_secret)
    )
    child.start()
    try:
        child.join(timeout=30)
        assert child.exitcode == 73
    finally:
        if child.is_alive():
            child.kill()
            child.join(timeout=5)
        child.close()

    interrupted = _key_file_digests(key_dir)
    digest = interrupted["dek_registry.json"]
    assert digest != before["dek_registry.json"]
    assert interrupted["kek.salt"] == before["kek.salt"]
    pending = key_dir / f"kek.salt.{digest}.pending"
    assert pending.is_file()
    with pytest.raises(RuntimeError, match="Unable to decrypt"):
        EncryptionManager(key_dir=str(key_dir))
    assert _key_file_digests(key_dir) == interrupted

    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", new_secret)
    if damage_pending_salt:
        damaged = bytearray(pending.read_bytes())
        damaged[0] ^= 1
        pending.write_bytes(damaged)
        corrupted = _key_file_digests(key_dir)
        with pytest.raises(RuntimeError):
            EncryptionManager(key_dir=str(key_dir))
        assert _key_file_digests(key_dir) == corrupted
        return

    recovered = EncryptionManager(key_dir=str(key_dir))
    assert recovered.decrypt(historical, field_name="record") == "historical"
    assert recovered.decrypt(current, field_name="record") == "current"
    assert not pending.exists()
    assert _key_file_digests(key_dir)["kek.salt"] == interrupted[pending.name]
    reopened = EncryptionManager(key_dir=str(key_dir))
    assert reopened.decrypt(historical, field_name="record") == "historical"
    assert reopened.decrypt(current, field_name="record") == "current"


def test_stale_manager_cannot_overwrite_committed_registry(key_dir, monkeypatch):
    current = EncryptionManager(key_dir=str(key_dir))
    stale = EncryptionManager(key_dir=str(key_dir))
    old = current.encrypt("original", field_name="record")
    current.force_rotation()
    fresh = current.encrypt("rotated", field_name="record")
    replacement = secrets.token_hex(32)
    current.rewrap_deks(replacement)
    protected = _key_file_digests(key_dir)
    with pytest.raises(RuntimeError, match="registry changed"):
        stale.force_rotation()
    with pytest.raises(RuntimeError, match="registry changed"):
        stale.rewrap_deks(secrets.token_hex(32))
    assert _key_file_digests(key_dir) == protected
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", replacement)
    recovered = EncryptionManager(key_dir=str(key_dir))
    assert recovered.decrypt(old, field_name="record") == "original"
    assert recovered.decrypt(fresh, field_name="record") == "rotated"


def test_failed_rotation_audit_cannot_mix_old_key_with_new_version(key_dir):
    class FaultyAudit:
        def log_audit_event(self, *, event_type, details):
            if event_type == "dek_rotated":
                raise OSError("synthetic audit interruption")

    manager = EncryptionManager(key_dir=str(key_dir))
    manager.audit_logger = FaultyAudit()
    with pytest.raises(OSError, match="audit interruption"):
        manager.force_rotation()
    ciphertext = manager.encrypt("after interruption", field_name="record")
    reopened = EncryptionManager(key_dir=str(key_dir))
    assert reopened.decrypt(ciphertext, field_name="record") == "after interruption"


def test_missing_salt_is_not_regenerated_for_existing_registry(key_dir):
    EncryptionManager(key_dir=str(key_dir))
    (key_dir / "kek.salt").unlink()
    before = _key_file_digests(key_dir)
    with pytest.raises(RuntimeError, match="missing its salt"):
        EncryptionManager(key_dir=str(key_dir))
    assert _key_file_digests(key_dir) == before


def test_wrong_secret_cannot_trigger_overdue_key_rotation(key_dir, monkeypatch):
    manager = EncryptionManager(key_dir=str(key_dir))
    current = manager.encrypt("before rotation", field_name="record")
    registry = key_dir / "dek_registry.json"
    data = json.loads(registry.read_bytes())
    data["last_rotation"] = "2000-01-01T00:00:00+00:00"
    registry.write_text(json.dumps(data), encoding="utf-8")
    overdue = _key_file_digests(key_dir)
    with monkeypatch.context() as wrong:
        wrong.setenv("ENCRYPTION_KEK_SECRET", secrets.token_hex(32))
        with pytest.raises(RuntimeError, match="Unable to decrypt"):
            EncryptionManager(key_dir=str(key_dir))
    assert _key_file_digests(key_dir) == overdue
    reopened = EncryptionManager(key_dir=str(key_dir))
    assert reopened.get_key_status()["current_version"] == 2
    assert reopened.decrypt(current, field_name="record") == "before rotation"


@pytest.mark.parametrize(
    "name,setting",
    [
        ("DLE_CRYPTO_PROVIDER", "unknown"),
        ("DLE_CRYPTO_PROVIDER", ""),
        ("DLE_REQUIRE_FIPS", "invalid"),
        ("DLE_REQUIRE_FIPS", ""),
    ],
)
def test_invalid_provider_configuration_stops_before_key_access(
    key_dir, monkeypatch, name, setting
):
    monkeypatch.setenv(name, setting)
    with pytest.raises(ValueError, match=name):
        EncryptionManager(key_dir=str(key_dir))
    assert not key_dir.exists()


def test_strict_mode_refuses_unverified_providers_before_key_access(
    key_dir, monkeypatch
):
    monkeypatch.setenv("DLE_REQUIRE_FIPS", "true")
    for name in (
        ["cryptography", "windows-cng"] if os.name == "nt" else ["cryptography"]
    ):
        monkeypatch.setenv("DLE_CRYPTO_PROVIDER", name)
        with pytest.raises(RuntimeError, match="DLE_REQUIRE_FIPS"):
            EncryptionManager(key_dir=str(key_dir))
        assert not key_dir.exists()


def test_explicit_cng_never_silently_falls_back(key_dir, monkeypatch):
    monkeypatch.setenv("DLE_CRYPTO_PROVIDER", "windows-cng")
    if os.name != "nt":
        with pytest.raises(RuntimeError, match="requires Windows"):
            EncryptionManager(key_dir=str(key_dir))
    else:

        def unavailable(*_args, **_kwargs):
            raise OSError("synthetic unavailable provider")

        monkeypatch.setattr("ctypes.WinDLL", unavailable)
        with pytest.raises(OSError, match="unavailable provider"):
            EncryptionManager(key_dir=str(key_dir))
    assert not key_dir.exists()


def test_failed_os_query_still_reports_explicit_provider(key_dir, monkeypatch, caplog):
    class ExplicitProvider(CryptographyAESGCMProvider):
        name = "disposable-test-provider"

        def __bool__(self):
            return False

    monkeypatch.setattr("ctypes.windll", None, raising=False)
    monkeypatch.setenv("DLE_REQUIRE_FIPS", "1")
    with pytest.raises(RuntimeError, match="DLE_REQUIRE_FIPS"):
        EncryptionManager(key_dir=str(key_dir), crypto_provider=ExplicitProvider())
    assert not key_dir.exists()
    assert any(
        "provider=disposable-test-provider validated=False mode_queried=False effective=False"
        in message
        for message in caplog.messages
    )


def test_switch_and_rotation_preserve_old_and_new_records(key_dir, monkeypatch):
    default = EncryptionManager(key_dir=str(key_dir))
    assert isinstance(default.crypto_provider, CryptographyAESGCMProvider)
    first = default.encrypt("first", field_name="field")
    before = {p.name: p.read_bytes() for p in key_dir.iterdir()}
    if os.name == "nt":
        monkeypatch.setenv("DLE_CRYPTO_PROVIDER", "windows-cng")
    else:
        monkeypatch.setenv("DLE_CRYPTO_PROVIDER", "cryptography")
    second = EncryptionManager(key_dir=str(key_dir))
    assert {p.name: p.read_bytes() for p in key_dir.iterdir()} == before
    assert second.decrypt(first, field_name="field") == "first"
    if os.name == "nt":
        assert isinstance(second.crypto_provider, WindowsCngAESGCMProvider)
        assert second.get_fips_status()["provider_name"] == "windows-cng-aes-256-gcm"
    assert second.get_fips_status()["effective_fips_compliant"] is False
    assert second.run_rotation_rewrap_drill()["status"] == "pass"
    current = second.encrypt("disposable λ", field_name="field")
    new_secret = secrets.token_hex(32)
    assert second.rewrap_deks(new_secret)["rewrapped_versions"] >= 2
    monkeypatch.setenv("ENCRYPTION_KEK_SECRET", new_secret)
    monkeypatch.delenv("DLE_CRYPTO_PROVIDER")
    restarted = EncryptionManager(key_dir=str(key_dir))
    assert restarted.decrypt(first, field_name="field") == "first"
    assert restarted.decrypt(current, field_name="field") == "disposable λ"
    with pytest.raises(InvalidTag):
        restarted.decrypt(current, field_name="other")


@pytest.mark.parametrize("payload", [b"", b"hello\x00world", bytes(range(256)) * 16])
@pytest.mark.parametrize("aad", [None, b"", b"field\x00binding"])
def test_interoperable_aead_and_rejection_of_bad_tags(payload, aad):
    portable = CryptographyAESGCMProvider()
    if os.name == "nt":
        native = WindowsCngAESGCMProvider()
        assert native.fips_validated is False
        with pytest.raises(ValueError):
            native.generate_key(128)
        providers = (native, portable)
    else:
        with pytest.raises(RuntimeError, match="requires Windows"):
            WindowsCngAESGCMProvider()
        providers = (portable,)
    for producer in providers:
        key, nonce = producer.generate_key(), secrets.token_bytes(12)
        sealed = producer.encrypt_aead(key, nonce, payload, aad)
        assert len(sealed) == len(payload) + 16
        for reader in providers:
            assert reader.decrypt_aead(key, nonce, sealed, aad) == payload
            with pytest.raises(InvalidTag):
                reader.decrypt_aead(key, nonce, sealed, b"wrong field")
            for changed in (sealed[:15], sealed[:-1] + bytes([sealed[-1] ^ 1])):
                with pytest.raises(InvalidTag):
                    reader.decrypt_aead(key, nonce, changed, aad)
