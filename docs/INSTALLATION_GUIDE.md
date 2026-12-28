# DataLogicEngine installation and lifecycle guide

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-USER-002 |
| Title | Installation and lifecycle guide |
| Document version | v1.6.2 |
| Last updated | 2026-12-27 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | qualification_only |
| Audience | Supported users, evaluators, desktop administrators, and release reviewers |
| Owner | Platform Operations |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | NSIS packaging controls, Windows runtime implementation, release trust policy, and installed qualification plan |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Installer, signing, prerequisite, lifecycle, data-location, update, or supported-Windows change |
| Requirements and evidence | Product requirements, release manifest, installer verification, Phase 15 evidence, and lifecycle acceptance |

## Current distribution status

**Version boundary.** Commands naming a 4.5.0 installer below are historical.
For 4.6.0 use only a separately verified candidate with matching source,
signature status and SHA-256. A version number alone is insufficient.

**Engineering evaluation only.** DataLogicEngine 4.6.0 remains
[release-blocked](RELEASE_READINESS_RECORD.md#current-decision). The
[December 26 handoff](../HANDOFF.md#windows-installation-evidence) records an
unsigned Stage 4 installation on the engineering workstation. All 5,165
expected files matched its workflow inventory. First launch, migration,
retained data and provider behavior still require acceptance.

| Your situation | Next step |
|---|---|
| You want to see how an answer is reviewed | [Inspect a recorded answer](USER_GUIDE.md#review-your-first-governed-answer) with the application closed. |
| You have a Stage 4 setup file | [Identify the Windows build](#identify-the-windows-build) before considering any action. |
| The candidate is already installed | [Prepare for supervised first use](#prepare-for-supervised-first-use). Resume from the existing installation. |
| You need a production installer | Wait for a signed artifact and an approved [release record](RELEASE_READINESS_RECORD.md#current-decision). |

### Identify the Windows build

Check the [4.6.0 build record](../reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json)
and the [contract index](generated/PRODUCTION_CONTRACT_INDEX.md#product-and-installer).
The engineering package came from `b700ecff`. From the review worktree,
use PowerShell to compare the file without launching it.

```powershell
$installer = 'dist/PR90-b700ecff/installer/DataLogicEngine Setup 4.6.0.exe'
$expected = 'a0bff46133075ab10ed839f1daa801090421029f478b30a90e021d6d23719cf8'
$actual = Get-FileHash -LiteralPath $installer -Algorithm SHA256 -ErrorAction Stop
if ($actual.Hash -ne $expected) { throw 'Installer hash mismatch. Stop here.' }
$actual.Hash
```

All 5,207 extracted files matched the unpacked build. The installer is unsigned.
A matching digest establishes identity only. Leave the installer closed.

#### Historical Stage 4 identification

Several builds share the same filename and displayed version. The Stage 4
candidate came from the [Windows workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51918823943)
at source revision `16d1fc60`. On the engineering workstation, run this
read-only check in PowerShell from the repository root.

```powershell
$installer = 'dist\Stage4-c80ad831\installer\DataLogicEngine Setup 4.5.0.exe'
$expected = '3dea4f85788f727594ca0e141cf0ee63c97327992389180ee89a4a130682b394'
$actual = Get-FileHash -LiteralPath $installer -Algorithm SHA256 -ErrorAction Stop
if ($actual.Hash -ne $expected) { throw 'Installer hash mismatch. Stop here.' }
$actual.Hash
```

The output must match the expected SHA-256, ignoring case. Stop if the file
is missing or differs. The same-named setup in the repository root predates
Stage 4. A matching digest establishes the file's identity. Leave the
installer closed.

### Prepare for supervised first use

1. Review the [current checkpoint](../TODO.md#december-26-checkpoint).
   Keep the candidate closed until the owner confirms a verified encrypted
   recovery point for the retained profile and is present for launch.
   Follow the [backup procedure](MAINTENANCE_DISASTER_RECOVERY.md#backup-procedure).
2. Record the Windows build, setup digest and source revision in the
   qualification record. Keep passphrases, credentials and user content
   out of the record.
3. Once authorized, use the [first-run workflow](USER_GUIDE.md#first-run-workflow)
   to check startup and retained data. Stop on an unexpected profile,
   migration error or failed readiness check. Record the safe error code and
   consult [troubleshooting](TROUBLESHOOTING_SUPPORT_GUIDE.md#common-problems).

<details>
<summary>Earlier engineering builds and their setup digests</summary>

The December 17 engineering candidate is `DataLogicEngine Setup 4.5.0.exe`
(369,437,123 bytes; SHA-256
`4bc12229e20635117f87a2f8928bbdc152d62da7b1fe1a416f4a93be8a69ee6e`), built on
2026-12-17 from source commit `91b63db70d525ba1211a52eceecabc7c4b4e273e`. It is
unsigned. No packaged-payload, portable, installed-mode, provider-chat,
upgrade, repair, uninstall, or retained-data acceptance is recorded for it.

A later local rebuild with the same file name (369,447,123 bytes; SHA-256
`707d68e6798e84fcbef533f3caa8f2e8a574ecda557472ac703ee5c2325419ac`, built
2026-12-19) has no recorded source commit. It is a different artifact, and no
result transfers between the two.

The previous `DataLogicEngine Setup 4.4.6.exe` (350,186,546 bytes; SHA-256
`303148bf4f559937d1a49a8cd98c353e42d36e6c2f7b96bdd13a3a5d4f9b763e`, clean
source commit `0f0d51d1`) and the older 4.4.3 Program Files loopback
observation are historical evidence for different artifacts. Their results do
not transfer to the 4.5.0 installer.

The earlier frozen candidate stopped safely at
`at_rest_protection_not_ready`; that result remains historical negative evidence
and is not the outcome of the current installed candidate.

</details>

The production procedure below becomes authoritative only when the release
record names the exact signed installer, SHA-256, publisher, timestamp, source
commit, supported Windows matrix, and accepted lifecycle evidence.

## Supported target

The approved target is Windows 11 x64 on a user-controlled desktop or Windows
VM. The installed application uses Electron, a loopback backend, and app-owned
PostgreSQL, Redis, Neo4j, ChromaDB, and S3-compatible object-store
services. Public cloud/SaaS,
macOS, Linux, mobile, and public-internet gateway deployments are unsupported.

The final release must document required disk, memory, CPU, virtualization,
rootless Podman/WSL2, protected-volume, elevation, and network prerequisites from
the signed installed qualification. Those hardware and delivery values are not
yet ratified and must not be guessed from development machines.

## Before installation

1. Obtain the installer only from the release location named in the approved
   release-readiness record.
2. Confirm the filename matches the exact approved release-readiness record; the current unsigned `DataLogicEngine Setup 4.5.0.exe` is engineering-only.
3. Confirm the published SHA-256 matches the installer.
4. Open Windows file properties and verify a valid signature from the approved
   publisher, a trusted chain, a valid timestamp, and no revocation failure.
5. Confirm the Windows build, available resources, protected data volume, and
   virtualization prerequisites are in the signed release support matrix.
6. Back up any existing DataLogicEngine data before repair, upgrade, rollback,
   or uninstall.
7. Close other DataLogicEngine processes. Do not remove a live runtime lock or
   stop a foreign process merely because it occupies a preferred port.

If any identity, signature, hash, prerequisite, or backup check fails, stop and
follow the troubleshooting guide. Do not bypass readiness or trust controls.

## Clean installation

1. Run the exact signed installer named by the release-readiness record as the Windows user who will own the
   installation.
2. Review the publisher and version displayed by Windows before continuing.
3. Select only an approved protected local data location when prompted.
4. Allow only the documented app-owned service and firewall changes. The normal
   desktop profile remains loopback-only.
5. Complete installation and launch DataLogicEngine from the installed shortcut.
6. Wait for readiness. A live backend is not necessarily ready; the desktop must
   show a safe blocker if required services, identities, migrations, storage
   protection, or policies do not pass.
7. Open Settings and Diagnostics and confirm the approved release version, runtime identity,
   required service state, external telemetry disabled, and update state.
8. Configure one supported provider only after reviewing the privacy/AI notice.
   A stored key is not `available` until its bounded live test passes.

These steps require completion of the signed CP15-A lifecycle matrix before they
may be described as production-validated.

## First-use acceptance

For the installed Stage 4 workstation, follow the [supervised checks](#prepare-for-supervised-first-use).
The following checks apply to an authorized clean-install qualification.
Provider calls require separate approval.

1. Dashboard opens without bypassing a readiness failure.
2. Settings shows truthful provider and storage states.
3. A governed chat request returns a stable run/trace ID or an explicit blocked,
   failed, cancelled, unavailable, or offline outcome.
4. Runs/Trace Explorer displays only executed stages and reports absent metrics
   as `not measured`.
5. Diagnostics can preview a content-free support bundle without uploading it.
6. Privacy controls identify local data, provider egress, exports, and supported
   deletion actions.
7. Restart, reboot, sleep/resume, and provider-offline behavior match the release
   acceptance record.

## Repair

Use repair only with the exact signed installer version named by the release
record. Create and verify an encrypted coordinated backup first. Repair must
preserve installation identity and retained data unless the UI explicitly states
otherwise, restore only approved binaries/configuration, rerun readiness and
migrations, and leave unrelated applications and ports untouched. Record the
repair log and rerun the first-use acceptance steps.

Repair behavior remains an open installed qualification gate for 4.5.0.

## Upgrade

1. Read the release notes and supported upgrade matrix.
2. Create an encrypted coordinated backup and verify its manifest.
3. Confirm the new installer signature, version, and hash.
4. Close the application and run the approved installer.
5. Allow the startup coordinator to apply versioned per-store migrations before
   readiness; never use automatic schema creation as a production shortcut.
6. Verify retained sessions, traces, provider settings, knowledge, graph/vector/
   object consistency, client keys/jobs, connector consent, backup, and deletion.
7. Retain the pre-upgrade backup until the acceptance window closes.

The populated 0.1.1-to-4.3.0 adoption passed on this engineering workstation.
Clean signed upgrade, interruption, rollback, wider populated-store, and
supported-Windows acceptance remain open gates.

## Rollback

Rollback is permitted only when the release matrix names a supported target and
the retained data/schema version is compatible. Stop the app, preserve failure
evidence, verify the prior signed installer and backup, restore into an isolated
root, verify integrity and schema compatibility, then atomically activate the
approved root. Never point an older binary at a newer unsupported populated
store or manually copy partial database directories.

Rollback and interrupted-update recovery remain open installed gates.

## Uninstall and data choice

Before uninstalling, export any approved records and create a verified backup if
retention is required. Use Windows Installed Apps or the signed installer's
documented uninstall entry. The final release must present an explicit choice:

- retain app-owned data for a later reinstall or recovery; or
- delete app-owned active data through the coordinated deletion path.

Deletion must reconcile PostgreSQL, Redis, Neo4j, ChromaDB, object storage,
memory/local records, and logs and must report a partial failure. Exported files,
backups, VM snapshots, and immutable media may remain outside the uninstall and
must be handled separately. Secure erasure cannot be guaranteed for every SSD,
snapshot, or retained backup.

The exact silent uninstall syntax, exit codes, data-choice behavior, remnant scan,
and reinstall result remain CP15-A qualification gates.

## Updates

Automatic update is disabled. Environment variables cannot override the release
trust policy. It may be enabled only after production authorization proves signed
metadata, publisher identity, downgrade/replay rejection, staged activation,
offline behavior, and interrupted-update rollback. Until then, use only the
owner-approved signed installer procedure.

## Installation failures

Do not weaken a failing gate. Record the product version, installer hash/signature,
Windows build, lifecycle action, time, safe error code, and whether data changed.
Then use `docs/TROUBLESHOOTING_SUPPORT_GUIDE.md`. Security or signature concerns
must follow `SECURITY.md`, not a public issue.

## Development builds

Python, Node.js, source checkouts, unsigned builds, Docker-compatible checks, and
the development launch scripts belong to `docs/DEVELOPER_GUIDE.md`. They are not
end-user installation requirements and are not production release evidence.
