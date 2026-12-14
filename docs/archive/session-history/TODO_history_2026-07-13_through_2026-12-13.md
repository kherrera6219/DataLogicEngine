# DataLogicEngine TODO history, July 13 – December 13, 2026

> **Archived 2026-12-13.** These sections were moved verbatim out of root
> `TODO.md` (v1.20.17) during the December 2026 documentation cleanup. They
> record completed checkpoints and a superseded 4.4.3 next action. They are not
> open work; current open work is in root [`TODO.md`](../../../TODO.md).

## Completed checkpoints

- **2026-08-27 4.4.3 loose-end source and portable-build closure:** runtime-capture failures no
  longer masquerade as disabled/empty state, malformed staged rows block
  partial export, matching capture files participate in trace retention, and
  the post-commit hook remains non-blocking. Product Layer 8 now denies
  configured OPA execution failures and returns safe error codes without raw
  exception disclosure. Direct capture, retention, persistence, Layer-8, and
  retained Phase-G coverage passes 71 tests. The canonical version authority
  advances the exact-source engineering artifact to 4.4.3/4.4.3.0 with 4.4.2
  retained as an upgrade source. The full Windows suite passes 3,317 tests with
  19 skipped; Python and frontend coverage, all 484 frontend tests, docs,
  version, environment, CI lint, production build, and dependency audits pass.
  Commit `171ba1db...` produced the unsigned 359,111,112-byte installer with
  SHA-256 `a9c80380...d377c5a`; integrity, NSIS, packaging resources, the
  6,100-file payload, strict package-owned `/ready`, and visible local portable
  launch pass. Elevated install/provider proof remains open; CR-D1's owner-
  gated name and calibration program are unchanged.

- **2026-08-26 CI recovery validated locally:** restored the complete Dataset
  Exporter regression suite and Developer Guide after the runtime-capture batch
  replaced them with partial files; fixed the capture-settings frontend hook
  lint failure and visible save feedback; and regenerated the Python lock with
  patched `pip 26.2`. The full Windows suite passes 3,308 tests with 18 skipped
  and zero setup errors. Python coverage passes independently for `backend/`
  (80.22%), `backend/security/` (80.67%), and `core/` (81.08%). All 484
  frontend tests, frontend coverage, lint, typecheck, production build,
  dependency audit, documentation, lockfile, environment, workflow-pin,
  legacy-retirement, Phase-3 integrity, and installer-integrity gates pass.
  GitHub replacement runs remain required after publication; CP19-M and the
  production/public release NO-GO are unchanged.

- **Phase 19 CP19-J passed 2026-08-01:** the authenticated product API,
  generated SDKs, and desktop Algorithms/History surfaces now share one
  principal-owned durable workflow through the canonical selector, executor,
  and controller. Server-owned context/scopes/budgets, exact confirmation,
  idempotency, encryption, cancellation/recovery, evidence integrity, and
  owning-service effect receipts fail closed. CP19-K per-KA proof is active,
  and rebuilding remains blocked through CP19-L.
- **Phase 19 CP19-I passed 2026-07-25:** simulation, MCP, provider/gateway,
  security/operations, durable jobs, proposal budgets, and authoritative
  effect receipts now execute through the one manifest/controller boundary;
  CP19-J subsequently passed and rebuilding remains blocked.
- **Phase 19 CP19-H passed 2026-07-25:** one manifest-owned registry now
  connects TruthGate, TruthCore, TruthMemory, TruthLink/FROST, ingestion,
  retrieval, graph, memory, provenance, quarantine, promotion, deletion, and
  recovery without a duplicate KA, provider, answer, persistence, or effect
  authority. Policy blocks before routing/provider; only authorized and
  retention-valid memory is recalled; memory promotion is release-gated and
  rollback-safe; lifecycle publication failure prevents release; ingestion KA
  failure leaves zero materialized knowledge effects. CP19-I subsequently
  passed; rebuilding remains blocked through CP19-L.
- **Phase 19 CP19-G passed 2026-07-25:** the committed L9 refine decision now
  enters one bounded 12-step manifest workflow. A normal refinement accounts
  for 10 executed/two skipped steps, performs one rewrite, and revalidates
  L6-L10; required step failure blocks before rewrite. External validation and
  lifecycle effects are never falsely claimed. CP19-H and CP19-I subsequently
  passed; rebuilding remains blocked through CP19-L.
