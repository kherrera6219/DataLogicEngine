# Deployment disaster-recovery pointer

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-03-011 |
| Title | Deployment disaster-recovery pointer |
| Document version | v1.1.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Operations |
| Audience | Owner/operator, platform and data engineering, support, and recovery reviewers |

This file is a deployment-directory pointer only. Canonical backup, restore,
rollback, and qualification procedures live in
[`docs/MAINTENANCE_DISASTER_RECOVERY.md`](../docs/MAINTENANCE_DISASTER_RECOVERY.md)
(`DLE-ENG-007`).

## Active December 26 hold

Product version **4.6.0** remains `release_blocked` and production/public
recovery remains **NO-GO**. Per the canonical plan (`DLE-ENG-007`) and the
[Windows installation record](../HANDOFF.md#windows-installation-evidence):

- The unsigned 4.5.0 Stage 4 installation passed file verification, but no
  verified coordinated encrypted backup exists in the standard recovery
  locations.
- Recovery of the retained profile is unresolved. Keep the application closed
  pending recovery readiness and Kevin's supervised first launch.
- Do not use the retained profile for a recovery drill. Paid model runs remain
  blocked.
- Signed clean-machine restore, retained-data upgrade, supported-Windows
  protection/ACL checks, object-store final selection, and independent recovery
  review remain open.

## Approved recovery objectives (UP-6.2)

- **RPO:** **24 hours** (daily encrypted 6-component `.dlebackup`); **`0` committed transactions** lost on a graceful quiesced coordinated backup.
- **RTO:** **30 minutes** (clean-root restore-to-ready target via `scripts/restore_managed_backup.py` on supported Windows 11 hardware).
- **Hold status:** Automated fixture tests (`tests/storage/test_restore_managed_backup.py`) pass against isolated `tmp_path` roots only; the **December 26 hold** remains open pending a physical clean-VM Windows 11 drill against a verified backup receipt.

## Planned recovery boundary

DataLogicEngine's designed recovery model (held pending qualification and
clean-machine restore drills) is an offline, all-store operation producing a
single AES-256-GCM encrypted `.dlebackup` archive containing six coordinated
components under one signed manifest:

1. PostgreSQL
2. Redis durable state
3. Neo4j
4. ChromaDB
5. App-owned S3-compatible object store
6. Approved retained configuration/JSON components

Per-store copies are not a supported recovery set.

## Where to go for procedures

- **Backup, receipt verification, isolated restore drill, and rollback:**
  [`docs/MAINTENANCE_DISASTER_RECOVERY.md`](../docs/MAINTENANCE_DISASTER_RECOVERY.md) (`DLE-ENG-007`)
- **Offline isolated drill entry point:**
  [`scripts/restore_managed_backup.py`](../scripts/restore_managed_backup.py)
  (use only with a separately authorized isolated drill root, never the live
  root or retained profile)
- **Operational readiness and incident handling:**
  [`docs/ADMINISTRATOR_OPERATIONS_GUIDE.md`](../docs/ADMINISTRATOR_OPERATIONS_GUIDE.md) (`DLE-USER-003`)
