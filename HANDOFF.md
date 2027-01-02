# DataLogicEngine Session Handoff

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-006 |
| Title | Current checkpoint and next action |
| Document version | v1.50.0 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | active |
| Audience | Product owner, maintainers, release reviewers, and the next execution session |
| Owner | Production Program Owner |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `TODO.md`, and validated evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-26 |
| Next-review trigger | Every checkpoint, handoff, blocker, or release-decision change |
| Requirements and evidence | Active plan, open-work ledger, and `reports/production-readiness/2026/` |
| Active plan | `PRODUCTION_COMPLETION_PLAN_2026.md` v1.85.0 (release program) |
| Supporting compliance program | `docs/compliance/REMEDIATION_PLAN.md` (CR-A0 … CR-G12). Phase A accepted for source testing. Phase B proof remains open. Phase C source work and CR-D1/CR-D2 are merged. See `AGENTS.md` for agent instructions. |
| Supporting update plan | `docs/audits/DataLogicEngine_Consolidated_Update_Plan_2026-08-18.md` (CU-2 4.4.3 exact-source portable engineering rebuild is complete while fresh-installed/provider/signing proof remains open; CU-3 deferred to post-release maintenance; CU-4 copy-only scope owner-approved and deferred until after CU-2; CU-5 source/publication partial) |
| Supporting installed-chat repair plan | `docs/audits/INSTALLED_GOVERNED_CHAT_REPAIR_PLAN_2026-08-26.md` (source work through CHAT-QC-05 and the 4.4.6 clean-commit engineering rebuild are complete; installed CHAT-QC-06 acceptance remains open) |
| Completed phase | Phase 18 closed incomplete with unresolved integration transferred without waiver |
| Current phase | Phase 19 release program with compliance remediation Phases B, D and E in progress. Version 4.6.0 is the pre-production source. The December 26 installation record is historical. Installed acceptance, signing, lifecycle and CP19-M remain open. |
| Release verdict | Production/public release: **NO-GO** |
| Historical handoff | `docs/archive/session-history/HANDOFF_2026-12-11_through_2026-12-13.md`, `docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md` and `docs/archive/session-history/HANDOFF_through_2026-07-12.md` |

## Development handoff

