# DataLogicEngine administrator and operations guide

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-USER-003 |
| Title | Administrator and operations guide |
| Document version | v1.5.1 |
| Last updated | 2026-12-27 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | qualification_only |
| Audience | Single owner/operator, Windows administrators, support engineers, and release reviewers |
| Owner | Platform Operations |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Implemented runtime supervision, data lifecycle, gateway, diagnostics, and operational controls |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Service, readiness, migration, backup, recovery, gateway, connector, diagnostics, or incident-control change |
| Requirements and evidence | Product requirements, architecture, runbook sources, tests, and installed qualification evidence |

## Production preflight and recovery

1. In the intended launch environment run `python scripts/validate_production_config.py`.
   The command reads declarations from that process only. It does not open
   the vault or contact a service. A nonzero exit blocks that configuration.
   Even an accepted declaration requires live startup and installed checks.
2. Require the complete five-service manifest. Check the profile, effective
   cookie protection, trusted origins, timeout values and secret source.
   Use the packaged handoff on the desktop. Keep loopback HTTP isolated
   on the owner host. The same-host gateway profile requires approved HTTPS
   origins and secure cookies. Avoid plaintext overrides, including copied
   environment files. Keep experimental audit settings visible in the
   incident record without asserting a verified egress boundary.
3. If the vault cannot be read, stop dependent work and preserve the exact
   encrypted bytes with restricted access. Have the owner verify the Windows
   identity and recover the matching key and application state on an
   isolated host. Never overwrite the original or generate a replacement
   to make startup succeed. Rotation requires a verified recovery point,
   a controlled migration, a read-back test and a recorded rollback plan.
4. When an operation returns 429 `OWNER_BUSY`, keep navigation available.
   Honor `Retry-After` and retain any idempotency key. Per app, the owner has
   two model slots, one media slot, two connector slots and one export slot.
   Queued jobs have a separate admission limit. Do not infer host capacity
   or safe multi-process scaling from these conservative limits.
5. Refuse new writes when a mandatory store or the shutdown drain is
   unhealthy. Preserve a failed-stop receipt, request ID, component, time
   and safe reason. Confirm no dependent writer remains before backup.
   After recovery, compare readiness, queue depth, pending cleanup receipts
   and restored relationships. Do not replay provider work automatically.

For a local incident, record the start time, owner acknowledgement,
affected operation, dependency and next check. Escalate lost records,
unreadable keys, unauthorized disclosure or unknown integrity immediately.
Treat insufficient latency observations as unknown. Capture a fresh sample
before clearing a warning. Close the event only with evidence of service
recovery, an audit review and disposition of pending work. Use a consented
local preview before any support export. No automatic outbound reporting
is authorized.

## Operating boundary

