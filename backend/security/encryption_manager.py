"""
Enterprise-grade encryption manager with key rotation and KEK/DEK pattern.

This module implements:
- Key Encryption Key (KEK) / Data Encryption Key (DEK) pattern
- Automatic key rotation with version tracking
- Integration with cloud KMS (AWS KMS, Azure Key Vault, GCP KMS)
- Audit logging for all encryption operations
- Field-level encryption for sensitive data

Compliance: SOC 2 Type 2, ISO 27001, GDPR, HIPAA
"""

from abc import ABC, abstractmethod
import base64
import binascii
import ctypes
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, UTC
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import secrets
import sys
import tempfile
import threading
from typing import Any, Dict, Optional

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.backends import default_backend

logger = logging.getLogger(__name__)

AES_256_GCM_ALGORITHM = "AES-256-GCM"
FERNET_ALGORITHM = "Fernet-AES-128-CBC"
AES_GCM_NONCE_BYTES = 12
AAD_PAYLOAD_MARKER = "aad1"


@dataclass(frozen=True)
class FipsStatus:
    """Honest status report from the Windows CNG FIPS mode self-check."""

    platform: str
    mode_queried: bool
    os_fips_mode_enabled: bool
    provider_name: str
    provider_fips_validated: bool
    effective_fips_compliant: bool
    detail: str


class CryptoProvider(ABC):
    """Pluggable cryptographic primitive provider interface for AEAD operations."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Human-readable identifier for this cryptographic provider."""

    @property
    @abstractmethod
    def fips_validated(self) -> bool:
        """Whether this provider uses a CMVP-validated FIPS 140 module."""

    @abstractmethod
    def generate_key(self, bit_length: int = 256) -> bytes:
        """Generate a symmetric key of the requested bit length."""

    @abstractmethod
    def encrypt_aead(
        self,
        key: bytes,
        nonce: bytes,
        plaintext: bytes,
        associated_data: Optional[bytes],
    ) -> bytes:
        """Encrypt plaintext with AEAD and bind associated_data."""

    @abstractmethod
    def decrypt_aead(
        self,
        key: bytes,
        nonce: bytes,
        ciphertext: bytes,
        associated_data: Optional[bytes],
    ) -> bytes:
        """Decrypt and verify AEAD ciphertext against associated_data."""


class CryptographyAESGCMProvider(CryptoProvider):
    """Default AES-256-GCM provider backed by the bundled cryptography wheel.

    NOTE: The bundled OpenSSL build in the standard cryptography wheel is not
    CMVP FIPS 140-3 validated, so ``fips_validated`` honestly returns ``False``.
    """

    @property
    def name(self) -> str:
        return "cryptography-openssl-aes-256-gcm"

    @property
    def fips_validated(self) -> bool:
        return False

    def generate_key(self, bit_length: int = 256) -> bytes:
        return AESGCM.generate_key(bit_length=bit_length)

    def encrypt_aead(
        self,
        key: bytes,
        nonce: bytes,
        plaintext: bytes,
        associated_data: Optional[bytes],
    ) -> bytes:
        return AESGCM(key).encrypt(nonce, plaintext, associated_data)

    def decrypt_aead(
        self,
        key: bytes,
        nonce: bytes,
        ciphertext: bytes,
        associated_data: Optional[bytes],
    ) -> bytes:
        return AESGCM(key).decrypt(nonce, ciphertext, associated_data)


class _CngAuthInfo(ctypes.Structure):
    """bcrypt.h BCRYPT_AUTHENTICATED_CIPHER_MODE_INFO for one-shot GCM."""

    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("dwInfoVersion", ctypes.c_uint32),
        ("pbNonce", ctypes.c_void_p),
        ("cbNonce", ctypes.c_uint32),
        ("pbAuthData", ctypes.c_void_p),
        ("cbAuthData", ctypes.c_uint32),
        ("pbTag", ctypes.c_void_p),
        ("cbTag", ctypes.c_uint32),
        ("pbMacContext", ctypes.c_void_p),
        ("cbMacContext", ctypes.c_uint32),
        ("cbAAD", ctypes.c_uint32),
        ("cbData", ctypes.c_uint64),
        ("dwFlags", ctypes.c_uint32),
    ]


def _check_cng(status: int, operation: str) -> None:
    if status:
        raise OSError(f"Windows CNG {operation} failed (0x{status & 0xFFFFFFFF:08X})")