- **Phase 19 CP19-F passed 2026-07-25:** all four axes 8-11 DSQP profiles are
  causally consumed by the applicable `KA-012`/`KA-013`/`KA-030` chain.
  Changing a profile changes the prompt and single provider candidate; missing
  or failed required weighting blocks first. No confidence, provider subcall,
  silent dissent, unrelated persona invocation, applied effect, or receipt is
  fabricated. CP19-G subsequently passed; rebuilding remains blocked through
  CP19-L.
- **Phase 19 CP19-E passed 2026-07-25:** every L9/L10 KA executes through the
  canonical selector/executor and only committed child execution states enter
  invocation evidence. The retained controllers use corrected canonical IDs,
  cannot write stores directly, and return deterministic proposals/seals.
  Adversarial safety, privacy, trace, recursion, promotion, and effect-receipt
  fixtures pass. CP19-F subsequently passed; rebuilding remains blocked
  through CP19-L.
- **Phase 19 CP19-D passed 2026-07-25:** the public gateway lifecycle carries
  one typed reasoning state through causal L1-L10 stages, uses a
  production-mode manifest-selected L1 KA plan, performs one provider
  candidate call, revalidates bounded rewrites through L6-L9, and requires L10
  release before success persistence. The legacy private TruthCore workflow is
  not called. Full all-ID L9/L10 safety execution remains CP19-E.
- **Phase 19 CP19-C passed 2026-07-25:** one manifest-driven typed selector
  classifies all 213 KAs, expands and validates dependencies, produces
  deterministic bounded execution batches, and records causal plan/execution
  states. All 426 generated positive/negative cases verify. Effect application
  remains unauthorized through CP19-I and rebuilding remains blocked through
  CP19-L.
- **Phase 19 CP19-A passed 2026-07-25:** generated and verified the 213-row
  integration authority, one primary subsystem owner per KA, governed consumer
  paths, selector/test/trace/effect evidence destinations, 16 explicit workflow
  dispositions, and generated backend/Python/TypeScript integration metadata.
  Both authority verifiers pass and the KA suite is 726 passed. CP19-A did not
  activate selectors/effects, authorize a rebuild, or change the release NO-GO.
- Phase 18 closed incomplete on 2026-07-25. CP18-A/CP18-B remain passed and
  CP18-C Batches 01-11 retain 213 unique implementation owners, zero source
  gaps, and the 721-test source baseline. CP18-D failed the whole-application
  wiring audit; CP18-C's broader effect/pre-existing qualification and
  CP18-E-H were not passed. All unresolved work transfers without waiver to
  Phase 19 and the rebuild remains blocked.
- Phase 17 CP17-A through CP17-D passed on 2026-07-15. The active documentation
  validator now discovers 38 maintained Markdown files with zero errors and zero
  warnings. The history gate verifies 47/47 dispositions: 17 controlled moves,
  29 removals of byte-identical active duplicates whose archive hashes match,
  and one obsolete audit-log pointer retained by Git identity. The generated
  truth gate passes 10/10 checks across product/installer versions, providers,
  five service candidates, 484 live Flask routes, OpenAPI, 48 environment keys,
  documentation authority, traceability, and both archive closures. CP17-E
  remains retained for the exact signed clean-installed RC.
- Phase 16 CP16-F replacement closure passed on 2026-07-15. All 72 approved
  merge sources were hash-frozen with Git blob identity, reviewed against all 18
  routed canonical targets, and archived under `docs/archive/phase-16/`. The
  retained SHA-256 count is 72/72, active legacy-source count is zero, active
  unmigrated-link count is zero, all 30 controlled headers pass, and the full
  154-file inventory remains classified with zero unclassified or duplicate
  routes. `docs/README.md` is now generated from the authority. CP16-G remains
  retained until an exact signed installed release candidate exists.
- The 2026-07-15 CodeQL follow-up removes the shared raw-exception disclosure
  path affecting 51 medium findings; public normalization now returns only
  canonical messages. Six high scanner false positives are dispositioned in
  GitHub with desktop-capability, path-confinement, MCP-consent, machine-token,
  encryption, and redaction evidence, leaving zero open high CodeQL findings.
  The cloud and standalone frontend images also receive their required product-
  version authority and build locally; 2,181 isolated backend tests pass with 18
  skipped. Replacement Security run 29401695782, CI run 29401695732, and Deploy
  run 29401695777 all pass; GitHub reports zero open CodeQL findings. CP16-F may
  resume.
