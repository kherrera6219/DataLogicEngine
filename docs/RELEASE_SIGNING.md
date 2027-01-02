# DataLogicEngine release signing and supply-chain verification

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-09-029 |
| Title | Release signing and supply-chain verification |
| Document version | v1.2.0 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | Reference |
| Assurance status | qualification_only |
| Audience | Release engineering, security engineering, product owner, and Microsoft submission reviewers |
| Owner | Release Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `config/release-trust-policy.json`, `frontend/electron-builder.yml`, `frontend/build_installer.ps1`, `.github/workflows/release-installer-signing.yml`, `scripts/generate_installer_sbom.py`, and `docs/compliance/REMEDIATION_PLAN.md` (`CR-E4`, `CR-E5`, `HD-5`) |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Signing-authority enrollment, workflow/action pin change, SBOM/provenance format change, deterministic build flag change, or Store submission change |
| Requirements and evidence | `CR-E4`, `CR-E5`, `UP-6.3`, `CP19-M`, `CHAT-QC-06`, `docs/MICROSOFT_SUBMISSION_DOSSIER.md`, and `scripts/verify_workflow_pins.py` |

## Current authorization posture

Product version **4.6.0** remains `release_blocked` and production signing is
**not yet authorized**:

- `config/release-trust-policy.json` keeps `signing.production_authorized: false`,
  all eight `updates.*` qualification gates `false`, and
  `distribution.authority_approved: false`.
- `DataLogicEngine Setup 4.6.0.exe` is currently **unsigned** (`NotSigned`,
  engineering candidate only).
- Do **not** set `signing.production_authorized: true` until Azure Trusted
  Signing enrollment completes, a signed installer passes Windows 11 clean-VM
  acceptance (`CP19-M` / `CHAT-QC-06`), and Kevin Herrera authorizes production
  release.

## Code signing strategy (`HD-5`: Azure Trusted Signing)

On 2026-12-31 the owner resolved `HD-5` (`CR-E4`) to **Azure Trusted Signing**
using GitHub Actions OIDC federation (cloud Authenticode) rather than a
locally stored hardware/PFX EV certificate:

- **Required digest and timestamp algorithms** (enforced by
  `config/release-trust-policy.json`):
  - File digest: `SHA-256` (`sha256_file_digest_required: true`, `/fd SHA256`)
  - Timestamp digest: `SHA-256` (`sha256_timestamp_digest_required: true`, `/td SHA256`)
  - Trusted RFC 3161 timestamp required (`trusted_timestamp_required: true`)
  - Revocation checking required (`revocation_check_required: true`)
- **Existing workflow scaffolding:**
  - `.github/workflows/release-installer-signing.yml` separates `candidate`
    (unsigned qualification) builds from `production` builds and fails closed on
    `config/release-channel.json` and `config/release-trust-policy.json`.
  - `.github/workflows/code-signing-governance.yml` runs a monthly certificate
    rotation and revocation health drill when signing secrets are configured.
  - `.github/workflows/release-checklist.yml` enforces governance parity,
    workflow SHA pins, changelog parity, and visual regression references.
  - Local PFX signing and verification scripts remain in `scripts/windows/`
    (`sign_release_installers.ps1`, `verify_signing_certificate_health.ps1`,
    `verify_installer_signature.ps1`, `verify_release_binary_signatures.ps1`).
- **Open enrollment boundary:** The current `sign-installer` job still
  references `WINDOWS_CODESIGN_CERT_BASE64` / `WINDOWS_CODESIGN_CERT_PASSWORD`
  PFX secrets. Migrating that job to Azure Trusted Signing OIDC (`azure/login` +
  Trusted Signing action, pinned to 40-char SHAs) is gated on Kevin's Azure
  Trusted Signing account/profile enrollment.

## Sigstore `cosign` and SLSA in-toto provenance (`CR-E5`)

Target posture is **SLSA Build Level 3** provenance bound to the exact signed
installer bytes:

1. **GitHub Artifact Attestations (wired in `release-installer-signing.yml`):**
   - Uses `actions/attest` pinned to 40-character SHA
     `f6bf1532d7d6793fce74eac584813a8eee607999` (v4) to emit in-toto build
     provenance and CycloneDX SBOM attestations for `DataLogicEngine Setup *.exe`.
   - Verifies published attestations via:
     ```powershell
     gh attestation verify "DataLogicEngine Setup 4.6.0.exe" --repo kherrera6219/DataLogicEngine
     ```