class WindowsCngAESGCMProvider(CryptoProvider):
    """Windows CNG data-key provider using the existing ciphertext + tag format."""

    name = "windows-cng-aes-256-gcm"
    # A local policy bit cannot establish the validation of a deployment.
    fips_validated = False
    _TAG_BYTES = 16

    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Windows CNG requires Windows")
        # Load from System32. Each instance owns its ctypes function bindings.
        loader = getattr(ctypes, "WinDLL", None)
        if loader is None:
            raise RuntimeError("Windows CNG loader unavailable")
        self._dll = loader("bcrypt.dll", winmode=0x00000800)
        ptr, size, wide = ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p
        out_handle = ctypes.POINTER(ptr)
        transform = [
            ptr,
            ptr,
            size,
            ctypes.POINTER(_CngAuthInfo),
            ptr,
            size,
            ptr,
            size,
            ctypes.POINTER(size),
            size,
        ]
        for function, arguments in (
            ("BCryptOpenAlgorithmProvider", [out_handle, wide, wide, size]),
            ("BCryptSetProperty", [ptr, wide, ptr, size, size]),
            (
                "BCryptGenerateSymmetricKey",
                [ptr, out_handle, ptr, size, ptr, size, size],
            ),
            ("BCryptGenRandom", [ptr, ptr, size, size]),
            ("BCryptEncrypt", transform),
            ("BCryptDecrypt", transform),
            ("BCryptDestroyKey", [ptr]),
            ("BCryptCloseAlgorithmProvider", [ptr, size]),
        ):
            native = getattr(self._dll, function)
            native.argtypes = arguments
            native.restype = ctypes.c_int32
        # Verify availability before the manager opens or creates its key files.
        key = self.generate_key()
        nonce = os.urandom(AES_GCM_NONCE_BYTES)
        probe = self.encrypt_aead(key, nonce, b"startup", b"CR-E6")
        if self.decrypt_aead(key, nonce, probe, b"CR-E6") != b"startup":
            raise RuntimeError("Windows CNG startup self-check failed")

    def generate_key(self, bit_length: int = 256) -> bytes:
        if bit_length != 256:
            raise ValueError("Windows CNG provider requires a 256-bit data key")
        buf = ctypes.create_string_buffer(32)
        try:
            # BCRYPT_USE_SYSTEM_PREFERRED_RNG
            _check_cng(self._dll.BCryptGenRandom(None, buf, len(buf), 2), "RNG")
            return buf.raw
        finally:
            ctypes.memset(buf, 0, len(buf))

    def encrypt_aead(self, key, nonce, plaintext, associated_data) -> bytes:
        return self._transform(key, nonce, plaintext, associated_data, decrypt=False)

    def decrypt_aead(self, key, nonce, ciphertext, associated_data) -> bytes:
        return self._transform(key, nonce, ciphertext, associated_data, decrypt=True)

    def _transform(
        self,
        key: bytes,
        nonce: bytes,
        data: bytes,
        aad: Optional[bytes],
        *,
        decrypt: bool,
    ) -> bytes:
        if not all(isinstance(value, bytes) for value in (key, nonce, data)) or (
            aad is not None and not isinstance(aad, bytes)
        ):
            raise TypeError("Windows CNG inputs must be bytes")
        if len(key) != 32 or len(nonce) != AES_GCM_NONCE_BYTES:
            raise ValueError("Invalid AES-256-GCM key or nonce length")
        if len(data) > 0x7FFFFFFF or (aad and len(aad) > 0x7FFFFFFF):
            raise OverflowError("Windows CNG input too large")
        if decrypt and len(data) < self._TAG_BYTES:
            raise InvalidTag

        tag = ctypes.create_string_buffer(self._TAG_BYTES)
        if decrypt:
            tag.raw = data[-self._TAG_BYTES :]
            data = data[: -self._TAG_BYTES]
        nonce_buf = ctypes.create_string_buffer(nonce)
        aad_buf = ctypes.create_string_buffer(aad) if aad else None
        info = _CngAuthInfo(
            cbSize=ctypes.sizeof(_CngAuthInfo),
            dwInfoVersion=1,
            pbNonce=ctypes.addressof(nonce_buf),
            cbNonce=len(nonce),
            pbAuthData=ctypes.addressof(aad_buf) if aad_buf is not None else None,
            cbAuthData=len(aad) if aad else 0,
            pbTag=ctypes.addressof(tag),
            cbTag=len(tag),
        )
        algorithm = ctypes.c_void_p()
        handle = ctypes.c_void_p()
        dll = self._dll
        _check_cng(
            dll.BCryptOpenAlgorithmProvider(
                ctypes.byref(algorithm), "AES", "Microsoft Primitive Provider", 0
            ),
            "open AES",
        )
        try:
            mode = ctypes.create_unicode_buffer("ChainingModeGCM")
            _check_cng(
                dll.BCryptSetProperty(
                    algorithm, "ChainingMode", mode, ctypes.sizeof(mode), 0
                ),
                "set GCM",
            )
            _check_cng(
                dll.BCryptGenerateSymmetricKey(
                    algorithm, ctypes.byref(handle), None, 0, key, len(key), 0
                ),
                "import key",
            )
            try:
                output = ctypes.create_string_buffer(len(data)) if data else None
                written = ctypes.c_uint32()
                transform = dll.BCryptDecrypt if decrypt else dll.BCryptEncrypt
                try:
                    status = transform(
                        handle,
                        data or None,
                        len(data),
                        ctypes.byref(info),
                        None,
                        0,
                        output,
                        len(data),
                        ctypes.byref(written),
                        0,
                    )
                    if decrypt and status & 0xFFFFFFFF == 0xC000A002:
                        raise InvalidTag
                    _check_cng(status, "decrypt" if decrypt else "encrypt")
                    if written.value != len(data):
                        raise RuntimeError("Unexpected Windows CNG output length")
                    result = output.raw if output is not None else b""
                    return result if decrypt else result + tag.raw
                finally:
                    if output is not None:
                        ctypes.memset(output, 0, len(output))
            finally:
                _check_cng(dll.BCryptDestroyKey(handle), "destroy key")
        finally:
            _check_cng(dll.BCryptCloseAlgorithmProvider(algorithm, 0), "close AES")