- The 2026-07-15 CI/security maintenance checkpoint repaired the dependency,
  backend, governance, code-security, and Cosign artifact-signing failures.
  A clean short-path Windows environment installed all 315 pre-replacement hash-locked packages
  with no broken requirements; `pip-audit` reports zero unignored findings;
  Ruff, Bandit, workflow-pin, lock, frontend lint/typecheck, and 2,177 backend
  tests pass.
- The 2026-07-15 Chroma client replacement removes the vulnerable `chromadb`
  Python SDK from both dependency authorities and uses a restricted loopback-
  only, caller-vector-only HTTP client. Eighteen focused regressions, the live
  five-service collection/query/restart gate, and an isolated audit of 266
  applicable dependencies with zero vulnerabilities pass. GitHub reports alert
  389 fixed as of 2026-07-15; installed-system gates remain open.
- The 2026-07-24 Replacement Control checkpoint passes 2,192 backend tests with
  18 skips, all 422 frontend tests, frontend lint/typecheck/production build,
  the CI Ruff rule set, and the 10/10 documentation truth gate. The Windows
  integration tests now use isolated runtime roots and no longer contend for a
  process-global runtime lock.
- Phase 16 CP16-A is owner-approved and complete. The information architecture
  inventories all 134 root and `docs/**` Markdown files with zero unclassified
  files and zero duplicate merge routes.
- The approved canonical set is exactly 30 hand-maintained documents across five
  classes: 10 existing and 20 planned. Generated BOM/crosswalk controls do not
  count against the cap.
- The approved disposition totals are 14 authoritative inputs, five generated
  replacements, 43 historical/archive records, and 72 merge routes. No move,
  archive, or deletion is authorized until target and link review passes.
- The post-consolidation integrity rerun expanded path validation beyond the two
  documentation indexes, migrated 175 missed active references to canonical or
  exact archived targets, repaired KA/provider/ADR runtime references, and
  passed the full suite (2,192 passed, 18 skipped). CP16-F link and retained-
  evidence verification is now enforced by the closure gate itself.
- All ten existing canonical documents now carry the required controlled header;
  the authority verifier passes IDs, owners, approver, product version, status,
  and all 13 fields. The two verifiers and five focused unit tests pass.
- The CP16-B content checkpoint adds and verifies the five canonical product/
  user targets: product requirements, installation/lifecycle, administrator/
  operations, troubleshooting/support, and privacy/AI notice. The canonical
  inventory is now 15 existing and 15 planned targets across 139 Markdown files.
- Canonical entry links now prefer the replacement set. The product/user verifier
  passes all five source maps, required topics, truthful statuses, and prohibited-
  claim checks. Six focused authority/document tests pass. No source was moved,
  archived, or deleted.
- The first CP16-C content batch adds seven canonical engineering/assurance
  targets: data architecture, interface/integration, security architecture,
  software lifecycle, maintenance/disaster recovery, requirements traceability,
  and V&V. The inventory is now 22 existing and eight planned targets across
  146 classified Markdown files.
- The engineering/assurance verifier passes all seven approved source maps,
  required topics, portal links, truthful statuses, and prohibited-claim checks.
  All 22 controlled headers and seven focused tests pass. No source was moved,
  archived, or deleted.
- The second CP16-C content batch adds the KA/TruthCore validation dossier,
  privacy impact assessment, accessibility conformance report, third-party
  software index, and release-readiness record. The canonical set is now 27
  existing and three planned targets across 151 classified Markdown files.
- The expanded engineering/assurance verifier passes 12/12 targets and all 27
  controlled headers pass. CP16-C content construction is complete; installed,
  manual, legal, independent, provider/model, pilot, and soak evidence remains
  retained. No source was moved, archived, or deleted.
- CP16-D/CP16-E content construction adds the professional review index,
  Microsoft submission dossier, and independent review record. All 30 canonical
  documents now exist with valid controlled headers; all 154 Markdown files are
  classified with zero unclassified/duplicate routes.
- The MSI/EXE Store route is selected for qualification from the reviewed
  official Microsoft policy snapshot, not for submission approval. The external-
  review verifier passes 3/3 records while policy/WACK, Partner Center, signing,
  reviewer assignment/findings, legal, and acceptance remain open. No source was
  moved, archived, or deleted.