**December 26 hold.** The unsigned Stage 4 build of 4.5.0 passed installed
file verification. Keep it closed until Kevin supervises first launch and
the [recovery prerequisites](../TODO.md#december-26-checkpoint) are met.
Paid model runs remain blocked. Match the installer SHA-256 to the
[installation record](../HANDOFF.md#windows-installation-evidence) before
using any observations from another session. Installed acceptance is open.
Production/public release remains **NO-GO**.

DataLogicEngine 4.6.0 is a single-owner local-first Windows application. The
normal desktop profile binds the backend and internal services to installation-
specific local boundaries. The application owns PostgreSQL, Redis, Neo4j,
ChromaDB, and app-owned S3-compatible object-store production responsibilities; externally managed databases
and public web/SaaS operation are outside the approved contract.

This guide describes the intended production operating model, but the signed
installed lifecycle, service, provider, failure/recovery, soak, accessibility,
and pilot matrices remain open. Use it for controlled qualification until the
release-readiness record promotes the exact signed artifact.

## Responsibility model

| Responsibility | Owner |
|---|---|
| Windows endpoint/VM, account, disk, encryption, updates, and endpoint security | Customer/owner operator |
| Provider accounts, keys, billing, regional settings, and provider retention | Customer/owner operator |
| Local application data, backup schedule, restore drills, retention, and exports | Customer/owner operator |
| Application binaries, migrations, manifests, and supported procedures | DataLogicEngine release authority |
| Client keys, connector consent, scopes, firewall, and private gateway approval | Customer/owner operator |
| Production go/no-go and accepted residual risks | Product owner/release authority |

## Startup and readiness

The installed desktop owns process construction, installation identity, runtime
root and ACL checks, exclusive lock, configuration, service supervision,
migrations, routes/workers, readiness, lifecycle events, and shutdown. Do not
start backend modules by importing `app.py` or replace installed startup with a
development script.

### Read a monitoring snapshot

Use this procedure only in an authorized, already running session. Check at
startup, after resume or maintenance, and when an operation stops progressing.

1. Open **Tools > Diagnostics** as the owner. In **Runtime**, record the time
   with zone, **Phase**, **Ready**, **Requests**, **In progress** and
   **Correlation ID**. Keep the affected job or run ID separately.
2. Compare **Local services** with the [required services](#required-services).
   Treat a missing service list or unknown state as unresolved. An open port
   cannot establish which installation owns the listener.
3. Check **Privacy boundary**. Expect external telemetry **Disabled**, user
   content and generic reports **Excluded**. On a mismatch, stop sharing and
   follow [incident response](#incident-response).
4. Select **Refresh diagnostics** after the lifecycle event completes. Compare
   both snapshots. Request counts alone cannot confirm that a particular job
   finished. Check its recorded outcome before any retry.

When reviewing local HTTP evidence, use the status **and** the response body.
Keep service ports private. The following interpretations come from the
[runtime routes](../app.py) and [HTTP contract tests](../tests/unit/test_runtime_http_contract.py).

| Observation | Operator action |
|---|---|
| `/live` returns 200 and `live` | The process answered. Check readiness before allowing work. |
| `/ready` returns 503 and `not_ready` | Pause new work. Record the safe blocker codes and correlation ID. Check for a suspend or maintenance event before attempting repair. |
| `/health` returns 200 and `degraded`, or returns 503 | Inspect the affected checks and service state. Hold work that depends on the affected service. |
| `/ready` returns 200 and `ready` | Confirm service identity and the required operation in authenticated `/api/v1/system/capabilities`. Readiness alone gives no release or provider approval. |

If diagnostics are unavailable, readiness remains blocked, or the observations
disagree, preserve both snapshots and follow [startup triage](TROUBLESHOOTING_SUPPORT_GUIDE.md#the-app-is-live-but-not-ready).
Never bypass identity, schema, volume protection, ACL or release checks.

## Required services

| Service | Production responsibility | Failure behavior |
|---|---|---|
| PostgreSQL | Relational authority for identity, configuration, jobs, traces, consent, audit, and lifecycle state | Not ready; no SQLite substitution |
| Redis | Session/cache, rate/concurrency, content-free coordination, queue, stream, and cancellation | Not ready; no silent memory substitute |
| Neo4j | Durable graph authority | Degraded/not ready according to required capability; no fabricated graph result |
| ChromaDB | Vector storage and semantic retrieval | Required retrieval capability fails closed |
| app-owned S3-compatible object store | App-owned S3-compatible objects and required buckets | Required artifact path fails closed; no filesystem production fallback |

ADR-0010 selects SeaweedFS 4.40-dle.1 as the implementation for rebuilt
installed qualification. It is not production-authorized until the installed
independent gates pass. Internal database, object, supervisor, and diagnostic
ports must not be exposed to client machines.

## Provider operations

An owner-requested candidate adds an opt-in fallback for desktop chat to an
already configured second provider: Google when the first provider is OpenAI or
Anthropic, and OpenAI when the first is Google. Each attempt remains subject
to the request, session, token, time, and spending controls. The second provider
may receive the question and selected context, so review both providers' data
handling and billing before enabling it. Installed fallback acceptance is open;
see `audits/CHAT_PROVIDER_EXPERIENCE_2026-11-02.md`.

The supported providers are OpenAI, Google and Anthropic, each with the
current models listed in `config/provider_manifest.v1.json`; Google Gemini is
the default, and the owner picks the provider and model in AI Model Controls.
Anthropic adds `api.anthropic.com` (or `ANTHROPIC_BASE_URL`) as a model
endpoint origin under the same egress guard. The owner saves credentials
through Settings > AI Models or the approved protected source. The renderer and
gateway clients never receive plaintext provider credentials. A key may be
`stored` but is not `available` until a bounded live test succeeds.

Before enabling provider-backed use, complete these qualification steps.

1. Review the provider contract, data categories, region, retention and billing.
2. Configure call, token, spend, retry and timeout controls.
3. Obtain separate approval for a live test and its cost. While the hold is in
   force, stop here. After approval, verify the exact provider and model in the
   bounded test result.
4. Inspect the content-free local usage and egress ledger.
5. Use controlled fixtures to check unavailable providers, invalid keys, rate
   limits, quota, timeout and cancellation without duplicate spend.

Unknown price remains unknown. The application does not centrally manage the
owner's provider bill.

### Reading the effective egress configuration

The owner can read which model origins the egress guard permits without reading
source. Both forms are read-only, make no network request, and never include API
keys or raw endpoint text:

- `GET /api/v1/admin/gateway/egress-configuration` on a running instance, with
  an owner session. It reflects that process's environment and active provider
  records at the time of the request.
- `--print-egress-configuration` on the backend executable, or
  `python -m backend.egress_configuration_cli` from source. It reads the same
  provider records without starting the runtime, so the local database must be
  reachable; otherwise it exits with status 2 and prints no report. It reflects
  the command's own environment, which may differ from the running instance.

The report lists `allowed_model_origins` (scheme, host and port only), each
configured model endpoint with whether the guard permits it and a fixed denial
reason when it does not, the `DLE_EXPERIMENTAL_AIR_GAP` state, and the
`DLE_EXPERIMENTAL_EGRESS_AUDIT` state. The default policy is deny: an empty
origin list means no model egress. Both settings are experimental. The report
covers model HTTP clients only; loopback-only application services and MCP
connector processes have separate controls. It describes configuration; it is
not observation of network traffic or an egress attestation (CR-B5).

## Backup

Use only the coordinated backup operation. It shall quiesce or consistently
capture required stores, encrypt payloads with the user-supplied recovery
passphrase, create a signed or hash-verified manifest, and exclude environment
files, provider/internal credentials, logs, and key material.

For every backup, record the product/schema versions, installation identity,
artifact path, size, hash, manifest verification, passphrase custodian, retention
class, and restore-test status. Never store the recovery passphrase in the app,
bundle, log, issue, or repository.

Create and verify a backup before upgrade, repair, rollback, destructive
migration, bulk deletion, or object-store migration.

## Restore and disaster recovery

Preserve the current root and redacted incident evidence. Have the recovery
owner [check the managed backup receipt](MAINTENANCE_DISASTER_RECOVERY.md#check-a-managed-backup-receipt)
before scheduling an [isolated restore](MAINTENANCE_DISASTER_RECOVERY.md#restore-procedure).
The managed restore operation switches the drill target itself. Do not move
directories manually. Keep clients, connectors and providers disconnected
until the owner accepts the local checks and separately authorizes reconnection.

A signed clean-machine restore, retained-data upgrade, and independent recovery
review remain release gates.

## Retention and deletion

Define owner-approved retention for sessions/messages, traces/audit, ingestion
sources and chunks, simulation artifacts, MCP results, gateway jobs/results,
usage metadata, logs, support bundles, exports, and backups. Provider and
connector copies follow their external contracts.

Use the canonical deletion operation. Success requires reconciliation across all
applicable PostgreSQL, Redis, Neo4j, ChromaDB, app-owned S3-compatible object store, memory/local, and log
surfaces. A partial failure must be visible and repairable. Non-PII audit
tombstones and time-bounded backup remnants may remain only with a documented
basis. Exported files and snapshots are separate operator responsibilities.

## Diagnostics, logs, and support bundles

Diagnostics is authenticated and content-free. It may show safe runtime,
service, request, logging, resource, configuration-shape, and telemetry state,
but not provider credentials, authorization headers, prompts, documents,
provider payloads, request/response bodies, or decrypted backups.

Support bundles require owner preview and confirmation. Verify the preview
inventory and fingerprint, generate locally, confirm the SHA-256 sidecar, and
encrypt before approved sharing. The app does not upload a bundle. External
telemetry and crash-reporting egress are not approved product behavior and
must remain disabled; a DSN or other setting does not authorize egress.

### Verifying the audit log

Run `DataLogic_Backend.exe --verify-audit-log` from the installed backend
folder (in development,
`python main.py --verify-audit-log`). It reads every audit day under the
configured log directory, recomputes each record's SHA-256 hash, and, when the
immutable replica is enabled, verifies the replica's HMAC-SHA-256 chain and
checks that every record appears in it. Exit code 0 means verified and prints a
JSON summary. Exit code 1 means a broken link and prints the file, line, event
ID, and reason, such as `event_hash_mismatch` or `previous_hash_mismatch`.
Exit code 2 means the log could not be opened. The same verification runs
whenever the app reads audit events, including the compliance CSV export, so
a tampered log produces an error, never a silently shortened result. Treat
exit code 1 as a security incident and preserve the log directory before any
other action.

## Client Gateway

The approved initial gateway is same-host. Issue each named application a
copy-once `ukg_` key with the minimum scopes, limits, expiry, and concurrency.
Record its owner and purpose. Test denial, rotation, revocation, job cancellation,
and client isolation. Clients receive no provider or data-service credentials.

`private_windows_gateway` is disabled and fails closed. It may be enabled only
after the exact signed release passes TLS certificate/name/chain/revocation,
Windows Firewall, two-machine client, key/mTLS identity, failure/recovery,
backup/restore, logging/redaction, update/rollback, and owner-approval evidence.
The [profile matrix](INTERFACE_INTEGRATION.md#client-gateway-profiles)
limits same-host browser tests to engineering evaluation on `/v1/*` with
a bearer key and no cookies. Public exposure remains unsupported.

## MCP connector operations

Registration records but does not run one exact absolute command. Before first
start, review the executable and argument fingerprint, approved file root,
granular scopes, credentials, expected tools/resources/prompts, timeout, and
data handling. Credentials use Windows DPAPI and are never returned to the UI.

Treat connector output as untrusted. On compromise or drift: stop the connector,
revoke consent and credentials, preserve redacted hashes/audit evidence, verify
the process tree is terminated, and require a new fingerprint and acceptance
before restart. Network targets and shell/package-runner authority are outside
the initial connector contract.

## Incident response

1. Classify severity and protect people/data before availability.
2. Stop the affected operation or external path without deleting evidence.
3. Record correlation/run/operation IDs, safe error codes, product/installer
   identity, service state, time, and recent lifecycle action.
4. Preview a redacted support bundle and collect only approved evidence.
5. Repair the root cause; do not disable the gate or substitute a development
   fallback.
6. Rerun the relevant normal, adversarial, failure, recovery, and regression
   matrix against the exact replacement build.
7. Record owner/reviewer disposition and any residual risk with expiration.

Security vulnerabilities follow `SECURITY.md`. Common user-facing recovery is
in `docs/TROUBLESHOOTING_SUPPORT_GUIDE.md`.

## Routine operating checklist

- Confirm product, installer, and release-manifest identity.
- Review readiness and required service identity/state.
- Review provider availability, budgets, and usage metadata.
- Review backup age, verification, retention, and last restore drill.
- Review storage growth, disk margin, logs, support bundles, queues, and jobs.
- Review failed/partial deletions, migrations, ingestion reconciliation, and
  simulation/MCP/gateway operations.
- Review client keys, connector consent, external-telemetry-disabled state, firewall, and
  update-disabled state.
- Review current dependency and test findings, legal/signing authority, and
  retained Phase 15 qualification gates before any release claim. Historical
  alert 389 was fixed, the NLTK path was removed, and replacement dependency
  scans and the Linux refinement module pass; exact-artifact review remains open.

## Shutdown and maintenance

Use the desktop's bounded graceful shutdown. If forced cleanup occurs, verify
process-tree termination, locks, interrupted jobs/migrations, and store
consistency before restart. For repair, upgrade, rollback, uninstall, and data
choice, follow `docs/INSTALLATION_GUIDE.md`. Production/public release remains
**NO-GO** until the release-readiness record says otherwise.
