# DataLogicEngine maintenance and disaster-recovery plan

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ENG-007 |
| Title | Maintenance and disaster-recovery plan |
| Document version | v1.5.1 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | qualification_only |
| Audience | Owner/operator, platform and data engineering, support, security, quality, and recovery reviewers |
| Owner | Platform Operations |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Implemented coordinated backup/restore, migration, service lifecycle, support, and release controls |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Store, backup, restore, retention, migration, recovery, update, service, or support-policy change |
| Requirements and evidence | Product/data requirements, recovery implementation/tests, runbooks, and Phase 3/4/13/15 evidence |

## Purpose and qualification boundary

Define preventive maintenance, backup, recovery, rollback, and evidence needed
to restore the supported local-first Windows application without bypassing data
authority or security controls. Populated engineering drills passed, but signed
clean-machine restore, retained-data upgrade, supported-Windows protection/ACL,
object-store final selection, and independent recovery review remain open. The
2026-08-10 engineering install did verify one-time populated 0.1.1 adoption with
an immutable recovery copy and retained relational/graph/object counts; that is
not a clean-machine restore or full rollback qualification.

**December 26 hold.** The unsigned 4.5.0 Stage 4 installation passed file
verification. The [Windows installation record](../HANDOFF.md#windows-installation-evidence)
reports no verified coordinated encrypted backup in the standard recovery
locations. Treat recovery of the retained profile as unresolved. Keep the
application closed pending recovery readiness and Kevin's supervised first
launch. Do not use the retained profile for a drill. Paid model runs remain
blocked. Production/public release remains **NO-GO**.

## Recovery objectives

Approved operational targets (UP-6.2, ratified 2026-12-31 for the supported
Windows 11 local-first profile):

| Objective | Approved target | Scope & basis |
|---|---|---|
| **RPO (scheduled daily backup)** | **24 hours** | Daily encrypted, hash-verified 6-component `.dlebackup` archive stored off-device or on a separate protected volume |
| **RPO (graceful coordinated backup)** | **`0` committed transactions** | Quiesced `exclusive_operation("backup")` snapshot after writer drain across all six components |
| **RTO** | **30 minutes** | Clean-root isolated restore and cross-store verification via `scripts/restore_managed_backup.py` on supported Windows 11 hardware |

**Qualification boundary:** Meeting these numeric targets on a physical clean
Windows 11 VM with a signed 4.6.0 installer and retained-data drill remains
open. Automated verification in `tests/storage/test_restore_managed_backup.py`
exercises isolated `tmp_path` fixtures only and does not clear the December 26
hold above. The minimum invariant remains consistent restoration of every
required authority and cross-store reference without secret exposure, silent
data loss, or false readiness.

## Protected recovery set

The coordinated set includes PostgreSQL, required Redis durable/coordination
state where specified, Neo4j, ChromaDB, app-owned S3-compatible object store objects/namespaces, Unified/Truth
memory and approved local records, installation/product/schema identity,
migration ledgers, and manifests/references required to reconcile sessions,
traces, knowledge, simulations, gateway jobs, MCP state, and audit.

Provider/internal-service/connector credentials, installation/signing secrets,
certificate private keys, logs, environment/settings files, and backup recovery
passphrases are excluded or handled only through their separately approved
protected recovery mechanism.

## Preventive maintenance

- Review readiness, service identity, migrations, queues/jobs, partial operations,
  disk margin, resource trends, and recent lifecycle/failure events.
- Verify backup age, encryption, manifest/hash, retention, off-device custody,
  and most recent restore drill.
- Review provider/model manifest, budgets, key age/test, connector fingerprint/
  consent, client keys/scopes, firewall/private-gateway disabled state, and
  external-telemetry-disabled state.
- Reconcile ingestion object/graph/vector revisions, memory integrity, simulation
  artifacts, gateway/MCP large-result references, deletion remnants, and exports.
- Review current dependency/security findings, Windows/service support,
  certificates, signing/update authority, and available disk for logs/support.
  Historical alert 389 was fixed and the NLTK path was removed; reassess the
  exact release artifact against current advisories before release.
- Apply only approved signed maintenance releases after impact analysis, backup,
  compatibility review, and rollback preparation.

## Backup procedure

1. Confirm the application identity, product/schema versions, required service
   readiness, active migrations, and available destination space.
2. Quiesce or consistently snapshot required operations through the coordinated
   backup command; do not copy live store directories independently.
3. Enter the recovery passphrase interactively. The application must not persist
   or log it.
4. Generate the encrypted archive and signed/hash-verified manifest.
5. Verify every required store/object/reference, archive size/hash, encryption,
   exclusions, and completion state.
6. Record backup ID, source installation/version, time, retention/expiry, storage
   location, custodian, verification result, and next restore-test date.
7. Protect the backup and passphrase separately and test restore on an isolated
   supported machine/root according to policy.

Identify the source data plane from the backup record. Both managed and
[legacy backups](../backend/routes/storage_routes.py) use passphrase-encrypted
`.dlebackup` archives, but their manifests differ. The extension alone cannot
establish managed restore compatibility. Protect older unencrypted legacy ZIP
files as plaintext and arrange a verified encrypted replacement.

Create a verified backup before upgrade, repair, rollback, destructive migration,
bulk deletion, object-store migration, or incident remediation.

### Check a managed backup receipt

Use the protected receipt from the original [managed backup](../backend/storage/managed_backup.py).
Match the source installation, version, date and `backup_id`. Expect
`component_count` of 6, with `encrypted` and `integrity_verified` both true.
If the receipt is missing or incomplete, stop and ask the recovery owner to
establish provenance.

For an existing offline copy, enter its full local path without quotes in
PowerShell. This reads the file without decrypting or extracting it.

```powershell
$archivePath = Read-Host 'Full path to the local backup copy'
& {
    $archive = Get-Item -LiteralPath $archivePath -ErrorAction Stop
    $digest = Get-FileHash -LiteralPath $archive.FullName -Algorithm SHA256 -ErrorAction Stop
    [pscustomobject]@{ size_bytes = $archive.Length; sha256 = $digest.Hash }
}
```

Compare `size_bytes` and every digit of `sha256` with the original receipt,
ignoring hex letter case. Stop on a read error or either mismatch. Preserve
the copy and obtain a separately verified one. A match confirms the bytes of
the copy. Passphrase validity and recoverability still require a drill.

## Restore procedure

Use this procedure for a separately authorized **isolated managed recovery
drill**. The [offline entry point](../scripts/restore_managed_backup.py)
changes the target directory. Never provide the live root, retained profile
or backup directory as the drill target.

1. Name the recovery owner and record the drill start time, last known good
   record, source versions and expected counts for the test data. Preserve
   the original root and redacted lifecycle evidence.
2. Select a fresh path on an isolated, protected volume. Verify available
   space, ACLs, service identity, product and schema compatibility, and
   recovery-secret custody. Confirm the desktop and its services are stopped
   on the drill machine. Leave clients, connectors and providers disconnected.
3. Have the recovery operator use the verified archive and drill path as the
   two arguments to the offline entry point, with the `qualification` profile
   and matching service lock. Supply the passphrase only at the protected
   prompt. Stop if the terminal cannot hide input.
4. Inspect the result. Expect `status` of `restored`, the original `backup_id`,
   the intended `restored_root` and a new `installation_id`. Record any
   `prior_root` privately. The operation has already switched the target.
   `activation` of `restart_application` identifies a pending restart. Do not
   switch roots again or start the application without launch approval.
5. Require a `pass` in each entry of `component_checks` for `postgresql`,
   `redis`, `neo4j`, `chroma`, `minio` and `retained`. Here `minio` is the
   archive's object-store key. Check `cross_store.status` for `pass` and
   reconcile `outstanding_work` before permitting retries.
6. After separate approval for offline startup, check readiness, service
   identities, ACLs, migration versions, required buckets and secret exclusions.
   Compare the expected test counts and follow a known ingestion record to
   its object, graph and vector revisions. Verify a session and its trace,
   simulation artifacts, gateway jobs, MCP state, exports and deletion records.
   Stop on missing references, partial migrations or unexplained differences.
7. Record the recovered point, elapsed time, losses, unresolved work and
   reviewer decision. Retain any prior root through the rollback window.
   Reconnection and production use require separate approval.

The [managed verifier](../backend/storage/managed_restore.py) checks the set
of components and their restore results. A passing result still requires the
record-level comparisons in step 6. The [coordinated restore tests](../tests/storage/test_coordinated_backup_restore.py),
[offline drill tests](../tests/storage/test_managed_restore_offline.py), and
[managed restore CLI tests](../tests/storage/test_restore_managed_backup.py)
use isolated `tmp_path` fixtures. Installed clean-VM Windows 11 acceptance and
the December 26 hold remain open.

## Failure and rollback

Stop on the first failed check. Keep the target offline. Preserve the archive,
all remaining roots, any recovery marker and redacted evidence. Record the
backup ID, time, failed step and safe error code.

| Observation | Next safe action |
|---|---|
| `restore_target_application_running` or `restore_target_identity_invalid` | Confirm the intended drill path and owner. Use normal shutdown for a known running instance. Never remove a lock or edit identity files to proceed. |
| `portable_backup_authentication_failed` | Recheck the copy against the original receipt. Ask the custodian to verify passphrase selection privately. The error alone cannot distinguish damage from a wrong secret. |
| `backup_restore_incompatible` | Verify the supported source version and migration path. Keep the archive intact. |
| `backup_restore_verification_failed` with a component name, or `backup_cross_store_verification_failed` | Record the failed component and preserve the evidence. Reject partial recovery. |
| `backup_post_restore_validation_failed` or `restore_recovery_required` | Have the recovery owner verify the prior root and any interrupted switch before another attempt. Never clear the marker or rename directories manually. |

Resume only after the recovery owner verifies the compatible root and
authorizes a rollback or a fresh isolated drill. Never point an older binary
at a newer unsupported store or copy individual store directories into place.

## Scenario coverage

Recovery qualification covers corrupt/incomplete backup, wrong passphrase,
manifest/hash mismatch, disk-full/interruption, service unavailable, partial
store restore, incompatible product/schema, lost credential reference, ACL or
protected-volume failure, foreign service identity, object/graph/vector drift,
interrupted migration/update, deleted active data with retained backup, provider
offline, gateway/MCP job interruption, and rollback/retry without duplicate
provider/tool effects.

### Automated isolated DR chaos drills (UP-7.5)

`tests/storage/test_restore_managed_backup.py` exercises four deterministic
chaos scenarios against isolated `tmp_path` fixtures (never touching the live
or retained December 26 profile):

- **Kill mid-backup:** export abort (`RuntimeError` and `KeyboardInterrupt`)
  leaves zero `.dlebackup` archives and zero `.dle-backup-*` staging folders.
- **Corrupt manifest:** malformed `manifest.json` or altered metadata with a
  stale HMAC fails closed with `backup_manifest_invalid` /
  `backup_manifest_signature_invalid` before touching the target root.
- **Tampered archive:** bit-flipped ciphertext/tag, truncated file, and invalid
  archive header magic all fail closed without activating a restore.
- **Interrupted restore:** a pending `.restore-pending` marker blocks new
  restores (`restore_recovery_required`), and
  `scripts/restore_managed_backup.py --recover-pending` restores the prior root
  idempotently.

## Supply-chain verification before rebuild recovery (SLSA L3)

When disaster recovery requires rebuilding or downloading a replacement
installer artifact after compromise or host loss, verify supply-chain integrity
before restoring customer data (see [`docs/RELEASE_SIGNING.md`](RELEASE_SIGNING.md)):

1. **SLSA L3 provenance verification (gate open until `HD-5` / `CR-E4` enrollment):**
   ```powershell
   gh attestation verify "DataLogicEngine Setup 4.6.0.exe" --repo kherrera6219/DataLogicEngine
   cosign verify-attestation --type slsaprovenance "DataLogicEngine Setup 4.6.0.exe"
   ```
2. **3/3 reproducible-build verification gate (open, not yet executed):** confirm
   three independent clean builds from the same pinned commit match in
   `scripts/compare_release_content_inventories.py` and SHA-256 payload digests
   (excluding Authenticode signature/timestamp overlays) before lifting
   `qualification_only`.

## Disaster and security events

For suspected compromise, isolate external/provider/client/connector paths,
preserve approved evidence, rotate/revoke keys and certificates, use a backup
known to predate compromise only after security review, and validate that the
restored root does not contain the original persistence mechanism. Security
recovery requires independent review before reconnecting external paths.

## Data deletion and retirement

Deletion reconciles active required stores and reports partial failure. Backups,
exports, snapshots, and immutable media follow their approved retention and may
outlive active deletion. At end of retention, remove them through the storage-
appropriate process and record the result. Secure erasure is not guaranteed on
every SSD, VM snapshot, or external system.

Product retirement includes final owner export/backup choice, client/connector/
provider key revocation, update/feed shutdown, active-data deletion, backup
expiry, documentation/evidence preservation, and supported-version disclosure.

## Acceptance record

The final record binds source commit, signed installer hash/signature, Windows/
hardware profile, data size, service/object implementation and versions,
product/schema versions, backup hash/manifest, scenarios, achieved RPO/RTO,
failures/retests, remnant scan, reviewers, and owner approval. Until accepted,
the recovery plan remains `qualification_only` and production is **NO-GO**.