def _configured_crypto_provider() -> CryptoProvider:
    choice = os.environ.get("DLE_CRYPTO_PROVIDER", "cryptography").strip().lower()
    if choice == "cryptography":
        return CryptographyAESGCMProvider()
    if choice == "windows-cng":
        return WindowsCngAESGCMProvider()
    raise ValueError("Invalid DLE_CRYPTO_PROVIDER")


def check_windows_cng_fips_mode(
    provider: Optional[CryptoProvider] = None,
) -> FipsStatus:
    """Query Windows CNG ``BCryptGetFipsAlgorithmMode`` and combine with provider status.

    On non-Windows hosts or if the OS query fails, reports an honest non-FIPS
    status without claiming compliance.
    """
    active_provider = provider if provider is not None else CryptographyAESGCMProvider()
    host_platform = platform.system() or os.name
    if os.name != "nt":
        return FipsStatus(
            platform=host_platform,
            mode_queried=False,
            os_fips_mode_enabled=False,
            provider_name=active_provider.name,
            provider_fips_validated=active_provider.fips_validated,
            effective_fips_compliant=False,
            detail=(
                "Windows CNG BCryptGetFipsAlgorithmMode is only available on Windows; "
                "running in non-FIPS mode."
            ),
        )

    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return FipsStatus(
            platform=host_platform,
            mode_queried=False,
            os_fips_mode_enabled=False,
            provider_name=active_provider.name,
            provider_fips_validated=active_provider.fips_validated,
            effective_fips_compliant=False,
            detail="ctypes.windll is unavailable; unable to query Windows CNG FIPS mode.",
        )

    try:
        bcrypt = windll.bcrypt
        query_fn = bcrypt.BCryptGetFipsAlgorithmMode
        query_fn.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
        query_fn.restype = ctypes.c_long
        enabled = ctypes.c_ubyte(0)
        status = int(query_fn(ctypes.byref(enabled)))
    except (AttributeError, OSError) as exc:
        return FipsStatus(
            platform=host_platform,
            mode_queried=False,
            os_fips_mode_enabled=False,
            provider_name=active_provider.name,
            provider_fips_validated=active_provider.fips_validated,
            effective_fips_compliant=False,
            detail=(
                f"Unable to invoke BCryptGetFipsAlgorithmMode: {type(exc).__name__}."
            ),
        )
    if status != 0:
        return FipsStatus(
            platform=host_platform,
            mode_queried=False,
            os_fips_mode_enabled=False,
            provider_name=active_provider.name,
            provider_fips_validated=active_provider.fips_validated,
            effective_fips_compliant=False,
            detail=(
                "BCryptGetFipsAlgorithmMode failed with "
                f"NTSTATUS 0x{status & 0xFFFFFFFF:08x}."
            ),
        )

    os_fips_enabled = bool(enabled.value)
    effective = os_fips_enabled and active_provider.fips_validated
    if effective:
        detail = (
            f"Windows CNG FIPS mode enabled and provider '{active_provider.name}' "
            "reports FIPS validation."
        )
    elif os_fips_enabled:
        detail = (
            f"Windows CNG OS FIPS mode is enabled, but active provider "
            f"'{active_provider.name}' is not CMVP FIPS-validated; "
            "effective status is non-FIPS."
        )
    else:
        detail = (
            f"Windows CNG OS FIPS mode is disabled; active provider "
            f"'{active_provider.name}' is running in non-FIPS mode."
        )

    return FipsStatus(
        platform=host_platform,
        mode_queried=True,
        os_fips_mode_enabled=os_fips_enabled,
        provider_name=active_provider.name,
        provider_fips_validated=active_provider.fips_validated,
        effective_fips_compliant=effective,
        detail=detail,
    )


def _restrict_key_file_permissions(file_path: str) -> None:
    """Enforce owner-only permissions on key material files.

    Uses explicit NTFS DACLs via ``ensure_restricted_user_acl(..., required=True)``
    on Windows (failing loudly on error) and POSIX ``0o600`` elsewhere.
    """
    if os.name == "nt":
        from backend.security.windows_acl import ensure_restricted_user_acl

        applied = ensure_restricted_user_acl(file_path, required=True)
        if not applied:
            raise RuntimeError(
                f"Unable to enforce required NTFS DACL on key file: {os.path.basename(file_path)}"
            )
        return
    os.chmod(file_path, 0o600)


class KeyType(Enum):
    """Encryption key types."""

    KEK = "key_encryption_key"  # Master key for encrypting DEKs
    DEK = "data_encryption_key"  # Data encryption keys
    FIELD = "field_encryption_key"  # Field-level encryption


def _replace_key_file(target: Path, payload: bytes) -> None:
    """Publish a complete owner-only file without truncating the live copy."""
    fd, temporary = tempfile.mkstemp(dir=target.parent, prefix=".key-")
    try:
        with os.fdopen(fd, "wb") as stream:
            _restrict_key_file_permissions(temporary)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def _registry_writer(directory):
    """Serialize registry replacement and restart recovery across processes."""
    # The lock must survive replacement of either key file. Closing the
    # descriptor (including on process exit) releases the OS lock.
    with (Path(directory) / "dek_registry.lock").open("a+b") as stream:
        stream.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError("Key registry busy or lock unavailable") from exc
        yield