- Phase 15 reached its release-candidate engineering checkpoint on 2026-07-14.
  Evidence is under `reports/production-readiness/2026/phase-15/`; CP15-A
  through CP15-H remain installed/signed/manual release gates.
- Commit `f2e4174f` freezes candidate inputs and separates unsigned candidate
  qualification from production signing and distribution authority.
- The canonical candidate installer is 299,129,416 bytes with SHA-256
  `5a76e0004e17ccee3e0721ec3f9fe0ee109ccc03d74c5ceb19273e99b3ae4620`;
  installer integrity, exact lock, version, workflow pins, and payload gates pass.
- The frozen backend contains 6,151 files and 513,329,279 bytes with zero
  forbidden source/test/cache, stale Electron test, or required-asset findings.
- The invalid drifted first build remains negative evidence. It contained 10,331
  backend files and a 1,330,613,366-byte portable tree, including developer
  source/tests/caches, and is not a release candidate.
- The packaged runtime reached the frozen backend and correctly failed closed at
  `at_rest_protection_not_ready` because this machine could not prove protected-
  volume readiness. The unsigned signature inventory also correctly fails.
- Two independent GitHub candidate builds succeeded with equal file counts, but
  backend, portable, and installer hashes differ. CP14-B reproducibility remains
  open; exact differing-file evidence is in the Phase 15 comparison report.
- Phase 14 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-14/`; the final installed/signed exit
  rows are retained for Phase 15 rather than misreported complete.
- Product `4.3.0` now has one authority across Python, Electron, UI, support,
  Windows metadata, artifacts, release workflows, and the release manifest.
- Python has 81 exact direct pins and a generated 315-package SHA-256 release
  lock; Node is exact and Electron is locked to 43.1.1.
- All 71 external workflow references are immutable. SBOM/content inventory,
  release-manifest, signing, update-trust, attestation verification, legal, and
  legacy gates fail closed.
- Focused Phase 14 validation passes 27 Python tests, Ruff, 18 version checks,
  lock/workflow/legacy/NSIS governance, frontend update tests/typecheck/Electron
  build, and npm audit. The unsigned stale local artifact correctly fails.
- Phase 0 CP0-A through CP0-G passed on 2026-07-13 and were committed as
  `52363a0e`.
- Phase 1 CP1-A through CP1-F passed on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-01/`; the phase commit is the commit
  containing this ledger update.
- The Phase 1 live inventory covers 424 Flask routes, 12 GraphQL operations, 19
  Electron IPC channels, 6 MCP methods, 5 file capabilities, and 5 network
  surfaces with zero unclassified entries.
- The Phase 1 mandatory security, public-error, packaged Electron, secret,
  backend, frontend, documentation, ACL, and CodeQL-status checks pass.
- Phase 2 CP2-A through CP2-E passed on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-02/`; the phase commit is the commit
  containing this ledger update.
- Phase 2 provides an import-safe application factory, per-app runtime and
  service supervisor, deterministic startup phases, installation/runtime lock,
  truthful readiness/capabilities, mutation drain, Windows lifecycle handling,
  and bounded Electron shutdown.
- Final Phase 2 validation reports 590 backend unit/route checks, 398 security/
  route checks, and 403 frontend checks passed. The 426-route manifest and all
  startup, public-error, secret, packaged Electron, and precheck gates pass.
- Phase 3 reached its engineering checkpoint on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-03/`; installed-production gates are
  retained rather than misreported as passed.
- One protected, per-install, digest-pinned Podman profile supervises
  PostgreSQL, Redis, Neo4j, ChromaDB, and the selected S3 implementation with
  loopback ports, verified identity, resource/security limits, and cleanup.
- Live qualification passed real operations and restart durability for all five
  services, six required object buckets, truthful status, and resource cleanup.
- Full validation passed 1,814 backend tests (18 skipped), 402 frontend tests,
  frontend lint/typecheck/build, and Ruff.
- ADR-0010 replaces the product-specific requirement with the capability
  **app-owned S3-compatible object store** and selects SeaweedFS 4.40-dle.1 for
  rebuilt installed qualification. Production authorization remains false.
