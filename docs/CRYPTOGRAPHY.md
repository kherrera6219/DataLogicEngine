# Cryptography and Key Management

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-02-002 |
| Title | Cryptography and Key Management |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | draft |
| Audience | Platform engineers, security reviewers, and operators |
| Owner | Platform Security |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `backend/security/encryption_manager.py`, `backend/security/windows_acl.py`, and remediation task UP-2.4 |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Any change to encryption algorithms, AAD format, key storage ACLs, crypto provider, or FIPS status handling |
| Requirements and evidence | `tests/security/test_encryption_manager_aes_gcm.py`, `tests/security/test_dpapi_crypto.py`, `tests/security/test_phase1_secret_boundaries.py` |

## Overview

DataLogicEngine protects stored secrets and sensitive fields locally on the
customer's workstation or server using a Key Encryption Key (KEK) / Data
Encryption Key (DEK) hierarchy implemented in
[`backend/security/encryption_manager.py`](../backend/security/encryption_manager.py).

## Algorithms and key hierarchy

| Layer | Algorithm | Parameters | Notes |
|---|---|---|---|
| KEK derivation | PBKDF2-HMAC-SHA256 | 32-byte random salt (`kek.salt`), 600,000 iterations, 32-byte output | Derived from `ENCRYPTION_KEK_SECRET`; required in production (`FLASK_ENV=production`) |
| DEK wrapping | Fernet (AES-128-CBC + HMAC-SHA256) | Encrypts each DEK entry stored in `dek_registry.json` | Refuses destructive regeneration if decryption fails |
| Field/data encryption (current) | AES-256-GCM | 256-bit DEK, 12-byte random nonce per encryption, canonical JSON AAD | Default algorithm for newly created/rotated DEKs |
| Field/data encryption (legacy read) | Fernet (AES-128-CBC + HMAC-SHA256) | Versioned and unversioned legacy blobs | Read-only backward compatibility during migration |
| Desktop secret storage (Windows) | Windows DPAPI / Electron `safeStorage` | Per-user secret vault under `%APPDATA%` | Tested in `tests/security/test_dpapi_crypto.py` |

Default DEK rotation period is 90 days. Archived DEKs remain in
`dek_registry.json` so historical ciphertexts remain readable after rotation.

## AES-256-GCM AAD binding

All new AES-256-GCM ciphertexts bind Associated Authenticated Data (AAD) to the
GCM authentication tag:

- **Wire format:** `v{version}:aad1:{base64(nonce || ciphertext || tag)}`
- **AAD encoding:** canonical UTF-8 JSON with sorted keys and compact separators:

  ```json
  {"alg":"AES-256-GCM","field":"<field_name_or_empty>","v":<version>}
  ```

Using canonical JSON prevents delimiter ambiguity when `field_name` contains
`:` or other punctuation. On decryption of an `aad1` payload, the exact same
`version` and `field_name` are required; mismatches fail authentication with
`cryptography.exceptions.InvalidTag` and never fall back to `aad=None`.

## Legacy migration format

To preserve existing customer data without weakening new writes, `decrypt()`
supports the following formats in strict order:

1. **Current AAD-bound format (`v{version}:aad1:{base64}`):** decrypted strictly
   with canonical JSON AAD for `{version, alg, field}`.
2. **Legacy versioned format (`v{version}:{base64}`):** decrypted with
   `aad=None` (for pre-AAD AES-256-GCM payloads) or Fernet (for legacy
   `Fernet-AES-128-CBC` keys). Emits a `legacy_payload_decrypted` audit event
   when an audit logger is configured.
3. **Legacy unversioned format (`{base64}`):** attempts the current DEK and then
   archived DEKs using Fernet. Invalid base64 raises `ValueError`; invalid
   tokens raise `InvalidToken`. Plaintext migration errors propagate loudly.

Callers can detect legacy ciphertexts with `is_legacy_payload()` and re-encrypt
them into the current `v{version}:aad1:...` format using `migrate_ciphertext()`
or `encrypt()`.

## Key file permissions (NTFS DACLs)

POSIX `os.chmod(..., 0o600)` does not restrict NTFS access on Windows. Key
material files (`kek.salt` and `dek_registry.json`) are protected by
`_restrict_key_file_permissions()`:

- **Windows (`os.name == "nt"`):** calls
  `backend.security.windows_acl.ensure_restricted_user_acl(path, required=True)`,
  which invokes `icacls` with `/inheritance:r`, granting Full Control only to
  the current user SID and `NT AUTHORITY\SYSTEM` (`S-1-5-18`). Any failure
  raises `RuntimeError` loudly rather than silently continuing with inherited
  permissions.
- **Non-Windows:** applies POSIX `os.chmod(path, 0o600)`.

## Pluggable crypto provider interface

`CryptoProvider` defines the abstract AEAD boundary (`name`, `fips_validated`,
`generate_key`, `encrypt_aead`, `decrypt_aead`). The default implementation is
`CryptographyAESGCMProvider`, backed by
`cryptography.hazmat.primitives.ciphers.aead.AESGCM`.

`EncryptionManager` accepts an optional `crypto_provider` argument so a
validated provider (for example, a FIPS 140-3 CMVP module) can be supplied
without changing callers or wire formats.

## Windows CNG FIPS mode status (HD-4)

On startup, `EncryptionManager` runs `check_windows_cng_fips_mode()` and stores
the result in `self.fips_status` (exposed through `get_fips_status()` and
`get_key_status()`):

- **Windows:** invokes `BCryptGetFipsAlgorithmMode` from `bcrypt.dll` via
  `ctypes.windll.bcrypt`. If the call returns a non-zero `NTSTATUS`, the check
  reports `mode_queried=False` and `effective_fips_compliant=False` with the
  exact `NTSTATUS` code.
- **Non-Windows:** reports `mode_queried=False`, `os_fips_mode_enabled=False`,
  and `effective_fips_compliant=False`.
- **Effective compliance rule:**
  `effective_fips_compliant = os_fips_mode_enabled and provider_fips_validated`.

> **Honest FIPS claim:** DataLogicEngine is **not** currently FIPS 140-3
> validated. Even when Windows CNG OS FIPS mode is enabled on the host, the
> default `CryptographyAESGCMProvider` wraps the standard bundled `cryptography`
> OpenSSL wheel, which is not a CMVP-validated FIPS module, so
> `provider_fips_validated` and `effective_fips_compliant` both honestly report
> `False`. Claiming FIPS compliance requires plugging in a validated
> `CryptoProvider` and verifying on a FIPS-enabled Windows host.