**January 1, 2027.** PRs [#172](https://github.com/kherrera6219/DataLogicEngine/pull/172),
[#173](https://github.com/kherrera6219/DataLogicEngine/pull/173),
[#174](https://github.com/kherrera6219/DataLogicEngine/pull/174) and
[#175](https://github.com/kherrera6219/DataLogicEngine/pull/175) merged.
The [pipeline at d2dffd90](https://github.com/kherrera6219/DataLogicEngine/actions/runs/53241609056)
passed with 6,406 Windows and 6,395 Linux tests. The
[subsequent checks](docs/VERIFICATION_VALIDATION_REPORT.md#pre-rebuild-checks)
use disposable databases, synthetic records and temporary keys.
Kevin remains the sole
maintainer, human reviewer and release approver. Version **4.6.0** is
for engineering evaluation. Production and public release remain **NO-GO**.

Before replacing the installed app, confirm a verified encrypted recovery
point, app closure and a usable rollback installer. Keep the application
profile and its keys intact. The unsigned builds below predate this work.
Record the chosen source revision and new installer digest separately.
Check both OpenCV notices in the new payload and verify Windows OCR on the
installed host. Keep live-provider checks and production release separate.

Start with the [coding checklist](TODO.md#coding-backlog). Optional Chat
paging is approved and implemented in source. Continue migration checks
with disposable stores. CR-F2 needs human-reviewed cases in the private
workspace. Keep backup and audit replica status
unknown in Diagnostics per Kevin's January 1 decision. The installed app
can stay closed during source verification.

[Which build to test](#which-build-to-test) · [Chat checks](#installed-chat-checks) · [Long conversations](#long-conversations) · [Search](#local-document-search) · [Diagnostics](#local-operator-warnings) · [Evaluation](#answer-quality) · [Production](#production-and-optional-work)

### Before starting

1. Check the current branch, working tree, open PRs and `main` and
   `backup` tips. Preserve unrelated local files. The earlier desktop review
   used [`68e714b4`](https://github.com/kherrera6219/DataLogicEngine/commit/68e714b4f8a7752d9a0e3566497fe5b74a30002c).
   [PR #158](https://github.com/kherrera6219/DataLogicEngine/pull/158)
   merged at `e07f30bd` after [22 checks passed](https://github.com/kherrera6219/DataLogicEngine/pull/158/checks).
   Only documentation and images changed. The
   [README tour](README.md#desktop-tour) shows the Client Gateway first,
   then policy, traces and operations, with Chat last. Keep the 14 full
   dark views linked to their originals. They use synthetic data.
2. Read [AGENTS.md](AGENTS.md), any applicable [test instructions](tests/AGENTS.override.md),
   the [production plan](PRODUCTION_COMPLETION_PLAN_2026.md), the
   [remediation work orders](docs/compliance/REMEDIATION_PLAN.md) and
   [task definitions](docs/compliance/remediation_tasks.json). Recheck
   each premise against code. Source links below are starting points.
   Match the task’s allowed paths, prerequisites and human gates.
3. Keep one task per commit. Preserve tests, comparison thresholds and
   historical results. Follow the three-failure stop. Both additional
   full local Windows runs were consumed. Obtain a new decision before
   another full local run. Use focused checks on disposable fixtures and
   count collection and setup errors as failures.
4. The [GitHub workflow](.github/workflows/ci.yml) runs on pull requests
   into `main` and on pushes to `main`, including documentation. Windows
   Backend Tests, backend-test on Linux and Python Coverage Gate are
   required. Keep the existing rules. Kevin approved separate integration
   of the tour and this handoff after checks, synchronization of `backup`
   and retirement of their merged branches. Later work needs its own scope.
5. Preserve the installed-software boundary. No telemetry, update check,
   external support upload or new outbound destination. Keep raw prompts,
   provider payloads, credentials, private labels and backup material out
   of the repository. Consult Kevin on external contracts, new security
   findings, dependencies, data handling, metric names and human gates.
   Keep work local to the approved environment.

### Which build to test

Two unsigned installers share the filename `DataLogicEngine Setup 4.6.0.exe`.
Use the [build identification procedure](docs/INSTALLATION_GUIDE.md#identify-the-windows-build).
Check the complete SHA-256 before opening anything.

| Windows build | SHA-256 of Setup | Status at handoff |
|---|---|---|
| [`74ff3e10`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52921263016) | `39bdd5a8b4157b4077d548d14cf4b3ea7e84494eca5cd395077e5a538ed67127` | Last recorded installation. Predates the chat correction. |
| [`68e714b4`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933570148) | `95c4fab442c41f12a11c01a53dcacaa7b13df7c1b9c221e295cbec5d1c246f6a` | Prepared test candidate. Installation awaits Kevin’s confirmation. |

The local candidate is under `dist/Chat-68e714b4/installer/`. The adjacent
local `README.md` and `verification/` directory contain the build records.
These local artifacts are outside Git. All 5,207 extracted files matched
the inventory. The packaged browser checks used seven window sizes and
covered 28 reply visibility cases, seven trace navigations and seven control
checks. The [source CI results](README.md#verification-snapshot) and those
browser checks leave installed behavior and live provider quality open.

### Installed chat checks

- **Wait for Kevin.** He will use **Settings → Storage → Backup**, save
  the verified encrypted backup receipt and close the app. Wait for his
  explicit confirmation before opening visible Setup. Keep the passphrase
  private. A Git backup cannot restore the application profile. Follow the
  [receipt procedure](docs/MAINTENANCE_DISASTER_RECOVERY.md#check-a-managed-backup-receipt)
  for a managed archive. Preserve the previous installer for rollback.
- Use the interactive wizard with visible progress. Silent setup previously
  showed no progress. Confirm the registered target, installed file hashes
  and readiness against the chosen candidate. Record any mismatch before
  launch. Keep a separate record for installed and live-provider checks.
- With approved test data, reopen a long conversation, switch sessions,
  follow a trace and scroll back while a reply arrives. Verify the start
  of a new answer is in view, errors stay visible and a withheld answer
  gives the same reason after reopening. Compare what the user sees with
  the saved run ID, status and public stage descriptions.
- [PR #157](https://github.com/kherrera6219/DataLogicEngine/pull/157)
  addressed visibility and explanations. The
  [public trace](backend/governed_execution/public_trace.py) can report
  that search returned no usable references. The
  [client](frontend/lib/abstention.ts) requires one matching completed
  provider stage for this explanation. Preserve this distinction from
  a provider failure or a policy block. Reproduce with fixtures first.
  A live retest needs separate authorization. The explanation alone
  cannot show that a provider can retrieve sources or answer correctly.

### Long conversations

Kevin approved optional history paging on January 1. At `365d157d`,
[Chat](frontend/components/Chat/ChatInterface.tsx) opens with `?limit=50`.
If a page starts with an answer it can read another page to display the
preceding question. The [session endpoint](backend/llm_gateway/api.py)
accepts `limit` from 1 to 200 and an exclusive `before` message ID.
Only paged requests return `next_cursor`. The [OpenAPI contract](docs/openapi.yaml)
and SDK copy retain the original messages-only response for unpaged reads.

Incomplete history triggers a complete read before sending a follow-up.
Private sessions and offline replay can depend on the submitted messages.
If the read fails, Chat keeps the draft and sends nothing. The
[source checks](docs/VERIFICATION_VALIDATION_REPORT.md#paged-chat-history)
cover session isolation, tied timestamps, concurrent appends, retry,
keyboard navigation and reopening. Installed acceptance remains open.

### Local document search

The [retrieval plan](docs/audits/FRONTEND_BACKEND_RETRIEVAL_REPAIR_PLAN_2026-10-26.md)
covers R-3. [Retrieval](backend/services/rag_service.py) uses a deterministic
projection by default. Earlier work checked SQL source identity and
[citation spans](backend/storage/semantic_family_verification.py).
[Migration staging](backend/storage/semantic_sql_migration.py) deliberately
refuses to run. Preserve that refusal until the protections are in place.

The [January 1 screen](docs/VERIFICATION_VALIDATION_REPORT.md#local-search-screen)
found the right source among MiniLM's first four results for 32 of 32
held-out queries. The default projection found it for 10 of 32.
`2f01e514` gives the profiled store responsibility for physical collection
names and rejects mismatched models. `b037c252` checks that the inventory
accounts for every row and the count stays stable during verification.
Neither check establishes full SQL-to-index parity.

The [additional search screen](docs/VERIFICATION_VALIDATION_REPORT.md#search-revisions-and-migration-checks)
found the answer among four results for all 24 owner-scoped queries after
eligibility checks. Raw similarity favored an ineligible revision in all 24.
Preserve source authorization and freshness checks.

At `3d886d65` a batch pins its installation, profile, revision and managed
Chroma destination. The [migration tests](tests/storage/test_semantic_sql_migration.py)
at `46177132` exercise cancellation, retry and changes between families.
At `020767d4` both vector passes run before locking. A cooperative deadline
limits work under the lock. A blocking call can still overrun it.

The [restart and inactive-index checks](docs/VERIFICATION_VALIDATION_REPORT.md#restart-and-inactive-index-checks)
exercise the disabled coordinator and read-only verifiers on disposable
data. A saved cursor identifies the last verified family. Earlier rows can
still change. Compare all authoritative records and all candidate IDs
before any cutover. Deleting from one profile left records in another.

The [embedded deletion drill](docs/VERIFICATION_VALIDATION_REPORT.md#inactive-profile-deletion-drill)
recovered from partial cleanup across two inactive profiles in a disposable
database. Test setup supplied the expected profiles and protected index
independently. Collection names and model metadata alone cannot establish
that a profile is inactive. Keep this procedure confined to tests.
The [disposable PostgreSQL and Chroma run](docs/VERIFICATION_VALIDATION_REPORT.md#disposable-search-services)
at `e7748fea` checked both SQL source types, rollback with a test-only
pointer and deletion retry. An incomplete deletion kept both cursors
unchanged. The Chroma user deletion adapter searched the complete catalog.
The [restore verifier](backend/storage/restore_relationships.py) checks
knowledge receipts against the original collection. The [managed adapter](backend/storage/managed_backup.py)
rejects unverified profile collections before import and rechecks catalog
membership and individual counts. Migration now limits PostgreSQL statement
time. The fixture route survived cancellation and loss of its transaction
connection in both directions. Require proof
for every inactive profile on restore, retention and withdrawal. Verify
runtime profile identity, hard bounds on blocking calls, durable routing
and synchronized rollback through service and process restarts.
Keep the old index available for recovery. Obtain separate approval before
activating a different index or touching retained records.

### Local operator warnings

[OBS-06](reports/production-readiness/2026/pr90/README.md#obs-06) is partly
implemented at `d97e4e49`. [Diagnostics](frontend/app/admin/diagnostics/OperatorWarnings.tsx)
checks the signed-in owner's queued jobs on open and manual refresh.
Expired deadlines open a warning. Only a complete empty reading closes
it. [Local checks](docs/VERIFICATION_VALIDATION_REPORT.md#local-queue-warnings)
cover acknowledgement, recovery, incomplete reads and account changes.
Pending work alone cannot establish a stalled worker. This page does
not monitor other owners or run a background poll.

Kevin chose **Unknown** with local instructions for protected backups and
audit replicas on January 1. No status API change is approved. A service
health check cannot prove a verified protected copy. The
[recovery owner](docs/MAINTENANCE_DISASTER_RECOVERY.md) checks the receipt.
For the [audit copy](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md#verifying-the-audit-log),
verify the chain and ordinary record membership with replication enabled.
Replica-only events can make raw counts differ. The
[operator recovery fixtures](tests/integration/test_pr90_operator_recovery.py)
cover a lagging copy and recovery independently of the page.

### Answer quality

[CR-F1](docs/VERIFICATION_VALIDATION_REPORT.md#phase-f-offline-evaluation)
passed 111 tests. The ten mock outcomes and 54 synthetic controls matched.
All ten scores were missing, so calibration remains unknown.

1. **CR-F2.** The [private review workspace](evals/datasets/README.md#prepare-a-held-out-directory)
   was created outside Git on January 1 with a blank question template,
   an empty case file and a draft manifest. The validator at `7950c363`
   rejected the draft. Human-reviewed questions, source rights, labels,
   review rubric and split still need approval. Keep source families apart
   across development and held-out cases. Validate the private snapshot locally.
2. **CR-F3 and CR-F4.** Report measured and missing counts before computing
   expected calibration error, Brier score and a reliability diagram on
   eligible examples. Define the denominator for unsupported claims and
   check citations against human-reviewed passages. Separate errors,
   policy blocks, abstentions and answers. The
   [metric definition](backend/truth_engine/truth_memory/metrics.py) and
   [release validator](backend/evaluation/release.py) do not supply those
   human judgments. Preserve the current scoring formula and high-risk
   protections.
3. **CR-F5.** Generate the [system card](docs/evaluation/AI_SYSTEM_CARD.md)
   from the evaluated revision, dataset identity, algorithm inventory,
   measurements and limitations. Keep paid comparisons, blinded reviewer
   acceptance and release approval separate.

### Production and optional work

- **OPS-01 and OPS-02.** The [engineering lock](deploy/internal-data-plane.candidate-lock.json)
  cannot authorize [production provisioning](backend/runtime/data_plane_delivery.py).
  Keep that refusal. Kevin must approve provenance, identities, digests
  and redistribution rights for PostgreSQL, Redis, Neo4j, ChromaDB and the
  SeaweedFS object store candidate. Verify a separately approved manifest.
  Test missing, tampered and unapproved entries. Follow the
  [installer checklist](docs/RELEASE_READINESS_RECORD.md#installer-qualification-checklist)
  for independent builds, publisher trust, timestamp, recovery and rollback.
  The [desktop export comparison](docs/VERIFICATION_VALIDATION_REPORT.md#desktop-export-reproducibility)
  covers the static frontend only. The [backend and license checks](docs/VERIFICATION_VALIDATION_REPORT.md#python-license-and-backend-packaging-checks)
  identified nine outstanding Python file gaps. Use a clean runtime-only
  environment for packaging. CR-E3 and CR-E5 still require whole installer
  reproducibility and verified provenance.
- **CR-B3 to CR-B6.** The [egress guard](core/security/egress_guard.py)
  enables model audit by default and restricts origins in experimental
  local mode. The [source checks](docs/VERIFICATION_VALIDATION_REPORT.md#audit-and-network-evidence)
  include process exit, policy parity and one governed loopback request. The
  [Windows probe](tests/security/windows_connection_probe.py) uses
  synthetic connections. Verify actual application and child-process
  traffic in an authorized isolated environment, including denied calls,
  startup, failures and restart. Reconcile observed calls with the audit journal.
  Verify that the installed endpoint and CLI agree on effective policy.
  Keep air-gap claims open pending evidence. Per
  [ADR-0012](docs/adr/ADR-0012-cloud-byok-only-generative-boundary.md)
  (`G-GEN=B0`, accepted 2026-12-31), Cloud-BYOK-only is authoritative and
  `CR-B4` local Ollama/vLLM/LM Studio models are deferred out of scope.
- **CR-G9 and CR-E6.** Kevin approved synthetic support-bundle checks and
  redaction fixes ahead of installed audit qualification. [Source evidence](docs/VERIFICATION_VALIDATION_REPORT.md#support-exports-and-provider-selection)
  covers CLI output and archives. Repeat on the installed build after
  CR-B3. Kevin approved [Windows CNG](docs/CRYPTOGRAPHY.md#pluggable-crypto-provider-interface)
  with disposable keys only. The default remains unchanged. Both providers
  refuse a strict FIPS requirement. No release qualification follows from
  the interoperability tests.
- **Optional features.** [Saved trace replay](backend/tracing/api.py)
  returns non-retryable HTTP 501 for an accessible run. Preserve the
  [existing contract](tests/integration/test_trace_replay_contract.py)
  until a linked new execution is approved. The
  [offline queue](docs/INTERFACE_INTEGRATION.md#saved-traces-and-offline-requests)
  is separate and can incur charges. [Database preference-pair export](backend/dataset_exporter/exporter_core.py)
  also stays disabled without authentic rejected candidates and approval
  for their retention. Neither feature is required to test Chat.

Record the exact revision, fixtures, observed results, remaining risks and
Kevin’s decisions when completing a task. Update the
[controlled documents](docs/DOCUMENTATION_STANDARDS.md) and run
`python scripts/document_control.py check`. Preserve CP19-M, independent
review, signing and the [release decision](docs/RELEASE_READINESS_RECORD.md#current-decision).

## December 31 chat layout

The [wider conversation](https://github.com/kherrera6219/DataLogicEngine/pull/157)
at `c22dee38` increased the message pane from 384 × 156 to 1,024 × 328
at 1,280 × 720 with the disclosure visible. Kevin approved replacing the
two Windows chat references and the dark Chat example in the README.
All 730 frontend tests, 16 unchanged-threshold screenshot comparisons,
three chat keyboard checks and 28 synthetic browser cases passed. Use
the [guide](docs/USER_GUIDE.md#2-start-governed-ai-chat) for the controls.
Keep the test installer separate from production approval. Wait for the
owner to confirm the encrypted backup and app closure before opening
visible Setup. Never request the recovery passphrase.

## December 30 restart point

**Installed chat follow-up · CHAT-QC-06.** [PR #155](https://github.com/kherrera6219/DataLogicEngine/pull/155)
merged. Both branches reached `74ff3e10`. The owner authorized a test
installation of the [unsigned Windows candidate](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52921263016).
Setup SHA-256 was `39bdd5a8b4157b4077d548d14cf4b3ea7e84494eca5cd395077e5a538ed67127`.
All 5,207 expected files matched and core readiness passed. Silent setup
showed no progress. Use the visible wizard for the next test installation.
That candidate predates the chat fix.

At `16fa3173`, Chat brings new results into view and explains why an
answer was withheld. Kevin approved a fixed sentence in the existing
provider stage description when search was requested and no usable
references came back. No draft, query or provider payload is added.
The source checks passed 725 frontend tests, 21 focused backend tests
and 24 synthetic browser cases across six window sizes. Check the
corrected Windows package separately. Keep installed acceptance, provider
qualification, signing and public release open.

### Earlier integration checkpoints

**[PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153)
and [PR #154](https://github.com/kherrera6219/DataLogicEngine/pull/154)
merged. Production and public release remain NO-GO.**
Kevin authorized source integration. After the second merge, `main`
and `backup` both pointed to [`8580658e`](https://github.com/kherrera6219/DataLogicEngine/commit/8580658e87db29c0d33ea8a0a0292df01f7b2fdd).
All seven retired GitHub branch tips were ancestors of that commit.
This supersedes the earlier draft and merge holds for these changes.
Kevin also authorized a temporary PR for the Windows evaluation repair.
Keep `backup` synchronized with `main` and retire merged temporary branches.

**Phase E.** The [supply chain checks](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52914104442)
and [security scan](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52914104419)
passed at `8580658e`. Only Windows, Linux and coverage are required by
the main ruleset. Keep the [license review](docs/VULNERABILITY_MANAGEMENT.md),
isolated rebuilds and signing open.

**CR-F1 verified.** The [Windows evaluation](docs/VERIFICATION_VALIDATION_REPORT.md#phase-f-offline-evaluation)
passed 111 tests. All ten mock cases and 54 release controls matched
expectations. All ten governance scores were missing.

**Next, CR-F2.** Kevin must supply or approve the source rights, labels,
rubric and split for the held-out evaluation. Keep real records private.
Use the [dataset tools](evals/datasets/README.md) after approval. The
synthetic report cannot establish quality or provide ground truth.

**[npm audit correction](docs/VERIFICATION_VALIDATION_REPORT.md#frontend-dependency-audit).**
The security job failed at `182aadaa`. Kevin approved one combined
correction. The updated lock at `448356e1` passed the local audit with
zero findings. The [final PR90 checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-integration-checks)
confirmed the hosted audit and packaging. GitHub marked Dependabot
alerts #798, #804 and #805 fixed after integration without dismissal.

**[Phase A accepted for source testing](docs/VERIFICATION_VALIDATION_REPORT.md#phase-a-source-testing).**
All three required checks passed at `7d0b13b3` and again at `572b26d6`.
Both extra local Windows runs are spent.
Keep the November sequencing decision, the skip register and the
separate installed, provider and release gates.

**[December 30 source checks](docs/VERIFICATION_VALIDATION_REPORT.md#december-30-source-checks).**
The owner export refuses more than 100,000 matching events with HTTP 422.
The [overlap check](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-integration-checks)
confirmed HTTP 429 during an open download.
The installer comparator rejects failed and incomplete generated inventories.
Use the [qualification checklist](docs/RELEASE_READINESS_RECORD.md#installer-qualification-checklist)
before requesting a new build. Kevin authorized separate CR-E2 work on
`remediation/phase-e` for CI secret scanning and offline license evidence.
Keep settings, signing, deployment and legal decisions separate.

### December 29 evidence

After the [passing checks at `4e65ec25`](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-hosted-verification-at-4e65ec25),
Windows failed on the same [transcript fixture](docs/VERIFICATION_VALIDATION_REPORT.md#windows-transcript-order)
at `17712b02` and `17b4c281`. Kevin approved the repair and the
corrected draft push. The fixture now supplies chronological UTC times.
The corrected hosted run passed with all original assertions.
The product keeps its shared timestamp and UUID order. Preserve both
failed runs and the original assertions. Do not start a further retry
without a new decision.

**[December 29 source checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-december-29-verification).**
All 376 focused cases passed together at `fc704a98`. Kevin approved
the short access transaction, owner audit CSV repair and report
interval checks. The real SQLite ledger admitted the
synthetic request. Audit export now uses the active application log.
Self-assessment PDFs show observation bounds and execution times.
Chat distinguishes repeated local hours by offset. The production
bundle, signing, updates and distribution remain blocked. Confirm the
[remaining work](TODO.md#pr90-follow-up) before any qualification.

### December 28 evidence

The [CR-D5 evidence refresh](docs/VERIFICATION_VALIDATION_REPORT.md#algorithm-evidence-refresh)
resolved the three failures at `c2176c76` on both platforms. All 213
classifications stayed the same. The approved evidence push is complete.
Match later results to the [tested revision](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks).

The [step 10 source checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-step-10-assurance-checks)
used disposable data. The offline corpus matched all ten expected
decisions with zero measured scores. High zoom and forced colors now
keep keyboard focus and the privacy export result visible in Chromium.
Signed installation, screen reader testing, provider trials, blinded
review and acceptance still require separate evidence and approval.

Kevin authorized phased pushes to the draft, compatible v1 pagination,
native error codes, SDK score validation, two CodeQL fixes and a bounded
repair for explicitly confirmed profile deletion. He separately approved
two further local full Windows runs in disposable fixtures, one at a time.
Both permissions have been used. Do not run another full local suite
without a new decision. At this checkpoint no merge, release,
provisioning, provider calls, installation, real data operation or
additional visual references were authorized.

The original readiness regression passed on Windows and Linux. The
second full local Windows run at `3b88961f` cleared all 25 previous
failures. It had one new failure on malformed JSON. The focused
restoration at `22ad2a38` preserves the original HTTP 400 and passed
151 checks. Kevin authorized one corrected push for hosted verification.
The [corrected revision](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-recovery-and-client-checks)
at `c8d403d9` passed both hosted suites, coverage, packaging, Docker and
security checks. Both local full-run approvals and the corrected push
have been used. Preserve the separate decision for any further retry.

The recovery phase checked interrupted jobs and shutdown,
the stored retention policy and queued SDK receipts. Backup and restore
now reject mismatched pending results and stale SQL knowledge revisions
in disposable fixtures.

At `68aebbb5` hosted Windows exposed an ingestion race. The
[correction](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-ingestion-status-correction)
publishes the requested Neo4j sync status with the outbox. All 155
focused Windows cases passed. The approved correction at `1c9c4c53`
passed both hosted suites and all three required checks.

For [local boundaries](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-local-boundaries),
Kevin approved two further repairs. Recognized document processing
limits now return HTTP 422 with a fixed instruction. Timed rotation
now replaces the server-side session ID for both supported identity
forms. At `dbdab111`, 364 focused Windows tests passed. The checks
used disposable files, a Redis double and intercepted SDK requests.
They did not exercise a live provider, installed client or service stack.
The draft at `99ee70bb` then passed Windows, Linux, coverage, security,
packaging, frontend, PostgreSQL admission and Docker checks.

The [load and recovery phase](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-load-and-recovery)
bounded in-process gateway dispatch, gave waiting jobs priority, aligned
continuation with displayed history and separated local projection cache
entries by revision. At `b4a7f4f1`, 412 focused Windows cases passed,
including post-dispatch cancellation, interrupted recovery and service
health transitions. The performance observations used disposable data
and offline adapters.

**Previous stop at the [Linux setup error](docs/VERIFICATION_VALIDATION_REPORT.md#hosted-checks-at-89dd61be).**
At `89dd61be`, hosted Windows passed 5,159 tests with 19 skips.
Coverage and Docker were skipped after Linux recorded 5,151 passes,
26 skips and one error before the confirmed deletion retry test could
run. SQLite converted a valid UUID to a float. An in-memory check
reproduced the failure.
Kevin approved the [mapping repair](docs/VERIFICATION_VALIDATION_REPORT.md#uuid-storage-in-new-tables)
for new ORM tables, focused verification and **one corrected draft push**
including the tested phases. The deletion assertions, existing databases
and migration history are unchanged. Compare GitHub with the exact head
before resuming. The approval does not cover a second push or a retry.

The local [steps 7 and 8](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-keyboard-and-quality-checks)
through `696c6e2f` restore dialog focus, identify cancelled requests and
verify worker correlation, receipt failure handling, decision order and
build identity. The focused Windows runs passed 410 distinct cases, the chat
component suites passed 82 and all six keyboard cases passed. The later
hosted suites include these source changes.

Kevin approved [preference refusal and the publication guard](docs/VERIFICATION_VALIDATION_REPORT.md#account-and-publication-decisions).
An unreadable preference stops provider selection and chat writes.
A publication failure now withholds the answer from both the caller
and the stored trace. Keep the SQL and publication outcomes separate.
At `1b795c07`, the [focused Windows checks](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-operational-checks)
passed 822 cases with zero errors, failures or skips. Step 9 covered
synthetic service outages, connector controls, logs, queue pressure,
encrypted recovery, startup and audit recovery. Signed, installed
qualification on clean hosts remains open.

The [generated index](docs/generated/PRODUCTION_CONTRACT_INDEX.md#product-and-installer)
identifies the recorded build and gives a read-only check. For the
remaining [qualification work](TODO.md#pr90-follow-up), keep PostgreSQL
user concurrency, sustained load, the five-service drill, installed
accessibility and independent review open.

[Main-only ruleset 30682441](https://github.com/kherrera6219/DataLogicEngine/settings/rules/30682441)
requires Windows Backend Tests, backend-test and Python Coverage Gate
from GitHub Actions. Kevin approved these three checks. The existing
force-push block remains in place. The [report follow-up](reports/production-readiness/2026/pr90/README.md#follow-up-by-roadmap-step)
points to follow-up evidence for all 90 findings. Several checks confirm
that production work remains blocked. This count does not measure closure.

See the [verification record](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-phased-repairs)
and the [open gates](TODO.md#pr90-follow-up). The [90-finding review](reports/production-readiness/2026/pr90/README.md)
and its counts remain dated evidence. The unsigned installer from
`b700ecff` predates the runtime fixes and cannot qualify this revision.
Keep OPS-01 and OPS-02 blocked. Phase A needs Kevin's disposition,
Phase B needs independent observation, and installed qualification and
CP19-M remain open.

### Review the integrated source

1. Check `git worktree list`, `git status -sb` and the PR head, base and
   checks on GitHub. Match each result to its tested commit. A later
   documentation commit has its own checks.
2. Read [AGENTS.md](AGENTS.md), [the compliance index](docs/compliance/README.md)
   and the [roadmap](reports/production-readiness/2026/pr90/README.md#prioritized-roadmap).
   Preserve all approval requirements, the existing Windows references
   and execution-only job expiry. Use disposable data and provider doubles.
3. Confirm the [remaining qualification](docs/RELEASE_READINESS_RECORD.md#current-decision)
   before any promotion. The earlier restart points below describe their
   original revisions and approvals.

## Earlier December 27 fixture checkpoint

This section preserves the earlier stop. Use the [current instructions](#december-30-restart-point)
for later approvals and verification.

**[Draft PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153)
is blocked. The gateway fixture repair is local.** Keep the review on
`remediation/production-readiness-90`. Leave `main` unchanged.

**Stop at the Windows gate.** Kevin retained the changes after three failed
full runs. He subsequently authorized focused diagnosis, the local router
fixture repair, focused checks and this checkpoint. Obtain a new decision
before another full run or a push that would trigger CI. No merge,
repository settings change, installation, provider call or release is authorized.

The [local follow-up](docs/VERIFICATION_VALIDATION_REPORT.md#pr90-gateway-fixture-follow-up)
reproduced the failure on the published head `ac1b859d`. Running
`test_gateway_sessions` first left a mocked API on the gateway package.
The repaired fixture restores it. Both orders passed and all 59 focused
cases passed with zero skips or errors. The readiness test is unchanged.
The existing [hosted checks](docs/VERIFICATION_VALIDATION_REPORT.md#review-of-draft-pr-153)
failed at the same assertion on Windows and Linux before the repair.
Combined coverage and Docker were skipped. Two CodeQL alerts and a v1
compatibility issue also require review.

**Original Windows result at `a8aa70ec`.**
At [test_pr90_runtime.py line 269](https://github.com/kherrera6219/DataLogicEngine/blob/a8aa70ec0537a9258b06f05c74416985dc6d8358/tests/unit/test_pr90_runtime.py#L269)
the package attribute and imported gateway API were different objects from
the same file. The full suite stopped that case before the readiness check.
The earlier 56 focused cases passed. The full gate remains open.
See [TST-02](reports/production-readiness/2026/pr90/README.md#tst-02) and [ERR-06](reports/production-readiness/2026/pr90/README.md#err-06).

The [full PR90 report](reports/production-readiness/2026/pr90/README.md) covers all 90 findings. Use the
[open tasks](TODO.md#pr90-follow-up), [current register](reports/production-readiness/2026/pr90/Remediation-status-4.6.0.csv)
and [validation record](reports/production-readiness/2026/pr90/Verification-4.6.0.json) together.
The 36-page PDF describes the 4.5.0 baseline. Read the 4.6.0 response
before deciding whether a finding is still open.

### Start the next session

1. Run `git worktree list` and use the checkout for `remediation/production-readiness-90`.
   The local review worktree is `C:\workspace\DLE-PR90`. The primary checkout
   remains on `main`. Confirm `git status -sb` and `git log -3 --oneline`.
   Preserve unrelated local files. Do not switch or reset the primary checkout.
2. Run `gh pr view remediation/production-readiness-90 --json url,headRefOid,baseRefName,isDraft,state,statusCheckRollup`.
   Compare the remote head with `git rev-parse HEAD`. Inspect failures and
   pending checks for that revision before using any older CI result.
   The owner requested a review PR only. Leave `main` unchanged.
3. Read [AGENTS.md](AGENTS.md) and the [compliance index](docs/compliance/README.md).
   PR90 is the owner's separate review work order. Its identifier refers
   to the 90 findings. The existing compliance phases and approval gates stand.
4. Compare the [local repair](docs/VERIFICATION_VALIDATION_REPORT.md#tst-02-and-err-06)
   with the [failed Windows gate](docs/VERIFICATION_VALIDATION_REPORT.md#december-27-engineering-verification).
   Keep the three-run stop. Obtain Kevin's disposition before further work
   on that gate. No test may be skipped or weakened.
5. Follow the [prioritized roadmap](reports/production-readiness/2026/pr90/README.md#prioritized-roadmap).
   Keep [OPS-01](reports/production-readiness/2026/pr90/README.md#ops-01) and [OPS-02](reports/production-readiness/2026/pr90/README.md#ops-02)
   blocked. A separate import-order issue is recorded under [ARC-01](reports/production-readiness/2026/pr90/README.md#arc-01).
   A clean interpreter importing `backend.llm_gateway.api` before `app`
   hits a circular import through Windows ACL and runtime initialization.
   [Both import orders](docs/VERIFICATION_VALIDATION_REPORT.md#arc-01)
   were checked in disposable environments. The app-first import succeeds.
   Runtime code remains unchanged.

### What the evidence covers

- Review base `2ab5866e` is the merged Pillow removal. See the
  [4.6.0 changes](CHANGELOG.md#460-pre-production-source) for the runtime,
  gateway, key recovery, retention, worker, logging and desktop corrections.
  API v1 and SDK release numbers are unchanged.
- The [unsigned build](reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json) came from
  `b700ecff`. The later `a8aa70ec` change addressed two fixture leaks
  and tightened the readiness assertion. Later report and documentation
  edits do not imply another installer build. All 5,207 extracted files
  matched. No install, application launch or provider check ran for this build.
- The local package is `dist/PR90-b700ecff/installer/DataLogicEngine Setup 4.6.0.exe`.
  Its SHA-256 is `a0bff46133075ab10ed839f1daa801090421029f478b30a90e021d6d23719cf8`. Check the
  [build instructions](docs/INSTALLATION_GUIDE.md#identify-the-windows-build).
  Keep the current application session and existing data untouched.
- Windows recorded 4,869 passes, 19 skips, one failure and zero
  setup or collection errors. Frontend, SDK and strict Windows visual checks
  passed. Check the [validation report](docs/VERIFICATION_VALIDATION_REPORT.md#december-27-engineering-verification)
  for coverage and exclusions.

### Decisions to retain

Use disposable fixtures only. Preserve unreadable keys, deny unsafe recovery
and persist explicit retention choices. Job expiry stops execution. Authorized
callers can still read saved results. Keep old client fields, including
compatible errors. Expensive owner requests may receive a retryable HTTP 429.
Navigation stays available. Only the five reviewed Windows references were
approved. Do not generate missing Linux references implicitly.

Release requires the [remaining qualification](docs/RELEASE_READINESS_RECORD.md#current-decision).
Earlier installation and branch instructions below describe their dated
checkpoints. Do not follow them for the current review.

## December 26 restart point

**The earlier 4.5.0 installer predates chat recovery.** Use the unsigned
candidate built from the integrated revision containing
[`dd975954`](https://github.com/kherrera6219/DataLogicEngine/commit/dd975954561ae1a6929ff1e5fccf0d6e55e73607).
Verify the installer checksum and source revision against its own manifest.
Start with [the December 26 checklist](TODO.md#december-26-checkpoint).
Keep the app closed until Kevin is ready for a supervised first launch.
Production release and paid model runs remain blocked.

### Where to resume

- Use the combined checkout at `C:\workspace\DLE-integrated-20261226` on
  `enterprise/stage-4-evaluation`. Run `git status -sb` and check
  [PR #150](https://github.com/kherrera6219/DataLogicEngine/pull/150)
  before editing. The previous installation used local `c80ad831`, published as
  [`16d1fc60`](https://github.com/kherrera6219/DataLogicEngine/commit/16d1fc6096a32c1e4a86029a2cd5703144e375d5).
  Stage 3 merged through [PR #149](https://github.com/kherrera6219/DataLogicEngine/pull/149)
  at `eb6c5f14`.
- The project folder `C:\software\DataLogicEngine` contains the same handoff
  and task list. Its Git branch is `claude/project-thread-n2c4kz` with
  pre-existing changes. Preserve those changes. Avoid resetting, switching
  branches or staging the whole project folder.
- The eight-stage enterprise update plan v1.1 is at Stage 4.2. The
  [ten synthetic cases](reports/evals/stage4-preflight.json) passed twice.
  Real-world accuracy, confidence calibration and the contribution of each
  component remain unmeasured. The [algorithm matrix](reports/evals/algorithm_matrix.json)
  records 537 tests at `dd975954` with 36 default, 175 conditional and two
  disabled algorithms. Follow the [refresh procedure](evals/README.md)
  when a measured input changes.

### Windows installation evidence

The following evidence covers the earlier `16d1fc60` candidate only.

The local rebuild matched 1,201 tracked project inputs. Verification covered
5,164 unpacked files, including 5,072 backend files, plus 222 compiled UI
files inside the Electron archive. Windows error 623 still affects local
NSIS compilation and direct setup launch from the build shell.

The [Windows candidate workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51918823943)
built the unsigned installer. Its download and setup checksums matched.
The Windows wizard installed it under `C:\Program Files\DataLogicEngine Desktop`.
The uninstall registration, shortcuts, candidate configuration and five
Electron security flags were verified. All **5,165 expected installed files**
matched the workflow inventory by SHA-256. Use that inventory for this
installation. The local unpacked build uses different OpenSSL DLL filenames
and omits the installer's elevation helper.

- Verified setup relative to the project folder is
  `dist\Stage4-c80ad831\installer\DataLogicEngine Setup 4.5.0.exe`.
  The same-named installer in the project root predates Stage 4.
- Setup SHA-256 is `3dea4f85788f727594ca0e141cf0ee63c97327992389180ee89a4a130682b394`.
  Local evidence is in `C:\workspace\DLE-Stage4-Reinstall\installed-verification.json`
  and `installed-fuses.log`. Keep generated binaries and local evidence out of Git.
- Kevin authorized installation with the app left closed. No coordinated
  encrypted backup was verified in the standard recovery locations. Confirm
  recovery readiness before using the retained profile. Startup, migrations,
  retained records, provider behavior and human acceptance remain open.

### Checks and decisions to carry forward

The [PR pipeline](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51916360540)
recorded 4,609 Windows passes, 19 skips and 36 warnings, plus 626 frontend
and nine PostgreSQL passes. Packaging smoke, lint, type checks and governance
passed. Both Python dependency audits failed. The pipeline reported Pillow
13.0.0 and CVE-2026-137940. See the [security run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51916360648).
Coverage and Docker were skipped. The PR #148 exception applied once.

Kevin reserved CR-F2 labels, source rights, split review and acceptance.
Only [dataset tooling](evals/datasets/README.md) was authorized. Keep real
data private. Preserve the 2% high-risk reduction and block all high-risk
answers. Block unpriced calls under dollar caps. Trace replay stays HTTP 501
until a linked new execution is proven. Keep uncertain offline deliveries
and unowned items on hold. CU-3 remains deferred.

## December 25 restart point

### Stage 4 evaluation checkpoint

[PR #149](https://github.com/kherrera6219/DataLogicEngine/pull/149) merged at
`eb6c5f14`. The post-merge Windows run passed 4,585 tests with 19 skips.
Both dependency audits still flagged Pillow. Stage 4 work continues separately
on [draft PR #150](https://github.com/kherrera6219/DataLogicEngine/pull/150).

The first [Windows preflight](https://github.com/kherrera6219/DataLogicEngine/blob/f1b729d2aaf4e231f7ca19bf1b1c17d7d12ebcfd/reports/evals/stage4-preflight.json)
passed six of ten cases. The [updated run](reports/evals/stage4-preflight.json)
passed ten of ten twice with identical output at local tree `7c4658b2`.
Three answers finalized, four abstained and three blocked. Every in-memory
trace matched. No confidence score was measured. The controlled model copied
a supplied passage or returned a fixed unsupported claim. This result cannot
establish hosted model accuracy, calibration or installed behavior.

- For the two empty lookups, the retry guard replaced a first-pass
  abstention with exhaustion. The fix preserves the original abstention on
  explicitly evidence-required standard requests. The code and test
  commits are separate. Existing exhaustion and high-risk blocks passed.
- The old policy fixture now specifies a 365-day validity window. Its
  effective date alone conveys no expiry. A linked stale source now
  produces a clear refusal. No default expiry changed.
- The graph control uses in-memory ingestion records and a local graph
  query fixture. It checks the matching edge in the provider prompt and
  rejects unrelated edges. A live graph database remains unqualified.
- The [evaluation guide](evals/README.md) explains the 13 selectable cloud
  models, one local control and 54 synthetic release challenges. The current
  evidence still blocks production signing.

The final Windows selection passed 597 tests with zero skips, failures
or setup errors. It includes the 70 [dataset tooling tests](evals/datasets/README.md).
The importer checks shared text across questions and passages in either
split order. Kevin authorized tooling only. No human labels, acceptance,
paid calls or production approval were supplied. The 18-question DSQP
coverage run reproduced the tracked report. Its 100.0 score is for profile
coverage and 95.3 is the threshold. The original StrataMind result remains
unverified.

**Stage 4 desktop build.** The [runtime source](https://github.com/kherrera6219/DataLogicEngine/commit/adc55069711e6b81e9d8d9a1dd5acc537cb34e5b)
produced a local 4.5.0 engineering build. All 5,164 unpacked files matched
the installation archive, which held one additional elevation helper.
The checks included 222 compiled frontend files and five Electron fuses.
All 5,072 packaged backend files matched the build outputs. The only
omitted backend file was Finder metadata. The NSIS compiler still could
not start. That earlier build had no installer. See the
[December 26 installation](#december-26-restart-point) for the subsequent candidate.

### Stage 3 source checkpoint

CU-3 remains deferred to post-release maintenance. Release and paid execution
remain blocked. Earlier formal entry gates remain open. Keep the 2% high-risk reduction and hold all
high-risk answers. Unpriced calls under dollar caps stay blocked.

**Local Windows build.** The application source at 866e10fd produced a
4.5.0 engineering build. All 5,164 unpacked files matched the local copy,
including 222 compiled files checked inside the Electron archive. The
installation archive also held the elevation helper. The NSIS compiler
failed to start with Windows error 623. No new local installer was created,
no reinstall ran and the retained profile was left alone. The older setup
file is unsuitable as proof of these changes.

The [December 21 analysis](docs/audits/DataLogicEngine_Gap_Analysis_2026-12-21.md) is a historical
baseline. Read the [remediation review](docs/audits/DataLogicEngine_Remediation_2026-12-21.md)
and the later branch evidence before using any of its findings.

| Area | Source evidence | Remaining boundary |
|---|---|---|
| 3.1 | [Nine client paths and two disconnects](reports/remediation/2026-12-25-Stage3-local/parity_checks.json) cover 47 interactions. Closing a native stream now finalizes cancellation before event-loop teardown. | The provider was controlled. The live database check used a disposable local PostgreSQL instance on CI. |
| 3.2 | [Reopened receipts](reports/remediation/2026-12-25-Stage3-local/execution_checks.json) cover a completed simulation, cancellation after the first turn, a real local MCP file read and offline retries. Trace reconstruction needs no provider. | Trace replay remains HTTP 501. Review uncertain delivery with the provider before resubmitting. |
| 3.3 | [Eight independently reviewed screenshots](reports/remediation/2026-12-25-Stage3-local/ui-independent-review.json) cover claim positions, conflicting revisions, nested steps and saved chat. The final targeted UI suite passed 155 tests. | These are synthetic source captures. Human baseline approval and installed acceptance remain open. |
| 3.4 | [Algorithm review](reports/remediation/2026-12-25-Stage3-local/algorithm_review.md) links 213 entries and reconciles the review inventory. The standard sample executed 36 IDs, a further 175 ran only under qualification and two were disabled. | Proposal traces do not prove a production write. Three fallback scores remain flagged for separate review. |

**Windows verification.** The first local migration archive had 4,516
passes, 19 skips and 30 failures. Twenty-nine concerned isolated connector
permissions or lifecycle. The Git-history test passed on rerun in the Git
checkout, alongside twelve other documentation tests. The subsequent
combined selection passed 568 cases. In the first GitHub Windows run the
connector checks passed. Five client scenarios failed after earlier tests
reloaded the API module. The revised fixture targets the registered routes
and retains all response and accounting assertions. Collection rose from 4,565 to
4,604 with one explained parameter rename and no unexplained loss.
The initial cached type result missed 51 diagnostics. The corrected
source passed a fresh locked mypy run. Both confidence schemas and all
runtime defaults matched.

**Combined source verification on 866e10fd.** The [clean Windows job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975008)
passed 4,585 tests with 19 skips and no failures, setup errors or collection
errors. This completes the Windows requirement for CR-D3 and CR-D4 together.
The [PostgreSQL job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975414)
passed all nine tests on 18.7. The [packaging job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975438)
passed portable smoke. The [CI audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975367)
and [security workflow audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444555/job/160026975980)
failed with the Pillow finding outstanding. Coverage and Docker checks were
skipped. The [source verification snapshot](README.md#verification-snapshot)
links the results. Keep the release blocked. Check the latest PR head
independently before any later merge decision.

**Structural scope.** See the [CR-D3 disposition](reports/remediation/2026-12-25-Stage3-local/migration_checks.json)
and [CR-D4 test references](reports/remediation/D4_SUPPRESSIONS.md).
The active simulation runner remains under `backend/simulation`.
Legacy master refinement lacks a compatible memory writer. Its placeholder
result is excluded from governed evidence. The old Layer 5 graph probe
still fails because the surviving engine does memory synthesis. No
historical demonstration substitutes for an execution receipt.

### Earlier main and dependency checkpoint

**4.5.0 remains release_blocked.** The owner authorized a one-time source
merge of [PR #148](https://github.com/kherrera6219/DataLogicEngine/pull/148)
with outstanding checks, including the two dependency audit failures.
The exception supersedes the December 24 merge hold only for this PR.
Keep the audits, branch protections and release gates in place. No installer,
deployment or stage sign-off is authorized by this decision.

**Source checkpoint.** GitHub [main at 7c96e26d](https://github.com/kherrera6219/DataLogicEngine/commit/7c96e26d2260de3888d0c8e7760f03941fa7d851)
includes both PRs. The local integration commit `1ab927cc` has the same
Git tree. The [Windows job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51754506604/job/159994868696)
on main passed 4,515 tests with 19 skips and 36 warnings. The frontend,
packaging smoke test, lint, type check and governance jobs passed.
The [backend audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51754506604/job/159994868741)
and [dependency scan](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51754506659/job/159994868904)
failed. The CI coverage gate and Docker job were skipped. Check the
[separate build workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51754506648)
for its own results.

### Pillow exposure assessment

**Open, release blocked.** The backend audit on main identifies
[CVE-2026-137940](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9)
in Pillow 13.0.0. Certain integer operations in ImageMath can terminate
the process. The maintainer lists 13.1.0 as the fix. Its
[release notes](https://pillow.readthedocs.io/en/latest/releasenotes/13.1.0.html)
still marked it unreleased on December 25. Both pytesseract and ReportLab
also require Pillow in the lockfile.

Ten new Windows tests used benign sample images. The authenticated document
route returned 415 for TIFF bytes with TIFF, PNG and JPEG names. A PNG
control reached OCR preparation. Direct use of the processor accepted an
integer TIFF labeled as PNG. Neither monitored ImageMath evaluator ran
during those checks. The tests replaced the native OCR handoff. They do
not establish safety for other consumers, installations or input formats.
Keep both audits active. Verify the published fixed package and hashes,
refresh the lock and rerun document, ingestion and packaging checks.

### Local retry and trace checks

The [local Windows evidence](reports/remediation/2026-12-25-CP19-local/recovery_checks.json) covers the
`enterprise/stage-2-recovery-checks` branch through `fbf9e7c1`. The local
selection passed 1,340 cases with one Neo4j skip and zero failures or
errors. Collection retained all 4,534 previous IDs and added 31. Ruff,
changed-file formatting, mypy and the KA manifest checks passed. These
results apply to source on Windows. Some initial failing Flask probes also
logged degraded database audit writes during test teardown. Do not use
this selection to certify audit delivery.

- **CP19-H.** Two synthetic scenarios exercised the gateway with a
  fresh client and SQL session on retry. A successful request retained one
  owner-scoped record. A required trace failure left none. Each exact retry
  kept the original result without dispatching again. A changed request
  with the same key returned 409. The provider and trace sink were fixtures.
- **G02.** Reviewers could recover four citation positions and the original
  insufficient-support decisions from both signed and encrypted downloads.
  No new run or gateway call occurred. The keys were disposable.
- **G18.** The previous trace replay route returned 200 with no new run.
  Kevin approved HTTP 501 until actual linked execution exists. Both Python
  clients surfaced the error once. A fixed public sentence survives the
  server error filter. The regression checks cover redaction, access and
  missing runs.
- **Offline queue.** A separate authenticated POST returned an unawaited
  coroutine. The handler now runs through the Flask async adapter. On a
  simulated success it checks the stored trace against the retry time,
  owner, final decision and answer. An unverifiable result becomes a failed
  queue item. Review the saved evidence and provider usage before deciding
  whether another call is safe. Never repeat a call to repair a receipt.

These initial queue checks covered sequential requests. The Stage 3
source checkpoint above adds concurrent and interrupted workers.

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

**December 24 merge hold (superseded for #148 on December 25).** Both audits reported CVE-2026-137940 on Pillow 13.0.0.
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

## December 19 restart point

Main is at `ed2efa7` (PR #141 merged). CI/CD Pipeline, Security Scan and
Deploy all pass on it, and GitHub reports zero open Dependabot alerts. Draft
PR #142 (code-review fixes) is open: three old tests in
`tests/integration/test_additional_coverage.py` still expect the invented
data-rights replies and fail on Linux and Windows. Fix them, merge PR #142,
then merge the documentation PR that describes it. Version 4.5.0 is the current engineering
candidate. Its unsigned installer was built from `91b63db` on December 17
and rebuilt locally on December 19 from an unrecorded commit; neither build has
recorded installed acceptance (hashes in the
[release readiness record](docs/RELEASE_READINESS_RECORD.md#candidate-identity)).

### What changed since December 13

- **Housekeeping (PRs #131, #132).** Unneeded docs were archived. The
  full-suite thread-leak check behind the December 13 Deploy failure is fixed,
  and audit-log verification only opens files inside the audit log directory.
- **Dependencies (PRs #133, #136).** Next.js 16.5.2 (the December 15 security
  release) and a `semver` override for the ReDoS advisory.
- **Model selector (PR #134).** OpenAI, Google Gemini and Anthropic Claude
  lineups in `config/provider_manifest.v1.json`; Gemini stays the default. The
  Anthropic client runs under the CR-B egress guard.
- **SDKs (PR #135).** Python and TypeScript SDKs expose `governance_score`
  (now Python 0.9.0 and TypeScript 0.3.0 after 4.5.0 added `sources`).
- **Fixes (PRs #137, #138).** The doubled `/api/v1` feature-flag prefix and the
  Gemini 504 after 30 seconds.
- **4.5.0 (PR #139).** Provider-hosted web search with `[S#]` citations and a
  `sources` response field, a local `web_sources` collection, dynamic L4
  personas, a 240-second request deadline, graph context on by default, and
  the Trace Explorer stage fix (Alembic `c7d8e9f0a1b2`, the current
  `data_plane_schema` head).
- **UI cleanup (PR #140).** One Knowledge page (Sources and Graph tabs), Truth
  Engine merged into Trace Explorer, Provider Connections merged into AI
  Models, Settings > Notifications removed, a Tools sidebar group, and KA
  input examples (`input_contract`).
- **README (PR #141).** Rewritten as a concise front page.
- **Code-review fixes (PR #142, open).** Data-rights endpoints answer 501
  instead of claiming work, legacy backups are encrypted, the anonymous-read
  gate accepts only 401/403, and `docker-compose.yml` binds to 127.0.0.1.

### Owner decisions on record

- Gemini is the everyday and testing default. Use OpenAI (Astra) only when a
  test needs it, because it costs about four times as much. Anthropic is
  approved with its official SDK; a real-key test is deferred.
- With cloud models, provider web search and dynamic personas are on by
  default. No workflow feature is hard-disabled in code; stages may be skipped
  at runtime.
- The score name is `governance_score`; old `confidence_*` fields remain as
  deprecated aliases, with no database migration.
- High-stakes requests fail closed at the 0.995 gate, whether the score is
  missing or measured low.
- Schema mismatches are fixed by matching code to the schema; extra fields go
  in the `attributes` JSON.
- The data-rights endpoints return 501 until a real request workflow exists
  (option A from the December 18 review).

### Resume in this order

1. Update the three GDPR tests in PR #142, merge it, then merge the
   documentation PR that follows it.
2. Owner: dismiss the 12 remaining CodeQL alerts in the Security tab using the
   recorded triage (one was a real issue and is fixed).
3. Rebuild the 4.5.0 installer from a recorded commit after PR #142, install
   it, and run on-screen QC, including a live Gemini chat with web citations.
4. Phase B: per
   [ADR-0012](docs/adr/ADR-0012-cloud-byok-only-generative-boundary.md)
   (`G-GEN=B0`), CR-B4 local Ollama/vLLM/LM Studio runtimes are deferred out of
   scope and egress-disabled proof is rescoped to loopback mock tests; CR-B5
   dated egress attestation from real network observation must cover
   `api.anthropic.com` and provider-hosted web search; decide whether model
   egress auditing is on by default (CR-B3); verify CR-B6 in an installed build.
5. Phase D: CR-D3 to CR-D6.
6. Knowledge Algorithms: 15 KAs publish no input schema and 4 examples do not
   validate; both are flagged on the Algorithms page.
7. Release gates: EV code signing (CR-E4), the FIPS-capable crypto layer
   (CR-E6), the labeled evaluation set (CR-F2), installed acceptance with real
   provider keys (including Anthropic), and CP19-M.
8. Owner: require the **Windows Backend Tests** check on `main` and record the
   Phase A disposition. The `main` ruleset currently only blocks force-pushes.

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
- OpenAI, Google and Anthropic are the supported optional model providers
  (Anthropic approved December 16, 2026), locked as Cloud-BYOK-only (`G-GEN=B0`)
  under [ADR-0012](docs/adr/ADR-0012-cloud-byok-only-generative-boundary.md).
  Local generative model runtimes (Ollama/vLLM/LM Studio, `CR-B4`) are deferred
  out of scope for this release track. Any other provider needs an owner
  decision and the CR-B egress controls.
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

The December 13 restart point is in
[`docs/archive/session-history/HANDOFF_2026-12-11_through_2026-12-13.md`](docs/archive/session-history/HANDOFF_2026-12-11_through_2026-12-13.md).
Earlier checkpoints, from the July 12 plan reset through the December 10
restart point, are in
[`docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md`](docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md).
Older history is in
[`docs/archive/session-history/HANDOFF_through_2026-07-12.md`](docs/archive/session-history/HANDOFF_through_2026-07-12.md).