- Phase 4 reached its engineering checkpoint on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-04/`; installed-release gates are
  retained rather than misreported as passed.
- The ownership registry covers 70 PostgreSQL entities and 28 logical data
  classes with one authority each. PostgreSQL-authoritative graph/vector
  materializations and required app-owned S3-compatible object store artifact writes use a durable, retryable
  outbox without changing object authority.
- Production startup now applies a fail-closed 14-revision migration chain and
  per-store version ledger before readiness. Newer, unsupported, and unversioned
  populated data are refused.
- A populated five-service drill passed encrypted six-component backup,
  isolated clean-root restore, restart, PostgreSQL/Redis/Neo4j/Chroma/app-owned S3-compatible object store/JSON
  value and hash parity, prior-root preservation, and cross-store deletion.
- The desktop backup requires a user recovery passphrase that is not stored.
  Offline restore creates a new installation identity and recovery credentials.
- The approved at-rest design requires protected Windows volumes, restrictive
  ACLs, DPAPI-wrapped secrets, and AES-256-GCM portable backups. The current
  machine did not prove BitLocker or installed-root ACL readiness, so production
  authorization remains false.
- Dependabot alert 389 had no patched upstream SDK release, so the vulnerable
  SDK was removed instead. GitHub now reports the alert fixed. The digest-pinned
  Rust service is accessed only through the restricted client described above.
  Chroma production approval remains false until installed service/security/
  recovery qualification passes.
- Phase 5 CP5-A through CP5-D passed on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-05/`; CP5-E remains a deferred
  installed-release blocker.
- The versioned `governed.v1` contract and one backend orchestrator now own
  admission, DMRF, retrieval, deterministic DSQP, TruthCore/KA preflight,
  provider execution, validation, persistence, and trace state.
- Built-in chat, gateway/replay/stream, compatible facades, the public TruthCore
  adapter, persona/video callers, and SDK service clients use the canonical
  boundary or an explicit unavailable boundary. Simulation stops at its Phase
  10 boundary and does not fabricate execution.
- Exact trace-stage and causality tests pass for success, policy block, provider
  failure, cancellation, and internal failure. Unmeasured confidence remains
  null pending Phase 6.
- Final Phase 5 validation reports 1,895 backend tests (18 skipped), 402
  frontend tests, and 25 SDK tests passed, plus production frontend/Electron,
  route, migration, source-quality, schema, lockfile, secret, and error gates.
- Phase 6 CP6-A through CP6-E passed on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-06/`; CP6-F installed provider/human
  acceptance remains deferred and release-blocking.
- The canonical path now uses typed source provenance, trace-bound evidence,
  stable claim/citation offsets, persisted relationship/validator records,
  `dle-confidence.v1`, explicit Not measured state, and one-cycle bounded
  finalize/refine/abstain/block convergence.
- TruthCore publishes `truthcore-preflight.v1`; stale product-specific routing
  and hash-vector convergence were removed from the production contract.
- Phase 6 classified all 125 then-registered KAs and enabled 11 deterministic
  entries, but the 2026-07-25 review proved that classification did not complete
  the subsystem. Phase 18 established lossless identity and source availability;
  Phase 19 now owns production wiring, individual proof, effect integration,
  and product workflow completion for every preserved KA capability.
- Golden corpus `2026.07.13.1`, automated thresholds, provider/model drift gate,
  human rubric, and AI system card are versioned. Deterministic local checks
  pass; OpenAI, Google, blinded review, and owner approval remain pending.
- Phase 7 CP7-A through CP7-E and CP7-G passed on 2026-07-13. Evidence is under
  `reports/production-readiness/2026/phase-07/`; CP7-F installed live-provider
  acceptance remains deferred and release-blocking.
- One generated OpenAI/Google provider manifest now controls Python, TypeScript,
  tests, product copy, and model support. Provider execution is backend-owned,
  async, deadline-bound, cancelable, circuit-broken, and has no silent
  cross-provider failover.
- Every provider attempt consumes the server call budget and writes a
  content-free egress/usage record. Session/day/month call and token ceilings,
  optional known-price spend ceilings, unknown-price truth, warning confirmation,
  and owner review/export/reset controls are implemented.
- Offline replay accepts only network/provider-outage/timeout failures, encrypts
  bounded expiring payloads, preserves idempotency, and re-runs policy. Current
  governed SSE is accurately labeled buffered pending Phase 8 native delivery.
- Final Phase 7 validation reports 1,945 backend tests (18 skipped), 402 frontend
  tests, and 25 SDK tests passed, plus frontend typecheck/lint/build, Ruff,
  compilation, generated-manifest, and 17-revision migration-head checks.
- Phase 8 CP8-A, CP8-D, CP8-E, and CP8-H passed; CP8-B, CP8-C, CP8-F, CP8-G,
  and CP8-J passed at the source/engineering boundary with their installed,
  recovery, failure/load, or visual proof retained. CP8-I remains deferred and
  release-blocking. Evidence is under
  `reports/production-readiness/2026/phase-08/`.
- The versioned `dle-gateway.v1` contract now covers strict native sync, live
  governed SSE, durable async/status/result/cancel, idempotency, capabilities,
  owned trace retrieval, stable errors, and a bounded OpenAI-compatible facade.
- PostgreSQL owns client/key lifecycle, virtual models, idempotency, durable jobs,
  and result references. Redis owns atomic minute/day/concurrency admission and
  content-free job coordination. Encrypted large job results use the seventh
  required `gateway-results` object bucket.
- The desktop separates outbound Provider Connections from inbound Client
  Gateway administration. Python SDK 0.7.0, a TypeScript SDK, examples,
  compatibility controls, API documentation, runbooks, and ADR-0005 are current.
- Final Phase 8 validation reports 1,993 backend tests (18 skipped), 403 frontend
  tests, 30 Python SDK tests, and 5 TypeScript SDK tests passed, plus frontend
  typecheck/lint/build, Ruff, compilation, contract-diff, documentation, and the
  21-revision migration head `b7c8d9e0f1a2`.
- Phase 9 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-09/`; rebuilt-installed causal
  retrieval and Knowledge/Graph acceptance remain explicit release gates.
