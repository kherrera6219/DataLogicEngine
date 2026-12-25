# DataLogicEngine Session Handoff

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-006 |
| Title | Current checkpoint and next action |
| Document version | v1.32.0 |
| Product version | 4.5.0 |
| Status | active |
| Audience | Product owner, maintainers, release reviewers, and the next execution session |
| Owner | Production Program Owner |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `TODO.md`, and validated evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-24 |
| Next-review trigger | Every checkpoint, handoff, blocker, or release-decision change |
| Requirements and evidence | Active plan, open-work ledger, and `reports/production-readiness/2026/` |
| Active plan | `PRODUCTION_COMPLETION_PLAN_2026.md` v1.84.0 (release program) |
| Supporting compliance program | `docs/compliance/REMEDIATION_PLAN.md` (CR-A0 … CR-G12). Phase A remains open; owner authorized Phase B to proceed before its disposition on 2026-11-16. Phase C source work and CR-D1/CR-D2 are merged. Agent entry point: `AGENTS.md`. |
| Supporting update plan | `docs/audits/DataLogicEngine_Consolidated_Update_Plan_2026-08-18.md` (CU-2 4.4.3 exact-source portable engineering rebuild is complete while fresh-installed/provider/signing proof remains open; CU-3 decision-gated; CU-4 copy-only scope owner-approved and deferred until after CU-2; CU-5 source/publication partial) |
| Supporting installed-chat repair plan | `docs/audits/INSTALLED_GOVERNED_CHAT_REPAIR_PLAN_2026-08-26.md` (source work through CHAT-QC-05 and the 4.4.6 clean-commit engineering rebuild are complete; installed CHAT-QC-06 acceptance remains open) |
| Completed phase | Phase 18 closed incomplete with unresolved integration transferred without waiver |
| Current phase | Phase 19 release program with compliance remediation Phases B and D in progress. Source review baseline `eeab648` with #142. Installed acceptance, signing, lifecycle, Phase A and CP19-M remain open. |
| Release verdict | Production/public release: **NO-GO** |
| Historical handoff | `docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md` and `docs/archive/session-history/HANDOFF_through_2026-07-12.md` |

## December 24 restart point

