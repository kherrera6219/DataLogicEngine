# DataLogicEngine security architecture and threat model

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ENG-004 |
| Title | Security architecture and threat model |
| Document version | v1.6.6 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Security/privacy engineers, architecture, platform operations, quality, incident responders, and independent reviewers |
| Owner | Security Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Implemented trust boundaries, threat controls, security tests, release policy, and evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Trust boundary, identity, network, provider, connector, data protection, dependency, incident, or release-policy change |
| Requirements and evidence | Product requirements, source controls, threat tests, security workflows, SBOMs, and Phase 1/3/7/8/11/13/14 evidence |

## Security objective

Protect owner authority, credentials, private content, governed execution,
causal traces, app-owned data, release identity, and recovery paths while failing
closed when a required trust or readiness fact cannot be proved. The product is
single-owner and local-first, not trustless, air-gapped, multi-tenant, or
certified by default.

The 2026-08-10 installed engineering candidate reached readiness with
installation-bound loopback services and the retained encryption-key authority.
Release trust correctly remains fail-closed because the candidate is unsigned;
this checkpoint does not waive publisher, protected-volume, independent review,
provider/no-egress, update, or signed-artifact acceptance.

The 2026-08-12 scheduled full-history TruffleHog Lob-detector finding was
subsequently closed by a clean scheduled full-history scan; that historical
closure does not replace exact-candidate scans. At the PR #91 source checkpoint
on 2026-09-27, the Python dependency security scan and `backend-test` fail on
transitive `nltk==3.10.3` (`PYSEC-2026-3740` / `CVE-2026-81726`). The
reviewed advisory lists no patched version. This finding is not suppressed or
waived; PR #91 merged into `main` at `39ba7e54`, and the post-merge dependency
scan failed on the same finding. The later 4.4.6 repair removed the NLTK
dependency path, and replacement source audits passed without exceptions.
Source integration did not change the release-blocked security disposition.

## Trust boundaries

1. Windows owner and protected installation/runtime root.
2. Electron main/preload versus the untrusted renderer surface.
3. Loopback backend authentication and versioned API envelope.
4. App-owned PostgreSQL, Redis, Neo4j, ChromaDB, and app-owned S3-compatible object store service identities.
5. Owner-configured OpenAI, Google, or Anthropic provider egress, including
   the provider-hosted web search that runs on the same model endpoint.
6. Same-host Client Gateway applications and copy-once scoped keys.
7. Owner-approved MCP child processes, file roots, scopes, and credentials.
8. Exports, backups, support bundles, logs, update/release artifacts, and any
   media that leaves the protected runtime boundary.
9. Disabled private Windows gateway boundary pending TLS/firewall qualification.

The renderer, clients, providers, connectors, retrieved content, imported files,
tool results, and external networks do not become trusted merely because the
owner invoked them.

## Protected assets

- Installation secret, provider/connector/internal-service credentials,
  certificate private keys, backup passphrases, and update/signing authority.
- Prompts, messages, documents, chunks, evidence, tool inputs/results, AI output,
  sessions, knowledge, graph/vector/object data, memory, and exports.
- Policy, route, scope, budget, consent, migration, deletion, and release state.
- Causal run/trace identity, executed stages, claims, citations, hashes,
  signatures, audit, diagnostics, and incident evidence.
- App and service binaries, exact dependency locks, SBOMs, manifests,
  attestations, installer signatures, and publisher/distribution authority.

## Identity and least authority

Desktop local authentication binds a per-install secret, nonce/HMAC, timestamp
skew, loopback/Electron policy, installation identity, and Windows owner context.
Session routes retain CSRF/trusted-host/CORS/session controls. API routes use
JSON-native authentication; admin operations require explicit owner checks.

