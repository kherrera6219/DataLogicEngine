"""CR-E6. Interoperate across providers using only disposable key directories."""

import os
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