**Source integration. Phase A and enterprise Stages 0, 1 and 2 remain open.**
The pre-repair 4.5.0 sources matched the reviewed tree at `cbeb9673` after
line-ending normalization and exclusion of one additional audit document.
The local Phase A checkpoint is `e7839f8b`. The provisional memory changes
are on `enterprise/stage-1-memory` at `e856ff64`. The evidence changes
build on that checkpoint on `enterprise/stage-2-evidence` in the same
separate local Git checkout. [PR #148](https://github.com/kherrera6219/DataLogicEngine/pull/148)
integrates the work. GitHub assigned new commit IDs. Each commit records
its local source ID and each published tree matched its local counterpart.

**PR #148 verification.** The first Windows run on `5bacb578` had
4,362 passes, 19 skips and one persona attribution failure. The
[CP19-F repair](reports/remediation/2026-12-24-CP19-DEH-local/persona_attribution.json)
kept the original test. The [Windows rerun on `3b5f496d`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51684356193/job/159767173893)
had 4,377 passes, 19 skips and zero failures or errors. Frontend build,
Windows packaging smoke, type checks and lint passed on that revision.
Both [first](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51681480465/job/159757732303)
and [second](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51684356193/job/159767173397)
Linux runs stopped at the dependency audit before pytest.

**PR148-DEPS candidate.** Kevin authorized the available dependency repairs
on December 24. The separate `enterprise/pr148-dependency-repair` branch
starts from the PR tree. It pins pypdf 7.2.0 and transformers 5.25.0,
aligns tokenizers 0.23.3 and huggingface-hub 2.4.0, and adds the required
kernels 0.19.1 and tomlkit 0.13.3. The frontend lock selects axios 1.22.0,
es-toolkit 1.53.1 and parse5 8.1.1 with entities 9.0.0.
The runtime and Chroma test locks were compiled offline with uv 0.9.26.
The six changed Python packages include all 85 release hashes from PyPI.
Chroma remains restricted to isolated tests.

A fresh Windows Python 3.11 environment matched all 285 applicable pins
and passed `pip check`. Collection found 4,396 tests. All 579 selected
governance, storage, ingestion, embedding, service and packaging tests
passed with zero skips or errors. A synthetic local CPU model produced
repeatable normalized embeddings without observed socket or DNS calls.
PDF read/write and lockfile verification passed. The offline npm dry run
resolved the lock. The cache lacked the new axios and es-toolkit archives.
Frontend lint and type checking used existing modules. A clean frontend
install, build and full candidate CI run remain due.

**Merge hold.** Both audits reported CVE-2026-137940 on Pillow 13.0.0.
The [maintainer advisory](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
identifies 13.1.0. The [release notes](https://pillow.readthedocs.io/en/latest/releasenotes/13.1.0.html)
still mark it unreleased at this checkpoint. Keep both audit gates intact.
After a patched package is published, verify the release and hashes,
refresh the locks, and validate the candidate before updating PR #148.
Require green Windows, Linux, coverage, security and build checks before
merging. Keep Stage 3 implementation separate until the merge.

### Memory, citation display and policy checks

The `enterprise/stage-2-integrity` branch builds on the dependency repair
candidate. The [Windows results](reports/remediation/2026-12-24-CP19-DEH-local/integrity.json)
cover 1,015 passes, one Neo4j skip and zero errors or failures. Collection
retained all 4,396 previous cases and added 40. That count describes
collection only. The chat selection passed 64 tests using existing modules.

**CP19-H.** Two pre-opened writers could lose a committed record. Withdrawing
a failed promotion also removed an unrelated writer's change. The service
now locks the graph before reading and updating it, checks for a newer
revision and withdraws only the affected record. An exact retry keeps
the same ID and importance. Full FROST checkpoint restoration stays separate.
A forced process exit after backup replacement tested recovery from the
pending rollback file before the next graph read.

A governed write stays quarantined during trace submission. Tests opened
a second service during that interval. Recall and review hid the record,
a competing update to it was rejected and an unrelated write survived.
A failure trace did not approve the record. A storage outage during
confirmation and withdrawal left no released record after restart.
A process exit before a trace decision may leave a quarantined record
requiring reconciliation. At this checkpoint raw graph exports and
statistics could still include provisional state. See the follow-up below.
Never replay a provider call to repair an audit receipt.

**G01–G03.** The chat Sources panel displays separately recorded web quotes
even when they share a URL. It checks run and evidence identity, preserves
line breaks and displays markup as plain text. The references remain
provider-reported. The standard-mode controls delivered one unverified
reference or its identical duplicate. Two different references or two
different quotes on a single claim caused abstention. Requiring evidence
blocked the unverified answer. The release rules did not change.

### Saved evidence and receipt recovery

The latest candidate is `enterprise/stage-2-trace-recovery`, based on the
metering preflight below. [Windows evidence](reports/remediation/2026-12-24-CP19-DEH-local/trace_recovery.json)
covers 1,272 selected passes, one existing Neo4j skip and zero failures or
errors. Separate collection retained all 4,494 cases and added 40.
The nine chat test files passed 121 cases with existing local modules.
Ruff, mypy, frontend lint and type checking passed. The 20 high-risk
controls remained blocked under the owner's unchanged 2% reduction.

**G02 and G03.** The authenticated saved chat and trace restored all four
citation markers in a repeated Unicode sentence. The original JSON export
omitted every link. Kevin approved including the existing `citations`
list on new exports. Each marker retains its position, claim, run, source
and evidence ID. Historical downloads keep their stored payload. Both
trace readers now keep incomplete provider counts unavailable independently,
so an unknown input count can no longer hide the whole trace.

Kevin also approved aligning the two conflicting fixture IDs in the
Reasoning Trace tests. All previous assertions remain. The chat readers
reject explicit run mismatches in saved metadata, stages, source bundles
and downloads. Switching runs prevents an old export from downloading
under the newly selected answer.

A separate check used a synthetic transcript and the actual Flask session,
trace and export routes. In a simulated browser the response showed two
different excerpts from one page, one repeated citation and a title-only
reference. All three sources remained unverified. The downloaded JSON
matched the server document including all four citations and the manifest.
Installed UI, keyboard navigation, scaling and signed-artifact checks remain open.

**G09 preflight.** The previous internal writer could append usage without a
reservation or overwrite the identity on an existing hold. Settlement now
requires a matching live reservation, a terminal result and valid reported
measurements. In disposable SQLite a child process reserved capacity and
exited. A matching synthetic receipt settled the same row once without a
new dispatch. Two competing receipts also produced one settlement. A
missing or conflicting receipt leaves the hold for reconciliation.
Do not infer an actual charge or automatically release the hold.

The PostgreSQL dialect compiled 12 statements offline. This did not run
the server, exercise the table lock or prove concurrency on PostgreSQL.
Server binaries were unavailable and local container access was blocked.
Verify real PostgreSQL transactions, external receipt provenance, pricing
and interrupted-worker recovery separately. Keep the merge, Stage 3 entry,
paid evaluation and release on hold.

### Memory visibility and provider budget preflight

`enterprise/stage-2-metering-preflight` builds on `enterprise/stage-2-integrity`.
[Windows verification](reports/remediation/2026-12-24-CP19-DEH-local/metering.json)
records 1,216 passes, one existing Neo4j skip and zero failures or errors
in the isolated selection. An earlier overlapping run had
one teardown error from a locked SQLite fixture. Repeat these checks in separate
checkouts. Collection reached 4,494 cases after one approved pricing test
correction and 58 additions. Full CI, installed qualification, Stage 3
entry, paid evaluation and release are still on hold.

**CP19-H.** Seven checks reproduced premature visibility or stale reads.
Nine follow-up cases tested owner exports and counts across concurrent
readers, confirmation, withdrawal and recovery. Quarantined vertices
and their links stay out of those views. Checkpoint, backup and rollback
retain the complete internal graph. Verify orphan recovery, consent,
other readers and installed storage separately.

**G09.** The previous diagnostics admitted two calls against one slot,
lost cancelled attempts and continued after persona accounting failed.
All three now pass with simulated providers. Four independent SQLite
sessions also competed for a single allowance in each of three tests
covering calls, tokens and estimated dollars. Only one reservation
succeeded in each test. In a separate probe four Windows processes
competed for one slot. A fifth process still saw the hold after all
four had exited. The first probe used an incomplete schema and refused
all attempts. The successful probe used the complete mapped schema.

- Each batch commits a reservation before dispatch. Optional personas
  require four slots and room for an answer. The answer and each retry
  must still qualify independently. Missing persona receipts stop the run.
- Cancellation and failed writes can leave capacity committed. A failed
  call with reported usage records those measurements. For unreported
  usage, the ledger retains the unresolved estimate. In-flight and
  unresolved holds contribute to the existing usage totals. A hold
  does not establish a provider charge. Reconcile it without redispatch.
- Kevin approved blocking unpriced calls under a monthly dollar cap on
  December 24. The corrected test checks refusal and preserves the
  unknown-price metadata assertions. A separate test covers uncapped
  calls. Unknown prices in the applicable monthly ledger also block new
  spend. Confirmation cannot override this rule.
- Hosted search has no tool rate in the token price table. With a dollar
  cap, cloud requests using hosted search stop before optional personas
  and the answer. An uncapped search records unknown total cost. The
  service does not silently turn search off or change providers.

Continue G09 with PostgreSQL, process interruption and reconciliation,
scope across owners, price dates, tool charges and provider-specific
token estimates. Verify approved ceilings against actual billing data
before claiming budget enforcement across deployments. No paid requests
were authorized or made here.

The installed December 18 application has no verified link to this source.
Production and publication remain blocked.

Start with the [Windows baseline](reports/remediation/2026-12-24-CR-A0-local/BASELINE.md)
and [remaining work](TODO.md#december-24-checkpoint). The corrected full
run on the original snapshot had 4,053 passes, 29 connector failures,
19 skips and zero setup or collection errors. Seven test dependency
versions differed from the lock. The original run also exposed a directory
containment defect. The separate local repair passed all 55 selected tests.
The patched source collected 4,104 cases, including all 4,101 previous cases.
A full run on the repaired source is still due.

**Next Windows action.** On an isolated standard-user host outside the
nested AppContainer, verify the exact test locks, compatible and
incompatible file permissions, junctions and connector profile creation.
Use a disposable Neo4j database and confirm the test and application
resolve the same service. Rerun the complete suite. Keep the first
failed evidence, the Windows required check and the Phase A decision open
until the [qualification criteria](docs/compliance/README.md) are met.

### Stage 2 local checks for claims, sources and release

The [ingestion replay](reports/remediation/2026-12-24-CP19-DEH-local/ingestion.json)
started with two text files requiring 30-day retention. It used the local
ingestion service, file storage, SQLite, outbox delivery, reconciliation,
retrieval and governed release. Local test adapters handled vector search
and graph writes. The provider and trace sink were simulated. The test
reopened the memory graph and checked exact recall under two identities.

| Proposed answer | Stage 1 source | Stage 2 source | Trusted records after restart |
|---|---|---|---|
| 30 days, no source quality policy | Completed, unmeasured | Completed, unmeasured | 0 |
| 30 days, measured sources | Completed, 0.9766 | Completed, 0.9766 | 1, owner only |
| 90 days, same measured sources | Completed, 0.9766 | Contradicted, 0.5016, abstained | 0 |

After a revision to 45 days, governed retrieval excluded the old dependent
memory both before indexing finished and after reconciliation. The stored
history digest stayed unchanged. Other readers still need review.

The validator compares each proposed statement with its cited passages
and checks retrieved counterevidence. The rules cover a limited set of
policy forms, names, quantities, times, units and exceptions. Unusual
paraphrases can be refused and unrecognized conflicts can still be missed.
The [KA-026 comparison](reports/remediation/2026-12-24-CP19-DEH-local/contradictions.json)
fell from eight mismatches in eleven cases to zero. KA-1042 propagated
the detected conflicts to the affected test dependency. The Layer 6
validator evaluates claims separately. Both tests used synthetic examples.

Standard-risk conflicts now produce a fixed refusal. The original Layer 6
score and link judgments remain in the trace. The Layer 8 binary policy
check applies to the refusal. It does not rate the rejected answer.
The redaction test covers the rejected claim in both the result and the
saved trace. Distinct quotes at one URL survive a database reload.
Standard mode can still display a single provider-reported reference as
unverified. Multiple unsupported links can trigger abstention. Saved chat,
export, display parity and installed-client behavior remain unverified.

**G06 owner decision on December 24.** The
[routing replay](reports/remediation/2026-12-24-CP19-DEH-local/risk.json)
used 55 correct proposals and one incorrect control. Layer 8 blocked all
32 high-risk proposals with unmeasured or sub-0.995 scores. The remaining
12 high-risk proposals met that cutoff and all were refused at Layer 10.
Even a score of 1.0 falls to 0.98 after decay, below 0.985. Three of
eleven standard proposals were also refused after decay. Kevin kept the 2% reduction and the high-risk hold. No thresholds or
weights changed. In a separate 20-case regression matrix, Layer 8 refused
eight cases and Layer 10 refused the other twelve, including four perfect
scores. The same evidence under standard risk produced an answer and one
trusted record. Record correct high-risk answers withheld by policy
separately from abstentions on conflicting evidence.

**Windows verification.** The [local checks](reports/remediation/2026-12-24-CP19-DEH-local/checks.json)
record 797 passes, one Neo4j skip and zero errors or failures. Collection
retained all 4,148 previous IDs and added 234. Repository lint, changed
Python formatting, the type baseline, runtime manifests, frontend lint
and frontend typechecking passed. The full patched suite is still due.

### Stage 1 baseline for validated memory, local CP19-H check

The [before and after evidence](reports/remediation/2026-12-24-CP19-H-local/memory_checks.json)
uses synthetic sources, a simulated provider and trace sink, the governed
orchestrator and an empty on-disk memory graph. A new process checked
exact content, validation state and trace ID under two owners.

| Experiment | Before | After |
|---|---|---|
| Two independent 30-day passages and a 30-day answer | One trusted record | One trusted record, visible only to its owner |
| Same passages and a 90-day answer | One trusted record | Zero trusted records |
| Two IDs for the same source | One trusted record | Zero trusted records |
| Required trace fails, then recovery uses the backup | Withdrawn record reappears | Both copies empty, rollback reported |
| Local review with either title | Quarantined | Quarantined, no provider call |

**In the Stage 1 synthetic fixture the 90-day answer reached the caller at 0.998.** The
new checks restrict promotion to memory. They do not establish semantic
entailment. The local review path listed titles without generating an answer.

The write check binds the final text, trace, staged release, claim and
citation spans, source identities, revision metadata and excerpt digests.
It requires literal support and independent corroboration in a restricted
set of policy sentence forms. Other paraphrases and spans verifiable only
against a parent digest can be declined. A history opt-out vetoes promotion.
No affirmative memory-consent authority was verified.

The storage tests reproduced five recovery failures, three ownership
collisions and two silent trusted-write failures. The repairs isolate
validated records by owner, principal and tenant, surface failed writes
and restore both disk copies. Each file replacement is atomic. The subsequent
process-interruption and concurrent-writer checks are recorded above.
Installed qualification remains open.

**Verification.** On Windows, 465 selected cases passed, one local Neo4j
case skipped and no tests failed or errored. The selection covered governed
execution, memory, Phase 19 integration and two documentation modules.
Strict collection found 4,148 cases. All 4,104 earlier cases remain after
normalizing the checkout path in 398 parameter IDs. The added 44 cases
are in the orchestrator and unified memory tests. The single-candidate
uncited-tail fixture now explicitly requires a Layer 9 block, an empty
answer and no staged or stored memory. The documentation Git check passed
in the isolated repository after an archive-only run lacked Git history.

**Next memory work.** Bind consent, sensitivity and required approvals to
server-side policy results. Verify revision supersession, distinct prior
and proposed snapshots, every direct write path and crash-safe retries.
Extend the local ingestion replay to the installed storage stack.
Keep historical data untouched,
the metric-repair stop, signed-candidate requirements and the existing
Phase B exception in place.

## December 21 restart point

Start with the [4.5.0 remediation record](docs/audits/DataLogicEngine_Remediation_2026-12-21.md)
and [open release checks](TODO.md#december-21-checkpoint). The integrated
source includes #142, the client gateway changes and the December 21 fixes.
A source merge does not update installed workstations. Record the candidate
commit and installer hash before starting installed qualification.

For interrupted recovery, preserve both directories and the marker. For
degraded audit writes, reconcile the reference without replaying the action.
See the [operator procedure](docs/audits/DataLogicEngine_Remediation_2026-12-21.md#recovery-and-reconciliation).

## December 13 restart point

On December 13, main was at `780f35d`. Everything from PR #118 through PR #130 is merged. On
that commit the CI/CD Pipeline and Security Scan workflows pass. The Deploy
workflow fails one Linux test,
`tests/unit/test_application_factory_isolation.py::test_create_app_builds_two_isolated_instances`
(3,992 passed, 26 skipped). It has failed intermittently in the full Linux
Deploy suite since December 12 and passes on its own. Investigate it without weakening the assertion.

### What changed since December 10

- **Egress readout and audit gate (PR #118).** CR-B6 added the owner-only
  `GET /api/v1/admin/gateway/egress-configuration` endpoint and the
  `--print-egress-configuration` backend option. CR-B3 added the gate file
  `tests/security/test_egress_audit.py`. CI runs the full `ruff check .`.
- **Local API hardening, Phase C (PR #119).** The packaged listener accepts
  loopback only (CR-C1). Anonymous GET access is limited to seven recorded
  probe and sign-in routes (CR-C2). Audit-log reads verify the hash chain
  and raise `AuditChainError` on a broken log, and `--verify-audit-log`
  checks it from the command line (CR-C3). The backend warns when it runs
  elevated (CR-C4). The same PR fixed the recurring "confidence formula
  produced no measurement" CI failure, which came from KA plan timeouts, and
  moved LangChain to 1.6 to clear the orjson advisories.
- **Types and frontend (PRs #121, #122).** Next.js moved to 16.5.1. mypy is
  at zero errors under a CI ratchet gate (`scripts/dev/check_mypy_baseline.py`,
  `config/mypy-baseline.json`). The 79 real bugs behind the last errors are
  fixed. Axis 13 gained an `attributes` column (Alembic `d4e5f6a7b8c9`).
- **Formatting (PR #124).** The Python tree is `ruff format`-clean, and CI
  runs `ruff format --check .`.
- **Desktop QC (PRs #125, #126).** Sidebar navigation works in the installed
  app. The CSP allows the loopback WebSocket. Packaged builds refuse remote
  debugging and Node inspection. Both themes meet WCAG AA contrast. The
  health check is no longer rate-limited. Diagnostics now reports
  `api_gateway` and `workers` correctly. The backend starts through
  `backend/desktop_server.py`, which never enables the Werkzeug debugger in a
  frozen build. The Compliance page has a working standards registry seeded
  with NIST CSF 2.0 and SP 800-53 Rev. 5.
- **Governance score, Phase D (PRs #123, #127, #130).** The governed
  confidence score is now `governance_score` (CR-D1/CR-D2). The old
  `confidence_*` API fields remain as deprecated aliases, and the database is
  unchanged. A high-stakes request is blocked when its score cannot be
  measured, and since PR #130 also when a measured score is below 0.995.
- **Models (PR #129).** OpenAI `gpt-6.3-astra` (High reasoning) and Google
  `gemini-4-carbon`. Gemini is the everyday default. Alembic `e5f6a7b8c9d0`
  moves saved selections forward and is the `data_plane_schema` head.

GitHub reported zero open Dependabot alerts on December 13. Thirteen
CodeQL alerts that the formatting PR re-flagged by moving lines are waiting
for triage in the repository's Security tab.

### Owner decisions on record

- Use Gemini for routine testing. Use OpenAI (Astra) only when a test needs
  it, because it costs about four times as much.
- The score name is `governance_score`. The API keeps the old fields as
  deprecated aliases, with no database migration.
- High-stakes requests fail closed at the 0.995 gate, whether the score is
  missing or measured low.
- Schema mismatches are fixed by matching code to the schema. Extra fields go
  in the `attributes` JSON. Axis 13 was the one exception and got a migration.

### Resume in this order

1. Investigate the Deploy failure in `test_application_factory_isolation.py`
   without weakening it.
2. Triage the 13 CodeQL alerts.
3. Apply the Next.js 16.5.x security patch released on or after December 15.
4. Phase B: CR-B4/CR-B5 whole-product air-gap proof and a dated egress
   attestation from real network observation; decide whether model egress
   auditing is on by default (CR-B3); verify CR-B6 in an installed build.
5. Phase D: CR-D3 to CR-D6.
6. Model selector: OpenAI, Gemini and Anthropic Claude lineups ship in the
   provider manifest (owner approved Anthropic and its SDK on December 16).
   Open: installed acceptance with a real Anthropic key, and the same
   CR-B4/CR-B5 egress proof for `api.anthropic.com`.
7. Release gates: EV code signing (CR-E4), the FIPS-capable crypto layer
   (CR-E6), the labeled evaluation set (CR-F2), installed acceptance, and
   CP19-M.
8. The owner still has to require the **Windows Backend Tests** check on
   `main` and record the Phase A disposition. The `main` ruleset currently
   only blocks force-pushes.

Production/public release remains **NO-GO**.

## Approved product boundary

- Local-first, single-owner Windows 11 x64 application.
- The versioned API gateway is the primary integration surface.
- Electron is the complete control, configuration, administration, audit,
  observability, support, and validation application.
- Built-in chat is the reference client for the same canonical governed
  request path used by approved clients.
- PostgreSQL, Redis, Neo4j, ChromaDB, and app-owned S3-compatible object store
  are required app-owned production services.
- OpenAI and Google are the supported optional model providers. Any other
  provider needs an owner decision and the CR-B egress controls.
- Cloud SaaS, multi-tenancy, Kubernetes, mobile, macOS/Linux packaging, public
  registration, and public-internet gateway exposure are out of scope.

## Phase rules

- Work one numbered phase at a time.
- Add tests that expose the defect before implementing behavior.
- Run focused and cross-system validation at each checkpoint.
- Validate the packaged application whenever runtime behavior changes.
- Store redacted evidence under the current phase directory.
- Update `TODO.md`, this handoff, and affected source-of-truth documents at
  each validated checkpoint.
- Commit only after a validated engineering checkpoint or full phase exit gate;
  installed-only deferrals must remain explicit release blockers.

## History

Earlier checkpoints, from the July 12 plan reset through the December 10
restart point, are in
[`docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md`](docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md).
Older history is in
[`docs/archive/session-history/HANDOFF_through_2026-07-12.md`](docs/archive/session-history/HANDOFF_through_2026-07-12.md).