The desktop HTTP loopback profile uses an HttpOnly, SameSite=Lax cookie
without Secure. The same-host HTTPS fixture uses HttpOnly, Secure and
SameSite=Strict. The initial 30-minute Flask lifetime becomes 15 minutes
when the [Redis session manager](../backend/security/session_manager.py)
starts with no lifetime override. An authenticated request starts the
rotation timer. After more than five minutes the next request asks
Flask-Session to retire the previous storage key and issue a new ID.
[Source checks](VERIFICATION_VALIDATION_REPORT.md#pr90-local-boundaries)
use an in-memory Redis double. Verify concurrent requests, logout,
suspend and restart separately on the installed system.

Client keys are copy-once, scoped, bounded, expiring, revocable, and isolated by
client ownership. Provider keys never reach clients or the renderer. MCP consent
binds the exact command fingerprint, file root, granular scopes, and encrypted
credentials. Caller-supplied authority and public registration are rejected.

## Network and process controls

The backend and internal services are loopback/private by default. An open port
is not trusted without installation-specific service identity verification.
Internal database/object/supervisor/diagnostic ports are not client interfaces.
CORS/browser and public-internet gateway use are unsupported.

The private Windows gateway remains disabled until exact signed-release TLS,
certificate chain/name/revocation, key ACL, firewall source/interface/profile,
two-machine, failure/recovery, redaction, update/rollback, and owner approval pass.

The packaged renderer's CSP removes `'unsafe-inline'` from `script-src` by
computing per-HTML-response SHA-256 script hashes inside
`frontend/electron/main.ts` (`protocol.handle('app', ...)`) and restricts
`connect-src` to the loopback backend (HTTP and WebSocket on `localhost:5000` /
`127.0.0.1:5000` plus the allocated dynamic loopback port) and `img-src` to
`'self' data: app:`; `style-src` retains `'unsafe-inline'` as a documented
residual risk for dynamic UI styling. See `docs/DESKTOP_CSP.md`. A CSP is not
proof of a sealed network boundary: CR-B must still measure egress on the exact
installed build.

The installed app refuses debugging entry points. Electron fuses set at
packaging (`frontend/electron-builder.yml` `electronFuses`) disable
`ELECTRON_RUN_AS_NODE`, `NODE_OPTIONS` and `--inspect`, and load only the
integrity-checked `app.asar`. Chromium's `--remote-debugging-*` switches are not
fuse-controlled, so `frontend/electron/debug-switch-guard.ts` makes the packaged
main process exit before `ready` when one is present. Verified 2026-12-11 on a
packaged build: with `--remote-debugging-port` the port never opened, the
process exited 1, and `desktop-runtime.log` recorded the refusal. Before this,
any local process could attach to a debug-launched app and drive the renderer
and the signed backend session.

MCP supports local stdio only. The backend owns process lifecycle, bounded I/O,
timeout/cancellation, and a Windows Job Object that terminates the process tree.
Network connectors, shells/package runners, unrestricted file roots, and
repository hot-start are outside the initial contract.

### Bundled Windows OCR runtime boundary (OG-05 / NN-R2-02)

Windows builds currently bundle Tesseract OCR 5.5.6 (`config/windows-ocr.json`,
installer `tesseract-ocr-w64-setup-5.5.6.20261219.exe`, SHA-256
`094084a2c183be3b2d834ae5e15a942ebb85695ea164b1364e50d650c931d7e8`). Upstream
MSYS2 packaging pulls in seven network-capable or URL/domain-support DLLs
transitively alongside the OCR engine:

| DLL | Upstream package | SHA-256 (`config/windows-ocr.json`) | Authenticode | Role |
|---|---|---|---|---|
| `libcurl-4.dll` | `curl-winssl 8.24.0-1` | `8775d156f76e95d854949cd607bdf1930088b10c21aea87a76318295d845d4f6` | `NotSigned` (unsigned) | HTTP/HTTPS/FTP client library (WinSSL/Schannel backend) |
| `libssh2-1.dll` | `libssh2-wincng 1.11.1-4` | `6d93582afac88cab94e395ea9628b05bbbd28da3a6bad61bbf36f0be81ca1653` | `NotSigned` (unsigned) | SSH2/SFTP transport library (WinCNG backend) |
| `libidn2-0.dll` | `libidn2 2.3.8-5` | `8e92dfa1a0cc08cc509f5c2136c9d379da5d29207827233ab3e28d5d1bdbab74` | `NotSigned` (unsigned) | IDNA2008 internationalized domain name support |
| `libpsl-5.dll` | `libpsl 0.23.3-1` | `ba71af8275bb177f14d7a35700a9462ca2e625a3d6e6aefc73ff41a8797dd986` | `NotSigned` (unsigned) | Public Suffix List domain-boundary support |
| `libintl-8.dll` | `gettext-runtime 1.0-1` | `b648dfd190711371bedd58f36cf7bf80cc60be0ff78e574e57f3bd81135eeff5` | `NotSigned` (unsigned) | Internationalization runtime supporting `libcurl`/`libidn2`/`libpsl` |
| `libunistring-5.dll` | `libunistring 1.5-1` | `2b6310e0635b3b8b6f00994420d609bf7bea08ad31caf15741e2ba8d0cdf6a93` | `NotSigned` (unsigned) | Unicode string handling supporting `libidn2`/URL processing |
| `libiconv-2.dll` | `libiconv 1.19.1-1` | `de91a00fc21d31a7a672ab04f44cd86db05d8711e07c873a8d5c57cd4a093d7a` | `NotSigned` (unsigned) | Character-set conversion supporting `libintl`/`libidn2` |

**Authenticode status:** Checked on 2026-12-31 against the staged runtime in
`.build-tools/ocr/`; all 31 PE binaries (`tesseract.exe` and 30 DLLs, including
all 7 DLLs above) are `NotSigned` (unsigned).

**No-egress containment posture:** `backend/services/image_ocr.py` invokes the
pinned `tesseract.exe` directly with `["stdin", "stdout"]` and `--tessdata-dir`
pointed at the bundled `tessdata/` directory, `shell=False`, a bounded timeout
(`<= 60 s`), no URLs or user-supplied file paths, and no `PATH` fallback in
frozen builds. `scripts/stage_windows_ocr.py` enforces exact file-set and
SHA-256 verification against `config/windows-ocr.json`. Because these binaries
remain unsigned and network-capable libraries are present on disk, exact
installed-build no-egress measurement (CR-B) remains required while Tesseract is
shipped.

**Owner-locked migration target (`OG-05`, locked 2026-12-31):** Replace the
bundled Tesseract 5.5.6 runtime with native Windows WinRT OCR
(`Windows.Media.Ocr`) to eliminate all unsigned third-party OCR binaries and
transitive network-capable DLLs from the shipped payload. Removal of the
Tesseract entries from `config/windows-ocr.json` remains **blocked** pending
coordinated replacement of `backend/services/image_ocr.py`,
`scripts/stage_windows_ocr.py`, `scripts/verify_release_payload.py`,
`deploy/ocr/THIRD-PARTY-NOTICES.txt`, and
`tests/unit/test_windows_ocr_packaging.py`.

### CI egress verification harness (`CR-B5`)

`tests/security/test_egress_ci_harness.py` blocks non-loopback `socket.connect`,
`socket.connect_ex`, and `socket.create_connection` attempts across startup
profile evaluation, `CR-B6` egress digest generation, `Settings.validate()`,
local-only Merkle hashing, observability redaction, remote syslog denial,
retired SSO fail-closed handling, local OCR preparation, and deterministic
seed fuzzing against `EgressPolicy` / `GuardedHTTPTransport`. The
`windows-egress-harness` job in `.github/workflows/security.yml` runs this
suite on `windows-latest` with 40-character commit-SHA-pinned actions and
uploads `egress-attestation-windows.json`. Note that source-level socket
interception complements (and does not replace) installed-build OS-level egress
measurement required to close CR-B.

### Disabled blockchain anchoring boundary (NN-R2-01)

`backend/truth_engine/truth_link/blockchain_adapter.py` retains pure local
SHA-256 `MerkleTree` hashing only. External Web3/RPC anchoring is disabled
(`status="disabled"`, `reason="not_configured"`, `transaction_hash=None`,
`confirmed=False`), with no `web3` import, no module-level RPC client, and no
simulated-production fake transaction hashes.

## Governed AI and content controls

Requests pass the API/security envelope, injection defense, TruthGate policy and
budget controls, measured routing, bounded provider/tool execution, output
controls, evidence/claim validation, convergence, memory/audit, and causal trace.
Retrieved documents, provider output, and connector results remain untrusted.

Content is bounded, typed, hashed where required, redacted at output boundaries,
and checked for secret disclosure and prompt-injection indicators. The system
distinguishes policy, validation, provider, quota/rate, timeout, cancellation,
capability, readiness, and internal failures without exposing exception details
or inventing safe-looking success.

Phase 19 extends this boundary to every Knowledge Algorithm. Selection and
direct execution use server-owned principal/scope, policy, dependency DAG,
deadline, cancellation, recursion/fan-out, resource, provider/tool, and
side-effect budgets. Effectful KAs require risk-specific confirmation,
idempotency, an approved app-owned service port, and an authoritative receipt.
SDK-local handlers, direct provider/store/network access, unmanaged queues,
forged effects, dependency cycles, and silent exception skips are prohibited.
Per-KA tests cover injection, path/network abuse, unsafe input, resource
exhaustion, sensitive data, cancellation, duplicate requests, partial effects,
recovery, and trace-persistence failure as applicable.

CP19-I source qualification now enforces `max_effects` before execution and
connects this boundary to the durable simulation, MCP, and provider paths. MCP
inline credentials block before the connector call; post-call output remains
untrusted and is evaluated by bounded security/operations KAs. Provider
required context is budgeted before egress. Applied simulation/MCP/provider
receipts are emitted only by their owning services after the real operation and
require service, operation, resource, idempotency, request SHA-256, and result
SHA-256 identity. Complete per-KA adversarial proof remains CP19-K and
rebuilt-installed proof remains CP19-M.

CP19-J binds every direct product plan to the exact authenticated desktop
session or external client key. Its idempotency namespace, list/detail access,
confirmation token, cancellation, and evidence reads cannot cross that
principal boundary even when two client keys belong to the same local owner.
Inputs and results use authenticated encryption at rest; status/list responses
are content-free. Confirmation stores only an expiring digest bound to the plan
ID and request fingerprint. Content-free Redis leases prevent cross-worker
duplicate execution and are renewed while work is active. Startup
reconciliation fails an unleased interrupted run explicitly instead of
replaying a potentially effectful plan. An applied effect claim is rejected
unless its receipt has matching plan, service, idempotency, and SHA-256
identity. Expired runs are not readable and expired terminal/planned records
are purged with their encrypted request/result payloads.

## Data and secret protection

Production requires a protected Windows volume, restricted runtime-root ACLs,
DPAPI for installation/provider/connector/offline-replay secrets, and approved
field encryption. The renderer receives opaque file-picker tokens, not arbitrary
filesystem paths. Required data services reject development fallbacks.

Coordinated backups are encrypted with an unpersisted user recovery passphrase
and use a signed/hash-verified manifest. Secret/settings/environment files, logs,
and keys are excluded. Restore verifies an isolated root before activation.
Deletion reconciles required stores and reports partial failure.

Logs, metrics, errors, diagnostics, traces, exports, and support bundles exclude
or redact credentials, authorization headers, prompts/documents, provider
payloads, private keys, and decrypted backups according to their contract.
CP19-E also requires the complete L10 privacy suite to redact detected PII from
the released answer and all trace-bearing governed state; findings contain only
type/count summaries and never the matched clear-text values.
External telemetry, license check-in, update-check egress, crash-reporting
egress, and phone-home are not approved product behavior and must remain
disabled. A DSN or other setting cannot authorize egress.

## Release and update trust

Product 4.6.0, Windows 4.6.0.0, exact Python/Node/Electron locks, immutable
workflow actions, SBOMs, manifests, content inventories, attestations, publisher
identity, signature/timestamp, malware/license review, and release authority form
one promotion boundary. Candidate mode cannot authorize production.

Automatic update is disabled until signed metadata, publisher identity,
downgrade/replay/interruption/rollback, staged activation, and offline behavior
pass. Unsigned, wrong-publisher, tampered, replayed, downgraded, stale, or
unauthorized artifacts fail closed.

## Principal threats and controls

| Threat | Primary controls | Residual/required evidence |
|---|---|---|
| Malicious renderer/client | Preload allowlist, opaque tokens, API auth/scopes, no secrets/direct stores | Packaged penetration and client isolation review |
| Prompt/document/tool injection | Admission defense, untrusted labeling, bounds, secret/injection checks, evidence validation | Hostile installed corpus/connector matrix |
| Malicious or over-privileged KA selection/effect | Canonical manifest, server-owned context, policy/scopes, bounded DAG, confirmation, idempotency, authoritative service receipt, causal trace | Phase 19 per-KA adversarial/effect matrix at CP19-L and rebuilt-installed acceptance at CP19-M |
| Credential/content leakage | DPAPI/encryption, backend-owned calls, redaction, support preview, no direct provider access | Installed all-output canary/no-egress proof |
| Foreign service/port/process | Installation identity, immutable service verification, lock, supervisor, Job Object | Installed collision/restart matrix |
| Cross-store inconsistency or partial deletion | Durable authority, migrations, hashes/revisions, reconciliation, explicit partial failure | Populated installed repair/remnant evidence |
| Backup/update/supply-chain tampering | Encryption/manifests, signatures, exact locks, SBOMs, attestations, trust policy | Signed clean restore/update and independent review |
| Gateway network exposure | Loopback default, disabled private profile, TLS/firewall/client scopes | Two-machine signed qualification |
| Dependency vulnerability | Locked inventory, Dependabot/CodeQL/scans, release-blocking severity policy | Alert 389 patched or owner-accepted under policy |
| Bundled unsigned OCR / transitive network DLLs (`NN-R2-02` / `OG-05`) | SHA-256-locked staging, `stdin`/`stdout`-only invocation, no `PATH` fallback, `shell=False`, bounded timeout | CR-B installed no-egress proof; migrate to Windows WinRT OCR (`Windows.Media.Ocr`) in Phase 5/7 |

## Incident response

Stop the affected external path or operation, protect people/data, preserve
redacted correlation and artifact identity, rotate/revoke exposed authority,
preview approved support evidence, repair the root cause without weakening the
gate, and rerun the exact normal/adversarial/failure/recovery matrix against the
replacement build. Vulnerabilities use the private process in root `SECURITY.md`.

## Current assurance status

Source/contract security gates cover authentication, public errors, trust
boundaries, provider budgets/privacy, data service identity, gateway scopes,
MCP consent/containment, diagnostics/support redaction, dependency/release trust,
and fail-closed update policy. The historical PR #91 NLTK path was removed and
replacement dependency audits pass without exceptions. Production remains **NO-GO** pending signed
installed security/privacy/network/failure matrices, protected-volume/ACL and
no-egress canaries, penetration and independent review, final legal/object-store
authority, and Phase 19 KA security/effect qualification. Alert 389 is fixed by
removing the affected SDK and qualifying the restricted replacement client; its
release evidence remains required. No certification or formal conformance
should be inferred from control mappings.