2. **Sigstore `cosign` SLSA L3 verification:**
   - `sigstore/cosign-installer` is pinned to a 40-character SHA in
     `.github/workflows/security.yml`.
   - Release target check (after production signing enrollment):
     ```powershell
     cosign verify-attestation `
       --type slsaprovenance `
       --certificate-identity-regexp "^https://github\.com/kherrera6219/DataLogicEngine/\.github/workflows/release-installer-signing\.yml@refs/tags/v" `
       --certificate-oidc-issuer "https://token.actions.githubusercontent.com" `
       "DataLogicEngine Setup 4.6.0.exe"
     ```
   - Fail closed if the attestation predicate is missing, the `source_digest`
     does not match the release tag commit, or the subject SHA-256 differs from
     the verified installer binary.
3. **Workflow pin governance:** Every external action across all workflows is
   verified to use a 40-character commit SHA via:
   ```powershell
   .\.venv\Scripts\python.exe scripts/verify_workflow_pins.py
   ```

## CycloneDX 1.6 SBOM generation

`.github/workflows/release-installer-signing.yml` generates three child SBOMs,
a normalized content inventory, and one composed **CycloneDX 1.6** installer
SBOM (`scripts/generate_installer_sbom.py` writes `"bomFormat": "CycloneDX"`,
`"specVersion": "1.6"`):

```powershell
# Backend Python dependencies (locked hashes)
cyclonedx-py requirements requirements.lock --output-file reports/release/sbom-backend.cdx.json

# Frontend Node dependencies (locked)
Push-Location frontend
npx --no-install cyclonedx-npm --package-lock-only --output-file ../reports/release/sbom-frontend.cdx.json
Pop-Location

# App-owned service assets
python scripts/generate_service_asset_sbom.py --output reports/release/sbom-services.cdx.json

# Normalized installer content inventory and composed CycloneDX 1.6 SBOM
python scripts/generate_release_content_inventory.py `
  --installer "DataLogicEngine Setup 4.6.0.exe" `
  --output reports/release/release-content-inventory.json
python scripts/generate_installer_sbom.py `
  --installer "DataLogicEngine Setup 4.6.0.exe" `
  --backend-sbom reports/release/sbom-backend.cdx.json `
  --frontend-sbom reports/release/sbom-frontend.cdx.json `
  --services-sbom reports/release/sbom-services.cdx.json `
  --output reports/release/sbom-installer.cdx.json