- Electron-selected files and folders are acquired into a bounded app-owned
  staging area before parsing. Path, reparse/link, device/UNC, special-file,
  content-signature, archive, decompression, page, file-count, byte, and parser
  time defenses fail closed and write versioned content-defense results.
- PostgreSQL now owns durable ingestion jobs, files, chunks, and attempts;
  Redis carries content-free queue, lease, state, cancellation, and progress
  events. The registry covers 77 PostgreSQL entities and 30 logical contracts,
  with migration head `c8d9e0f1a2b3`.
- Approved original and normalized artifacts use the eighth required bucket,
  `knowledge-sources`. Completion requires the expected PostgreSQL, Neo4j,
  Chroma, original-object, and normalized-object revisions; consistency scan,
  repair, update, retry, and reference-aware deletion are implemented.
- Retrieval validates authoritative source, permission, retention, hash,
  defense, embedding, and materialization state; considered/selected/rejected
  decisions and graph context are traceable. UnifiedMemory v2 separates working
  from validated trust and adds review, export, deletion, compaction, recovery,
  integrity hashes, and v1 migration under ADR-0006.
- Knowledge, Graph, ingestion settings, memory settings, and run-detail pages
  now expose real state and navigation without synthetic compliance or status
  labels. Final Phase 9 validation reports 2,033 backend tests passed (18
  skipped) and 407 frontend tests passed, plus frontend typecheck/lint/build,
  Ruff, and Python compilation.
- Phase 10 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-10/`; rebuilt-installed simulation,
  live-provider, service, and artifact proof remain explicit release gates.
- ADR-0007 selects `backend/simulation/multi_agent_engine.py` as the sole
  user-triggered authority under `dle-simulation.v1`. Core/FROST and legacy
  engines are reference-only and no production entry point instantiates them.
- Quick, standard, and deep plans declare exact 4/5/7 provider-call ceilings.
  One simulation-only adapter enforces call, token, cost, timeout, cancellation,
  pause, and content-free attempt-ledger limits without recursively invoking
  `governed.v1`.
- PostgreSQL now owns sessions, steps, events, provider calls, evidence,
  checkpoints, artifacts, cancellation, and terminal state; Redis is
  content-free coordination; required transcript/result objects use the
  `simulation-artifacts` authority. Live measured summaries/relationships are
  eligible for Chroma/Neo4j materialization.
- The desktop Simulation Monitor exposes preflight provider/call/token/tool/cost
  admission, real progress, run/pause/resume/retry/cancel, artifacts, results,
  and explicit Not measured confidence. Fixed-seed output is qualification-only.
- Final Phase 10 validation reports 2,050 backend tests passed (18 skipped) and
  410 frontend tests passed, plus frontend typecheck/lint/build and Ruff.
- Phase 11 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-11/`; rebuilt-installed file/network,
  lifecycle, store, hostile-fixture, and Electron gates remain explicit.
