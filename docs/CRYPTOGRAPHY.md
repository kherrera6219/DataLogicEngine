# Cryptography and Key Management

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-02-002 |
| Title | Cryptography and Key Management |
| Document version | v1.2.0 |
| Last updated | 2027-01-01 |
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
| Requirements and evidence | `tests/security/test_encryption_manager_aes_gcm.py`, `tests/security/test_windows_cng_provider.py`, `tests/security/test_dpapi_crypto.py`, `tests/security/test_phase1_secret_boundaries.py` |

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

`EncryptionManager` reads these settings when it starts. An explicit
`crypto_provider` argument takes precedence over the provider setting.

| Setting | Default | Effect |
|---|---|---|
| `DLE_CRYPTO_PROVIDER` | `cryptography` | `windows-cng` selects the Microsoft Primitive Provider on Windows. A missing native library or unsupported platform fails explicitly. |
| `DLE_REQUIRE_FIPS` | `false` | `true` or `1` requires both a positive Windows mode check and a validated provider. Both shipped choices currently refuse this setting before opening the key directory. `false` and `0` allow ordinary operation. |

Unknown or empty settings are invalid. Startup logs identify the provider,
validation flag, OS query result and effective status. CNG generates data
keys and performs [authenticated encryption](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptencrypt)
and [decryption](https://learn.microsoft.com/en-us/windows/win32/api/bcrypt/nf-bcrypt-bcryptdecrypt)
using the existing AES-GCM envelope. KEK derivation, Fernet wrapping, legacy
reads and DPAPI are separate. Removing the provider setting restores the
default at the next initialization. [Interoperability tests](../tests/security/test_windows_cng_provider.py)
used only disposable keys. No installed registry or retained ciphertext
was migrated.

## Key rotation, re-wrap drill, and NTFS DACL verification (UP-7.2 / SEC-13)

- **KEK re-wrap (`EncryptionManager.rewrap_deks`):** validates the new KEK
  secret (minimum 16 UTF-8 bytes), decrypts every DEK entry in
  `dek_registry.json` before mutating state, generates a fresh 32-byte salt
  (`kek.salt`), re-wraps every DEK under the derived Fernet KEK, reapplies
  `_restrict_key_file_permissions()`, and logs a `deks_rewrapped` audit event.
  Reloading with the old KEK fails before automatic rotation.
- **Interrupted re-wrap.** The manager stages the new salt under
  `kek.salt.<registry-digest>.pending` with restricted permissions.
  Atomic replacement of the encrypted registry commits the new version.
  Before that replacement, the old secret and salt still open the old keys.
  After replacement, restart with the new secret. If the final salt rename
  was interrupted, recovery checks every wrapped key before promoting the
  matching pending salt. An incorrect secret or damaged salt stops recovery.
  Preserve the complete directory. Do not rename or remove individual files.
  [Disposable process checks](../tests/security/test_windows_cng_provider.py)
  cover this interruption. Power-loss recovery on an installed host remains open.
- **Automated rotation drill (`EncryptionManager.run_rotation_rewrap_drill`):**
  encrypts a canary payload, rotates the active DEK via `force_rotation()`,
  verifies the previous-version ciphertext stays readable, migrates it to the
  active AAD-bound version (`v{new}:aad1:...`), verifies cross-field AAD
  tampering fails with `InvalidTag`, and returns a secret-free attestation
  dictionary including `fips_status`.
- **Negative NTFS DACL verification:** `tests/security/test_encryption_manager_aes_gcm.py`
  explicitly grants `Everyone` read access (`*S-1-1-0:(R)`) on a temporary key
  file via `icacls` on Windows and asserts `verify_restricted_user_acl()`
  rejects it, and verifies `_restrict_key_file_permissions()` restricts a
  normal inherited-ACL key file to current user + `NT AUTHORITY\SYSTEM`.
  > **Resolved (2026-12-31):** `backend/security/windows_acl.py::ensure_restricted_user_acl()`,
  > `core/security/windows_acl.py::ensure_restricted_user_acl()`, and
  > `frontend/electron/main.ts::secureWindowsAclBestEffort()` now pass
  > `/remove:g` for explicit broad-access SIDs (`*S-1-1-0` `Everyone`,
  > `*S-1-5-11` `Authenticated Users`, `*S-1-5-32-545` `BUILTIN\Users`)
  > alongside `/inheritance:r /grant:r`, and run post-apply `icacls`
  > verification (failing closed when `required=True` / `app.isPackaged`).
  > Verified on Windows by `test_negative_ntfs_dacl_detected_and_inherited_acls_restricted`
  > and `test_windows_acl_helper_uses_current_user_and_system`.
- **DPAPI status (`backend/security/dpapi_store.py::get_dpapi_status`):**
  reports `available`, `platform`, `custom_entropy_configured` (boolean only,
  never the entropy value), and the honest `fips_status` dictionary from
  `check_windows_cng_fips_mode()`.

## Windows CNG FIPS mode status (HD-4)

On startup, `EncryptionManager` runs `check_windows_cng_fips_mode()` and stores
the result in `self.fips_status` (exposed through `get_fips_status()`,
`self_check_fips()`, and `get_key_status()`):

- **Windows:** invokes `BCryptGetFipsAlgorithmMode` from `bcrypt.dll` via
  `ctypes.windll.bcrypt`. If `ctypes.windll` is missing, loading `bcrypt`
  raises `OSError`/`AttributeError`, or the call returns a non-zero `NTSTATUS`,
  the check reports `mode_queried=False` and `effective_fips_compliant=False`.
- **Non-Windows:** reports `mode_queried=False`, `os_fips_mode_enabled=False`,
  and `effective_fips_compliant=False`.
- **Effective compliance rule:**
  `effective_fips_compliant = os_fips_mode_enabled and provider_fips_validated`.

**Qualification remains open.** Both built-in providers report
`provider_fips_validated=False`. Windows CNG selection alone cannot
establish a validated module, operating environment or complete key
lifecycle. Verify the exact module, scope, mode and installed build
before making a compliance claim.