class EncryptionManager:
    """
    Enterprise encryption manager with key rotation and versioning.

    Features:
    - KEK/DEK pattern for key hierarchy
    - Automatic key rotation (90-day default)
    - Version tracking for backward compatibility
    - Cloud KMS integration ready
    - Comprehensive audit logging
    """

    def __init__(
        self,
        key_dir: Optional[str] = None,
        audit_logger=None,
        crypto_provider: Optional[CryptoProvider] = None,
    ):
        """
        Initialize encryption manager.

        Args:
            key_dir: Directory for storing encrypted keys (overriden by UKG_KEY_DIR env var)
            audit_logger: Optional audit logger instance
            crypto_provider: Optional pluggable AEAD crypto provider
        """
        if key_dir is None:
            key_dir = os.environ.get("UKG_KEY_DIR", "data/security/keys")

        self.key_dir = key_dir
        self.audit_logger = audit_logger
        self.crypto_provider: CryptoProvider = (
            crypto_provider
            if crypto_provider is not None
            else _configured_crypto_provider()
        )
        self.fips_status: FipsStatus = check_windows_cng_fips_mode(self.crypto_provider)
        required = os.environ.get("DLE_REQUIRE_FIPS", "false").strip().lower()
        if required not in {"true", "false", "1", "0"}:
            raise ValueError("Invalid DLE_REQUIRE_FIPS")
        status = self.fips_status
        logger.log(
            logging.INFO if status.effective_fips_compliant else logging.WARNING,
            "Crypto FIPS self-check: provider=%s validated=%s mode_queried=%s effective=%s. %s",
            status.provider_name,
            status.provider_fips_validated,
            status.mode_queried,
            status.effective_fips_compliant,
            status.detail,
        )
        if required in {"true", "1"} and not status.effective_fips_compliant:
            raise RuntimeError(
                "DLE_REQUIRE_FIPS requires a verified provider and OS mode"
            )

        self.kek_file = os.path.join(key_dir, "kek.enc")
        self.dek_registry_file = os.path.join(key_dir, "dek_registry.json")

        # Create key directory if it doesn't exist
        os.makedirs(key_dir, exist_ok=True)

        # Bind recovery to the exact bytes committed by the previous writer.
        self._key_lock = threading.RLock()
        self._registry_digest: str | None = None
        self.dek_registry = self._load_dek_registry()
        self._kek = self._load_or_create_kek()

        # Initialize current DEK
        self._current_dek = self._get_current_dek()

    def _load_or_create_kek(self) -> Fernet:
        """
        Load existing KEK or create new one.
        KEK is derived from environment secret + salt.

        Returns:
            Fernet instance with KEK
        """
        # Get KEK secret from environment
        kek_secret = os.environ.get("ENCRYPTION_KEK_SECRET")

        if not kek_secret:
            if os.environ.get("FLASK_ENV", "").lower() == "production":
                raise RuntimeError("ENCRYPTION_KEK_SECRET is required in production")
            # Generate a strong random secret (for development only)
            kek_secret = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(
                "utf-8"
            )
            logger.warning(
                "Generated temporary KEK secret. Set ENCRYPTION_KEK_SECRET in production!"
            )

        salt = self._get_or_create_salt()
        kek = self._derive_kek(kek_secret, salt)
        if self._registry_digest is not None:
            pending = self._pending_salt(self._registry_digest)
            if pending.exists():
                kek = self._recover_rewrap(kek, kek_secret, pending)
        return kek

    @staticmethod
    def _derive_kek(kek_secret: str, salt: bytes) -> Fernet:
        kdf = PBKDF2HMAC(
            algorithm=hashes.SHA256(),
            length=32,
            salt=salt,
            iterations=600000,  # OWASP recommendation for 2024
            backend=default_backend(),
        )
        key = base64.urlsafe_b64encode(kdf.derive(kek_secret.encode()))

        return Fernet(key)

    def _get_or_create_salt(self) -> bytes:
        """Get or create salt for KEK derivation."""
        path = Path(self.key_dir) / "kek.salt"
        with _registry_writer(self.key_dir):
            self._check_saved_registry()
            if not path.exists():
                if self._registry_digest is not None:
                    raise RuntimeError("Existing key registry is missing its salt")
                _replace_key_file(path, secrets.token_bytes(32))
            return path.read_bytes()

    def _check_saved_registry(self) -> None:
        path = Path(self.dek_registry_file)
        observed = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        )
        if observed != self._registry_digest:
            raise RuntimeError("Key registry changed, reload before writing")

    def _pending_salt(self, digest: str) -> Path:
        return Path(self.key_dir) / f"kek.salt.{digest}.pending"

    def _recover_rewrap(self, current: Fernet, secret: str, pending: Path) -> Fernet:
        """Promote only a salt that authenticates every committed key version."""
        with _registry_writer(self.key_dir):
            self._check_saved_registry()
            keys = [
                base64.b64decode(entry["encrypted_key"], validate=True)
                for entry in self.dek_registry["keys"]
            ]
            try:
                for key in keys:
                    current.decrypt(key)
                return current
            except InvalidToken:
                # The registry commit may have preceded the final salt rename.
                if pending.is_symlink() or not pending.is_file():
                    raise RuntimeError(
                        "Unable to decrypt existing key registry"
                    ) from None
            salt = pending.read_bytes()
            if len(salt) != 32:
                raise RuntimeError("Invalid pending key salt")
            candidate = self._derive_kek(secret, salt)
            try:
                for key in keys:
                    candidate.decrypt(key)
            except InvalidToken:
                raise RuntimeError(
                    "Unable to decrypt the existing DEK registry; restore the correct ENCRYPTION_KEK_SECRET"
                ) from None
            _restrict_key_file_permissions(str(pending))
            os.replace(pending, Path(self.key_dir) / "kek.salt")
            return candidate

    def _load_dek_registry(self) -> Dict[str, Any]:
        """Load DEK registry from disk."""
        if os.path.exists(self.dek_registry_file):
            raw = Path(self.dek_registry_file).read_bytes()
            registry = json.loads(raw)
            if (
                not isinstance(registry, dict)
                or not isinstance(registry.get("keys"), list)
                or not registry["keys"]
            ):
                raise RuntimeError("Existing DEK registry has no usable keys")
            self._registry_digest = hashlib.sha256(raw).hexdigest()
            return registry
        else:
            return {
                "keys": [],
                "current_version": 1,
                "rotation_days": 90,
                "last_rotation": datetime.now(UTC).isoformat(),
            }

    def _save_dek_registry(self, registry=None, *, new_salt=None):
        """A registry replacement commits the change. Its salt stays recoverable."""
        updated = self.dek_registry if registry is None else registry
        raw = json.dumps(updated, indent=2).encode("utf-8")
        digest = hashlib.sha256(raw).hexdigest()
        with _registry_writer(self.key_dir):
            self._check_saved_registry()
            pending = self._pending_salt(digest)
            if new_salt is not None:
                _replace_key_file(pending, new_salt)
            _replace_key_file(Path(self.dek_registry_file), raw)
            if new_salt is not None:
                os.replace(pending, Path(self.key_dir) / "kek.salt")
            self._registry_digest = digest
            self.dek_registry = updated

    def _get_current_dek(self) -> bytes:
        """Get or create current DEK."""
        if not self.dek_registry["keys"]:
            # Create first DEK
            return self._rotate_dek()

        # Authenticate before an overdue rotation can change the registry.
        try:
            current_key_entry = self.dek_registry["keys"][-1]
            encrypted_dek = base64.b64decode(current_key_entry["encrypted_key"])
            dek = self._kek.decrypt(encrypted_dek)
        except Exception as exc:
            logger.error(
                "Failed to decrypt the existing DEK registry; refusing destructive key regeneration"
            )
            raise RuntimeError(
                "Unable to decrypt the existing DEK registry; restore the correct ENCRYPTION_KEK_SECRET"
            ) from exc

        # Check if rotation is needed
        last_rotation = datetime.fromisoformat(self.dek_registry["last_rotation"])
        rotation_days = self.dek_registry["rotation_days"]

        if datetime.now(UTC) - last_rotation > timedelta(days=rotation_days):
            self._log_audit(
                "key_rotation_triggered",
                {
                    "reason": "rotation_period_exceeded",
                    "last_rotation": last_rotation.isoformat(),
                    "rotation_days": rotation_days,
                },
            )
            return self._rotate_dek()

        return dek

    def _rotate_dek(self) -> bytes:
        """
        Rotate DEK by creating a new version.

        Returns:
            New AES-256-GCM DEK bytes.
        """
        # Generate new DEK
        new_dek = self.crypto_provider.generate_key(bit_length=256)

        # Encrypt DEK with KEK
        encrypted_dek = self._kek.encrypt(new_dek)

        # Add to registry
        version = self.dek_registry["current_version"]
        key_entry = {
            "version": version,
            "encrypted_key": base64.b64encode(encrypted_dek).decode("utf-8"),
            "created_at": datetime.now(UTC).isoformat(),
            "algorithm": AES_256_GCM_ALGORITHM,
            "status": "active",
        }

        archived = [dict(key, status="archived") for key in self.dek_registry["keys"]]
        self._save_dek_registry(
            {
                **self.dek_registry,
                "keys": [*archived, key_entry],
                "current_version": version + 1,
                "last_rotation": datetime.now(UTC).isoformat(),
            }
        )

        # An audit sink failure must not leave this instance encrypting under
        # the previous key with the newly committed version number.
        self._current_dek = new_dek
        self._log_audit(
            "dek_rotated",
            {
                "version": version,
                "previous_version": version - 1 if version > 1 else None,
                "rotation_date": datetime.now(UTC).isoformat(),
            },
        )

        return new_dek

    def _get_dek_entry_by_version(self, version: int) -> Dict[str, Any]:
        """Get DEK registry entry by version."""
        for key_entry in self.dek_registry["keys"]:
            if key_entry["version"] == version:
                return key_entry

        raise ValueError(f"DEK version {version} not found")

    def _get_dek_by_version(self, version: int) -> bytes:
        """Get DEK by version for decrypting old data."""
        key_entry = self._get_dek_entry_by_version(version)
        encrypted_dek = base64.b64decode(key_entry["encrypted_key"])
        return self._kek.decrypt(encrypted_dek)

    def _get_algorithm_by_version(self, version: int) -> str:
        """Return the encryption algorithm registered for a DEK version."""
        key_entry = self._get_dek_entry_by_version(version)
        return key_entry.get("algorithm", FERNET_ALGORITHM)

    def _key_snapshot(self, version: int | None = None) -> tuple[int, bytes, str]:
        """Take the version, key and algorithm from the same registry state."""
        with self._key_lock:
            current = self.dek_registry["current_version"] - 1
            if version is None:
                version = current
            dek = (
                self._current_dek
                if version == current
                else self._get_dek_by_version(version)
            )
            return version, dek, self._get_algorithm_by_version(version)

    @staticmethod
    def _build_aad(version: int, field_name: Optional[str] = None) -> bytes:
        """Build canonical JSON AAD binding key version, algorithm, and field context."""
        payload = {
            "alg": AES_256_GCM_ALGORITHM,
            "field": field_name or "",
            "v": int(version),
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
            "utf-8"
        )

    def _encrypt_with_dek(
        self,
        data: str,
        dek: bytes,
        algorithm: str,
        aad: Optional[bytes] = None,
    ) -> bytes:
        """Encrypt text with the selected DEK algorithm."""
        if algorithm == AES_256_GCM_ALGORITHM:
            nonce = os.urandom(AES_GCM_NONCE_BYTES)
            ciphertext = self.crypto_provider.encrypt_aead(
                dek, nonce, data.encode(), aad
            )
            return nonce + ciphertext

        return Fernet(dek).encrypt(data.encode())

    def _decrypt_with_dek(
        self,
        encrypted: bytes,
        dek: bytes,
        algorithm: str,
        aad: Optional[bytes] = None,
    ) -> str:
        """Decrypt bytes with the selected DEK algorithm."""
        if algorithm == AES_256_GCM_ALGORITHM:
            nonce = encrypted[:AES_GCM_NONCE_BYTES]
            ciphertext = encrypted[AES_GCM_NONCE_BYTES:]
            return self.crypto_provider.decrypt_aead(
                dek, nonce, ciphertext, aad
            ).decode()

        return Fernet(dek).decrypt(encrypted).decode()

    def _decrypt_legacy_unversioned(
        self, encrypted: bytes, original_error: Exception
    ) -> str:
        """Decrypt old unversioned Fernet payloads after the AES-GCM migration."""
        for key_entry in reversed(self.dek_registry.get("keys", [])):
            try:
                version = int(key_entry["version"])
                dek = self._get_dek_by_version(version)
                return Fernet(dek).decrypt(encrypted).decode()
            except Exception:
                continue

        raise InvalidToken from original_error

    def is_legacy_payload(self, encrypted_data: str) -> bool:
        """Return True if a non-empty ciphertext is not in the current AAD-bound format."""
        if not encrypted_data:
            return False
        if not (encrypted_data.startswith("v") and ":" in encrypted_data):
            return True
        _version_str, remainder = encrypted_data.split(":", 1)
        return not remainder.startswith(f"{AAD_PAYLOAD_MARKER}:")

    def migrate_ciphertext(
        self, encrypted_data: str, field_name: Optional[str] = None
    ) -> str:
        """Re-encrypt legacy or outdated-version payloads into the current AAD format."""
        if not encrypted_data:
            return encrypted_data
        current_version = self.dek_registry["current_version"] - 1
        if not self.is_legacy_payload(encrypted_data):
            version_str, _ = encrypted_data.split(":", 1)
            if int(version_str[1:]) == current_version:
                return encrypted_data
        plaintext = self.decrypt(encrypted_data, field_name=field_name)
        return self.encrypt(plaintext, field_name=field_name)

    def encrypt(self, data: str, field_name: Optional[str] = None) -> str:
        """
        Encrypt data using current DEK.

        Args:
            data: String data to encrypt
            field_name: Optional field name for AAD binding and audit logging

        Returns:
            Base64-encoded encrypted data with version prefix.
            AES-256-GCM format: v{version}:aad1:{encrypted_data}
            Legacy Fernet format: v{version}:{encrypted_data}
        """
        if not data:
            return data

        version, dek, algorithm = self._key_snapshot()
        if algorithm == AES_256_GCM_ALGORITHM:
            aad = self._build_aad(version, field_name)
            encrypted = self._encrypt_with_dek(data, dek, algorithm, aad=aad)
            encrypted_with_version = (
                f"v{version}:{AAD_PAYLOAD_MARKER}:"
                f"{base64.b64encode(encrypted).decode('utf-8')}"
            )
        else:
            encrypted = self._encrypt_with_dek(data, dek, algorithm)
            encrypted_with_version = (
                f"v{version}:{base64.b64encode(encrypted).decode('utf-8')}"
            )

        self._log_audit(
            "data_encrypted",
            {
                "field": field_name,
                "version": version,
                "aad_bound": algorithm == AES_256_GCM_ALGORITHM,
                "data_hash": hashlib.sha256(data.encode()).hexdigest()[:16],
            },
        )

        return encrypted_with_version

    def decrypt(self, encrypted_data: str, field_name: Optional[str] = None) -> str:
        """
        Decrypt data, automatically detecting version and legacy formats.

        Args:
            encrypted_data: Encrypted data with or without version prefix
            field_name: Optional field name for AAD verification and audit logging

        Returns:
            Decrypted string
        """
        if not encrypted_data:
            return encrypted_data

        # Parse version from prefix
        if encrypted_data.startswith("v") and ":" in encrypted_data:
            version_str, remainder = encrypted_data.split(":", 1)
            version = int(version_str[1:])

            has_aad = remainder.startswith(f"{AAD_PAYLOAD_MARKER}:")
            if has_aad:
                encrypted_b64 = remainder.split(":", 1)[1]
            else:
                encrypted_b64 = remainder
            encrypted = base64.b64decode(encrypted_b64)

            version, dek, algorithm = self._key_snapshot(version)
            if has_aad:
                if algorithm != AES_256_GCM_ALGORITHM:
                    raise ValueError(
                        f"AAD payload marker is invalid for algorithm {algorithm}"
                    )
                aad = self._build_aad(version, field_name)
                decrypted = self._decrypt_with_dek(encrypted, dek, algorithm, aad=aad)
            else:
                # Backward-compatible read path for legacy v{n}:{b64} blobs (aad=None or Fernet).
                decrypted = self._decrypt_with_dek(encrypted, dek, algorithm, aad=None)
                self._log_audit(
                    "legacy_payload_decrypted",
                    {
                        "field": field_name,
                        "version": version,
                        "algorithm": algorithm,
                    },
                )

            self._log_audit(
                "data_decrypted",
                {
                    "field": field_name,
                    "version": version,
                    "aad_bound": has_aad,
                    "decrypted_hash": hashlib.sha256(decrypted.encode()).hexdigest()[
                        :16
                    ],
                },
            )

            return decrypted
        else:
            # Legacy format without version (backward compatibility)
            try:
                encrypted = base64.b64decode(encrypted_data, validate=True)
            except binascii.Error as exc:
                raise ValueError("Invalid legacy encrypted payload") from exc

            _, dek, algorithm = self._key_snapshot()
            try:
                return self._decrypt_with_dek(encrypted, dek, algorithm, aad=None)
            except Exception as exc:
                with self._key_lock:
                    return self._decrypt_legacy_unversioned(encrypted, exc)

    def encrypt_dict(
        self, data: Dict[str, Any], fields_to_encrypt: list
    ) -> Dict[str, Any]:
        """
        Encrypt specific fields in a dictionary.

        Args:
            data: Dictionary with data
            fields_to_encrypt: List of field names to encrypt

        Returns:
            Dictionary with encrypted fields
        """
        result = data.copy()
        for field in fields_to_encrypt:
            if field in result and result[field]:
                result[field] = self.encrypt(str(result[field]), field_name=field)
        return result

    def decrypt_dict(
        self, data: Dict[str, Any], fields_to_decrypt: list
    ) -> Dict[str, Any]:
        """
        Decrypt specific fields in a dictionary.

        Args:
            data: Dictionary with encrypted data
            fields_to_decrypt: List of field names to decrypt

        Returns:
            Dictionary with decrypted fields
        """
        result = data.copy()
        for field in fields_to_decrypt:
            if field in result and result[field]:
                result[field] = self.decrypt(result[field], field_name=field)
        return result

    def self_check_fips(self) -> FipsStatus:
        """Re-run the Windows CNG FIPS mode self-check and refresh cached status."""
        self.fips_status = check_windows_cng_fips_mode(self.crypto_provider)
        return self.fips_status

    def get_fips_status(self) -> Dict[str, Any]:
        """Return the Windows CNG FIPS mode self-check status as a dictionary."""
        return asdict(self.fips_status)

    def rewrap_deks(self, new_kek_secret: str) -> Dict[str, Any]:
        """Re-wrap every DEK in the registry under a new KEK secret and salt.

        Decrypts and verifies every registered DEK before mutating state so a
        corrupt entry aborts without losing existing key material.
        """
        with self._key_lock:
            return self._rewrap_deks(new_kek_secret)

    def _rewrap_deks(self, new_kek_secret: str) -> Dict[str, Any]:
        if (
            not isinstance(new_kek_secret, str)
            or len(new_kek_secret.encode("utf-8")) < 16
        ):
            raise ValueError("New KEK secret must be at least 16 UTF-8 bytes")

        decrypted_deks: list[tuple[Dict[str, Any], bytes]] = []
        for entry in self.dek_registry.get("keys", []):
            encrypted_dek = base64.b64decode(entry["encrypted_key"])
            dek = self._kek.decrypt(encrypted_dek)
            decrypted_deks.append((entry, dek))

        new_salt = secrets.token_bytes(32)
        new_kek = self._derive_kek(new_kek_secret, new_salt)

        updated_entries: list[Dict[str, Any]] = []
        for entry, dek in decrypted_deks:
            new_entry = dict(entry)
            new_entry["encrypted_key"] = base64.b64encode(new_kek.encrypt(dek)).decode(
                "utf-8"
            )
            updated_entries.append(new_entry)

        self._save_dek_registry(
            {**self.dek_registry, "keys": updated_entries}, new_salt=new_salt
        )
        self._kek = new_kek

        rotated_at = datetime.now(UTC).isoformat()
        self._log_audit(
            "deks_rewrapped",
            {
                "rewrapped_versions": len(updated_entries),
                "active_version": self.dek_registry["current_version"] - 1,
                "timestamp": rotated_at,
            },
        )
        return {
            "status": "success",
            "rewrapped_versions": len(updated_entries),
            "active_version": self.dek_registry["current_version"] - 1,
            "rotated_at": rotated_at,
        }

    def run_rotation_rewrap_drill(
        self,
        sample_plaintext: str = "dle-rotation-drill-canary",
        field_name: str = "rotation_drill",
    ) -> Dict[str, Any]:
        """Run an automated DEK rotation, migration, and AAD tamper drill."""
        if not sample_plaintext:
            raise ValueError("sample_plaintext must be non-empty")

        old_ciphertext = self.encrypt(sample_plaintext, field_name=field_name)
        rotation = self.force_rotation()
        old_version = rotation["old_version"]
        new_version = rotation["new_version"]

        old_readable = (
            self.decrypt(old_ciphertext, field_name=field_name) == sample_plaintext
        )
        migrated_ciphertext = self.migrate_ciphertext(
            old_ciphertext, field_name=field_name
        )
        migrated_to_active = (
            migrated_ciphertext.startswith(f"v{new_version}:{AAD_PAYLOAD_MARKER}:")
            and self.decrypt(migrated_ciphertext, field_name=field_name)
            == sample_plaintext
        )

        aad_tamper_rejected = False
        try:
            self.decrypt(migrated_ciphertext, field_name=f"{field_name}_mismatch")
        except InvalidTag:
            aad_tamper_rejected = True

        if not (old_readable and migrated_to_active and aad_tamper_rejected):
            raise RuntimeError(
                "DEK rotation/re-wrap drill failed invariant verification"
            )

        return {
            "status": "pass",
            "old_version": old_version,
            "new_version": new_version,
            "old_ciphertext_readable": old_readable,
            "migrated_to_active": migrated_to_active,
            "aad_tamper_rejected": aad_tamper_rejected,
            "fips_status": self.get_fips_status(),
            "verified_at": datetime.now(UTC).isoformat(),
        }

    def get_key_status(self) -> Dict[str, Any]:
        """
        Get encryption key status for monitoring.

        Returns:
            Dictionary with key status information
        """
        last_rotation = datetime.fromisoformat(self.dek_registry["last_rotation"])
        rotation_days = self.dek_registry["rotation_days"]
        next_rotation = last_rotation + timedelta(days=rotation_days)
        days_until_rotation = (next_rotation - datetime.now(UTC)).days

        return {
            "current_version": self.dek_registry["current_version"] - 1,
            "total_versions": len(self.dek_registry["keys"]),
            "last_rotation": last_rotation.isoformat(),
            "next_rotation": next_rotation.isoformat(),
            "days_until_rotation": days_until_rotation,
            "rotation_period_days": rotation_days,
            "rotation_needed": days_until_rotation <= 0,
            "active_keys": sum(
                1 for k in self.dek_registry["keys"] if k["status"] == "active"
            ),
            "archived_keys": sum(
                1 for k in self.dek_registry["keys"] if k["status"] == "archived"
            ),
            "crypto_provider": self.crypto_provider.name,
            "fips_status": self.get_fips_status(),
        }

    def force_rotation(self) -> Dict[str, Any]:
        """
        Force immediate key rotation.

        Returns:
            Status of rotation operation
        """
        with self._key_lock:
            old_version = self.dek_registry["current_version"] - 1
            self._current_dek = self._rotate_dek()
            new_version = self.dek_registry["current_version"] - 1

        self._log_audit(
            "forced_key_rotation",
            {
                "old_version": old_version,
                "new_version": new_version,
                "timestamp": datetime.now(UTC).isoformat(),
            },
        )

        return {
            "status": "success",
            "old_version": old_version,
            "new_version": new_version,
            "rotation_time": datetime.now(UTC).isoformat(),
        }

    def _log_audit(self, event_type: str, details: Dict[str, Any]):
        """Log encryption operation to audit log."""
        if self.audit_logger:
            self.audit_logger.log_audit_event(event_type=event_type, details=details)


class FieldEncryption:
    """
    Field-level encryption decorator for SQLAlchemy models.

    Usage:
        @field_encryption(['ssn', 'credit_card'])
        class User(db.Model):
            ssn = db.Column(db.String(255))
            credit_card = db.Column(db.String(255))
    """

    def __init__(self, encryption_manager: EncryptionManager):
        self.encryption_manager = encryption_manager

    def encrypt_field(self, value: Any, field_name: str) -> Optional[str]:
        """Encrypt a field value."""
        if value is None:
            return None
        return self.encryption_manager.encrypt(str(value), field_name=field_name)

    def decrypt_field(self, value: Optional[str], field_name: str) -> Optional[str]:
        """Decrypt a field value."""
        if value is None:
            return None
        return self.encryption_manager.decrypt(value, field_name=field_name)


# Singleton instance
_encryption_manager_instance: Optional[EncryptionManager] = None


def get_encryption_manager(audit_logger=None) -> EncryptionManager:
    """Get or create singleton encryption manager instance."""
    global _encryption_manager_instance
    if _encryption_manager_instance is None:
        _encryption_manager_instance = EncryptionManager(audit_logger=audit_logger)
    return _encryption_manager_instance