- ADR-0008 selects MCP `2025-11-25` local stdio. Exact command/scope consent,
  DPAPI secrets, durable PostgreSQL/Redis/object state, named cancellation,
  Windows process-tree containment, governed untrusted results, hostile fixture
  tests, and truthful owner controls are implemented.
- Final Phase 11 validation reports 2,094 backend tests passed (18 skipped) and
  411 frontend tests passed, plus frontend typecheck/lint/build, Ruff, migration,
  schema, and documentation gates.
- Phase 12 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-12/`; installed workflow/store,
  packaged visual/scaling/high-contrast, and NVDA acceptance remain open.
- Phase 13 reached its engineering checkpoint on 2026-07-14. Evidence is under
  `reports/production-readiness/2026/phase-13/`; installed correlation,
  failure-injection, redaction/no-egress, diagnostics/support, and 24/72-hour
  soak acceptance remain open.
- Backend/Electron logs share `dle.log.v1`; request/background correlation,
  external telemetry disabled/unapproved, authenticated Diagnostics, and previewed,
  confirmed, re-redacted, hashed, retained, optionally encrypted support bundles
  are implemented.
- Typed failures and critical-boundary semantics are enforced. The regression
  inventory records 1,104 broad/bare catches in 321 files and zero module
  `logging.basicConfig` calls. The real import analyzer records four open cycles
  rather than emitting the former fabricated pass.
- Compliance/status/report paths are evidence-backed self-assessment/control
  maps; empty evidence is Not measured and no certification/coverage is invented.
- Final Phase 13 validation reports 2,135 backend tests passed (18 skipped), 419
  frontend tests passed, 28 axe-clean routes, and 10/10 browser
  readiness workflows; typecheck, Electron build, Next build, Ruff, and Python
  compilation pass.

## Historical 4.4.3 next action — superseded by the October 28 R-3 restart

The artifact-specific sequence below is retained history. Follow the current
October 28 restart at the top of `HANDOFF.md` and the R-3 work above; do not
resume implementation from this older installer checkpoint.

The documentation/evidence closure is published and its replacement GitHub
jobs pass. Continue only with `DataLogicEngine Setup 4.4.3.exe` bound to commit
`171ba1db...` and SHA-256 `a9c80380...d377c5a`; the artifact bound to commit
`103f52e5` is superseded source-relative evidence only. The installed 4.4.3
runtime is healthy and its core files match the extracted payload, but that
narrow observation does not close lifecycle or provider acceptance. Prove a
normal Google chat invokes the configured provider once, releases
through Layer 10, and exposes persisted validation telemetry. Restore or
replenish OpenAI quota and rerun `gpt-5.6-sol` with High reasoning without
exposing or re-entering stored keys. After both provider checks pass, obtain
owner-authorized production signing material and rebuild/sign/timestamp from
the then-current exact commit before treating the result as a CP19-M candidate.

Only after that replacement hash exists, resume elevated per-machine install/
upgrade/repair/uninstall, retained-data, Diagnostics service-role, installed
Phase 9-13, provider corpus/blinded-human, visual/scaling/high-contrast/NVDA,
protected-volume lifecycle/backup/recovery, independent review, pilot, and
24/72-hour soak acceptance. Bind CP16-G/CP17-E only to the replacement artifact.

Continue to retain every CP15-A through CP15-H installed/signed/manual gate,
legal/distribution NO-GO, automatic-update disablement, and object-store
production-approval false until their required evidence exists.

### Parallel compliance-remediation entry point

The CR workstream above runs alongside the CU-2 sequence and does not gate on
it. Its agent entry point and corpus are now present. CR-A0 remains a human gate
until the owner explicitly dispositions it; do not introduce a broad line-
ending rewrite as part of this closure. After that disposition, execute CR-A0
and then CR-A1 on
the remediation branch defined by the plan.

Owner decisions outstanding and blocking: the replacement name for the
confidence score (CR-D1), the FIPS module choice (CR-E6), evaluation-set ground
truth (CR-F2), disposition of the January standards assessment (CR-D6), and
approval before any test is retired (CR-A3, CR-D3).