python scripts/generate_release_manifest.py --output reports/release/release-manifest.json
```

After Authenticode signing, the workflow refreshes the content inventory
(comparing against the unsigned payload inventory), re-composes the installer
SBOM around the signed binary hash, re-runs `verify_installer_integrity.py`,
and emits the final `release-manifest.json` with `--require-clean`,
`--require-artifacts`, and `--require-release-authority`.

## Deterministic build flags

`frontend/build_installer.ps1`, `frontend/electron-builder.yml`, and
`.github/workflows/release-installer-signing.yml` apply deterministic build
settings to reduce environment-driven variance across clean builds:

| Layer | Flag / setting | Purpose |
|---|---|---|
| Shared environment | `SOURCE_DATE_EPOCH` | UTC Unix timestamp derived from `git log -1 --format=%ct` when unset (fail-closed in `release-installer-signing.yml`) |
| Shared environment | `TZ=UTC` | Eliminates local timezone drift in embedded timestamps |
| PyInstaller (`scripts/build_backend.py`) | `PYTHONHASHSEED=0`, `PYTHONUTF8=1`, `backend.spec --noconfirm`, pinned `requirements.lock` | Stabilizes Python hash ordering, text encoding, and dependency inputs |
| Next.js (`frontend/next.config.ts`) | `BUILD_MODE=electron`, `NEXT_TELEMETRY_DISABLED=1`, `experimental.agentUpgrade=false` | Uses the Git revision for the static export ID and disables the framework upgrade lookup during desktop builds |
| NSIS / `electron-builder` (`frontend/electron-builder.yml`) | `asar: true`, `compression: normal`, `-c.compression=normal --publish never`, `electronFuses`, `win.verifyUpdateCodeSignature: true`, `nsis.deleteAppDataOnUninstall: false` | Pins archive format/compression, prevents accidental publish egress, enforces embedded ASAR integrity fuses, and preserves user data on uninstall |

### Desktop export identity

Prepare locked dependencies before the offline build. For an Electron
export, the [Next.js configuration](../frontend/next.config.ts) uses
`dle-` followed by the lowercase full commit ID. Set `GITHUB_SHA` to
the exact 40- or 64-character hexadecimal source revision in CI. If it
is absent, the build reads the checkout's `git rev-parse --verify HEAD`.
A supplied empty or malformed value fails the build. An exported source
archive with no Git metadata needs the explicit revision.

Keep the clean-checkout check. A commit ID cannot distinguish uncommitted
changes or validate an environment variable against the source. Leave
`__NEXT_AGENT_UPGRADE` unset during offline verification. The
[desktop comparison](VERIFICATION_VALIDATION_REPORT.md#desktop-export-reproducibility)
covers only `frontend/out/`. Standalone web builds retain their existing
settings. Continue the separate dependency and vulnerability checks.

### 3/3 reproducible-build verification gate (open)

Before claiming reproducible builds for a production release candidate, run
**three (3) independent clean builds** from the exact same tagged commit and
pinned toolchain (`requirements.lock`, `frontend/package-lock.json`, pinned
Python/Node/OCR tool versions, identical `SOURCE_DATE_EPOCH`, `PYTHONHASHSEED=0`,
`PYTHONUTF8=1`, and `TZ=UTC`):

1. Generate normalized payload inventories for builds 1, 2, and 3 via
   `scripts/generate_release_content_inventory.py`.
2. Verify all three pairs match (`1==2`, `2==3`, `1==3`) using
   `scripts/compare_release_content_inventories.py` (payload hashes and entry
   sets must be byte-identical; document any Authenticode PE signature/timestamp
   overlay separately).
3. Archive all three SHA-256 digests and comparison reports with the release
   evidence bundle.

**Honesty boundary:** Deterministic flags reduce build variance, but the
**3/3 reproducible-build gate has not yet been executed** and bit-for-bit
PE/NSIS reproducibility is **not yet claimed**.

## Microsoft Store and WACK checklist

Full submission requirements live in `docs/MICROSOFT_SUBMISSION_DOSSIER.md`
(`DLE-EXT-002`). Key signing and Windows App Certification Kit (WACK) gates:

- [ ] Standalone `.exe` NSIS installer (not a downloader stub) served over a
      versioned, immutable HTTPS URL.
- [ ] Installer and all bundled PE binaries signed with a trusted CA chain
      (Azure Trusted Signing) with valid RFC 3161 SHA-256 timestamp and
      revocation checks.
- [ ] Unattended silent install (`/S`) verified on clean Windows 11 with exit
      code `0` (UAC prompt permitted).
- [ ] Installer, file version (`4.6.0.0`), UI, and API report matching version
      authority (`config/product-versions.json`).
- [ ] Clean Windows 11 active-session WACK run completed against the exact
      signed installer hash; HTML/XML reports archived without marking skipped
      or unavailable tests as `pass`.
- [ ] Privacy URL, support contact, copyright/trademark, and third-party
      redistribution notices verified prior to Partner Center submission.

## `CP19-M` and `CHAT-QC-06` acceptance checklist

All items below remain **open** until verified against the exact **signed**
4.6.0 installer artifact on clean Windows 11 hardware:

| Gate | Requirement | Status |
|---|---|---|
| Signing (`HD-5` / `CR-E4`) | Azure Trusted Signing enrolled; `Setup 4.6.0.exe` and bundled PEs signed, timestamped, revocation-checked; `config/release-trust-policy.json` flipped only after owner sign-off | Open |
| Provenance & SBOM (`CR-E5`) | In-toto SLSA provenance + CycloneDX 1.6 installer SBOM attested and verified (`gh attestation verify` / `cosign verify-attestation`) | Open |
| Recovery hold (Dec 26 / UP-6.2) | Verified encrypted 6-component `.dlebackup` receipt confirmed; physical clean-VM Windows 11 restore drill meets RPO `24h` (`0` graceful) / RTO `30m` | Open |
| Clean install & lifecycle (`CP19-M`) | Per-machine install, Program Files launch, `/ready`, five Podman services, repair, upgrade, rollback, uninstall preserving user data | Open |
| Supervised first launch (`CHAT-QC-06`) | Verify installed bytes/SHA-256; test new and reopened chats, answer visibility, refusal reasons, trace links, scrollback, and live-provider runs | Open |
| Governance & accessibility (`CP19-M`) | Ten-layer, persona, refinement, effect receipt, egress-disabled loopback mock, keyboard/contrast/scaling/NVDA evidence | Open |
| Owner release decision | Kevin Herrera approves lifting `release_blocked` and `production_authorized: false` | Open |
