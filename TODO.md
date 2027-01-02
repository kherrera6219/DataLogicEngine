# DataLogicEngine Production TODO

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-005 |
| Title | Open production work and release blockers |
| Document version | v1.48.0 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Product owner, engineering, assurance, and release reviewers |
| Owner | Production Program Owner |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md` and validated phase evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-26 |
| Next-review trigger | Phase checkpoint, blocker disposition, or release-decision change |
| Requirements and evidence | Active plan and `reports/production-readiness/2026/` |
| Active plan | `PRODUCTION_COMPLETION_PLAN_2026.md` v1.85.0 |
| Supporting compliance program | `docs/compliance/REMEDIATION_PLAN.md` (CR-A0 … CR-G12); agent entry point `AGENTS.md` |
| Completed phase | Phase 18 closed incomplete with all unresolved integration transferred without waiver |
| Current phase | Phase 19 release program with compliance remediation Phases B, D and E in progress. The Phase F offline evaluation passed. Human labels, installed acceptance, signing and CP19-M remain open. |
| Release decision | Production/public release: **NO-GO** |
| Historical backlog | `docs/archive/session-history/TODO_through_2026-07-12.md`, `docs/archive/session-history/TODO_history_2026-07-13_through_2026-12-13.md`, and `docs/archive/session-history/TODO_history_2026-12-13_checkpoint.md` |

This file contains current open work only. Detailed requirements, stop
conditions, and exit gates remain authoritative in the active root plan.

## Coding backlog

Kevin assigned the next development work to **Gemini Orchestrator / Neon
Swarm**. Kevin remains the sole human reviewer. Start with the
[handoff](HANDOFF.md#development-handoff) for build identity,
prior decisions and safe starting points. This is a prioritized index of
existing work. Check [scope and dependencies](docs/compliance/remediation_tasks.json)
and [approval rules](AGENTS.md) before implementation. These priorities
do not authorize a contract change, data migration, live request or release.

### User-facing work

- [x] **PER-02 and CON-06 · Open long conversations quickly.** At
      `507ab89d`, Chat shows recent turns first and preserves the reading
      position when loading earlier messages. [Measurements and checks](docs/VERIFICATION_VALIDATION_REPORT.md#opening-long-conversations)
      cover 50, 500 and 5,000 synthetic pairs.
- [x] **PER-02 and CON-06 · Reduce history transfer size.** Kevin approved
      [optional paging](HANDOFF.md#long-conversations) on January 1.
      `365d157d` requests recent messages first and preserves complete
      follow-up context. At 5,000 synthetic pairs the [first response](docs/VERIFICATION_VALIDATION_REPORT.md#paged-chat-history)
      fell from 3,321,633 to 16,693 bytes. Unpaged requests are unchanged.
- [x] **R-3 · Compare search methods and check the candidate store.**
      [Synthetic results](docs/VERIFICATION_VALIDATION_REPORT.md#local-search-screen)
      cover paraphrases, exact copies and unrelated queries. Profiled
      stores now resolve their own collection names. Family checks reject
      incomplete inventories and changes in row count.
- [x] **R-3 · Check competing revisions and interrupted batches.** The
      [new synthetic cases](docs/VERIFICATION_VALIDATION_REPORT.md#search-revisions-and-migration-checks)
      cover long documents and two owners. The disabled prototype checks
      destination changes, cancellation and retries. A separate inventory
      check detects unexpected parent IDs, including equal-count substitutions.
- [x] **R-3 · Verify restart and deletion on disposable data.** The
      [checkpoint and reconciliation checks](docs/VERIFICATION_VALIDATION_REPORT.md#restart-and-inactive-index-checks)
      cover process exits, complete fixture inventories and remnants
      after a deletion reaches only one of two profiles.
- [x] **R-3 · Exercise inactive profiles on embedded Chroma.** The
      [disposable deletion drill](docs/VERIFICATION_VALIDATION_REPORT.md#inactive-profile-deletion-drill)
      checked the full catalog and retried interruptions within and
      between profiles. The old index and another owner remained intact.
- [x] **R-3 · Rehearse migration on disposable services.** The
      [PostgreSQL and Chroma drill](docs/VERIFICATION_VALIDATION_REPORT.md#disposable-search-services)
      at `e7748fea` verified resume, complete fixture parity, conflicting
      writes, a test routing switch and rollback, and owner deletion retry.
- [x] **R-3 · Protect restore and interrupt a route change.** The
      [pre-rebuild checks](docs/VERIFICATION_VALIDATION_REPORT.md#pre-rebuild-checks)
      cover profile refusal, catalog changes, PostgreSQL statement limits,
      and loss of a connection during a fixture switch and rollback.
- [ ] **R-3 · Qualify migration.** Establish which profiles are
      inactive from authoritative runtime records. Verify all retention
      and restore paths across them and bound blocking calls under the lock.
      Demonstrate safe cutover and rollback under concurrent writes, restart
      and cancellation. Keep staging disabled and existing data untouched
      until the [migration prerequisites](HANDOFF.md#local-document-search)
      and owner decisions are satisfied.
- [x] **OBS-06 · Warn about overdue queued jobs.** Diagnostics at
      `d97e4e49` shows the signed-in owner's queue, the last complete check,
      warning duration, acknowledgement and recovery. A complete empty
      reading closes an incident. [Checks](docs/VERIFICATION_VALIDATION_REPORT.md#local-queue-warnings)
- [ ] **OBS-06 · Qualify remaining signals.** Kevin chose to keep backup
      and audit replica status unknown with local verification instructions.
      Automated readings require approved evidence sources. Agree on
      thresholds for pre-deadline stalls and audit delay before reporting
      either. [Operator workflow](HANDOFF.md#local-operator-warnings)
- [x] **CR-F2 · Prepare private review.** The [loader](evals/datasets/README.md)
      checks the bytes bound to the manifest and counts coverage on held-out
      examples only. The private workspace starts with zero reviewed cases.
- [ ] **CR-F2 to CR-F5 · Measure answer quality.** Kevin supplies or approves
      source rights, human labels, rubric and held-out split first. Then
      measure score availability, calibration and unsupported claims,
      distinguishing a correct refusal, an unnecessary refusal and a failed
      request. Publish the methodology, sample counts and limitations in
      the generated system card for the evaluated build. Preserve missing
      scores as missing. [Evaluation sequence](HANDOFF.md#answer-quality)

### Production engineering and optional features

- [x] **CR-E2 and CR-E3 · Compare license inventories and select OpenCV notices.**
      [Evidence review](docs/VULNERABILITY_MANAGEMENT.md#pre-rebuild-license-review)
      covers both hosted inventories, the nine shared gaps and the Windows
      build rule for both notices.
- [ ] **CR-E2 and CR-E3 · Verify the actual payload.** Check the installed
      notices, native components and corresponding source. Resolve missing
      evidence, review Windows OCR support and obtain redistribution decisions.

- [ ] **OPS-01 and OPS-02 · Qualify a trusted installation.** After owner
      approval, implement a separate authorization path for the five
      production services. Keep the engineering manifest unable to authorize
      itself. Reject absent, mismatched or unapproved components. Verify
      signed upgrade, repair, rollback and recovery on clean hosts. Track
      reproducible builds and provenance separately under CR-E3 and CR-E5.
- [x] **CR-B3, CR-B5 and CR-B6 · Verify source behavior.** The
      [audit and network checks](docs/VERIFICATION_VALIDATION_REPORT.md#audit-and-network-evidence)
      cover interrupted transports, a governed loopback request, its
      journal entries and configuration agreement after policy changes.
- [ ] **CR-B3 to CR-B6 · Qualify the installed build.** Complete the
      [Phase B exit criteria](#phase-b-open-work). Local generative
      providers remain deferred under ADR-0012.
- [x] **CR-G9 · Check synthetic support exports.** Kevin approved
      the source review and redaction fixes. [Bundle checks](docs/VERIFICATION_VALIDATION_REPORT.md#support-exports-and-provider-selection)
      include the CLI preview, every archive member and rotated logs.
- [ ] **CR-G9 · Verify installed exports.** Repeat after installed
      audit qualification using only authorized synthetic material.
- [x] **CR-E6 · Select a provider and report startup status.** Kevin
      chose [Windows CNG](docs/CRYPTOGRAPHY.md#pluggable-crypto-provider-interface).
      Cross-provider reads, rotation and rewrapping used disposable keys.
- [x] **CR-E6 · Recover interrupted key updates.** The
      [synthetic checks](docs/VERIFICATION_VALIDATION_REPORT.md#pre-rebuild-checks)
      exercised registry write failure, process exit, historical keys,
      wrong secrets, a damaged pending salt and a stale writer.
- [ ] **CR-E6 · Qualify the module and full key lifecycle.** Verify the
      exact installed Windows build and approved operating mode. Keep
      validation claims open.
- [ ] **Optional saved-trace replay.** Leave the current HTTP 501 contract
      intact until Kevin approves a linked rerun design. A future replay
      must recheck permissions and policy, avoid duplicate charges, create
      a distinct run linked to its parent and preserve the original evidence.
- [ ] **Optional preference-pair export.** Keep database export of preferred
      and rejected answers disabled until genuine rejected candidates have
      verified provenance and Kevin approves how they would be retained.
      [Production and optional work](HANDOFF.md#production-and-optional-work)

### Testing the prepared build

- [x] **CHAT-QC-06 · Package inspection.** Verified the unsigned
      [Windows test build](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933570148)
      at `68e714b4` and exercised the packaged interface with synthetic
      responses. [Build identity and results](HANDOFF.md#which-build-to-test)
- [ ] **CHAT-QC-06 · Installed experience.** Wait for Kevin to confirm a
      verified encrypted backup receipt and app closure before visible
      Setup. Verify the installed bytes, then check new and reopened
      conversations, answer visibility, refusal reasons, trace links and
      scrollback. Keep live-provider tests separately authorized. Record
      whether a response was withheld, failed or simply out of view.
      [Acceptance procedure](HANDOFF.md#installed-chat-checks)

The [PR90 register](reports/production-readiness/2026/pr90/Remediation-status-4.6.0.csv)
is a dated assessment. Later fixes and testing can supersede individual
entries. The remaining qualification work below still applies.

## PR90 follow-up

**January 1, 2027 · 4.6.0 · Release blocked.** Start at the
[latest handoff](HANDOFF.md#development-handoff). The [full report](reports/production-readiness/2026/pr90/README.md)
contains all 14 areas, evidence, recommendations and acceptance checks.
The [register at `a8aa70ec`](reports/production-readiness/2026/pr90/Remediation-status-4.6.0.csv) records 25 locally
verified cases, 49 partial responses, 3 recorded decisions and 13 items
requiring qualification. Use the [original PDF](reports/production-readiness/2026/pr90/Production-readiness-review.pdf)
for the review at `2ab5866e`. The initial register deliberately retains
the original open status.

- [ ] **CHAT-QC-06** Complete the [installed checks](#testing-the-prepared-build)
      for the verified candidate. Keep installed and live-provider results separate.
- [x] **UP-6.1 / UP-6.2 / UP-6.3 documentation & tooling pass (2026-12-31):**
      documented Werkzeug `make_server` vs Waitress + `ADR-0010` 5-service
      trade-offs + UP-6.5 DB pool formula & persona cache note
      (`docs/ARCHITECTURE.md`, `docs/DEPLOYMENT_HARDENING.md`); published
      approved numeric RPO (`24h` daily / `0` graceful) & RTO (`30m`) with
      isolated 6-component `.dlebackup` CLI tests
      (`tests/storage/test_restore_managed_backup.py`; December 26 hold stays
      open pending physical clean-VM Windows 11 drill); created
      `docs/RELEASE_SIGNING.md` (`DLE-09-029`, pending register sync) and
      hardened deterministic build flags (`frontend/electron-builder.yml`,
      `frontend/build_installer.ps1`,
      `.github/workflows/release-installer-signing.yml`). `production_authorized`
      remains `false`, `CP19-M` and `CHAT-QC-06` remain open.
- [x] Record the [failed npm audit and approved correction](docs/VERIFICATION_VALIDATION_REPORT.md#frontend-dependency-audit).
      Check both runtime and development dependencies without exclusions.
- [x] Confirm the corrected hosted audit, Windows packaging and both
      suites [on the same revision](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-integration-checks).
- [x] Verify that GitHub marked Dependabot #798, #804 and #805 fixed
      on `main` without dismissal after [PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153).
- [ ] Reconcile default branch alerts and scan results on each change.
      Keep alert and branch decisions separate.
- [x] Restore both gateway bindings, keep the readiness assertions and
      [verify the approved source changes](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-phased-repairs).
      Both additional local Windows runs have been used. The second
      failed only on malformed JSON. The [focused repair](docs/VERIFICATION_VALIDATION_REPORT.md#local-windows-qualification)
      passed 151 tests. Obtain a new decision before any further retry.
- [x] Address CodeQL #689 and #690, the ARC-01 import cycle, the
      [v1 compatibility issue](docs/VERIFICATION_VALIDATION_REPORT.md#gateway-client-and-database-evidence)
      and concurrent PostgreSQL admission. The SDK keeps plain lists
      and uses explicit opt-in for pagination. Coverage includes denial codes,
      conflicting score rejection and pre-dispatch chat cancellation.
- [x] Check archive admission and stale deletion receipts, block job
      dispatch during service failures and drain, preserve the upgraded
      owner record, distinguish local contention and retain video references.
      Use [confirmed-deletion evidence](docs/VERIFICATION_VALIDATION_REPORT.md#confirmed-profile-deletion)
      for the scope of DAT-06.
- [x] Verify the [corrected push and recovery checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-recovery-and-client-checks).
      Hosted checks passed at `c8d403d9`. The recovery phase checked
      pending gateway objects, live SQL revisions, retention across
      processes, lost workers, shutdown receipts and HTTP 202 clients.
- [x] Reproduce the Windows ingestion race at `68aebbb5`, commit the
      [sync status and outbox together](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-ingestion-status-correction)
      and verify the first visible result without changing the original test.
- [x] Confirm hosted correction `1c9c4c53` and run the [local boundary checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-local-boundaries).
      Verify session rotation, configuration, authority, path controls,
      offline provider fields and approved document error responses.
- [ ] Qualify step 5 on the installed candidate. Include concurrent
      sessions, revocation and recovery with Redis, all roles and aliases,
      key recovery, ACLs, packaged origins, parser memory and provider
      disclosures. Obtain separate authorization for live operations.
- [x] Verify [the hosted correction at `4e65ec25`](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-hosted-verification-at-4e65ec25).
      Both backend suites, combined coverage, Docker and security passed
      after the CR-D5 evidence refresh. All 213 classifications matched.
- [x] Check the final PR #153 revision `572b26d6` against its own results.
      [The three required GitHub Actions checks](docs/VERIFICATION_VALIDATION_REPORT.md#branch-checks-and-hosted-suites)
      now apply to `main` only.
- [ ] Qualify recovery, service stops and explicitly confirmed deletion
      with disposable data on the real five-service stack. Preserve
      uncertain results and the second owner. Obtain a separate decision
      on tenant scope, legal holds and any disposal schedule.
- [ ] Keep [OPS-01](reports/production-readiness/2026/pr90/README.md#ops-01) and [OPS-02](reports/production-readiness/2026/pr90/README.md#ops-02)
      blocked. Require owner approval of the five service identities, provenance,
      digests and redistribution rights. Obtain trusted signing, timestamp
      and rollback evidence for one immutable candidate.
- [ ] Finish [steps 1–4](reports/production-readiness/2026/pr90/README.md#prioritized-roadmap) on the signed candidate.
      Confirm key custody, power loss and restart, service identity,
      supported client versions and the approved egress boundary.
      Use disposable data only.
- [x] Verify both [fresh import orders](docs/VERIFICATION_VALIDATION_REPORT.md#source-repairs-and-regression-checks)
      after removing the Windows helper cycle. Keep the remaining
      [ARC-01](reports/production-readiness/2026/pr90/README.md#arc-01)
      dependency review separate.
- [x] Verify the hosted boundary phase at `99ee70bb` and the [synthetic load checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-load-and-recovery).
      Cover queue pressure, dispatch fairness, cancellation after dispatch,
      retry timing, cache isolation, history, cleanup and interrupted restore.
- [x] Reproduce the [Linux setup error](docs/VERIFICATION_VALIDATION_REPORT.md#hosted-checks-at-89dd61be)
      at `89dd61be`. With Kevin's approval, [repair UUID storage](docs/VERIFICATION_VALIDATION_REPORT.md#uuid-storage-in-new-tables)
      for new ORM tables. Verify numeric and exponent-shaped values,
      foreign keys and native PostgreSQL type compilation. Preserve the
      deletion assertions and all existing data. One corrected push approved.
- [x] Run [step 7 and 8 source checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-keyboard-and-quality-checks)
      through `696c6e2f`. Verify keyboard focus, interrupted streaming and deliberate retry,
      interleaved and recovered jobs, audit storage faults, transaction
      order, four worker lifecycles and the registered installer hash.
- [x] Implement Kevin's [account and publication decisions](docs/VERIFICATION_VALIDATION_REPORT.md#account-and-publication-decisions).
      Verify unreadable preferences, opt-out during persona work, withheld
      results, rollback, capture exclusion and withdrawal of pending memory.
- [x] Run [step 9 source checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-operational-checks)
      for ARC-03, ARC-05, OBS-05, PER-06, SEC-08, TST-05, CFG-06 and OBS-06.
      Keep synthetic measurements separate from installed qualification.
- [x] Prepare [step 10 source evidence](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-step-10-assurance-checks)
      for retrieval trust (ARC-04), stage effects
      and answer quality (ARC-06, TST-06), audit custody and deployment
      boundaries (PRV-03 through PRV-06) and accessibility (UX-05).
      Record missing approvals, evidence and reviewer decisions separately.
- [x] Repair the [Windows fixture](docs/VERIFICATION_VALIDATION_REPORT.md#windows-transcript-order)
      at `655cd34e`. Preserve all assertions and product ordering.
- [x] Verify [ARC-04](docs/VERIFICATION_VALIDATION_REPORT.md#retrieval-and-budget-admission)
      with a real SQLite budget ledger, matched ownership, concurrent
      admission, durable receipts and an unrelated rollback.
- [x] Check [PRV-03 and PRV-05](docs/VERIFICATION_VALIDATION_REPORT.md#owner-audit-exports-and-dated-evidence)
      with a nonempty owner export, temporary cleanup, rejection outside
      explicit bounds and dated evidence on every PDF page.
- [x] Verify [UX-06](docs/VERIFICATION_VALIDATION_REPORT.md#chat-time-display)
      through a clock change and recheck the [three release safeguards and QUA-05](docs/VERIFICATION_VALIDATION_REPORT.md#release-safeguards-and-score-compatibility).
- [x] Verify [Windows, Linux and coverage at `f3775f60`](docs/VERIFICATION_VALIDATION_REPORT.md#hosted-verification-at-f3775f60).
      Both platforms accounted for all 5,347 tests. The 19 Windows and
      26 Linux skips are recorded separately.
- [x] **PRV-03.** [Verify 100,000 and 100,001 events](docs/VERIFICATION_VALIDATION_REPORT.md#december-30-source-checks)
      and measure peak working set. Confirm HTTP 422 on overflow, the
      manual one-day retry and refusal on damaged custody records.
- [ ] Repeat on minimum supported hardware with multiple days, variable
      record sizes and concurrent exports. Check live time zone changes
      and long translated labels on the installed client.
- [x] **CR-E3.** Reject incomplete generated inventories in the comparator.
- [ ] Follow the [installer qualification checklist](docs/RELEASE_READINESS_RECORD.md#installer-qualification-checklist).
      Two isolated builds, a signed candidate and independent lifecycle
      testing still require evidence and authorization.
- [ ] Complete the independent parts of step 10. Establish audit custody
      and the support window. Confirm use-case and supplier review, agree
      on the labeled set and split, and run the approved paired and blinded
      comparisons. Retain signed-build and Windows accessibility requirements.
- [ ] Complete the steps 6–8 qualification. Measure PostgreSQL user
      concurrency and rows scanned, maximum-size restores, Redis key
      growth, rendering of long histories and sustained service load.
      Verify installed keyboard navigation, cancellation, error correlation
      and screen reader announcements. Resolve native OCR redistribution and frozen import
      questions. Review the [skip register](docs/VERIFICATION_VALIDATION_REPORT.md#skip-register).
      Independent Linux visual review remains open. Keep the Windows references.
- [ ] Complete steps 9–11 on an authorized signed build. Include two clean hosts,
      upgrades, repair and rollback, recovery drills, independent traffic
      observation, resource and soak measurements, accessibility, provider
      and blinded answer quality checks. Retain independent review and CP19-M.
- [ ] For every follow-up, record the finding ID, tested revision, artifact
      hash if applicable, observed result, remaining risk and disposition.
      Preserve dated evidence and update the handoff. A local pass alone
      cannot close a release gate.

The December 26 checklist below is an earlier installation checkpoint.
Its launch and upgrade instructions do not apply to this review.

## December 26 checkpoint

Use the [December 26 handoff](HANDOFF.md#december-26-restart-point) for the
checkout, exact installer, evidence paths and decisions. Resume in this order.

- [x] Rebuild 4.5.0 from the Stage 4 source. Verify the unsigned
      [candidate installer](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51918823943)
      at `16d1fc60` and install it on this workstation. All 5,165 expected files,
      the five Electron flags and Windows registration passed verification.
- [ ] Verify the new chat recovery candidate against its own release manifest
      before using it. Check retained queue ownership and inspect saved answers
      without dispatching pending requests. Verify new installed files against
      the matching inventory. Keep the earlier installer evidence separate.
- [ ] Confirm the retained profile has a verified encrypted recovery point
      with Kevin before first use. Follow the [backup procedure](docs/MAINTENANCE_DISASTER_RECOVERY.md#backup-procedure).
      Keep the recovery passphrase out of chat, logs and the repository.
- [ ] With Kevin, check [installed startup](docs/INSTALLATION_GUIDE.md),
      service readiness, migrations, sign-in, retained settings, sessions,
      knowledge, traces and offline queue ownership. Verify citation exports,
      review holds and a clean restart without paid calls. Record any failures
      and obtain human visual approval. Do not reinstall solely to resume.
- [ ] Recheck [PR #150](https://github.com/kherrera6219/DataLogicEngine/pull/150).
      Resolve the [Pillow finding](HANDOFF.md#pillow-exposure-assessment)
      when a patched dependency is available. Rerun both audits, coverage,
      Docker and all required Windows and Linux checks on the integration
      revision before merge. Local error 623 remains a separate build issue.
- [ ] **Stage 4.2** — Kevin confirms source rights and approves the labels,
      rubric and split between development and held-out data for the
      proposed 200 cases.
      Validate the private records, create and verify a new snapshot with
      the [dataset tools](evals/datasets/README.md), then record his acceptance.
- [ ] **Stages 4.3–4.4** — After entry gates, dataset acceptance and explicit
      budget approval, compare the same model alone, with retrieval and
      with full DLE. Measure accuracy, false refusals, calibration, component
      contributions, latency and cost on matched cases.
- [ ] **Stages 5–7** — Qualify a reproducible signed build, security and
      offline boundaries, upgrade and recovery, sustained installed operation
      and supported providers. Obtain Kevin's release decision before publishing.

## December 25 checkpoint

- [x] Reconcile PR #143 with the enterprise README, contract index and release history.
- [x] Record the owner's [one-time source merge decision](HANDOFF.md#december-25-restart-point)
      for PR #148. The normal checks still apply to subsequent merges.
- [x] Verify main `7c96e26d`, including the Windows job and both failed
      audits. See the [December 25 results](HANDOFF.md#december-25-restart-point).
- [x] Exercise the Pillow upload and OCR paths without invoking native OCR.
      Keep the [exposure assessment](HANDOFF.md#pillow-exposure-assessment)
      open until a patched dependency passes both audits.
- [x] Verify successful and failed full-request retries with disposable
      memory. Reconstruct signed and encrypted citation evidence offline.
- [x] Return 501 for unavailable trace replay. Check both Python clients,
      the separate offline retry route and missing or stale receipts.
      See the [local evidence](reports/remediation/2026-12-25-CP19-local/recovery_checks.json).
- [x] Verify overlapping queue claims, account isolation, cancellation,
      process exit and failed settlement after a stored answer.
      See [execution receipts](reports/remediation/2026-12-25-Stage3-local/execution_checks.json).
- [x] Verify source client parity, export reconstruction, claim access
      and keyboard recovery. [Review the candidate comparisons](reports/remediation/2026-12-25-Stage3-local/ui-independent-review.json).
- [ ] Obtain human visual baseline approval and installed acceptance.
- [x] Reconcile the [866e10fd results](README.md#verification-snapshot)
      for [PR #149](https://github.com/kherrera6219/DataLogicEngine/pull/149).
      Windows and PostgreSQL passed. Both dependency audits failed.
- [x] Verify the Stage 4 unpacked build, archive, fuses and 5,164 copied files.
- [ ] Resolve Windows error 623 in the local build shell. The [December 26 checkpoint](#december-26-checkpoint)
      tracks the separate Windows candidate installation and open acceptance checks.
- [x] Verify the Stage 3 merge at `eb6c5f14` and reproduce all ten
      [Stage 4.1 source decisions](reports/evals/stage4-preflight.json)
      and the 54 positive and negative release challenges.
- [x] Validate Stage 4.2 [dataset import and snapshot tooling](evals/datasets/README.md).
- [ ] Obtain owner-supplied ground truth, source rights, reviewed splits
      and label acceptance. Keep synthetic cases separate from held-out data.
- [ ] Resolve formal entry gates and obtain independent budget approval
      before any paid comparison. Validate confidence measurement before calibration.
- [ ] Verify linked execution before offering true trace replay. Keep
      Stage 3 entry and release approval on hold.

## December 24 checkpoint

- [x] Recheck the [CP19-F repair](reports/remediation/2026-12-24-CP19-DEH-local/persona_attribution.json)
      on [PR #148](https://github.com/kherrera6219/DataLogicEngine/pull/148).
      Windows recorded 4,377 passes, 19 skips and zero failures or errors
      on `3b5f496d` before the dependency changes.
- [x] Prepare the five available dependency repairs on
      `enterprise/pr148-dependency-repair`. The owner authorized the
      required dependency updates. See the [Windows checks and limitations](HANDOFF.md#december-24-restart-point).
- [ ] Resolve [CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
      with a published patched Pillow version. Verify the hashes, regenerate
      the release lock and retest parsing, ingestion and packaging.
      The first two Linux audits failed on this finding.
- [ ] Run a clean Node 24 install and frontend tests with the new lock.
      Verify both dependency audits on the updated source.
      Confirm Windows and Linux tests, coverage, Docker and packaging on
      the exact integration commit. See the December 25 source exception.
      Keep the release block in place.

- [x] Preserve the [December baseline](reports/remediation/2026-12-24-CR-A0-local/BASELINE.md)
      and November evidence. Record both Windows runs and the test environment.
- [x] Repair path containment and retain the existing tests. The 55 focused
      cases passed and all original case IDs remain in collection.
- [x] Align the CR-D3 caller inventory and CR-D5 generator command in the
      [orders](docs/compliance/REMEDIATION_PLAN.md) and
      [task data](docs/compliance/remediation_tasks.json). Implementation
      gates remain open. Kevin deferred CU-3 to post-release maintenance.
- [ ] Requalify all 29 connector failures and all 19 skipped cases on Windows
      with the approved locks and isolated services. Run the full patched
      suite with zero failures and zero setup or collection errors. Preserve
      the 4,534 cases collected after the trace checks and justify changes.
- [ ] Recheck the effective Windows Backend Tests requirement on main at
      integration time. Retain the [source testing decision](docs/VERIFICATION_VALIDATION_REPORT.md#phase-a-source-testing).
- [x] Compare the 30-day control, 90-day substitution, duplicate sources,
      local title review and failed trace with a separate process after
      restart. See the [CP19-H results](reports/remediation/2026-12-24-CP19-H-local/memory_checks.json).
- [x] Test interrupted writes, cancellation during trace persistence,
      restore from backup, same-owner retries and identical text across
      separate owners, principals and tenants.
- [ ] Keep G01-G04 open. Verify server-side consent and approval records,
      sensitivity, source supersession, prior-state comparisons and all
      direct trusted-write callers. Verify full-request retries and reconcile
      orphaned quarantine records without repeating a billable operation.
- [x] Test simultaneous local writers, stale shutdown saves, record-specific
      withdrawal, failed confirmation and a process exit between replacements.
      See the [Windows results](reports/remediation/2026-12-24-CP19-DEH-local/integrity.json).
- [x] Reproduce the 90-day substitution through local ingestion, retrieval,
      release and storage. Verify refusal, correct owner recall and exclusion
      of stale memory before and after indexing. See the
      [ingestion replay](reports/remediation/2026-12-24-CP19-DEH-local/ingestion.json).
- [x] Check short answers, the 51st statement, competing links, distinct
      quotes at one URL, invalid measurements, evidence age, rejection
      redaction and KA-026 propagation. The [Windows selection](reports/remediation/2026-12-24-CP19-DEH-local/checks.json)
      passed with one Neo4j skip. Keep the scope and exceptions in the
      [handoff](HANDOFF.md#december-24-restart-point).
- [x] Record Kevin's December 24 decision to keep 2% confidence decay and
      block high-risk delivery. All 20 high-risk controls remained blocked,
      including four perfect scores. Standard risk retained its positive
      control. Preserve the 0.995 minimum and report policy refusals separately.
- [x] Exercise single, duplicate and multiple unverified web references.
      Show distinct excerpts in the chat Sources panel with provenance,
      explicit verification status and per-run isolation.
- [x] Exclude provisional records and incident links from owner exports
      and counts while keeping internal recovery snapshots complete.
- [x] Verify [saved evidence and trace downloads](reports/remediation/2026-12-24-CP19-DEH-local/trace_recovery.json)
      with repeated text and two excerpts from one page. Preserve the
      unverified designation. Reject mismatched run IDs and stale exports.
      Confirm that missing token counts leave the saved evidence readable.
- [ ] Keep G01-G06 open pending wider wording and scope controls, direct
      readers, installed storage and signed-build chat verification.
      Check keyboard navigation, scaling, offline recovery and trace display.
- [x] Apply Kevin's decision to block unpriced calls under dollar caps.
      Preserve the uncapped call and token controls. Test search with and
      without a cap and prior unpriced usage in the current month.
- [x] Recheck the three [G09 diagnostic failures](reports/remediation/2026-12-24-CP19-DEH-local/metering.json)
      with simulated dispatch and disposable SQLite. Verify atomic
      reservations, cancellation, retries and failed persona accounting.
- [x] Reconcile a matching synthetic receipt after the reserving process
      exits. Verify that duplicate and conflicting receipts cannot reassign
      or release a hold. Inspect the SQL generated for PostgreSQL offline.
- [ ] Keep Stage 3 entry and paid testing on hold. Exercise a disposable
      PostgreSQL server with competing independent clients, interrupted
      workers, lock failure and rollback. Establish receipt provenance,
      owner scope, provider-specific token bounds, tool costs and dated
      prices. Reconcile the approved budget before any paid run.

## December 21 checkpoint

- [x] Test restore compensation, legacy archive contents, profile export scope,
      missing token counts, governance fields and degraded audit receipts.
- [x] Reconcile the #143 draft against the current README and generated contract index.
- [ ] Complete the [review inventory](docs/audits/DataLogicEngine_Review_Inventory_2026-12-21.md)
      dispositions under the existing compliance work orders.
- [ ] Verify recovery, provider evaluations, connector permissions and private
      network restrictions on the exact signed candidate. Retain Phase A and B gates.

## December 19 checkpoint

See the [December 19 restart point](HANDOFF.md#december-19-restart-point).
Main is at `ed2efa7`; CI/CD, Security Scan and Deploy pass. The December 13
checkpoint is archived in
`docs/archive/session-history/TODO_history_2026-12-13_checkpoint.md`.

- [x] Fix the full-suite thread-leak check behind the December 13 Deploy
      failure and confine audit-log verification (PR #132).
- [x] Move to Next.js 16.5.2 and patch the `semver` advisory (PRs #133, #136).
- [x] Model selector across OpenAI, Gemini and Anthropic Claude (PR #134).
- [x] Expose `governance_score` in the SDKs (PR #135); Python 0.9.0 and
      TypeScript 0.3.0 also expose `sources` (PR #139).
- [x] Release 4.5.0 source: provider web search with citations, dynamic
      personas, Trace Explorer stage fix (PR #139).
- [x] UI cleanup: Knowledge, Tools group, merged settings pages, KA input
      examples (PR #140).
- [x] Rewrite the README and bring the active documentation up to date with
      4.5.0 (PR #141 and the December 19 documentation PR).
- [ ] Fix the three GDPR tests in `tests/integration/test_additional_coverage.py`
      that still expect invented success replies, then merge PR #142.
- [ ] Owner: dismiss the 12 remaining CodeQL alerts using the recorded triage.
- [ ] Rebuild the 4.5.0 installer from a recorded commit after PR #142, install
      it and run on-screen QC with a live Gemini chat, including web citations
      and the Sources panel.
- [ ] Publish input schemas for the 15 KAs without one and fix the 4 examples
      that do not validate.
- [ ] Installed acceptance with a real Anthropic key.
- [ ] Remove the unused `langchain_community` entry from `backend.spec`.
- [ ] The main Linux failure
      `test_evidence_dsqp_and_ka_are_causal_and_trace_matches_execution` seen
      at `a1e27513` has not recurred; reopen it if it fails again.
- [ ] Synchronize the local `.venv` with `requirements.lock`.

## Phase B open work

- [ ] **CR-B3.** The [guard](core/security/egress_guard.py) already enables
      auditing by default. Qualify crash recovery and transport coverage in
      an installed build. A pending start leaves the send outcome unknown.
- [ ] CR-B4/CR-B5: whole-product air-gap proof, then run the observer on a
      disposable Windows runner against real product traffic and produce the
      dated egress attestation.
- [ ] CR-B6: verify the egress configuration endpoint and CLI in an installed
      build.

## Remaining release gates
- [x] Require **Windows Backend Tests** on `main`, verify the effective rule
      and record the [Phase A source testing disposition](docs/compliance/README.md).
- [ ] Verify a current recovery point for the installed 4.4.6 retained data
      before replacement. Bind the patched engineering candidate to its
      source commit and digest, then execute installed acceptance for provider,
      fallback, saved-chat, audit and lifecycle behavior. Signed CP19-M
      acceptance and production release remain open.

## Post-merge Windows gateway failure

- [ ] Determine the cause of the intermittent governed-trace test failure on
  main `7351b3d5`. The post-merge Windows job failed once while the PR job,
  isolated test and a corrected full local run passed. Targeted CI diagnostics
  capture bounded failure and stage identifiers if the test fails again; they
  do not fix or waive the finding. The plugin-enabled Windows suite passed 3,549
  tests, 18 skipped and zero failures or errors. Preserve the metric-work stop.

## Chat provider and presentation installed checkpoint

- [ ] Complete installed validation for the opt-in desktop fallback, model
  identity, citation disclosure, answer rendering and saved trace work. On
  November 4 the isolated Windows suite passed 3,546 tests, 19 skipped, 35
  warnings and zero failures or setup/collection errors; 533 frontend tests,
  frontend lint and type checking also passed.
- [x] Resolve the existing repository-wide lint/format and mypy gate failures.
  Closed December 13: `ruff check .`, `ruff format --check .` and the mypy
  ratchet (zero errors) all run in CI (PRs #118, #121, #122, #124).
  History: On December 10 the
  full Ruff check reached zero findings without suppressions, and CI and the
  pre-commit check now run it unrestricted (PR #118). The format check
  remains open. On December 11 a locked mypy environment
  (`requirements-typecheck.lock`, mypy 2.4.1) and a per-file ratchet gate
  (`scripts/dev/check_mypy_baseline.py`, `config/mypy-baseline.json`) were
  added to CI; the baseline starts at 1,124 errors in 366 files and is being
  burned down to zero in batches.
- [ ] Isolate the DMRF test tracking path by default. A Windows suite run
  appended test records to the installed application's tracking log; the
  current workaround sets `MLFLOW_TRACKING_URI` to a temporary directory.
- [ ] Create and verify a coordinated retained-data backup and complete
  live-provider, fallback, saved-chat and full installed acceptance. The unsigned
  `11af8185` engineering build was installed on November 6; installed UI/backend
  hashes match the build and local health and readiness checks pass. The cold
  recovery copy is hash-verified but not restore-tested. Do not mark the earlier
  semantic retrieval repair or the release gate complete.
- [ ] Complete remaining hosted and installed acceptance for the owner-approved
  `oauthlib` 4.0.1 fix for `CVE-2026-49272`. The updated locks pass the local
  audit and full Windows suite, and the hosted security and Windows tests pass.
  The new engineering build was installed; the earlier post-merge dependency
  scan failed, while Cosign passed.

## November 2 metric-repair stop

- [ ] Follow the `AGENTS.md` three-failure stop: source was restored to green
      `330b849c`. Investigate the repeated full-suite gateway failure using the
      preserved patch/logs referenced by `HANDOFF.md` before further metric
      gate attempts; do not weaken the test or bypass the stop.
- [ ] Complete the L2/cosine scoring repair, SQL-authority semantic migration,
      audit-chain repair, documentation, and installed rebuild/acceptance. No
      metric code was committed or installed at this checkpoint.

## November 1 review-repair checkpoint

- [ ] Reverify GitHub checks for the final PR commit; they passed at `330b849c`.
      Python runtime audit and
      the frontend production audit pass locally; 38 moderate frontend
      build/lint findings remain for `minimatch` and `glob`. Preserve the
      isolated test-only Chroma boundary and its disclosed advisory status.
      The first new-lock Windows run had one unexplained failure; the test
      passed alone and the full retry passed 3,535 tests with 18 skipped.
- [ ] Repair the reviewed vector distance scoring, complete the safe SQL-backed
      semantic migration and activation, and repair audit-chain restart/read
      verification. Preserve the migration staging guard until its lifecycle
      and cutover prerequisites are proven.
- [ ] Complete documentation, source and installed validation, then rebuild and
      reinstall only after a current recovery point is verified. The previous
      4.4.6 installer is preserved in the private recovery set. See `HANDOFF.md`.

## October 27 frontend and retrieval fast-track

PR #103 merged at `e9e0fc61`; post-merge CI and Deploy exposed a missing
test-only Chroma package. Kevin approved a separately locked, socket-blocked
synthetic test environment after disclosure of four unpatched advisories;
see `HANDOFF.md` and `reports/r3-test-chroma-dependency-audit-20261029.json`.
The test environment must not be used for packaging. Verify follow-up checks,
the runtime-only build and installed acceptance independently.

R-3 authority/span incompatibility is reproduced. Kevin approved proceeding with
the precise-span citation contract in
`docs/evaluation/R3_SOURCE_AUTHORITY_QUALIFICATION_2026-10-28.md` on October 29.
Existing R-3 approvals remain applicable. SQL-backed span verification and
focused tests are implemented; installed acceptance remains open. Full Windows
source validation passed 3,530 tests, 19 skipped and zero errors before the
staging safety guard; the final source run passed 3,534 tests, 19 skipped and
zero failures/setup/collection errors. Its environment differed from the
dependency lock, including Authlib and cryptography.

The staging prototype remains deliberately disabled pending inactive-index
retention, destination binding, bounded lock work, complete-family inventory,
global parity, and synchronized cutover/rollback qualification. Disposable
PostgreSQL staging was unavailable when Docker's Linux engine returned errors.

Next implementation: R-3 authority/span compatibility, then resumable migration,
synchronized routing/rollback, full app packaging and installed acceptance.
The ordered restart and completed approvals are in `HANDOFF.md`. This
documentation checkpoint adds no migration runtime code.

- [ ] Complete installed acceptance of the owner-approved
      nested-ownership deletion repair. Source `ebf835d2` passes 3,480 Windows
      tests (19 skipped; zero errors) and the disposable native PostgreSQL/Chroma/Neo4j probe;
      the original reproducer now has no actual remnants. Shared ownership is
      held for review, and other owners in the same tenant are preserved.
      Customer cleanup has not run; full installed lifecycle acceptance remains
      open. Later source `00dfebd6` retains SQL ownership for retries when an
      external store fails; 41 focused checks and the full Windows run pass:
      3,481 passed, 19 skipped, zero failures/setup/collection errors.
      The additional approval is granted and no longer blocks migration work.
- [ ] Qualify the new durable chat-index recovery in the installed app. Source
      now saves content-free retry records atomically with transcripts, limits
      attempts, rechecks source fingerprints and deletion receipts, and removes
      retry records during retention. Forty-one focused Windows tests pass.
      Final full Windows run: 3,433 passed, 19 skipped, zero failures or setup
      errors. Installed restart/outage checks remain open.
- [ ] Investigate the unconfirmed intermittent persona-causality failure from
      an earlier full run. Diagnostic assertions preserve the failure details;
      its module, 1,056 governance tests, twenty repetitions and the final full
      suite pass. Do not claim an established root cause or a runtime fix.
- [ ] Extend qualification beyond the small approved corpus. Short/long profiled
      RAG tests pass 32/32 held-out targets, 0/12 unrelated matches and p95
      0.103/0.091 seconds including HTTP vector search. Another test with 1,000
      competing other-owner records has zero leaks, 32/32 hits and p95 0.085
      seconds; deleting 16 target records preserves the other 1,000. Fresh
      held-out/version-conflict/larger same-owner/installed cases remain open.
      See `docs/evaluation/RETRIEVAL_QUALIFICATION_CANDIDATE_2026-10-28.md`.
- [ ] First qualify original SQL source identity/hash and citation locators for
      model-split ingestion spans through governed retrieval. Static review
      identifies a compatibility concern between original `ki_` authority chunks
      and model-sized child IDs/text; reproduce before editing and preserve the
      existing source, owner, revision, object and content-defense checks.
- [ ] Build bounded, resumable migration, synchronized routing and verified
      cutover/rollback from retained SQL authority. Profile-bound model-sized
      families are prepared, but the active factory remains hash-based. Preserve
      legacy vectors and complete JSON cache behavior; test interruption and
      deletion during migration. No customer migration has run.
- [ ] Finish recovery qualification and full application model packaging. Both
      user-data folders and the stopped data disk are copied/hash-verified.
      Locked read-only inspection verifies all ten managed chat records against
      search by text/session/role/owner; the old SQLite copy has no chats. A fresh
      SQL dump passes isolated PostgreSQL 18 restore (88 tables / 36,062 rows,
      counts and sorted row digests match). Full multi-store/disk/user-data
      restore and installed recovery remain unqualified. Private backup contents
      stay outside the repository; aggregate reports are in `reports/r3-*`.
- [ ] Qualify the owner-approved session-retention repair in the installed app.
      An isolated real index passed synthetic deletion, preservation and retry
      checks; the full locked-environment Windows suite passed 3,423 tests
      with 19 skipped. Source now verifies index removal before
      transcript deletion, coordinates active writers and profile deletion,
      reports incomplete batches, and refuses archive-required cleanup until
      real archival exists. Focused Windows tests pass; do not use customer
      data as a cleanup test. Installed chat-index retry qualification remains open.
- [ ] Complete installed verification of the later source
      fixes for document/knowledge index acknowledgments, safe failure logs,
      and chat/trace reconnect. At `e25170a9`, the Windows backend suite passed
      3,410 tests with 19 skipped, all 521 frontend tests passed, and the
      Electron-mode frontend build passed. The later backend source also passes
      the 3,481-test full Windows run; installed verification remains open.
- [ ] Complete representative threshold acceptance without treating cosine
      scores as answer confidence. The approved small corpus passes at cosine
      0.25; the historical squared-L2 screen is not a compatible threshold or
      production-quality/customer-data evaluation.
- [ ] Complete and validate the owner-approved
      `docs/audits/FRONTEND_BACKEND_RETRIEVAL_REPAIR_PLAN_2026-10-26.md`.
      Session/trace scoping, recent-session search, metric display and explicit
      retrieval/index warnings have source changes and focused tests; installed
      acceptance remains open. The sequential Windows backend suite passed
      3,401 tests with 19 skipped; the latest frontend suite passed 520 tests.
      A simulated-API browser check verified key UI states and the socket
      connection repair; installed testing remains open. Keep the two older UI entries below open until
      their full regression and installed evidence is recorded.
- [ ] Complete offline MiniLM qualification, packaging and safe index lifecycle,
      including write/delete/retention reconciliation, concurrent cutover and
      rollback. The prepared separate-index tool does not activate an index;
      existing retrieval remains hash-based. Qualify bounded chat-index recovery,
      verify per-run graph-use visibility in the installed app, then rerun final
      gates and rebuild.
- [ ] Disposition the unchanged main-branch unrestricted Ruff and formatting
      findings and unavailable `mypy` separately from this repair. The existing
      CP19-M release gate remains open.
- [x] Verify PR #98 checks after the Authlib 1.9.1 update. The local audit and
      final PR checks pass; main security, CI/CD, and Deploy also pass at
      `f82e0a86`.
- [ ] Investigate the unconfirmed cause of the evidence-change test failing
      twice in Deploy run `40575335328`; its third attempt and later run pass.
      PR #99 added diagnostics without changing the existing assertions.
- [ ] Verify the owner-approved Chroma deletion-error repair in installed,
      cross-store, failure/retry and concurrent-deletion scenarios. Source tests
      pass and an isolated synthetic Chroma deletion preserved the other owner.

## October 26 owner-approved repair

- [x] Complete the full Windows suite (3,373 passed, 19 skipped, zero
      test/setup/collection errors), frontend tests (506 passed), and independent
      coverage gates. Refreshed Python/NPM audits pass locally and on GitHub
      without exceptions; LlamaIndex/NLTK are removed and JWT claims tested.
- [x] Build 4.4.6 from clean commit `0f0d51d1` and verify payload, resources,
      NSIS policy, version, and checksum. The unsigned installer is 350,186,546
      bytes; exact SHA-256 is in `docs/audits/CI_CHAT_REPAIR_2026-10-26.md`.
- [x] Merge repair PR #94 at `57c7b4b0`. Final-head security, backend,
      frontend, governance, lint, and Windows portable packaging checks pass;
      the preceding source checkpoint also passed both Docker builds.
- [x] Retain final-head Docker and post-merge CI/Deploy/Security results. All
      pass at main commit `bc245bf3` (runs `40433850148`, `40433850156`, and
      `40433850255`). Earlier red jobs remain historical evidence.
- [x] Apply the owner-approved test timing correction in PR #96: wait for a
      provider-start signal, allow the real request deadline enough planning
      time, and explicitly test rejection of an insufficient planning budget.
      Cancellation, timeout, trace, and provider-call assertions remain intact.
      The full Windows suite passes 3,374 tests with 19 skipped and zero
      test/setup/collection errors after this correction. PR #96 merged at
      `73187a8d`, and its GitHub checks pass.
- [ ] Investigate the previously observed privacy-response failure and the
      original cancellation failure's unproven cause. The full Windows and
      GitHub validation and merge status of the timing correction are tracked
      in PR #96.
- [ ] Validate the new chat refinement explanation and comprehensive mechanism
      answers in a rebuilt installation. Standard no-evidence answer behavior
      remains owner-approved; no extra provider call is implicit.

## Governed-chat UI finding from the 2026-09-27 owner observation

- [ ] Verify the PR #98 source fix in the installed app: a fresh chat shows an
      empty trace, and returning to a saved session restores its own trace.
      Visual reset does not mean persisted traces were deleted.
- [ ] Verify the PR #98 Truth Engine fix in the installed app: unavailable
      confidence is distinguished from a measured zero, and the owner-approved
      label is **Average Run Confidence**.

## Merged PR #91 source and open release gates

PR #91 merged into `main` at `39ba7e54`. At its source checkpoint
`7e86feae`, local npm audit reported zero advisories;
the frontend build, 504 unit tests, five route/sidebar browser tests, Analytics
accessibility scan, type checking, lockfile governance, and the sequential
Windows Python suite (3,364 passed, 18 skipped, zero setup errors) pass.
GitHub's npm audit, frontend, Windows packaging, governance, lint, code scans,
and SBOM jobs passed. Its Python dependency scan and `backend-test` failed on
the same NLTK advisory, and the post-merge `main` Security Scan failed at the
dependency audit. The repository merge did not waive the finding or authorize
release.

The post-merge Deploy run `36378632388` separately failed
`tests/knowledge_algorithms/test_phase19_cp19g_refinement_workflow.py::test_cp19g_refinement_accounts_all_steps_and_revalidates_once`
on Linux (one failed, 3,355 passed, 26 skipped). The PR #94 replacement backend
job `121691827783` passes all three tests in that module and the full Linux
suite (3,366 passed, 26 skipped). The failure does not reproduce with the
refreshed source/lock; this does not independently isolate its original cause.

- [x] Recheck the Linux refinement-workflow failure against current source and
      rerun the full suite. PR #94's Linux backend suite passes without skipped
      or weakened refinement controls. Retain the historical failure above.
- [x] Remove the NLTK path and rerun the affected source security and backend
      checks. The owner-approved 4.4.6 repair records replacement passing scans,
      backend tests, and a clean-source engineering package.
- [ ] Record exact-artifact installed acceptance and complete the retained
      release gates before a release decision.
- [x] Remove the transitive NLTK path under Kevin's October 26 fast-track
      approval. The replacement splitter is versioned and tested; refreshed
      local Python/NPM audits report zero findings without exceptions. Retain
      replacement GitHub and rebuilt-artifact evidence before release.
- [ ] Track existing repository-wide lint debt through the compliance
      remediation program: the full Ruff check reported 58 errors and the
      format check would change 862 files. The Ruff findings were cleared on
      December 10 (PR #118); formatting remains open. The CI-scoped Ruff rule set
      passes; this dependency merge does not weaken either full gate.
- [ ] Repeat installed acceptance using the new exact-source 4.4.6 engineering
      installer. The preceding 4.4.5 artifact does not contain this repair.

## Active Phase 19 canonical KA system-of-systems integration

Phase 18 closed incomplete after CP18-D proved the source-complete KA catalog is
not yet the product's dynamic production system. The signed rebuild remains
paused. Retain 213 canonical capabilities, 213 unique implementation owners,
zero source gaps, the one manifest/controller boundary, and the retained
Phase 18 source baseline while completing the whole-application wiring.

- [x] **CP19-A — transfer and architecture authority:** froze the 213-row
      primary-owner/consumer-path matrix, canonical ten-layer lifecycle,
      duplicate-prevention rule, workflow dispositions, finding transfers, and
      evidence destinations; migrate current Phase 18 qualification labels in
      manifest/inventory generators and generated SDK/runtime/documentation
      outputs while retaining CP18 labels only as historical provenance.
      Authority version `2026.07.25-cp19a.1` verifies 213/213 implementation
      owners, 213/213 primary subsystem owners, 16 workflow dispositions, zero
      new runtime registries, and a 726-test KA suite.
- [x] **CP19-B — contract parity:** migrated every existing caller across
      TruthCore, L9/L10, persona, refinement, simulation, SEKrE, API, and SDK
      surfaces to typed canonical result variants; inventoried data, MCP,
      provider, and operations as later CP19-H/CP19-I integration rather than
      falsely claiming absent calls were migrated. The verifier scanned 621
      production Python files,
      verified 18 caller/API/SDK surfaces and 32 typed call sites, and found
      zero legacy result call sites. Real-controller Layer 9 passes; the
      then-contained Layer-10 ID drift was corrected by CP19-E.
      The KA/Python-SDK suite is 738 passed and the full suite is 2,486 passed,
      18 skipped.
- [x] **CP19-C — selector and dependency DAG:** runtime manifest
      `2026.07.25-cp19c.1` now drives typed selection plans for all 213 KAs.
      The generated set verifies 213 positive and 213 negative fixtures, 212
      selectable evaluation capabilities, and the intentional fail-closed
      reserved `KA-033`. Three reciprocal relationships were corrected into a
      119-edge, zero-cycle prerequisite DAG. Bounded structured concurrency,
      required-failure/parent cancellation, budgets, service/policy admission,
      serial effect proposals, dependency-result namespacing, and truthful
      trace states pass 13 focused tests; the KA/Python-SDK suite is 781 passed
      and the full source suite is 2,499 passed with 18 skipped.
- [x] **CP19-D — canonical ten-layer path:** L1-L10 now execute as explicit
      stages of the one `GovernedExecutionOrchestrator` lifecycle over typed
      `GovernedReasoningState`. L1 uses the CP19-C selector and executes the
      production-qualified `KA-004`/`KA-061` plan plus tier/risk-selected
      `KA-001`; L2-L5 prepare evidence, DSQP, and the one provider candidate;
      L6-L9 validate and converge, including a second L6-L9 pass after the
      bounded rewrite; only L10 release permits success persistence. Causal,
      adversarial-block, abstain/refine, release-halt, trace-persistence,
      regulatory local-review, and no-private-workflow proofs pass. The focused
      cross-system set is 103 passed and the full source suite is 2,506 passed
      with 18 skipped and 21 warnings.
- [x] **CP19-E — Layer-9/Layer-10 safety:** all 14 L9/L10 KAs are registered,
      production-admitted, manifest-selected, bounded, and committed through
      the canonical result/child-trace contract. Wrong semantic IDs and manual
      invocation appends are removed; PII is redacted from answers and traces;
      required failure/timeout, trace forgery, low confidence, containment
      bypass, recursion exhaustion, unauthorized promotion, and false receipts
      fail closed. The live registry is 132 with zero unregistered L9 KAs, the
      then-current DAG was 134 edges/zero cycles, the focused set was 104 passed, and
      the full source suite is 2,522 passed with 18 skipped and 21 warnings.
- [x] **CP19-F — causal Quad Persona/DSQP:** axes 8-11 profiles now drive
      `KA-012` -> `KA-013` -> `KA-030` exactly once through the canonical
      selector/DAG. Measured profile authority, weighting, objections,
      sufficiency, and retained dissent change the one provider prompt;
      required failure blocks before the provider. The KAs use zero provider
      subcalls, invent no confidence, preserve all dissent, and emit only an
      unapplied proposal. The manifest is 213 capabilities, 132 live registry
      entries, 25 production-enabled capabilities, and 132 edges/zero cycles.
      The focused set passes 48 tests; the full source suite passes 2,524 with
      19 skipped and 21 warnings.
- [x] **CP19-G — one 12-step workflow:** one manifest registry defines 12
      ordered, uniquely identified steps owned by the governed orchestrator.
      All steps execute or explicitly skip/block/fail, use zero provider
      subcalls, collect findings before one authorized rewrite, and re-enter
      L6-L10. Four refinement KAs are newly production-qualified, five retained
      variants are non-production references, and lifecycle output is an
      unapplied proposal with no receipt. The then-current manifest had 29
      production-enabled capabilities and 131 edges/zero cycles. Eight focused,
      955 broader subsystem, and 2,528 full-source tests pass.
- [x] **CP19-H — Truth/data/knowledge lifecycle:** manifest
      `2026.07.25-cp19h.1` retains 213 canonical capabilities, production-
      admits 60 distinct Truth/data/knowledge owner KAs, and verifies 136
      dependency edges with zero cycles. Entry TruthGate and L8 share typed
      fail-closed decisions; TruthCore remains a stage library; authorized
      recall, staged memory, L10/integrity/provenance/containment/quarantine/
      promotion gating, and persistence rollback are causal. TruthLink/FROST
      publish verified parent/child stage and KA transitions, with publication
      failure blocking release. Secure acquisition runs `KA-071` through
      `KA-078` before materialization, and any required failure produces a
      failed job with zero knowledge effects. Existing authoritative services
      retain real effect/receipt/reconciliation ownership. Deletion dispatches
      cache-invalidation and recovery-analysis KAs through its fail-closed
      cross-store coordinator. Thirteen focused, 79 affected-subsystem, 767 KA,
      six TypeScript SDK, and 2,541 full-source tests pass; the full suite has
      19 skipped and 21 known warnings.
- [x] **CP19-I — extended subsystems and effects:** manifest
      `2026.07.25-cp19i.1` retains all 213 identities, production-enables 149
      capabilities, and keeps the 136-edge graph acyclic. Durable simulation
      planning blocks before provider/artifact effects; MCP consent/scope plus
      KA security/operations admission blocks before connector calls; provider
      context governance runs before the one gateway call and measured
      monitoring follows its durable usage ledger. Simulation, MCP, and
      provider owners bind SHA-256/idempotency receipts only after real effects.
      The selector enforces an explicit effect-proposal budget. Alembic has 25
      linear revisions and head `f1a2b3c4d5e6`. Twenty focused, 126 affected,
      767 KA, six TypeScript SDK, and 2,550 full-source tests pass; the full
      suite has 19 skipped and 21 known warnings.
- [x] **CP19-J — product workflow:** manifest `2026.07.25-cp19j.1` retains
      213 canonical capabilities, 149 enabled capabilities, and the 136-edge
      acyclic graph. Twelve scoped API paths, generated Python and TypeScript
      SDKs, and the real-backend Algorithms/History pages now share one
      principal-owned, encrypted, idempotent durable plan/confirm/execute/
      cancel/result/trace/artifact/effect workflow. Cross-process Redis leases
      prevent duplicate claims. Exact confirmation is
      required for high/critical/effect plans; interrupted running work is not
      silently replayed; only owning-service receipts may report an applied
      effect. Alembic now has 27 linear revisions and head `b2c3d4e5f6a7`.
      Forty-one focused workflow, six Python SDK, seven TypeScript SDK, 426
      frontend, and 2,557 full-source tests pass; the source suite has 19
      skipped and 35 known warnings.
- [x] **CP19-K — per-KA proof:** close the generated 213-row matrix with one
      individually named semantic test, positive/negative selector fixtures,
      real owning-path assertion, limitation, trace proof, and applicable
      security/effect/performance evidence for every KA.
      - Batch 01 passed 2026-08-01: `KA-001`, `KA-004`, and `KA-061` now close
        all required evidence classes through the real governed L1 path. The
        batch fixed KA-061 dependency consumption so its safe result cannot
        overwrite KA-004 normalization, and added real per-node trace events to
        the governed TruthCore adapter.
      - Batch 02 passed 2026-08-01: `KA-005` and `KA-113` now execute through
        the real production-mode DMRF selector plan. KA-113 consumes normalized
        input and committed classification, may raise but never lower the DMRF
        tier, emits the complete real trace, and fails closed with its required
        plan. Its unrelated KA-1080 prerequisite was removed.
      - Batch 03 passed 2026-08-01: `KA-032`, `KA-037`, `KA-042`, `KA-070`,
        `KA-1080`, `KA-1081`, and `KA-1091` now execute causally through the
        durable simulation owner. KA-1080 feeds KA-1081 admission, KA-037 caps
        the provider token budget, KA-042 feeds KA-070, the resulting bounded
        projection changes the actual simulation prompt context, and the job
        binds plan/context/artifact effects to separate authoritative receipts.
        Registry-only `KA-1101` and `KA-1103` remain unqualified because no
        product-owned chaos or rollback action consumes them.
      - Batch 04 passed 2026-08-01: `KA-137`, `KA-177`, and `KA-179` now close
        through the real MCP admission owner. Credential findings, consent/
        policy, and access decisions are consumed before the connector effect,
        and the authoritative receipt is bound to the admission plan and exact
        KA-177/KA-179 proposals that authorized the call. Ten audited MCP rows
        were retained for later owner-consumption and recovery batches rather
        than being waived.
      - Batch 05 passed 2026-08-01: `KA-010`, `KA-022`, `KA-024`, `KA-136`,
        `KA-175`, and `KA-182` now close through their real TruthGate and MCP
        owners. Risk, bias, trust, threat-model, control-audit, and threat-
        detection outputs now causally block admission or result release. A
        rejected post-call result retains the connector-effect receipt while
        persisting and returning no result content.
      - Batch 06 passed 2026-08-01: `KA-096`, `KA-097`, `KA-106`, and `KA-184`
        now close through the real MCP owner. Result handling emits a content-
        free structured record, persists the audit proposal, and binds both to
        authoritative receipts. Every failed tool call invokes the registered
        recovery operation, disables automatic retry, persists the fault/
        incident plan, and receipts only that durable plan record; no proposed
        containment, notification, eradication, or recovery step is reported as
        applied. The audit also removed KA-096's false Elasticsearch backend
        label in favor of the application-owned structured-log authority.
      - Batch 07 passed 2026-08-01: `KA-084` and `KA-1072` now close through
        the real provider owner. Required system/final-user context is enforced
        before the provider call, and the provider receipt remains bound to
        that pre-call plan. Post-call measured monitoring is consumed
        separately, recommends alerts without claiming a notification, and no
        longer replaces the applied provider receipt's KA identity. The other
        11 provider/gateway rows remain open without equivalent production
        owners or authoritative effect evidence.
      - Grouped roadmap accepted 2026-08-02: the 186-row baseline backlog is
        assigned exactly once across 36 dependency-safe batches, numbered 08
        through 43 and bounded to two through eight KAs. The 28 security/
        operations rows are split into five owner/effect batches rather than
        one oversized batch. The machine authority is
        `config/phase19-ka-grouped-batches.json`; the reviewed roadmap is
        `reports/production-readiness/2026/phase-19/cp19-k-grouped-qualification-roadmap.md`.
      - Batch 08 passed 2026-08-02: `KA-091`, `KA-092`, `KA-094`, `KA-095`,
        `KA-098`, `KA-099`, and `KA-100` now execute together through the real
        authenticated diagnostics owner. Measured, content-free application
        state drives deterministic visualization/dashboard/report/alert/
        profile/debug/optimization advice. The audit removed fabricated report
        files/distribution and runtime optimization claims; the group renders,
        distributes, delivers, persists, profiles secretly, opens no debug
        port, and applies zero runtime effects.
      - Batch 09 passed 2026-08-02: `KA-071` through `KA-078` now form one real
        causal secure-ingestion chain. Each stage consumes its declared
        predecessor; cleaning and resolution are deterministic exact operations;
        validation is fail closed and content free; enrichment makes zero
        external calls and fabricates no coordinates; archival remains an
        eligibility proposal. `LocalKnowledgeIngestionService` validates the
        exact acquired metadata set before materialization, stores the plan
        identity with nodes, and binds KA-071 to an idempotent transaction
        receipt while excluding the unapplied KA-078 archive proposal. The
        shared selector now records candidate state for transitive dependencies
        before dependency/selection, closing the required trace sequence.
      - Batch 10 passed 2026-08-02: `KA-081`, `KA-082`, `KA-085`, and `KA-086`
        now close through `ProviderModelLifecycleService`. KA-085 applies only
        measured in-memory feature transforms; KA-086 ranks only supplied
        observations and reports `MEASUREMENT_REQUIRED` without them; KA-082
        requires equal-length prediction/label evidence and invents no baseline;
        and KA-081 consumes the feature/tuning dependency results before the
        owner records an idempotent training admission. The durable record and
        receipt explicitly apply no training, provider call, epoch, checkpoint,
        worker assignment, deployment, or model artifact.
      - Batch 11 passed 2026-08-04: `KA-083`, `KA-087`, `KA-088`, `KA-089`, and
        `KA-090` now close through `ProviderModelLifecycleService`. Semantic
        versioning, A/B analysis, pruning, and quantization are recorded as
        explicit proposals with zero applied deployment effects. `KA-083`
        recommends admission after consuming all four preparation plans and
        measured health. The owner writes one idempotent release-preparation
        record and receipt while applying no deployment, traffic, registry,
        rollback, weight, artifact, or provider effect.
      - Batch 12 passed 2026-08-04: `KA-023`, `KA-052`, `KA-064`, `KA-1082`,
        `KA-1083`, `KA-1093`, and `KA-1105` now close through
        `KnowledgeTemporalHealthService`. Drift measurements causally feed
        scheduling; scheduling feeds temporal review; drift and scheduling feed
        obsolescence review. Legacy nondeterministic timestamps, raw-log regex
        scanning, and false applied decay/version/retirement/alert claims are
        removed. The owner persists only a content-free idempotent review and
        receipt with zero applied knowledge, confidence, trust, version,
        retirement, alert, blacklist, job, request, provider, or egress effects.
      - Batches 13-15 passed 2026-08-04: the truth-context owner closes
        `KA-003`, `KA-011`, `KA-015`, `KA-017`, `KA-025`, and `KA-040`; the
        retrieval owner closes `KA-018`, `KA-079`, `KA-1049`, `KA-1077`, and
        `KA-1092`; and the governed DMRF path closes `KA-031`, `KA-036`,
        `KA-1073`, `KA-1107`, and `KA-Master`. All remain bounded proposals or
        controller authority, with deterministic traces and zero hidden
        provider, store, graph, knowledge, memory, or capability effects.
      - Batches 16-18 passed 2026-08-04: TruthGate closes adversarial-case,
        field-privacy, safety, and exact-value redaction; the knowledge owner
        closes provenance/trust, regression, integrity, quarantine, and
        containment; and the retrieval owner closes bounded supplied-graph
        expansion plus promotion. Exact dependency outputs replace duplicated
        caller claims, and no KA applies an attack, graph, quarantine,
        containment, persistence, or promotion effect.
      - Batches 19-23 passed 2026-08-04: the complete five-node Quad Persona
        DAG, L6 evidence/confidence/entropy chain, adaptive DMRF decisions,
        retrieval-store maintenance proposals, and knowledge-content evolution
        proposals execute through their real owners. Persona context has one
        bounded owner receipt; reserved routing remains disabled; confidence is
        not presented as calibrated; and store/content mutation requires a
        separate idempotent owner or release transaction.
      - Batches 24-26 passed 2026-08-05: lifecycle analytics, transition
        planning, policy evolution, human escalation, bounded L10 loop/release
        oversight, and TruthGate system-integrity decisions now execute through
        their real owners. Keyword/config-driven KA-020, KA-021, and KA-116
        behavior was replaced by measured deterministic contracts; no KA starts
        a loop, establishes causal emergence or system decay, trains, mutates,
        dispatches, contains, blocks, or releases.
      - Batches 27-28 passed 2026-08-05: knowledge release now consumes the
        exact promotion decision and remains staged, long-horizon drift consumes
        introspection and remains advisory, and six TruthGate regulatory/
        compliance KAs now use explicit governed evidence without query keyword
        inference, legal conclusions, causal-discrimination claims, or state mutation.
      - Batch 29 passed 2026-08-05: six persona-adaptation KAs execute through
        one manifest-governed DSQP owner operation. Persona, emotional, domain,
        and locale context is explicit; convergence and bias dependencies are
        causal; and no inference, rewriting, profile mutation, fairness/truth
        claim, consensus application, or external request occurs.
      - Batches 30-34 passed 2026-08-08: planning, recursion control, and
        cognitive allocation remain bounded proposals; advanced reasoning uses
        supplied evidence and applies no transfer, learning, provider, or store
        effect; synthesis/explainability is trace-only; and the exact seven-KA
        L9 and seven-KA L10 DAGs execute through their real TruthCore owners
        without directly applying refinement, persistence, containment,
        escalation, or release.
      - Batches 35-39 passed 2026-08-08: inference mapping, signal analysis,
        and language/identity/explanation remain bounded evidence; external
        research consumes authoritative auth/policy/rate/domain/source/time
        controls; and delivery/messaging effects require owner record IDs,
        SHA-256 receipts, and durable ledger records.
      - Batches 40-43 passed 2026-08-08: operations health/recovery, crypto and
        key lifecycle, simulation chaos/rollback, and topology/evolution close
        the final 18 rows. Legacy local-probe, environment-read, active-mesh,
        failover/RPO/RTO, injected-service, scaling, and fake-node claims were
        removed. Effectful KAs now emit bounded proposals applied only by
        OperationsControlService or SimulationJobService with durable,
        hash-bound receipts; seven advisory KAs remain effect-free.
      - The generated matrix and integrity verifier pass at 213/213 qualified
        and zero incomplete; CP19-K is complete and rebuild authorization
        remains false. Runtime manifest `2026.08.08-cp19k.24` retains 213
        capabilities, 211 production-enabled capabilities, and a 112-edge
        zero-cycle graph. The 991-test KA suite, 458-test Phase-19/governed/
        TruthCore/simulation integration set, seven TypeScript SDK tests, and
        3,070-test full source suite pass; the source suite has 18 skipped and
        32 known warnings.
      - Parallel candidate training-dataset exporter review passed after
        hardening: owner-authenticated API, app-owned output containment,
        mandatory redaction, explicit release evidence, real persisted trace
        fields, and 26 backend/3 frontend focused tests. SFT and status-derived
        PRM are available as candidate exports; database/UI DPO stays disabled
        until real rejected-candidate provenance is persisted. This tooling
        remains supporting tooling; Batch 10 and 11 qualification comes from the
        new provider-owned model-lifecycle path and closes no installed acceptance
        gate.
      - Dependency review: the earlier 31 GitHub alerts remain remediated.
        Ten newly published alerts reported on 2026-08-04 across `aiohttp`,
        `undici`, and `ip-address`, plus one local `socket.io-parser` and three
        `cryptography` advisories, are remediated in the governed locks. Local
        `pip-audit` and `npm audit` report zero vulnerabilities; the 2026-08-04
        live GitHub query reports zero open Dependabot alerts.
      - At that checkpoint, CP19-L clean-source qualification was next and
        rebuild authorization remained false. CP19-L subsequently passed.
- [x] **CP19-L — clean source qualification:** passed 2026-08-10 across focused/full backend, SDK,
      frontend, Electron/browser, security, docs/governance, environment,
      packaging-smoke, source-cleanliness, and no-capability-reduction gates.
      The clean candidate rebuild was authorized and completed.
- [ ] **CP19-M — rebuilt-installed acceptance:** bind the exact signed rebuilt
      artifact and pass representative ten-layer, persona, refinement,
      subsystem, effect, failure/recovery, performance, UI/accessibility,
      trace/replay, provider, five-service, gateway, object-store, pilot, and
      soak acceptance. The 2026-08-10 unsigned installed engineering subset
      passed per-machine installation, Program Files launch, `/ready`, retained
      data adoption, five managed services, authentication, diagnostics, and
      representative governed KA execution. Signing and the retained installed,
      manual, external, provider, pilot, and soak rows remain open. Subsequent
      source-only CI portability, packaging retry, Algorithms-page,
      documentation-authority fixes, and the **2026-08-12 slow-audit
      remediation workshop changes** are now qualified and committed locally.
      The owner authorized a new exact-source rebuild/install from the clean
      post-QC checkpoint. The first rebuild exposed and then received a fix for
      retained 4.3.0 runtime identity migration. The replacement package from
      `e893d424` passes integrity/resources, package-owned `/ready`, `/health`,
      retained-identity advancement, and visible dashboard/trace/diagnostics/
      algorithm-registry checks. It is unsigned and the elevated per-machine
      lifecycle is not conclusively accepted. Signing and production/public
      release remain blocked. The 2026-08-16 provider refresh superseded that
      package. Its local replacement now passes static and portable readiness
      qualification, but live-provider, clean-source binding, signing, and
      installed lifecycle rows remain open.
- [x] **Current cloud-model source refresh:** the canonical manifest now allows
      OpenAI `gpt-5.6-sol` with explicit High reasoning and Google
      `gemini-3.7-flash`; adapters, settings/dashboard, saved-default migration,
      evaluation matrix, tests, and active product documentation are aligned.
      Validation passes 3,115 backend tests with 18 skipped, 435 frontend
      tests, frontend lint/typecheck, 36 Python SDK tests, eight TypeScript SDK
      tests, focused Ruff/compile checks, migration/product-version gates, and
      documentation validation with zero errors or warnings.
- [x] **Independent 80% coverage gates:** the clean complete-suite run passes
      3,287 Python tests with 18 skipped at 80.30% `backend/`, 80.67%
      `backend/security/`, and 80.89% `core/`. The complete 482-test frontend
      run passes at 89.54% statements, 80.69% branches, 86.11% functions, and
      91.36% lines. CI now blocks below 80.00% for every named scope/metric.
- [x] **Clean-runner documentation/CI repair:** commit `1a631128` replaced four
      historical wildcard examples that incorrectly required ignored local
      directories during active-reference validation. A fresh clone passes 57
      active Markdown references with zero errors/warnings and the 10/10
      documentation truth gate. Replacement Deploy run 32099906333 and CI/CD
      Pipeline run 32099906332 both pass, including the originally failing
      `Build and Test` / `backend-test` jobs, independent coverage gates,
      Windows packaging smoke, and Docker builds. Production deployment remains
      gated and this result does not close CP19-M.
- [x] **Portable replacement artifact after provider refresh:** local artifact
      `DataLogicEngine Setup 4.4.0.exe` is 358,859,969 bytes with SHA-256
      `1da8b8d6a10b1ce72993448baf0c18d2eb41749f7aa7d76b43d4d085983be521`.
      Integrity, NSIS/resources, 6,096-file payload, package-owned `/ready`, and
      retained migration to Alembic `b2c3d4e5f6a7` pass. Saved Google/OpenAI
      rows are `gemini-3.7-flash` / `gpt-5.6-sol`; no key was read or printed.
      The artifact is unsigned and was built immediately before source checkpoint
      `5e8733b3` was committed to `main` (based on `b3132966`). It was not rebuilt
      from that clean commit, so exact clean-source/signing/installed acceptance
      is open.
- [x] **Exact-source provider-refresh engineering rebuild:** reviewed source and
      evidence checkpoint
      `c765ba03257e58e69a4cd4b80f92390c71346801` produced
      `DataLogicEngine Setup 4.4.0.exe` at 358,848,516 bytes and SHA-256
      `650034eeec76cbfc582ce81551f40d14e527aeea2707682bdf040d808062a591`.
      Integrity, NSIS governance, the 6,096-file payload, required packaging
      resources, and package-owned `/ready` pass. Readiness completed in 30,701
      ms with verified launched-process ownership; shutdown was clean. The
      artifact is unsigned and was not installed, so this closes only the clean
      source binding/portable engineering row.
- [x] **Desktop chat compatibility hotfix and exact-source rebuild:** field
      evidence showed the saved Google provider test returning successfully
      while desktop chat returned HTTP 422 before orchestration. Canonicalizing
      desktop modes (`chat`, `trace`, `explain`, and `quad`) in the virtual-model
      resolver corrects the alias/policy mismatch. Commit
      `e99119e222227eaf98940a9e34f0f587550ce2ca` passes 14 focused contract and
      route tests and produced the unsigned 358,849,321-byte installer with
      SHA-256
      `78800b84a670f6c5828894a26b6fc76d664fdf3f9e98876cb7d6fa11b15f49e3`.
      Integrity, NSIS governance, the 6,095-file payload, packaging resources,
      and strict portable `/ready` pass in 25,138 ms with verified process
      ownership and clean shutdown.
- [x] **Installed Layer 4 failure diagnosis and 4.4.1 source correction:** the
      replacement installed run reached Layer 4, proving the HTTP 422 alias
      repair, but four worker threads attempted required DSQP saves through one
      Flask-SQLAlchemy request session and failed before Google was called.
      Durable FROST checkpoints were also queued as simulation artifacts without
      simulation authority rows. Persona construction remains parallel while
      required saves now run serially on the originating request thread; FROST
      checkpoints use the distinct `frost_snapshot` entity type. Production-
      mode, DSQP/FROST, governed-orchestrator, and gateway regressions pass
      89/89; the full Windows source suite passes 3,295 with 18 skipped and zero
      failures or setup errors. The standing version rule advances this rebuild
      to 4.4.1/4.4.1.0 and retains 4.4.0 as an allowed upgrade source.
- [x] **Exact-source 4.4.1 portable engineering rebuild:** source commit
      `ab7b1b181d65d0fc10c1a88706258710b2b34807` produced the unsigned
      358,849,159-byte `DataLogicEngine Setup 4.4.1.exe` with SHA-256
      `a92b836145bb23eccc2f89c33a005a6ec66683fae28e13824cd988ec18b05156`.
      Installer integrity, NSIS governance, the 6,096-file release payload, and
      package-owned portable `/ready` pass with zero issues. Readiness completed
      in 28,447 ms with verified package-process ownership and clean shutdown.
- [x] **Installed 4.4.1 Layer 10 diagnosis and 4.4.2 source correction:**
      installed run `101494a0-f0b0-4f71-b5ed-f13410b965d9` invoked Google once
      and received a safe Paris answer, then failed closed at final containment.
      PyInstaller had removed readable source, so selector source inspection
      omitted manifest dependency results from five mapping-based Layer 9/10
      KAs. The selector now uses deterministic schema/signature contracts, and
      behavior regressions prove all five consumers with source inspection
      disabled. The focused runtime/version set passes 49/49, and the full
      Windows source suite passes 3,297 with 18 skipped and zero failures or
      setup errors. The standing version rule advances the replacement to
      4.4.2/4.4.2.0 and retains 4.4.1 as an allowed upgrade source.
- [x] **Exact-source 4.4.2 portable engineering rebuild:** source commit
      `103f52e5f9b51f937ac2da8adc17523ec98affdb` produced the unsigned
      358,849,388-byte `DataLogicEngine Setup 4.4.2.exe` with SHA-256
      `ece59ad3e1e36afabd9856b29839254c626638cbcb2d4f00d7efe51c24031f8a`.
      Version parity, installer integrity, NSIS governance, the 6,096-file
      release payload, and strict package-owned portable `/ready` pass with zero
      issues. Readiness completed in 38,848 ms with verified package-process
      ownership and clean shutdown.
- [x] **Exact-source 4.4.3 loose-end closure rebuild:** clean source commit
      `171ba1db39a915aacc5a2ca1c108d03d4d9cb15b` produced the unsigned
      359,111,112-byte installer with SHA-256
      `a9c803808dad8c7b552737a068bbbbd53dea421d33d170808ec3d11d6d377c5a`.
      Full source, frontend, documentation, dependency, version, integrity,
      NSIS, packaging-resource, and 6,100-file payload gates pass. Strict
      package-owned portable `/ready` passed in 56,001 ms with zero blockers
      and verified descendant ownership; the visible local portable launch
      reached the main workspace and remains running. The non-elevated session
      did not run per-machine install mode. This is engineering evidence only
      and does not satisfy signing or retained CP19-M acceptance.
- [ ] **Live-provider and installed replacement acceptance:** run bounded
      owner-authorized Google/OpenAI tests, sign/timestamp the then-current
      exact-source rebuild, and complete the remaining CP19-M installed rows.
  - [x] Google `gemini-3.7-flash` source-level availability passed in 2,552.15
        ms without persisting credentials or response content; an
        owner-requested retest passed again in 1,021.73 ms.
  - [ ] OpenAI `gpt-5.6-sol` used the required High reasoning contract but is
        blocked on `quota_exhausted`; a fresh retry reached the API and failed
        the same way in 2,224.49 ms. Restore quota and rerun the bounded call.
  - [x] Build and validate the exact-source 4.4.3 replacement with integrity,
        payload, governance, and package-owned portable readiness evidence.
  - [x] Publish documentation/evidence closure commit `43fd86df...` to `main`;
        replacement Deploy `33039993475`, Security `33039993480`, and CI/CD
        `33039993472` workflows all pass.
  - [x] Observe the exact 4.4.3 payload installed under Program Files and
        running loopback-only; desktop/backend/`app.asar` hashes match the
        extracted build and `/health` plus `/ready` pass with no blockers.
        This is not full installed lifecycle or provider acceptance.
  - [ ] Confirm a normal Google chat invokes the configured provider once,
        releases through Layer 10, and exposes persisted validation telemetry.
  - [ ] Complete elevated install/upgrade/repair/uninstall, retained-data, and
        post-uninstall cleanup acceptance on the exact replacement artifact.

## Installed governed-chat findings — 2026-08-26

Owner-observed installed-app review and source reconciliation. These findings
do not reopen CP19-D through CP19-G: the canonical ten-layer path, causal DSQP
preparation, and conditional 12-step refinement workflow remain implemented.
They identify missing or misleading product presentation, durability, and
acceptance behavior that must close before the CP19-M chat, trace, UI, and
accessibility rows can pass.

Evidence snapshot: installed run `0779492c-c054-4630-b321-b2e13be7b4ef`
completed through 14 governed stages with Google `gemini-3.7-flash`. The run
was Standard mode, trivial tier, had zero evidence, reported confidence as
`not_measured`, and did not execute `refinement_1`. Its 107-token answer was
short and ended mid-sentence. The chat trace showed compressed stage labels,
no working detail controls, no distinct analyst contributions, and no visible
explanation for the absent refinement workflow.

Supporting implementation plan:
`docs/audits/INSTALLED_GOVERNED_CHAT_REPAIR_PLAN_2026-08-26.md`.

Source checkpoint (2026-08-31): CHAT-QC-01 through CHAT-QC-05,
TRACE-QC-01 through TRACE-QC-06, and DATA-QC-01 through DATA-QC-02 are
implemented. The integrated gate passes 3,353 backend tests with 18 skipped
and zero failures/setup errors, 504 frontend tests, the production frontend
build, frontend lint/type checking, documentation references, and requirements
traceability. Product source was 4.4.4 at that checkpoint. Installed artifact-bound CHAT-QC-06
acceptance remains open and none of these source results closes CP19-M.

### A. Chat durability and answer quality

- [x] **CHAT-QC-01 — create and retain a durable session before the first
      send.** A new-chat request currently omits `session_id`, so the backend
      cannot attach the exchange to recent-session history. Create or resolve
      the session before provider execution, use the same ID for the governed
      run and history writes, and restore the conversation after navigation and
      application relaunch. Acceptance: a first-message chat appears once in
      Recent Sessions, reopens with the complete transcript, and never creates
      a duplicate session during retry or replay.
- [x] **CHAT-QC-02 — prevent incomplete or prematurely truncated answers.**
      Reconcile configured output limits, provider finish reasons, response
      parsing, persistence, and rendering. Never present content ending
      mid-sentence as an ordinary successful answer. Acceptance: the installed
      Mars-engine question produces a complete answer appropriate to the
      requested breadth, or an explicit typed truncation/limit result with a
      safe continuation action; persisted and displayed content must match.
- [x] **CHAT-QC-03 — report confidence truthfully and explain absence.** Show a
      measured evidence-support score only when the governed confidence formula
      produced one. Otherwise show `Not measured` plus its reason. Do not use
      DSQP profile coverage as persona-answer confidence and do not infer high
      confidence from successful provider execution. Acceptance: measured,
      unmeasured, failed-validation, and insufficient-evidence fixtures render
      distinct, accurate states in chat, Live Trace, run detail, and export.
- [x] **CHAT-QC-04 — render the actual governed mode.** Direct chat responses
      currently mark every assistant message as enhanced. Bind the badge and
      explanatory copy to the returned governed mode. Acceptance: Standard and
      Enhanced fixtures display their real mode and provider-attempt budget.

### B. Trace truthfulness, reasoning narrative, and refinement visibility

- [x] **TRACE-QC-01 — establish one live trace event contract.** Normalize the
      backend fields (`stage_name`, `input`, `output`, `duration_ms`) and the
      renderer contract, return or correlate the run ID early enough to join
      its room before execution, and reconnect without losing ordered events.
      Acceptance: stage-start and stage-finish events appear while a request is
      running, then reconcile exactly with the persisted trace bundle.
- [x] **TRACE-QC-02 — stream safe structured reasoning summaries.** For every
      stage, show its purpose, authorized inputs/evidence, selected KAs,
      material findings, decision and reason, checks, warnings, output summary,
      and duration as those records become available. Do not expose private raw
      chain-of-thought, credentials, full prompts, personal data, or unbounded
      internal JSON. Generate the narrative deterministically from governed
      records without an additional provider call. Acceptance: a user can tell
      what each stage did and why it advanced, blocked, failed, or skipped,
      while redaction/canary tests prove sensitive values are absent.
- [x] **TRACE-QC-03 — make refinement disposition visible on every run.** Show
      one of `not_enabled`, `not_needed`, `not_measured`, `executed`, `blocked`,
      or `failed`, with the exact policy/convergence reason. Never say
      confidence was high when it was not measured. For the observed Standard
      run, the truthful message is that Standard mode permitted zero refinement
      cycles and confidence was not measured. Acceptance: every run has a
      refinement card even when no `refinement_1` stage exists.
- [x] **TRACE-QC-04 — stream and expand all 12 canonical refinement steps when
      invoked.** Preserve the single persisted refinement receipt while
      presenting each ordered step, status, reason, selected/executed/reused
      KAs, findings, constraints, effects, and rewrite decision in chat and run
      detail. Acceptance: Enhanced refine, explicit skip, blocked-step, failed-
      step, and completed-rewrite fixtures show all 12 accounted steps and the
      post-rewrite L6-L10 pass.
- [x] **TRACE-QC-05 — expose truthful analyst contributions before synthesis.**
      Display each knowledge, sector, regulatory, and compliance analyst's
      actual findings, objections, constraints, evidence references, and
      measurement status separately from the combined answer. Replace the
      misleading 100% profile-coverage display and generic persona descriptions.
      If separately generated full prose answers require extra provider calls
      or an external response-contract change, stop for owner approval of the
      call budget, latency, and public field names. Acceptance: no analyst card
      is shown as an answer unless that contribution actually affected the
      synthesis and is trace-linked.
- [x] **TRACE-QC-06 — repair the Trace Explorer layout and controls.** Move the
      explorer out of the composer, prevent fixed sidebars from collapsing the
      center pane, provide responsive/scrollable stage navigation, and make
      Tree View, Timeline View, and View Details real keyboard-operable
      controls. Acceptance: 14 stages plus a 12-step refinement remain readable
      at supported scaling, contrast, keyboard, and screen-reader settings.

### C. Trace analytics and knowledge connectivity

- [x] **DATA-QC-01 — connect Trace & Review analytics to persisted run data.**
      Verify the analytics page uses the authoritative trace API and current
      principal scope; implement explicit loading, empty, error, filtered, and
      populated states. Acceptance: the observed run and its real stage,
      provider, token, duration, confidence-measurement, evidence, persona, and
      refinement disposition are visible without fabricated zero values.
- [x] **DATA-QC-02 — connect the Knowledge Base page to authoritative ingestion
      and retrieval state.** Verify source/job/revision, graph/vector/object
      materialization, retrieval use, failure, and deletion/reconciliation
      bindings. Acceptance: an authorized source moves through visible durable
      states, affects a governed answer with traceable source identity, and its
      deletion reconciles every store; unavailable services render an explicit
      reason instead of an empty or synthetic page.

### D. Integrated acceptance and documentation

- [x] **CHAT-QC-05 — complete focused source regression coverage.** Add backend
      contract tests, frontend component tests, live-event ordering/reconnect
      tests, session idempotency tests, trace-redaction tests, and browser tests
      covering CHAT-QC-01 through DATA-QC-02. Do not weaken existing gates.
- [ ] **CHAT-QC-06 — rebuild and perform installed visual/functional
      acceptance.** After the source tasks pass, apply the standing major-update
      version rule, rebuild from the exact clean commit, and bind the artifact
      hash to session persistence, answer completeness, confidence semantics,
      live narrative, analyst contribution, conditional 12-step refinement,
      analytics, Knowledge Base, scaling, keyboard, contrast, and NVDA evidence.
      This acceptance is required before the affected CP19-M rows can close.
      Include the 2026-09-27 4.4.5 source changes for Gemini 3.8 Flash and
      GPT-6 Sol High output capacity, full desktop input, saved-session context,
      and current-data dashboard. Confirm both configured providers against
      installed builds, verify a continued answer after leaving and returning
      to chat, and retain provider usage and completion evidence. A source test
      pass is not installed proof.
      The 4.4.6 engineering installer is 350,186,546 bytes, SHA-256
      `303148bf4f559937d1a49a8cd98c353e42d36e6c2f7b96bdd13a3a5d4f9b763e`,
      packaged from clean source `0f0d51d1fea7aadfb1f739c98c1b1565063b880c`.
      It is unsigned and has not passed installed or provider acceptance. It
      predates the later test and documentation-only changes; do not close
      this acceptance item from source/build evidence alone.

Execution order: CHAT-QC-01 through CHAT-QC-04; TRACE-QC-01 through
TRACE-QC-05; DATA-QC-01 and DATA-QC-02; TRACE-QC-06; CHAT-QC-05; then
CHAT-QC-06. Independent tasks within the same group may be prepared together,
but their evidence must remain individually attributable.

- [x] **CU-4 terminology evidence inventory:** classified the archived rename
      proposals against current code, UI, APIs, SDKs, schemas, active docs, and
      tests; rejected unsupported mathematical, standards, deployment,
      provider, and training equivalences without changing identifiers.
- [ ] **CU-4 deferred copy-only terminology hardening:** owner-approved for
      execution after the CU-2 installed desktop-chat proof and before the final
      signed CP19-M candidate freeze. This is queued work, not the current next
      action.
  - [ ] Update only public/operator copy and description-only SDK documentation;
        preserve source, API, OpenAPI, SDK type, schema, database, migration,
        trace, result-key, stored-value, and historical identifiers.
  - [ ] Use the approved plain-language set: uncertainty sampling; sampled
        confidence; multi-hypothesis analysis; cross-domain relationship
        mapping; bounded hierarchical planner; tiered reasoning depth (FROST);
        evidence and policy validation (TruthCore); multi-perspective review
        (DSQP); post-run knowledge refinement (SEKRE); and bounded 12-step
        refinement workflow (DMRF).
  - [ ] Keep Bayesian, conformal-prediction, Common Criteria EAL,
        deterministic-factuality, air-gap, certification, complete DPO/training,
        GDCH, Gemma/Med-Gemma, and local-open-weight claims prohibited unless
        separate implementation and reviewed evidence are approved.
  - [ ] Mark surfaced `core/simulation` FROST/quantum/AGI implementations as
        reference-only; do not rename or reactivate them in this copy pass.
  - [ ] Add focused frontend/documentation and prohibited-public-claim
        regressions; run documentation reference/truth gates, frontend tests,
        lint, typecheck, and affected SDK documentation checks.
  - [ ] Rebuild from the exact clean post-CU-4 commit and bind every later
        portable, signed, installed, accessibility, and release result to the
        replacement artifact hash.

## Slow-audit remediation (engineering) — 2026-08-12

Supporting update plan:
`docs/audits/DataLogicEngine_Consolidated_Update_Plan_2026-08-18.md`.
The completed audit, QC, coverage, orphan, and Phase 5 source plans are retained
under `docs/archive/audits/` and are not active work queues.
Does **not** authorize production/public release (G-SIGN deferred).

- [x] **Phase 0 — owner gates locked:** G-GEN=B0, G-API=hard-off default,
      G-GQL=keep+harden, G-DSQP=7-part, G-TRAIN=export-only,
      G-MCP-CONN=delete, G-SIGN=not now.
- [x] **Phase 1 — hygiene / orphans:** orphan pyc scan+purge tools and unit
      guard; `run_test_suite` path fix; health product version; service verify
      no longer treats active_defense as required.
- [x] **Phase 2 — API surface uniqueness:** single regulatory owner at
      `/api/v1/regulatory`; knowledge at `/api/v1/knowledge/*`; gateway admin
      `/api/v1/admin/gateway/*`; legacy mirrors off unless
      `DLE_LEGACY_API_PREFIXES`; route uniqueness script/contract tests;
      OpenAPI + frontend clients updated.
- [x] **Phase 3 — generative B0:** `generative_locality=cloud_byok`; local
      model residue purged; settings defaults honest.
- [x] **Phase 4 — authority / honesty:** memory authority API + docs; DSQP
      7-part contract; vector backend forbid-list on desktop/prod; dataset/
      truth UI honesty; runtime package deps corrected.
- [ ] **Phase 5 structural follow-up.** Kevin deferred the four CU-3
      package splits to post-release maintenance on December 25. Preserve
      the startup, layer and Electron path contracts when reopening them.
- [x] **Phase 6 — polish / SDK implementation:** server, Python catalog, and
      TypeScript SDK KA manifest version/count/SHA-256 parity; Python SDK 0.7.0;
      provider orphan residue removed. Full post-QC qualification passed.
- [x] **Phase 7 — CI / packaging UX:** CI orphan + route uniqueness hard steps;
      packaging resource verification; Podman recovery UX; CSP policy doc.
- [ ] **Phase 8 — signing / release GO:** owner only; keep fail-closed updates
      and release **NO-GO** until CP19-M and trust policy pass.
- [x] **Post-remediation portable engineering rebuild:** replacement artifact
      built from `e893d424`; 358,857,127 bytes; SHA-256
      `54dfb496bc2c45a5d02656bdf3d9a02a571868889dc7a76b59ce4fc1ed44fc97`;
      unsigned. Integrity, checksum/block map, NSIS governance, packaged
      resources, package-owned `/ready` (46,402 ms), `/health`, retained 4.3.0
      to 4.4.0 identity advancement, and visible dashboard/Trace Explorer/
      Diagnostics/Algorithm Registry checks pass. Evidence is under
      `reports/production-readiness/2026/phase-19/post-qc-rebuild/`.
- [ ] **Exact-artifact elevated installed lifecycle:** per-machine install,
      Program Files launch, upgrade/repair, retained data, uninstall, and cleanup
      remain inconclusive after UAC canceled the retry. Do not treat the
      portable pass as installed acceptance.
- [x] **Full post-QC source re-baseline (2026-08-15):** 3,108 backend tests
      passed with 18 skipped; 435 frontend tests passed; frontend lint,
      typecheck, Next production build, and Electron TypeScript build passed;
      Python SDK 36 passed; TypeScript SDK 8 passed; documentation truth 10/10;
      live route inventory 350 with zero unclassified/unauthenticated
      mutations; route collisions 0; orphan/blocked counts 0; lock clean-install
      dry runs and packaging-resource verification passed. Initial reviewed
      commits are `3054d5de` (source), `6e2fdd5b` (governance), and `cbfacbdb`
      (documentation/evidence); later checkpoints are `2d166456`, `16faaeb4`,
      `e893d424`, and `56bc4aa7`. These source/evidence checkpoints were later
      pushed to `origin/main`; installer distribution remains blocked.

### Integrator notes (open until docs/SDK consumers migrate)

- Default boot exposes **canonical `/api/v1` only** (plus intentional OpenAI
  `/v1` compat and a few retained non-versioned control paths such as
  `/api/methods`, `/api/search`).
- External clients must not call `/api/ukg/*`, `/api/simulations`,
  `/api/truth/*`, `/api/ka/*`, or bare gateway-admin paths unless the owner
  deliberately enables legacy mirrors.

Phase 18 audit and transfer evidence:
`reports/production-readiness/2026/phase-18/cp18-d-ka-subsystem-wiring-audit.md`
and
`reports/production-readiness/2026/phase-18/phase-18-closeout-and-phase-19-transfer.md`.

## Compliance remediation (CR) — 2026-08-17

Supporting plan: `docs/compliance/REMEDIATION_PLAN.md` (44 work orders,
`CR-A0` … `CR-G12`, each with a deterministic shell exit gate).
Machine-readable set: `docs/compliance/remediation_tasks.json`.
Rationale and standards mapping: `docs/compliance/STANDARDS_BLUEPRINT.md`.
Source findings: `docs/compliance/EXTERNAL_REVIEW_2026-08-16.md`.
Generated evidence destination: `reports/remediation/`.
Agent entry point: `AGENTS.md` (Codex loads this automatically).

This is an **engineering-integrity** workstream, not a release phase. It does
not authorize production/public release and does not displace Phase 19 or the
consolidated update plan. It exists because three findings from the 2026-08-16
independent review remain open and each one invalidates evidence the release
program depends on.

Product/market facts that scope this work: DataLogicEngine is installed
software, not SaaS; the approved boundary permits provider egress only to
owner-configured model endpoints, and CR-B must still prove that enforcement;
**US market only** (recorded 2026-08-18), so EU CRA, EU AI Act, GDPR, NIS2, and
DORA are out of scope. FedRAMP and SOC 2 do not apply to installed software and
are removed from the compliance roadmap.

**Phase A accepted for source testing on December 30.** Preserve the
November 16 sequencing decision and independent Phase B exit criteria.

- [x] Confirm the [three required checks on main](docs/VERIFICATION_VALIDATION_REPORT.md#phase-a-review-inputs)
      and run all six CR-A3 groups in isolation at `f3775f60`.
      The [baseline](reports/remediation/BASELINE.md) and
      [original triage](reports/remediation/A3_TRIAGE.md) retain their
      November results.
- [x] **Phase A (CR-A0 – CR-A3).** Record the [owner-directed source testing decision](docs/VERIFICATION_VALIDATION_REPORT.md#phase-a-source-testing),
      Windows counts, skips, triage and the required checks. Keep the
      remaining installed and independent evidence requirements in force.
- [ ] **CR-B0 – CR-B6 — egress proof:** source work is merged. The egress
      inventory is `reports/remediation/EGRESS_INVENTORY.md`; the default-deny
      guard is `core/security/egress_guard.py`; connector calls route through
      it (CR-B2, including the pinned ACL handle fix); model egress is
      journaled to the hash chain before send with a gate file at
      `tests/security/test_egress_audit.py` (CR-B3); experimental model origins
      are loopback-restricted (CR-B4, partial); an observer probe workflow
      exists (CR-B5, prototype); and the effective configuration is readable
      through `GET /api/v1/admin/gateway/egress-configuration` and
      `--print-egress-configuration` (CR-B6). Open: whole-product air-gap
      proof, real-traffic observation, the dated product attestation and
      installed verification. See
      [Phase B open work](#phase-b-open-work).
- [x] **CR-C1 – CR-C4 — local API hardening (PR #119):** loopback-only packaged
      listener, an anonymous GET allowlist of seven recorded routes, audit-chain
      verification on read with `AuditChainError` and `--verify-audit-log`,
      and an elevation warning at startup.
- [x] **CR-D1/CR-D2 — governance score honesty (PRs #123, #127, #130):** the
      live score in `backend/governed_execution/quality.py` is renamed
      `governance_score`. API responses add `governance_score` fields and keep
      `confidence_*` as deprecated aliases. Layer 8 blocks a high-stakes
      request whose score is not measured (`governance_score_not_measured`),
      and the TruthGate policy now blocks measured high-stakes scores below
      0.995. The formula identifier stays `dle-confidence.v1`. The legacy
      `backend/truth_engine/confidence_calculator.py` has no production caller;
      retiring it and its test is owner-gated. Do not implement the spec'd
      sigmoid formula before CR-F3 exists. Detail:
      `docs/compliance/REMEDIATION_PLAN.md`, "December 12 Phase D verify-first
      checkpoint".
- [x] **CR-D3** moved 29 historical modules to the archive and six
      helpers to core orchestration. [Migration inventory](reports/remediation/2026-12-25-Stage3-local/migration_checks.json)
      records all 24 affected test files and 28 tools. The old graph demo
      lacks its persona engine and is excluded from production evidence.
      The [complete Windows run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975008) passed with 4,585 passes and 19 skips.
- [x] **CR-D4** attached executed tests to all nine surviving annotations.
      [Per-site evidence](reports/remediation/D4_SUPPRESSIONS.md) reconciles
      the original count and distinguishes scanner examples.
      The same 866e10fd Windows run passed the dependent CR-D4 gate.
- [x] **CR-D5** checked all 213 IDs against observed source execution
      and classified the [results](reports/remediation/2026-12-25-Stage3-local/algorithm_effects.csv).
      Keep installed and committed effects separate from proposals.
- [ ] **CR-D6 — supersede the January standards assessment:** it scores 86%
      enterprise-ready and marks confidence calibration (Brier) as covered; no
      code computes it. Re-header as target-state or supersede. **Owner-only.**
      The `.docx` is not in this repository or the local clone, so the action
      happens wherever Kevin keeps it.
- [x] **CR-E1 — SBOM generation:** already satisfied. Implemented 2026-02-16 in
      `.github/workflows/release-installer-signing.yml` ("Generate release
      SBOMs and normalized content inventory").
- [ ] **CR-E4 — signed installer and update path:** **OPEN.**
      Workflow scaffolding exists in `.github/workflows/release-installer-signing.yml`
      and `.github/workflows/code-signing-governance.yml`, but
      `config/release-trust-policy.json` has `"production_authorized": false`
      and `DataLogicEngine Setup 4.6.0.exe` is unsigned. `HD-5` resolved
      2026-12-31: Azure Trusted Signing (OIDC cloud Authenticode) + Sigstore
      cosign; `production_authorized` remains gated on Azure account enrollment
      and signed artifact verification.
- [x] **CR-E2.** Add [Gitleaks and offline license checks](.github/workflows/supply-chain.yml)
      on `remediation/phase-e` and document [security thresholds and review](docs/VULNERABILITY_MANAGEMENT.md).
- [x] **CR-E2 · Repeat the Windows license inventory.** The
      [offline scan](docs/VERIFICATION_VALIDATION_REPORT.md#python-license-and-backend-packaging-checks)
      verified file evidence for 218 of 227 active pins in two environments.
- [ ] **CR-E2.** Review the four controls on each change, including CodeQL
      alerts and the existing dependency scans. Reconcile the nine Python
      file gaps, conflicting declarations and release notices. Compare the
      [hosted inventories](docs/VULNERABILITY_MANAGEMENT.md#installed-python-license-evidence)
      on each target. Obtain a separate decision on required checks.
- [x] **CR-E3 · Exclude unpinned backend imports.** The [freeze configuration](backend.spec)
      excludes six optional packages that could vary with the build host.
- [x] **CR-E3 · Stabilize the desktop frontend export.** Use the full
      source revision and compare [exported paths and bytes](docs/VERIFICATION_VALIDATION_REPORT.md#desktop-export-reproducibility)
      across two fresh build directories.
- [ ] **CR-E3 and CR-E5.** Prove [whole installer reproducibility](docs/RELEASE_SIGNING.md#deterministic-build-flags), then verify
      SLSA Build L3 provenance over the approved signing pipeline.
- [ ] **CR-E6 · Verify effective compliance.** The Windows CNG selection
      and startup report are implemented. Verify module coverage including
      key wrapping, legacy formats and DPAPI before any validation claim.
- [x] **CR-F1.** Verify the [clean Windows evaluation](docs/VERIFICATION_VALIDATION_REPORT.md#phase-f-offline-evaluation),
      including commit, tree, configuration, file digests and missing scores.
- [ ] **CR-F2 through CR-F5**. The [offline evaluation harness](evals/README.md)
      exercises a controlled corpus. Keep the owner-approved labels,
      source rights, held-out split and evaluation criteria open. Require
      blinded measurements, calibration, unsupported-claim rates and a
      system card tied to the evaluated candidate before making quality claims.
- [ ] **CR-G1 - CR-G12 — product security package:** CVD policy and
      `security.txt` (routine priority; no CRA duty), US incident reporting
      runbook (DFARS 252.204-7012, CIRCIA when final, customer contractual
      windows), data-flow diagram, hardening guide, SSDF and 800-218A mappings,
      Customer Responsibility Matrix against NIST 800-53 Rev 5, HIPAA
      deployment guide with the Business Associate analysis (counsel review
      required), PHI-safe diagnostics, support-period declaration, AI incident
      playbooks, Section 508/WCAG 2.2 AA conformance report.

## Phase 5 objective - engineering checkpoint complete

Deliver one causal, testable governed request path from built-in chat and
approved clients through policy, retrieval, routing/personas, provider/tool
execution, validation, persistence, trace, and result.

## Phase 5 work packages

- [x] Inventory every built-in chat, gateway, replay, SDK, compatible facade,
      and simulation entry into governed reasoning.
- [x] Define one versioned governed request/context/result/failure contract.
- [x] Select one backend-owned orchestrator and remove or thin duplicate paths.
- [x] Make policy, retrieval, DMRF, DSQP, KAs, provider/tool calls, validation,
      bounded refinement, persistence, and trace causally connected.
- [x] Eliminate synthetic stages, fixed durations, default confidence, and
      planned-but-unexecuted telemetry.
- [x] Prove blocked, failed, cancelled, and successful runs record only stages
      that actually executed and return one stable trace ID.
- [x] Keep installed Gemini/OpenAI proof as a later installed release gate when
      provider credentials and the rebuilt application are available.

## Phase 6 objective - engineering checkpoint complete

Replace plausible defaults, templates, and synthetic governance metrics with
typed provenance, category-valid evidence and validators, calibrated confidence,
explicit insufficiency, and executable TruthCore/KA records.

## Phase 6 work packages

- [x] Inventory all source, evidence, claim, citation, validator, confidence,
      convergence, TruthCore, and KA shapes and default values.
- [x] Define stable source identity, provenance, permissions, transformation,
      claim-offset, citation, and validator contracts.
- [x] Define category-specific evidence sufficiency and contradiction rules.
- [x] Replace default confidence/convergence with a versioned measured formula,
      local calibration baseline, and explicit unavailable state. Installed
      provider calibration remains in CP6-F.
- [x] Persist validator and KA inputs, outputs, status, duration, version, and
      causal relationship to the final decision.
- [x] Prove unsupported/high-stakes claims fail safely and trace only measured
      evidence and executed validation.

## Phase 7 objective

Make supported OpenAI and Google calls bounded, cancelable, observable,
privacy-aware, and truthfully represented across synchronous, streaming, and
offline behavior.

## Phase 7 work packages

- [x] Inventory provider/model factories, SDK call types, request-wide timeout
      gaps, retries/failover, cancellation, streaming, usage/cost, egress,
      offline queue/replay, and UI states.
- [x] Generate one supported OpenAI/Google provider/model capability manifest
      for Python, TypeScript, tests, and docs.
- [x] Remove unknown-provider fallback and unsupported production factories and
      probes; retain only explicit archived/disabled compatibility evidence.
- [x] Enforce one request-wide deadline and cancellation path through retrieval,
      provider execution, validation, persistence, and refinement.
- [x] Implement truthful streaming, retry/failover, quota/cost, privacy/egress,
      and offline/replay contracts with failure-first tests.
- [x] Preserve separate installed corpus approval for every supported
      provider/model combination; provider-disabled checks cannot approve live
      paths.

## Phase 8 objective - engineering checkpoint complete

Make DataLogicEngine usable by approved applications, agents, and chatbots as
versioned governed LLM middleware without creating a second execution path or
exposing provider credentials.

## Phase 8 work packages

- [x] Define fail-closed loopback, same-host, and qualification-gated private
      profiles, explicit principals/scopes, server-owned virtual models, and
      ADR-0005.
- [x] Implement copy-once client keys, rotation/revocation/expiry/deletion,
      per-client policy, atomic Redis admission, and durable lifecycle audit.
- [x] Publish strict native sync, live SSE, durable async/cancel/result,
      idempotency, discovery, trace, stable-error, and bounded OpenAI contracts.
- [x] Keep every external answer on `governed.v1`, with validation completed
      before provider text is released and no governance-bypass fields.
- [x] Add PostgreSQL/Redis/object-store authority, encrypted large results,
      restart-safe job disposition, and fail-closed dependency behavior.
- [x] Separate Provider Connections and Client Gateway desktop controls and add
      supported Python/TypeScript SDKs, examples, compatibility checks, and
      operational documentation.
- [x] Preserve installed same-host/private, provider, backup/restore, UI visual,
      load/soak, TLS/firewall, and two-machine proof as explicit release gates.

## Phase 9 objective - engineering checkpoint complete

Make local knowledge ingestion durable, secure, reconcilable, and causally
useful to governed responses.

## Phase 9 work packages

- [x] Acquire picker-authorized local files/folders into bounded app-owned
      staging and enforce content, path, archive, decompression, and parser
      defenses before authority is granted.
- [x] Persist jobs, files, chunks, attempts, checkpoints, and source revisions
      in PostgreSQL; use Redis only for content-free coordination and events.
- [x] Persist approved original/normalized artifacts in `knowledge-sources` and
      reconcile PostgreSQL, Neo4j, Chroma, and both required object revisions.
- [x] Implement deterministic causal retrieval with authority, permission,
      retention, defense, embedding, revision, diversity, and budget checks.
- [x] Define the memory authority/trust boundary in ADR-0006 and add review,
      export, deletion, compaction, integrity recovery, and source deletion.
- [x] Replace synthetic Knowledge/Graph state with live progress, consistency,
      provenance, graph controls, repair actions, and answer/source navigation.
- [x] Preserve rebuilt-installed CP9-D and Knowledge/Graph visual acceptance as
      release gates; source tests are not represented as installed evidence.

## Phase 10 objective - engineering checkpoint complete

Select one simulation authority and deliver bounded provider use, durable
progress, evidence-aware results, and safe lifecycle controls.

## Phase 10 work packages

- [x] Compare multi-agent debate and FROST/core implementations and select the
      backend multi-agent workflow in ADR-0007.
- [x] Define `dle-simulation.v1` scenarios, participants, plans, budgets,
      artifacts, results, events, calls, evidence, and checkpoints.
- [x] Enforce exact call/token/tool/time/cost budgets through a non-recursive
      simulation-only provider adapter and fail closed on unknown live pricing.
- [x] Persist authoritative lifecycle state in PostgreSQL, use Redis only for
      content-free coordination, and reconcile required S3 artifacts.
- [x] Implement fixed-seed and bounded live modes, real progress, pause/resume/
      cancel/retry/restart behavior, and safe ambiguous-call recovery.
- [x] Derive confidence only from explicit cited evidence and validators;
      qualification fixtures remain Not measured.
- [x] Replace the unavailable Simulation UI with supported preflight, lifecycle,
      result, artifact, and truthful confidence controls.
- [x] Preserve installed simulation, live-provider, service/materialization, and
      visual acceptance as release gates for the rebuilt application.

## Phase 11 objective - engineering checkpoint complete

Turn MCP into a real, scoped connector/tool subsystem with no caller-controlled
authority or placeholder production behavior.

## Phase 11 work packages

- [x] Select MCP `2025-11-25` local stdio in ADR-0008; keep REST/JSON-RPC as the
      authenticated app control plane and remove unsupported transport claims.
- [x] Derive identity/scope from the server, reject caller authority, and require
      exact fingerprint plus granular owner consent before start or expansion.
- [x] Validate absolute executable/arguments/cwd/file roots/environment/scopes/
      limits, reject shells/package runners and network targets, and DPAPI-wrap
      credentials without returning values to the renderer.
- [x] Add a durable stdio loop, Windows Job Object, bounded output/stderr/memory/
      deadlines, explicit execution cancellation, process-tree stop, and app-exit
      cleanup.
- [x] Remove fake default UKG/pillar/KA/graph/simulation/sampling behavior;
      unsupported features are absent rather than formatted as successful.
- [x] Persist connector/consent/lifecycle/discovery/execution authority in
      PostgreSQL, content-free live state in Redis, and large governed results in
      `mcp-results`.
- [x] Mark every connector result untrusted, hash/redact/bound it, detect prompt
      injection, omit content from history, and prevent a direct answer bypass.
- [x] Replace name-only/obsolete WebSocket UI with exact command, scope,
      credential, qualification, consent, and lifecycle controls.
- [x] Add real hostile stdio fixtures for malformed/oversized/delayed output,
      cancellation, child-process cleanup, command/path/network/scope abuse,
      secret leakage, ID binding, and prompt-injection output.
- [x] Preserve installed OS file/network, process/reboot, data-plane, hostile-
      fixture, backup/restore, and Electron workflow proof as release gates.

## Phase 3 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP3-A | Exact artifacts plus redistribution/security/support approval | Engineering candidates locked; independent reviews and final object selection open |
| CP3-B | Clean install provisions protected loopback-only services | Lab provisioning passed; clean signed-installer proof deferred |
| CP3-C | Instrumented workflows prove real read/write use of every service | Engineering qualification passed; final installed workflow proof deferred |
| CP3-D | Supervisor survives lifecycle/failure/relaunch cases | Start/restart/identity/cleanup passed; full failure matrix continues in Phases 4/15 |
| CP3-E | Installed Storage UI truthfully reports/actions the data plane | UI/backend contract implemented; installed-app proof deferred |

## Phase 4 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP4-A | Every entity has one authority and documented materializations | Passed; 70 physical entities and 28 logical contracts, zero registry errors |
| CP4-B | Every supported prior release upgrades without loss | Fresh/current migrations passed; populated 0.1.1 retained-data upgrade deferred |
| CP4-C | Installed populated coordinated backup passes | Current populated five-service engineering backup passed; signed installed proof deferred |
| CP4-D | Clean-machine restore reproduces all state | Isolated clean-root engineering restore passed; signed clean-machine proof deferred |
| CP4-E | Delete parity leaves no unapproved remnants | Live seven-surface engineering deletion passed; installed matrix retained |
| CP4-F | All retained data meets at-rest/key contract | Policy and fail-closed checks implemented; BitLocker/ACL Windows matrix deferred |

## Phase 5 deferred release gate

| Checkpoint | Required result | Status |
|---|---|---|
| CP5-E | Installed built-in chat and external boundary complete real Gemini and OpenAI runs with resolvable traces | Source/engineering path passed; rebuilt installed proof deferred and release-blocking |

## Phase 6 deferred release gate

| Checkpoint | Required result | Status |
|---|---|---|
| CP6-F | Every supported provider/model plus deterministic workflow passes the versioned corpus and signed blinded human sample | Deterministic contract row passed; OpenAI/Google installed evaluations, second reviewer, blinded sample, and owner approval deferred and release-blocking |

## Phase 7 deferred release gate

| Checkpoint | Required result | Status |
|---|---|---|
| CP7-F | Rebuilt installed app completes owner-run Google and OpenAI contract, latency, cancellation, trace, and no-secret evidence | Engineering fixtures and failure matrix passed; installed live-provider acceptance deferred and release-blocking |

## Phase 8 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP8-B | Rebuilt installed same-host/private profiles prove TLS, firewall, certificate, listener, and policy behavior | Loopback and fail-closed source contract passed; installed private profile remains disabled and release-blocking |
| CP8-C | Client lifecycle survives coordinated backup/restore and installed compromise drills | Source lifecycle and audit tests passed; installed backup/restore proof deferred |
| CP8-F | Installed desktop controls and reference client prove visible and durable parity | UI/backend contract tests passed; packaged visual and reference-client acceptance deferred |
| CP8-G | Expanded gateway state passes installed seven-bucket backup/restore/restart/deletion qualification | Source authorities and object-result contract passed; rebuilt installed lifecycle drill deferred |
| CP8-I | Same-host and private two-machine clients complete real governed Google and OpenAI requests | Deferred to the rebuilt signed application and release-blocking |
| CP8-J | Installed concurrency, failure, latency, security/privacy, restart, and soak matrix passes | Engineering adversarial coverage passed; full installed load/soak matrix deferred |

## Phase 9 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP9-A | Ingestion survives backend/Electron restart without loss or duplication | PostgreSQL/Redis restart and idempotency tests passed; rebuilt installed lifecycle drill deferred |
| CP9-B | Corpus scanner reports no unexplained PostgreSQL/Neo4j/Chroma/S3 divergence | Scanner, repair, and required-revision tests passed; installed populated-store proof deferred |
| CP9-C | Malicious path/archive/content fixtures are contained and reported | Failure-first source tests passed; packaged hostile-corpus acceptance deferred |
| CP9-D | Source changes alter citations, validation, or answer behavior | Source-level causal retrieval tests passed; rebuilt installed E2E proof remains release-blocking |
| CP9-E | Source deletion reconciles every store and memory layer | Reference-aware cross-store and memory deletion tests passed; installed lifecycle drill deferred |

## Phase 10 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP10-B | Installed live-provider run proves declared provider/token/tool/cost ceilings | Source budget and failure-first tests passed; owner-configured installed provider proof deferred |
| CP10-C | Rebuilt app restart resumes from a verified checkpoint or terminates safely without duplicate calls | Restart/checkpoint tests passed; packaged lifecycle drill deferred |
| CP10-D | Installed UI progress and controls match durable transitions and artifact state | Frontend/API contract tests passed; packaged visual/event parity deferred |
| CP10-E | Installed result, evidence, validators, trace, S3 artifacts, and approved graph/vector links reconcile | Deterministic/source contracts passed; populated five-service installed proof deferred |

## Phase 11 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP11-C | Installed child process, OS file/network isolation, output, shutdown, crash, and reboot controls pass adversarial tests | Command/path/network/output/cancellation/Job Object source tests pass; installed OS isolation and lifecycle matrix retained |
| CP11-E | Installed owner workflow passes add, discover, call, cancel, stop, restart, remove, persistence, and visible state | API/UI source contracts pass; rebuilt packaged Electron acceptance retained |

## Phase 12 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP12-C | All primary workflows pass against rebuilt installed Electron and real internal services/stores | Source/API/component/browser contracts pass; installed durable-effect matrix retained |
| CP12-E | Accessibility automation plus packaged visual/scaling/high-contrast checks pass | All 27 routes axe-clean and keyboard/app-readiness 10/10; installed display/visual matrix retained |
| CP12-F | Manual NVDA checklist completes without a release blocker | Deferred to rebuilt release-candidate UI |

## Phase 13 deferred release gates

| Checkpoint | Required result | Status |
|---|---|---|
| CP13-A | One installed run reconstructed across every participating process/store | Source request/context/trace contract passes; installed reconstruction retained |
| CP13-B | Complete installed failure-injection matrix produces approved safe states/evidence | Typed taxonomy/matrix/regression gate passes; installed matrix retained |
| CP13-C | Canary secrets/PII/content absent from every installed local/exported output and no unexpected egress | Source canary suites pass; installed all-output proof retained |
| CP13-D | Every compliance/control status resolves to evidence without certification claims | Source resolver/report/API/UI contract passes; installed wording/export review retained |
| CP13-E | Installed 24-hour stress and 72-hour idle/normal soaks stay bounded with no silent degradation | Profile/evaluator and short observation pass; full-duration runs retained |

## Phase 14 retained release gates

| Checkpoint | Source checkpoint | Open closure evidence |
|---|---|---|
| CP14-A | Version parity passes | Rebuilt/installed 4.3.0 artifact and UI/support proof |
| CP14-B | Clean/tag/lock/content gates implemented | Two isolated same-input builds |
| CP14-C | Installer policy foundations present | Full install/repair/upgrade/rollback/uninstall/Windows matrix |
| CP14-D | Signature inventory/verifiers implemented | Approved publisher and every final executable valid |
| CP14-E | SBOM/manifest/attestation pipeline implemented | Final candidate SBOM/provenance/AV/license/alert evidence |
| CP14-F | Updates fail closed | Complete adversarial signed-update matrix |
| CP14-G | Register structure passes | Ten legal/authority actions and notices approved |
| CP14-H | Legacy installer payload excluded | Full disposition and signed-runtime reachability proof |

Details: `reports/production-readiness/2026/phase-14/deferred-gates.md`.

## Phase 15 retained release gates

| Checkpoint | Engineering checkpoint evidence | Open closure evidence |
|---|---|---|
| CP15-A | Candidate inputs frozen; integrity and payload checks pass | Signed clean install, repair, upgrade, rollback, uninstall, reboot, sleep/resume, collision, and Windows matrix |
| CP15-B | Packaged backend reached the production startup gates | Real installed five-service workflows, both providers, offline mode, MCP, simulation, and durable-effect proof |
| CP15-C | Protected-storage and signature boundaries fail closed | Complete installed service/provider/gateway/content/resource fault and recovery matrix |
| CP15-D | Release build and short source-level resource checks exist | Ratified hardware budgets, concurrency/load proof, 24-hour stress, and 72-hour idle/normal-use soak |
| CP15-E | Payload leakage gate passes; unsigned state is explicit | Final RC security/privacy/network/egress/malware/license/penetration and independent review |
| CP15-F | Source accessibility and documentation gates exist | Packaged visual/scaling/high-contrast, manual keyboard/NVDA, and clean-document walkthrough |
| CP15-G | Pilot protocol exists | Named multi-day pilot on two clean non-development Windows machines with signed acceptance |
| CP15-H | Gateway contracts and source tests pass | Signed-RC same-host/private client native, SSE, async/cancel, SDK, TLS/firewall, recovery, and UI acceptance |

Details: `reports/production-readiness/2026/phase-15/deferred-gates.md`.

## Phase ledger

| Phase | Result | Status |
|---:|---|---|
| 0 | Scope, baseline, and authority lock | **Complete 2026-07-13** |
| 1 | Trust boundary and public error closure | **Complete 2026-07-13** |
| 2 | Runtime factory, startup, and capability state | **Complete 2026-07-13** |
| 3 | Full internal service delivery and supervision | **Engineering checkpoint complete 2026-07-13; installed exit gates retained** |
| 4 | Data contracts, migrations, backup, and recovery | **Engineering checkpoint complete 2026-07-13; installed exit gates retained** |
| 5 | Canonical governed reasoning path | **Engineering checkpoint complete 2026-07-13; installed CP5-E retained** |
| 6 | Evidence, confidence, convergence, TruthCore, and KA validity | **Engineering checkpoint complete 2026-07-13; installed CP6-F retained** |
| 7 | Provider execution, latency, privacy, streaming, and offline behavior | **Engineering checkpoint complete 2026-07-13; installed CP7-F retained** |
| 8 | External API Gateway and LLM middleware productization | **Engineering checkpoint complete 2026-07-13; installed gates retained** |
| 9 | Ingestion, retrieval, graph, and memory completion | **Engineering checkpoint complete 2026-07-14; installed gates retained** |
| 10 | Simulation completion | **Engineering checkpoint complete 2026-07-14; installed gates retained** |
| 11 | MCP and connector completion | **Engineering checkpoint complete 2026-07-14; installed gates retained** |
| 12 | UI workflow, Session Library, and accessibility completion | **Engineering checkpoint complete 2026-07-14; installed/manual gates retained** |
| 13 | Observability, diagnostics, compliance semantics, and support | **Engineering checkpoint complete 2026-07-14; installed gates retained** |
| 14 | Packaging, signing, updates, dependencies, and supply chain | **Engineering checkpoint complete 2026-07-14; installed/authority gates retained** |
| 15 | System qualification and release candidate | **Release-candidate engineering checkpoint complete 2026-07-14; installed/signed exit gates retained** |
| 16 | Production documentation replacement and professional review dossier | **CP16-F replacement closure complete 2026-07-15; CP16-G exact-artifact binding and signed/manual/external exits retained** |
| 17 | Documentation consolidation and release lock | **CP17-A through CP17-D complete 2026-07-15; CP17-E retained for clean signed installed walkthrough** |
| 18 | Knowledge Algorithm identity, contract, and source completion | **Closed incomplete 2026-07-25; CP18-A/CP18-B retained, CP18-C source batches produced 213 owners/zero source gaps, CP18-D failed, CP18-E-H transferred without waiver** |
| 19 | Canonical KA system-of-systems integration and qualification | **Active; CP19-A through CP19-L passed, 213/213 KAs qualified, clean candidate rebuilt/installed, CP19-M retained acceptance open** |
| 20 | Production launch and maintenance | Blocked by prior phases |

## Release blockers retained across phases

- [ ] Zero open P0/P1 findings; every P2 fixed, removed, or owner-accepted with an expiration.
- [ ] One causal governed request path shared by built-in chat and approved clients.
- [ ] Full required data plane installed, supervised, secured, migrated, backed up, restored, and truthfully reported.
- [ ] Every enabled UI control performs its stated real-backend action.
- [ ] Ten legal/distribution authority actions resolved before release.
- [ ] Independent architecture, security, API, usability/accessibility, and operations reviews completed.
- [ ] Signed, timestamped, reproducible Windows artifacts and verified updates.
- [ ] Installed-system accessibility, security, failure, recovery, performance, soak, and human-acceptance evidence.
- [x] **Current local security collection executes on the shipping platform.**
      The 2026-08-20 full Windows run completed 3,295 tests with 18 skipped and
      zero errors, including the previously named security files. This local
      result does not replace CR-A0 evidence or the open Windows CI parity task.
      (CR-A0/CR-A2)
- [ ] **No published accuracy figure without a measurement behind it.** The 0.995 high-stakes gate now uses the renamed `governance_score`, an evidence-support ratio that is still uncalibrated. Measure it (CR-F3) before any datasheet, pilot, or review cites it as accuracy. (CR-D1 done, CR-F3 open)
- [x] **Scheduled full-history secret-scan finding closed:** run `32093054806`
      job `95578937904` scanned 1,298 commits and 2,632,118,047 bytes with zero
      verified and zero unverified secrets after the historical Lob-detector
      failure in run `31561547302`; three intervening scheduled runs and push
      Security run `32102824942` also pass. Future candidate scans remain
      mandatory.
- [x] GitHub closed alert 389 after the vulnerable SDK disappeared from `main`;
      retain the adversarial replacement evidence with the release record.

## Current-build documentation reconciliation

- [x] Reconciled every active document under `docs/` and its active
      subdirectories against product 4.4.0, manifest `2026.08.11-al10.2`, the
      live 507-route surface, current source, current CI evidence, and the two
      distinct installer subjects.
- [x] Rebuilt the current local installer from source commit
      `55e1497cf2aa53e04a0faa91f9a16759d09ffa7c` as
      `DataLogicEngine Setup 4.4.0.exe` (283,876,702 bytes; SHA-256
      `b1a331f0592ebf0d874ae97e1a7b0a5fee491955e94567a12d6bfe8ab887c438`;
      unsigned; not launched or installed). Static integrity, checksum,
      block-map, 6,095-file payload, version, and dependency audits pass.
- [x] Preserved the separate 2026-08-10 installed engineering evidence only for
      SHA-256 `1b7bb3202f1ac320d266f1203e12956c152040c42ba015f405ca33c2425a018e`.
      It must not be attributed to the newer local artifact.
- [x] Regenerated the documentation portal, authority/crosswalk/inventories,
      contract index, route manifest, spec exports, and documentation truth
      reports. Historical material under `docs/archive/` remains frozen and is
      not rewritten as current product documentation.

Evidence: `docs/audits/CURRENT_BUILD_DOCUMENTATION_RECONCILIATION_2026-08-11.md`.

## Algorithms page and specification-drift remediation (Codex handoff)

Supporting review inputs added 2026-08-10. These are **not** phase authority and
change no release gate; `PRODUCTION_COMPLETION_PLAN_2026.md` remains the sole
active execution plan and production/public release remains **NO-GO**.

These inputs were revalidated against the current tree. Continue to read them
before further Algorithms, manifest, security-wiring, API-contract, or axis work.

| Document | Location | Purpose |
|---|---|---|
| Codex work queue | `docs/archive/session-history/CODEX_WORK_QUEUE_2026-08-10.md` | Completed and archived remediation queue: Groups V (verify), D (owner decisions), C (code), S (spec exports), H (hygiene), AL (Algorithms page) |
| Algorithms page plan | `docs/archive/session-history/ALGORITHMS_PAGE_REMEDIATION_PLAN_2026-08-10.md` | Completed AL-1 to AL-10 plan and validation record |
| Spec vs app findings | `docs/audits/UKG_Spec_vs_App_Findings_2026-08-10.md` | Evidence: canonical UKG specification compared against live code |
| AL-10 backfill record | `reports/production-readiness/2026/phase-19/al10-metadata-backfill-proposal.md` (+ `.csv`, 99 rows) | Approved derivation policy and completion record |

### State on handoff

- **AL-1 through AL-9 are complete and validated.** Verify, do not redo. Six
  files changed: `backend/routes/ka_routes.py`,
  `frontend/app/algorithms/page.tsx` and `page.test.tsx`,
  `frontend/components/layout/AppSidebar.tsx` and `AppSidebar.test.tsx`, plus
  `tests/integration_routes/test_ka_route_auth_boundaries.py`. Gates at
  completion: 11/11 focused frontend tests, 24/24 focused route tests, 3,101
  backend tests with 19 skipped, 435 frontend tests, and clean lint/typecheck.
- **AL-10 is complete.** Manifest `2026.08.11-al10.2` fills all purpose,
  category, risk, subsystem, and layer/stage fields from implementation,
  CP19-A ownership, effect, and stage authorities. Generated backend/SDK
  catalogs, spec export, runtime receipt, and CP19-K matrix are synchronized.
- **Group V is complete.** The manifest is 213/211; DSQP already has seven
  components; 16 axis managers are registered with Axis 5 explicitly unmanaged;
  the live resolved route count is 507; trace UI coverage is partial for named
  refinement/debate details; and all three old worktrees are merged but contain
  uncommitted files, so they were preserved.
- **C-1/C-2 and H-2 are complete.** Axis 3/4 modules and the Axis 4 manager now
  use canonical identities, and the standard inventory scan excludes worktrees
  and generated build/coverage folders. C-5 was already covered by a regression.
- **S-1/S-2/S-3 are complete as review exports.** See `docs/spec-exports/` and
  `scripts/generate_spec_exports.py`; freshness tests bind them to the live
  manifest, coordinate code, canonical v3.2 spec copy, and current OpenAPI file.
- **D-2/D-3 and C-3/C-4 are complete/dispositioned.** The unverified external
  Axis 9 label was not adopted; a regression now binds the live coordinate
  `Qualifications & Skills` payload to the `Sector Expert` / `Sector Expert
  Persona` display roles. C-6/C-8 closed through D-2 retirement. C-7 is obsolete
  because DSQP is already seven-part. D-3 selects `docs/openapi.yaml`; the old
  `/ukg/*` roadmap contract is archived and removed from the release payload.

### Open items with the widest blast radius

- [x] **Regenerate the spec-facing KA registry** from the 213-row live manifest.
      Review/upload `docs/spec-exports/ka_registry_213.yaml` to replace the
      114-row project-knowledge copy.
- [x] **Generate the corrected axes 14-17 replacement block.** Review/upload
      `docs/spec-exports/17_axis_coordinate_schema_axes14-17.yaml` to project
      knowledge; the external source itself is not stored in this repository.
- [x] **Generate the canonical-vs-live API delta.** The 45 canonical paths are
      accounted against 67 live documented paths in
      `docs/spec-exports/api_delta.md`; candidate mappings are not compatibility
      claims. D-3 selects `docs/openapi.yaml` and live `/api/v1` routes; the
      compared `/ukg/*` document is archived roadmap history.
- [x] **Resolve `backend/security/defense_supervisor.py`.** The disconnected,
      fail-open, pre-governance provider screen was retired with its prompt,
      dedicated test, and payload requirement. Gateway `PromptInjectionShield`
      plus `AIGuardrailService` and canonical TruthGate/KA admission remain the
      live authorities; wiring tests and DAN/encoded-payload regressions pass.
- [x] **Revalidate the DSQP profile contract.** The five-component claim was
      stale: `backend/dsqp/dsqp_chain.py` has seven components and the validator,
      templates, answer generator, and Axis 9 manager all enforce the seven-part
      construction.
- [x] **Backfill KA contract metadata (AL-10).** All 213 capabilities now carry
      purpose, category, risk, subsystem, and layer/stage metadata. The 99-row
      finding and reserved `KA-033` layer gap are closed in
      `2026.08.11-al10.2`.
- [x] **Publish the reviewed spec exports to external project knowledge.** The
      validated 213-row registry and axes 14-17 replacement were uploaded to the
      connected Google Drive root as files `1mlD37Pmj-Xj08VB_pq7ppSARkt-cAXTC`
      and `1MP_D9IbYZLFXsbX1Ebq3R2nWAB81SnIG`; readback names, MIME types, and
      byte counts match the local exports.
- [ ] **Archive or de-rank the superseded external gap analyses.** An archive
      folder was created, but Google rejected move/rename of the three exact old
      Docs with `403 appNotAuthorizedToFile`. Grant the connected app write
      access or move them manually; no stale file was changed.
- [x] **Expose nested refinement detail in the source trace UI.** The Trace
      Explorer now expands the existing persisted canonical receipt into named
      12-step details without a second trace authority; focused backend/frontend,
      type, and lint checks pass.
- [ ] **Validate nested refinement detail in the installed trace UI.** Complete
      packaged visual, keyboard, scaling, contrast, and NVDA acceptance against
      the later exact signed CP19-M candidate.

### Notes for the next session

- `config/documentation-authority.json` registers the remaining root work queue
  as a supporting review input; the completed Algorithms plan is historical
  under `docs/archive/session-history/`. `docs/spec-exports/` remains a
  supporting-review prefix.
- `docs/DOCUMENTATION_BOM.md`, `docs/DOCUMENTATION_CROSSWALK.md`, and
  `docs/README.md` were regenerated from that authority and pass the 157-file
  174-file classification plus 72-route replacement-closure gates.
- The Phase 18 capability inventory, runtime manifest, SDK catalogs, and
  integration authority were regenerated in dependency order. Both prior
  catalog-staleness failures are resolved.
- The normal frontend test command passes 435 tests. Keep tests in their normal
  test environment; `NODE_ENV=production` is not the supported Vitest mode.

## Owner decisions still open

- Approval of evidence for the exact Windows CNG environment (CR-E6).
- Evaluation-set ground truth (CR-F2).
- Disposition of the January standards assessment (CR-D6).
- Approval before any test is retired (CR-A3, CR-D3).

Completed checkpoints through 2026-08-27 and the superseded 4.4.3 next action
are in
[`docs/archive/session-history/TODO_history_2026-07-13_through_2026-12-13.md`](docs/archive/session-history/TODO_history_2026-07-13_through_2026-12-13.md).
