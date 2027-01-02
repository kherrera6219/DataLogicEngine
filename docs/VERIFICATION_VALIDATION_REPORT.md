# DataLogicEngine verification and validation plan and report

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-002 |
| Title | Verification and validation plan and report |
| Document version | v1.18.0 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Product owner, quality, engineering, security, release authority, independent reviewers, and evaluators |
| Owner | Quality Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Approved requirements, tests/workflows, phase evidence, candidate artifacts, human rubric, and release gates |
| Confidentiality | Public |
| Last reviewed | 2026-11-25 |
| Next-review trigger | Requirement, test method/result, candidate artifact, finding, risk acceptance, or release decision change |
| Requirements and evidence | Requirements traceability, test suites, CI/release workflows, Phase 0-16 reports, and final release record |

## Pre-rebuild checks

**January 1, 2027.** The following focused Windows runs used temporary
keys and synthetic data. All three completed with zero test, setup or
collection errors. No installed application, customer record, live provider
or active search route was changed.

- **126 search checks.** At `aac36d8b` the [service drill](../tests/storage/qualify_semantic_services.py)
  used an isolated PostgreSQL and Chroma pair. PostgreSQL canceled a
  blocked read without checkpoint advancement and retained a stricter
  session limit. Competing writers could not replace the uncommitted
  fixture route. Cancellation and connection loss preserved the previous
  route during both cutover and rollback. Connection acquisition, Chroma
  I/O and filesystem calls still need hard bounds. Production staging is
  disabled pending authoritative profile selection and retention proof.
- **177 restore, key and packaging checks.** The [restore adapter](../backend/storage/managed_backup.py)
  rejects unverified profile collections before import and compares the
  restored catalog and per-collection counts. At `18c87654` the
  [key tests](../tests/security/test_windows_cng_provider.py) stopped a child
  process after registry replacement. A new manager recovered both key
  versions using the new secret. Incorrect credentials and damaged staged
  salt could not complete recovery. The [packaging tests](../tests/unit/test_release_payload.py)
  checked OpenCV notice selection and refusal. Inspect the
  [license review](VULNERABILITY_MANAGEMENT.md#pre-rebuild-license-review)
  and verify the actual installer separately.
- **160 network, audit and privacy checks.** The
  [loopback interruption test](../tests/security/test_egress_audit_durability.py)
  covered HTTPX sync and async plus HTTPX2. Each interrupted request left
  one pending intent and no automatic replay. The [support export check](../tests/unit/test_support_bundle.py)
  verified the encrypted archive digest, recovered it in memory and
  inspected member names and content for synthetic private values.
  Installed audit custody, child-process traffic and support exports
  remain open.

The [hosted Windows evidence](https://github.com/kherrera6219/DataLogicEngine/actions/runs/53241608986)
for the earlier `d2dffd90` matched the GitHub archive digest and commit.
Both reports passed. The governed request used one loopback connection
with correlated journal entries. This was a synthetic Python observation.

## Disposable search services

**January 1, 2027 · R-3.** On Windows, 187 focused search and storage
tests passed with zero errors. At `020767d4` the [coordinator](../backend/storage/semantic_sql_migration.py)
prepares both sets of vectors before locking. It pins the model and
destination, rechecks source authority, limits a family to 100 spans and
checks an inventory of at most 1,000 vectors. The 120-second batch,
30-second family and two-second lock-held budgets are cooperative.
Blocking I/O and an in-progress atomic file replacement can overrun them.
The staging entry point still refuses every production call.

The additional [service drill](../tests/storage/qualify_semantic_services.py)
at `e7748fea` passed on Windows with Python 3.11 and Docker Desktop.
Run it explicitly with `python -m pytest tests/storage/qualify_semantic_services.py --no-cov -q --tb=short -rE`.
It requires the cached Linux amd64 images in the [candidate lock](../deploy/internal-data-plane.candidate-lock.json).
The [fixture](../tests/storage/semantic_disposable_services.py) checks their
digests, starts disposable PostgreSQL 18.4 and Rust Chroma 1.5.9 on an
internal network and uses loopback relays through the local Docker pipe.
The Chroma version endpoint returned `1.0.0`. The image digest identifies
the build. Both containers and the network were removed.

The fixture supplied the destination, a synthetic embedding provider and
three chat messages plus one knowledge source. Only the test substituted
the staging guard, with refusal asserted before and after the exercise.

- Reopening connections resumed the checkpoint. Cancellation and an
  independent SQL update during preparation each left it unchanged. A
  full comparison verified IDs, text, spans, metadata and vectors in both
  collections. A later edit behind the cursor passed the resume check
  and failed the full comparison as expected.
- PostgreSQL refused a competing update while the source tables were
  locked. A fixture-only routing row switched to the verified collection
  and back. Fresh connections saw each committed route. The original
  collection retained its identifier and sentinel.
- Simulated deletion failure left a committed tombstone. Both resumes
  and both comparisons rejected the owner. Retrying the same request
  through the real Chroma adapter removed the owner's vectors across both
  candidate collections and preserved a second owner's rows. SQL deletion
  was deliberately unavailable, so the receipt remained incomplete.

Separately, 126 Windows backup, deletion, retention and recovery checks
passed with synthetic fixtures and zero errors. The six-store restore
fixture uses substitutes. The [knowledge restore checks](../backend/storage/restore_relationships.py)
still address the original collection. Authoritative profile discovery,
all-profile retention and restore, installed service restarts and live
routing remain open. No customer data or active index was changed.

## Audit and network evidence

**January 1, 2027 · CR-B3, CR-B5 and CR-B6.** A Windows run of the
egress, loopback, fuzz and configuration checks passed 141 tests with
zero errors. The [guard](../core/security/egress_guard.py) already enables
auditing when the setting is absent. The [restart cases](../tests/security/test_egress_audit_restart.py)
at `f2995167` cover HTTPX and HTTPX2 doubles, including abrupt process
exit before send and after body consumption. Both leave a pending attempt
with unknown outcome. Reopening the journal caused no automatic replay.
At `15b1c45f` the [owner endpoint and CLI](../tests/security/test_egress_configuration.py)
agreed after synthetic provider changes.

The Windows [security job](../.github/workflows/security.yml) at `e1971193`
checks two reports against the tested SHA before upload. In the 70-test
local job the [governed request](../tests/security/test_airgap_mode.py) made
one TCP connection to its configured loopback mock and no denied attempts.
The correlated audit records matched 18,860 request and 356 response body
bytes. The test used the in-memory bus. These reports cover selected Python
operations. Native code, child processes, Redis, the installed desktop,
live providers and hosted search still require separate evidence.

## Support exports and provider selection

**January 1, 2027 · CR-G9 and CR-E6.** Kevin approved synthetic support
checks before installed audit qualification and Windows CNG testing with
disposable keys only.

- Two new cases exposed nested health identifiers and free-form probe
  data. The [exporter](../backend/observability/support_bundle.py) at
  `8cfb2c92` redacts birth dates and medical record fields and limits
  preview data to recognized states and correlation IDs. The [CLI and
  member scans](../tests/unit/test_support_bundle.py) at `0f2b9fec` and
  related privacy checks passed 52 Windows tests with zero errors.
  Repeat with the installed audit configuration.
- At `af0748b5` the [provider selection](CRYPTOGRAPHY.md#pluggable-crypto-provider-interface)
  keeps the portable default. The [interoperability checks](../tests/security/test_windows_cng_provider.py)
  at `0029b4d1` and the existing AES-GCM suite passed 29 Windows tests
  with zero errors, including alternate-provider reads, rotation, KEK
  rewrapping, invalid tags, field mismatch and strict refusal before key
  access. The host reported FIPS mode disabled. Neither provider claims
  validation. The installed key registry was outside the exercise.

## Opening long conversations

**January 1, 2027 · PER-02 and CON-06.** The [Chat client](../frontend/components/Chat/ChatInterface.tsx)
at `507ab89d` renders recent turns first. The baseline `f19f266e` has the
same source tree as [the merge at `707359fb`](https://github.com/kherrera6219/DataLogicEngine/pull/169).
Both runs used Windows, Chrome 159 at 1920 × 1080 and a local Next.js
development server. Each case used a synthetic session with tied timestamps.

| Question and answer pairs | Browser response bytes | Rows before → after | Median first display before → after | Trace requests with missing metadata before → after |
|---:|---:|---:|---:|---:|
| 50 | 46,688 | 100 → 50 | 205 → 96 ms | 52 → 27 |
| 500 | 468,191 | 1,000 → 50 | 709 → 101 ms | 502 → 27 |
| 5,000 | 4,696,694 | 10,000 → 50 | 3,330 → 150 ms | 5,002 → 27 |

The size and time columns use inline model metadata. Time is the median of
three runs from selecting a saved session in a ready Chat page to the next
animation frame after both parts of the newest turn were visible. The
browser supplied uncompressed JSON in memory and released trace responses
after first display. This excludes app startup, backend work and transport.
The client still receives the same bytes at each size.

With inline metadata the open trace pane made two requests at every size.
The last column removes that metadata and counts all requests including the
pane. At 5,000 pairs the original run reached the 55-second observation
limit after 422 requests. A separate run released the synthetic responses
in batches to confirm the full count. The updated client requested details
for 25 distinct visible answers plus two calls for the selected trace.

In a separate [Flask and SQLite fixture](../tests/integration/test_pr90_chat_history.py)
at `707359fb`, the three response sizes were 32,783, 330,133 and 3,321,633
bytes. Median times for five warm reads were 12.5, 35.5 and 340.7 ms.
The endpoint issued 1, 2 and 13 trace queries. A different owner received
HTTP 404 before any message or trace lookup. These fixtures have different
payloads from the browser cases. The two sets of timings cannot be added.

All four backend cases and 110 focused frontend tests passed. Twelve
keyboard and pointer checks covered the three sizes with and without
metadata. After earlier messages appeared, the previous first visible
row retained focus and moved less than one pixel. Reopening displayed
50 rows. The [component tests](../frontend/components/Chat/ChatInterface.test.tsx)
also cover retries, switching sessions, sources and saved explanations.
The paging decision was pending at that revision. The approved change
and its measurements follow.

## Paged Chat history

**January 1, 2027 · PER-02 and CON-06.** Kevin approved optional paging.
At `365d157d`, [Chat](../frontend/components/Chat/sessionHistory.ts)
requests 50 messages and uses the oldest returned ID to obtain earlier
messages. An initial answer can require another page to include its
question. [Unpaged requests](openapi.yaml) retain the original response.

The Windows [Flask fixture](../tests/integration/test_pr90_chat_history.py)
used disposable SQLite sessions with tied timestamps and saved trace
metadata. Each mode had one warm-up and five timed reads in alternating
order with separate authenticated clients and SQL sessions. The intervals
cover the GET through body generation and exclude login, transport, JSON
parsing and rendering. Each page matched the last 50 unpaged messages.

| Question and answer pairs | Full bytes | First page bytes | Full median | First page median | Trace queries, full / page |
|---:|---:|---:|---:|---:|---:|
| 50 | 32,783 | 16,493 | 16.2 ms | 15.3 ms | 1 / 1 |
| 500 | 330,133 | 16,593 | 37.2 ms | 11.9 ms | 2 / 1 |
| 5,000 | 3,321,633 | 16,693 | 388.1 ms | 24.6 ms | 13 / 1 |

Chrome 159 at 1920 × 1080 used a separate synthetic API with a 75 ms
delay for earlier pages. Six cases covered the same three conversation
sizes with and without saved model metadata. Each opened with one paged
history request. All 12 keyboard and pointer checks preserved focus and
moved the first visible question by 0.125 pixels. Page Up, Jump to latest
and reopening worked. These browser runs did not submit prompts.

Seven backend history cases and 46 contract, citation and replay cases
passed. The focused frontend run passed 189 cases across Chat, Diagnostics
and the request client. The checks included owner and session separation,
deleted cursors, new replies between reads, retries, repeated follow-ups,
cancellation and switching conversations. OpenAPI compatibility and SDK
copy parity passed. The test browser emulator emitted its navigation
warning during the frontend run.

**Scope.** These savings apply to opening history. A follow-up can
still trigger a complete read when earlier messages are missing. This
preserves submitted context for private sessions and offline replay.
An incomplete context read stops dispatch and preserves the draft.
Installed acceptance and live-provider qualification remain open.

## Local search screen

**January 1, 2027 · R-3.** The [offline screen](../scripts/evaluate_retrieval_qualification.py)
at `507ab89d` used the existing [16 synthetic documents](evaluation/retrieval_qualification_v1.json)
and locally cached all-MiniLM-L6-v2 weights. The full model manifest
matched `8c4ccf957588dbe5df32048c58a29a8e81fd46e3fa8d940e8d7777b348b0c979`
before and after the run. The harness blocked a local IPv6 capability
probe. It recorded no outbound connection attempts.

| Method | Held-out target first | Held-out target in first four | Exact copy first | Warm p95 with sort |
|---|---:|---:|---:|---:|
| Current hash projection | 2/32 | 10/32 | 16/16 | 1.27 ms |
| Lexical overlap | 16/32 | 21/32 | 16/16 | 0.46 ms |
| Local MiniLM | 29/32 | 32/32 | 16/16 | 16.11 ms |

At the previously selected cosine threshold of 0.25, MiniLM retained
16/16 calibration and 32/32 held-out targets in the first four and
matched 0/12 unrelated queries. The script measured 14.06 ms warm p95
through encoding and cosine scoring, before sorting. Loading the model
and encoding 16 documents took 6.60 s. The Windows process peaked at
601.4 MiB of resident memory. These results meet the three
[screening criteria](evaluation/RETRIEVAL_QUALIFICATION_CANDIDATE_2026-10-28.md).

The table's timing column comes from a separate CPU comparison using
Python 3.11.14. After one warm-up per method, five passes rotated method
order across the 60 original queries. Each timing included query processing,
16 similarity scores and the complete sort. Precomputed document vectors
were reused. The 95th percentile uses 300 samples per method and Python's
exclusive quantiles. Exact copies were separate controls. The measurements
exclude database and UI work. This repeated small corpus cannot establish
quality on new documents or installed latency.

Two defects were reproduced with disposable stores.

- Retrieval added the legacy cosine suffix before a profiled store could
  resolve its own name. Ten cases failed before `2f01e514`. The
  [profile regressions](../tests/storage/test_semantic_index_profile.py)
  at `d5458421` cover direct and wrapped stores, mismatched providers,
  writes, search and deletion.
- A short final inventory page could hide an extra chunk. Five invalid
  inventories passed verification before `b037c252`. The verifier now
  requires unique IDs covering the reported count and a stable final
  count. [Regression cases](../tests/storage/test_semantic_family_verification.py)
  at `3709cc9d` and the [disposable Chroma test](../tests/storage/test_semantic_family_real_chroma.py)
  passed together on Windows with Python 3.13.15 (22 tests, zero errors).
  The Python 3.11 environment lacked Chroma. No packages were installed.

The caller still needs a mutation lock because a replacement can preserve
the row count. SQL parity, inactive-index retention, safe cutover and
rollback remain open. Staging remains disabled. No model or index was
activated and no retained records were used.

## Search revisions and migration checks

**January 1, 2027 · R-3.** A separate synthetic fixture at `83747996`
paired 24 long current documents with 24 competing revisions. Twelve
paraphrases were repeated for two owners in one tenant. The frozen input
digest was `acb6b936e5632c2f13f79fd4771a87627191ce0bb337f9e55211f26808997ab5`.
The run used the same pinned local model as the earlier screen, Python
3.13.15, sentence-transformers 5.5.1, torch 2.13.0 and disposable embedded
Chroma 1.5.9. The SDK's default embedding configuration failed the guard.
Provisioning the vector-only cosine configuration through the embedded
Rust interface passed the existing checks. Network access was blocked.

The documents had 471 to 619 tokens, with answers beginning at token
positions 454 to 601. The 90 chunks spanned 48 families whose source
spans and vectors were reverified. Raw similarity favored an ineligible
revision in 24/24 queries. With explicit principal, eligibility and
freshness checks at cosine 0.25, the correct document ranked first for
22/24 queries and the answer-bearing chunk ranked first for 20/24. The
answer appeared among the first four in all 24. A heading outranked the
answer for two ferry queries. A cello policy outranked a guitar policy
for two queries. No returned item crossed owners. Wrong-tenant and
absent-owner lookups returned no results and missing scope was rejected.
Twelve unrelated queries returned no hits.

After the raw lookup, the screened search had a 20.03 ms median and
24.50 ms p95 across 24 calls. This screen exercised local retrieval
without SQL authority checks, a managed HTTP service or an installation.
It cannot establish production accuracy or latency.

The [disabled migration prototype](../backend/storage/semantic_sql_migration.py)
at `3d886d65` checks the managed Chroma origin, namespace and ledger.
A changed installation, store, profile, model revision or destination
prevents the batch from returning a progress cursor. Cancellation yields
between families. A completed write still goes through verification.
The [inventory check](../backend/storage/semantic_family_verification.py)
compares the complete ID set to independently supplied parent and chunk
counts. It detects an unrelated orphan even when one family verifies.

At `46177132`, 79 focused Windows checks passed on Python 3.11, including
destination drift, cancellation, replay and deletion between families.
Thirty checks passed separately on Python 3.13 with disposable Chroma.
The two runs share the inventory tests. Injected coordinator fixtures
exercise the dormant logic. The normal entry point still refuses staging
before reading the runtime. No retained data, live destination, installed
service or index cutover was used. One family per lock does not bound
elapsed time. Durable checkpoint recovery, inactive-index deletion, full
SQL parity, concurrent cutover and rollback remain open.

## Restart and inactive-index checks

**January 1, 2027 · R-3.** The [disabled coordinator](../backend/storage/semantic_sql_migration.py)
at `7f52a45e` uses a 48-byte checkpoint for each source kind. A checksum
binds the last SQL UUID to the installation, model, profile and collection.
It detects accidental corruption. An interrupted child process left the
previous UUID before replacement and the new UUID after replacement.
In both cases the next process acquired the lock and advanced again.
The simulated coordinator rechecked the last source and vector family
on resume. A changed destination or missing source stopped the batch.

The [read-only comparison](../backend/storage/semantic_sql_reconciliation.py)
checked the complete in-memory SQLite fixture against disposable embedded
Chroma 1.5.9. One knowledge record produced one vector. Twenty messages
produced 60 vectors. Both cases rejected a changed owner, a substituted
vector and an orphan that left the total count unchanged. The test used
synthetic embeddings and the embedded Rust interface for vector-only
provisioning. The Python creation helper adds a legacy embedding setting
that the existing profile check rejects.

The [deletion check](../backend/storage/semantic_retention_verification.py)
found remaining chat and knowledge records in a second synthetic profile
after deletion in the first. It also detected a mislabeled child by its
independent message ID. It checks only supplied profiles and targets.

On Windows, 153 focused checks passed with Python 3.11. The Python 3.13
run passed the same checks plus three embedded Chroma cases, 156 total.
There were no failures, skips or collection or setup errors. The checks
used disposable data and left staging disabled. Managed PostgreSQL and
Chroma, discovery and deletion across all profiles, lock duration, changes
behind a saved cursor, concurrent cutover and rollback remain open.

## Inactive profile deletion drill

**January 1, 2027 · R-3.** The [embedded Chroma tests](../tests/storage/test_semantic_profile_discovery.py)
enumerated 15 collections in a private, in-memory database. Two inactive
profiles each had seven collections. Setup separately identified the
protected old index, expected profile IDs and physical collection IDs.
The drill compared the complete catalog with that inventory before
calling the existing chat and knowledge deletion methods.

An interruption after one profile left matching records in the second.
A separate interruption between chat and knowledge removal left a partial
profile. Retrying removed all eight target vectors. Repeating the operation
preserved the other owner's four vectors and all three protected records.
Missing, unexpected, replaced or incompletely listed collections and
changed ownership or eligibility stopped the drill.

On Windows CPython 3.13.15 with embedded Chroma 1.5.9, 168 focused
checks passed, including 12 discovery and recovery cases. There were
no failures, skips, setup errors or collection errors. Socket access
was blocked during the drill. This test used a quiescent catalog and
synthetic data. Runtime profile authority, managed deletion under
concurrent writes, bounded lock duration, cutover and rollback remain
open. No runtime cleanup path was enabled.

## Private evaluation intake

**January 1, 2027 · CR-F2.** A synthetic file with 200 held-out records
and two development records previously passed when only the development
records carried the required tags. A second fixture changed the file after
the digest check and the validator parsed different bytes. At `7950c363`,
the [validator](../evals/datasets/heldout.py) counts only held-out tags
and categories and parses the bytes matched to the manifest. Mixed
files remain supported. All 78 dataset checks passed on Windows.

The [private workspace](../evals/datasets/README.md#prepare-a-held-out-directory)
was initialized outside the checkout with zero records, a blank template
and a draft manifest. The validator rejected the draft. No human baseline,
calibration result or unsupported-claim rate can be reported from it.

## Local queue warnings

**January 1, 2027 · OBS-06.** [Diagnostics](../frontend/app/admin/diagnostics/OperatorWarnings.tsx)
at `d97e4e49` samples the existing signed-in owner's queued jobs on open
and manual refresh. The [reader](../frontend/app/admin/diagnostics/queueReading.ts)
uses a five-second budget and up to five 200-row pages. A queued job at
or past its own expiry opens an incident. Invalid timestamps, inconsistent
pagination, timeouts and partial reads yield unknown. Acknowledgement and
pending jobs leave the incident open. A later complete empty reading
records recovery. No wait-time threshold was introduced.

The [warning scenarios](../frontend/app/admin/diagnostics/OperatorWarnings.test.tsx)
advanced a synthetic clock from detection through acknowledgement at one
minute, a failed read at two minutes, pending work at five minutes and
recovery at ten minutes. A new fault reopened without acknowledgement.
Other cases checked reload, a different owner, interrupted requests,
backward clock changes and unavailable or malformed local history. The
account-specific history stores only four timestamps. A
[client check](../frontend/tests/unit/lib/api/client.test.ts) verified
that a failed request's cursor stays out of its local error report.

On Windows, 70 focused frontend tests passed across Diagnostics, API
client and local error handling. The Python 3.11 run passed 94 tests
across search, [gateway paging](../tests/integration/test_pr90_gateway.py)
and [operator recovery](../tests/integration/test_pr90_operator_recovery.py)
with zero collection or setup errors. These counts overlap the separate
Chroma run. The frontend cases use simulated requests. Installed operation
and fresh evidence of pre-deadline stalls remain unverified.

Kevin chose to keep protected backup and audit replica status unknown
with [local verification instructions](USER_GUIDE.md#check-queued-jobs-and-recovery-evidence).
The fixture for a delayed replica checks offline verification independently.
The page has no source for a verified protected receipt or replica progress.

## Phase F offline evaluation

**December 30, 2026 · CR-F1.** [Phase E](https://github.com/kherrera6219/DataLogicEngine/pull/154)
merged at `8580658e` after 24 checks passed. The artifact signing and
crash jobs were skipped on the PR. The [security run on main](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52914104419)
and the [supply chain run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52914104442)
passed. The npm and Python audit reports contained zero findings.
The license inventory matched the local output after normalizing line
endings. The [outstanding license questions](VULNERABILITY_MANAGEMENT.md#december-30-engineering-checks)
still require separate review.

On Windows with CPython 3.11.14, all 110 evaluation tests passed at
`8580658e`. The first end-to-end run stopped at the second provenance
check. After environment restoration, Git inherited a configuration
count without its empty values and exited 128. An isolated child without
the host overrides completed the baseline run. A separate three-value
fixture reproduced the missing middle entry.

The [repair](https://github.com/kherrera6219/DataLogicEngine/commit/fbdcdb05a07fe73795391f8d5c9b7a902ce6a517)
passes the restored environment to Git. The original command succeeded
with the host settings intact. At [`c86fbb3d`](https://github.com/kherrera6219/DataLogicEngine/commit/c86fbb3dd997607be7d506d620d044ba0900db11),
`python -m pytest tests/evaluation evals --no-cov -q --tb=short -rE`
passed 111 tests with no failures, errors or skips. `python -m evals`
produced the [synthetic report](../reports/evals/cr-f1-preflight-c86fbb3d.json). The commit,
tree and all 12 normalized source digests matched. The harness was clean.
Case results, configuration and controls matched the isolated baseline.

| Check | Observed result |
|---|---|
| Fixed mock corpus | 10 of 10 expected outcomes, with three answers, four abstentions and three blocks |
| Synthetic release controls | 54 of 54 matched. The live matrix retained six blockers. |
| Governance scores | Zero measured and ten missing. No calibration estimate. |

No provider was contacted. CR-F2 requires owner-approved human labels,
source rights, rubric and a held-out split. The existing persona coverage
threshold cannot substitute for [labeled evidence](../evals/datasets/README.md).

## PR90 integration checks

**December 30, 2026 · Source integration only.** [PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153)
merged at [`8a96f6b4`](https://github.com/kherrera6219/DataLogicEngine/commit/8a96f6b4cb386bfb1d8c7526f526a3c5ab0c0d73).
Its Git tree matched the reviewed head `572b26d6`. GitHub recorded 20
successful checks. The crash probe and artifact signing were skipped.
The [skip register](#skip-register) and installed qualification gates remain open.

| Hosted check | Result at `572b26d6` |
|---|---|
| [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916414/job/163791564006) | 5,364 passed, 19 skipped and 45 warnings |
| [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916414/job/163791564210) | 5,357 passed, 26 skipped and 45 warnings |
| [Python coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916414/job/163801419789) | Backend 84.35%, backend security 83.62% and core 81.42% |
| [Frontend](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916414/job/163791564068) | 712 tests in 107 files and three browser groups of 6, 50 and 35 passes |
| [Windows packaging](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916414/job/163791564013) | Installer build, portable launch and resource checks passed |
| [Security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52905916418) | Zero npm audit findings and no open code scanning alerts on the PR at verification |

Both suites accounted for 5,383 tests with no failures, setup errors
or collection errors. Both additional local Windows runs were already
used. The [owner download measurements](https://github.com/kherrera6219/DataLogicEngine/blob/572b26d67375500f72010c3221d120fcfe1767ba/reports/production-readiness/2026/pr90/README.md#owner-audit-downloads-on-december-30)
include the earlier probes. Two overlapping requests received HTTP 429
while the client held the 100,000-event response open. A shorter retry
returned 50,000 events. A longer range returned HTTP 422. These synthetic
checks leave sustained load, installed behavior and independent review open.

The [Phase E checks](VULNERABILITY_MANAGEMENT.md#december-30-engineering-checks)
ran separately. Recheck alerts and workflows on the actual integrated commit.

## Frontend dependency audit

**December 30 · PR90 · `448356e1`.** The [hosted npm audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52903184302/job/163782633770)
failed on `182aadaa` with three high and ten moderate entries, including
affected parents. Dependabot alerts [804](https://github.com/kherrera6219/DataLogicEngine/security/dependabot/804)
and [805](https://github.com/kherrera6219/DataLogicEngine/security/dependabot/805)
alone did not explain the failure. Kevin approved a combined correction
with no new direct dependencies or audit exceptions.

| Dependency path | Locked correction |
|---|---|
| Runtime and tooling | `js-yaml` 4.3.3, `ws` 8.23.4 and the bundle analyzer's `ws` 7.5.16 |
| Development glob override | `glob` 15.0.14 requires `minimatch` 11.0.26 or newer. The lock uses 11.0.26, `path-scurry` 4.1.5, `brace-expansion` 5.1.6 and `@isaacs/nonrecursive-glob-match` 1.1.13. |
| Archive tooling | `tar` 8.2.3. The intermediate 8.2.1 audit still reported a low [Windows extraction finding](https://github.com/advisories/GHSA-h4px-73qx-fmc4). |

The new graph removed the nested `path-scurry` copy of `lru-cache`.
`minipass` 7.1.3 became optional. A clean Windows install in a disposable
Node 26.1.0 and npm 11.13.0 environment passed dependency resolution
and `npm audit --audit-level=high` with zero findings at every severity.
See [PR90 integration checks](#pr90-integration-checks) for hosted
verification. Inspect the final payload and default branch alerts separately.

The [lock](../frontend/package-lock.json) has SHA-256
`c615151d3ba610ec203109b085f53e4ec453e151824098822d7d3a3acc29aa08`
for the committed bytes. Lint, type checking, Electron compilation and
the static desktop build passed. The first Vitest run inherited desktop
authentication and failed one browser redirect assertion. With the
runtime override unset as in CI, all 12 API tests and then all 712 cases
across 107 files passed unchanged. The build still warns about React 18
deprecation and static export rewrites.

NSIS governance and 70 focused release and packaging checks passed.
The existing postinstall helper warned that the old rename patch no
longer matched. The locked `app-builder-lib` 26.18.0 already retries.
A synthetic archive extracted correctly after injected EPERM and EBUSY
failures. The third rename succeeded and glob selected the expected file.
The helper, installer and signing policy stayed unchanged.

## Phase A source testing

**December 30, 2026 · CR-A0 through CR-A3 · Accepted for source testing.**
Kevin directed work to proceed with the recommended source disposition.
The [hosted run at `7d0b13b3`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52485185774)
accounted for 5,347 cases on each platform, above both prior baselines.
[Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52485185774/job/162369278200)
passed 5,328 and skipped 19. [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52485185774/job/162369278714)
passed 5,321 and skipped 26. Both had zero failures and zero collection
or setup errors. [Combined coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52485185774/job/162382430743)
passed at 84.34% for backend, 83.58% for backend security and 81.42% for core.
The [security run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52485185768)
also passed. Artifact signing and the crash probe were skipped.

The effective rules on `main` still require those three test and coverage
checks from GitHub Actions. The [six groups and original triage](#phase-a-review-inputs)
remain available. Retain the [skip register](#skip-register), the November
sequencing decision and separate Phase B proof. Later revisions require
their own checks. Kevin subsequently approved source integration.
Installed acceptance, independent review and release still require separate decisions.

## December 30 source checks

**PR90 · Windows · Synthetic data.** At `f8b73aac`, 228 focused cases
passed together with no failures, skips, collection errors or setup errors.
The selection covered audit custody, documentation, algorithm authority,
load, recovery, packaging and dependency controls. Its JUnit SHA-256 was
`fe044337e11009d656446779565d19c29ec93968ce596201cc4f8631a1d843e2`.
The narrower checks below overlap. Neither additional full local Windows
run remains available.

### Audit export capacity

**PRV-03.** The [earlier incident](#owner-audit-exports-and-dated-evidence)
reproduced on `7d0b13b3` with authenticated HTTP, a synthetic primary log
and its verified replica. The exporter used a capped query as evidence
that every match was present. The [CSV writer](../backend/security/audit_logger.py)
now reads one additional match and verifies all candidate partitions.
At `73a47607` it refuses overflow before opening a destination. The
[route](../backend/routes/compliance_routes.py) returns HTTP 422 and
`{"status":"error","message":"More than 100,000 audit events match. Choose a shorter date range."}`.
The [regression tests](../tests/integration/test_pr90_audit_custody.py)
followed separately at `87ba15e2`. All 86 audit checks passed. A later
corrupt partition still produces a custody failure.

| One-day matches | Result | Response time | Peak process working set |
|---:|---|---:|---:|
| 100,001 before | HTTP 200, only 100,000 rows | 4.032 s | 432,377,856 bytes |
| 100,000 after | HTTP 200, 100,000 ordered rows, 22,600,083 CSV bytes | 4.142 s | 432,631,808 bytes |
| 100,001 after | HTTP 422, 98 JSON bytes, no attachment | 2.870 s | 432,705,536 bytes |

Each measurement used a separate Windows process with fixed-size synthetic
details. Timings include the response body and exclude CSV parsing. Neither
repaired request left a CSV. Process peaks include the application and test
harness. Larger records, full-day verification and simultaneous downloads
can raise memory use. These observations do not establish a memory bound.

The [dashboard](../frontend/app/admin/compliance/page.tsx) at `f22d491c`
offers a one-day interval. At `0013929f`, 13 focused client and dashboard
checks passed. Three additional disposable cases exercised the real client
and dashboard against simulated HTTP responses. Refusal started no download
or automatic retry. Manual retry preserved the CSV for both observed MIME
types. A one-day refusal directed the owner to support.

### Desktop export reproducibility

**January 1, 2027 · CR-E3.** Two Windows desktop exports at `dbadb569`
differed in 30 HTML files and 87 text files. Three manifests changed
paths. Replacing only the randomly generated build IDs in the comparison
removed every difference. A Node network guard also blocked a framework
upgrade lookup at the npm registry.

At `ffee6fa5`, [Electron exports](../frontend/next.config.ts) used the
full Git revision and disabled that lookup. Two fresh directories received
the tracked frontend, product version file and separate copies of the
existing dependencies. Both builds used Node 26.1.0, Next.js 16.5.2,
Turbopack, UTC, `SOURCE_DATE_EPOCH=1798847994`, `BUILD_MODE=electron`
and disabled telemetry. One read Git HEAD. The other received the same
revision through `GITHUB_SHA` without Git metadata.

Each built 31 pages. All 204 paths and 5,621,094 bytes under `out/`
matched without normalization. The SHA-256 of the compact UTF-8 JSON
list of sorted relative path and file SHA-256 pairs was
`709a65e4c0b82d280d0a076d95b60538614b2ca2bbcc53c4368e3622b2b78734`.
The guard observed no external Node fetch, DNS or TCP attempts in either
run. It did not monitor all system traffic. The builds retained warnings
about React 18 and static route headers and rewrites.

These runs did not install packages, bundle the backend, build the
installer or sign artifacts. The [three-build release check](RELEASE_SIGNING.md#deterministic-build-flags)
remains open.

### Python license and backend packaging checks

**January 1, 2027 · CR-E2.** The [Python inventory](../.github/workflows/python_license_inventory.py)
at `515ccc0c` produced identical reports in two Windows CPython 3.11.14
environments. All 227 active requirements matched exactly one installed
version. Platform markers excluded 24 more rows. The checker verified
439 file digests across 218 packages. Nine pins lacked matching files.

| Package | Version |
|---|---|
| flask-cors | 6.0.2 |
| flask-graphql | 2.0.0 |
| flatbuffers | 25.12.19 |
| graphene-sqlalchemy | 2.1.0 |
| graphql-server-core | 1.1.1 |
| kernels | 0.19.1 |
| ordered-set | 4.1.0 |
| packageurl-python | 0.17.6 |
| tokenizers | 0.23.3 |

The [December check](VULNERABILITY_MANAGEMENT.md#december-30-engineering-checks)
covered 257 active pins. Its tenth gap, `urlobject`, and the conflicting
`qrcode` declaration are outside the current runtime lock. Verify any
extras separately against the delivered artifact. The report still
requires review. A third environment with two missing packages and four
version mismatches failed as expected.

All 11 installed-package tests and 14 existing license checks passed.
The first duplicate-version fixture reused a cached Windows directory
listing. Reproducing the unchanged directory timestamp demonstrated
why the fixture needs to refresh the listing after creating packages.
At `27222675`, the workflow pin check passed all 107 references. The
three required backend and coverage jobs matched `c9a3f60c` after YAML
parsing. Hosted Windows and Linux results remain open.

**CR-E3.** At `a5f46fb0`, [backend packaging](../backend.spec) excludes
`chromadb`, `eventlet`, `web3`, `eth_account`, `langchain_openai` and
`langchain_community`. A local harness captured the PyInstaller configuration
without building an executable. It simulated all 64 combinations of these
packages. The earlier configuration selected 64 different sets of optional
inputs. The revised configuration selected one set and retained all 40
other direct imports and 11 data inputs. The 54 focused payload, release
comparison, bind-address and module checks passed. The available build
environment contained 30 extra packages. A clean backend build comparison
and the signed installer checks remain open.

### Installer comparison and dependency checks

**CR-E3.** Two failed inventories with a missing portable payload had
compared equal because both counts and missing digests matched. Kevin
approved the [comparator correction](../scripts/compare_release_content_inventories.py)
at `fd4919e1` and [separate tests](../tests/unit/test_release_reproducibility.py)
at `f8b73aac`. The CLI accepted equal complete inventories and refused
missing, empty and changed payloads. The 53 focused cases included
28 new regressions. The compact summary format remains available for
comparison only. No clean build pair or signed candidate was produced.

At `7d0b13b3`, 36 preflight and load checks and 55 dependency and
governance checks passed in separate selections. Three synthetic waves
with two workers completed 18 jobs at 6.39 jobs/s. Submit to readback
took 536.22 ms at p95. Six recovery cases took 258.17 ms at p95.
The history probes used 22 SQL statements per cycle at both 20 and
200 rows. This sample cannot establish sustained installed capacity.
Checks covered 15 lock controls, 96 pinned action references and 26
release governance controls. The service SBOM listed six components.
Redistribution and production provisioning remain unapproved. Follow
the [installer checklist](RELEASE_READINESS_RECORD.md#installer-qualification-checklist).

## Hosted verification at f3775f60

**December 29, 2026 · [Draft #153](https://github.com/kherrera6219/DataLogicEngine/pull/153) · Release blocked.**
The [source revision](https://github.com/kherrera6219/DataLogicEngine/commit/f3775f60806b1e73bc6709682f545889485680fa)
passed the three required checks after the [transcript fixture correction](#windows-transcript-order).
Both backend suites accounted for 5,347 tests. Neither reported a failure,
collection error, setup error or teardown error.

| GitHub Actions job | Result |
|---|---|
| [Windows Backend Tests](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937387) | 5,328 passed, 19 skipped, 45 warnings |
| [Linux backend](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937370) | 5,321 passed, 26 skipped, 45 warnings. Separate API contract run had 47 passes and one skip. |
| [Combined Python coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162364935484) | Backend 84.34%, backend security 83.58%, core 81.42%. Each scope requires 80%. |
| [PostgreSQL](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937438) | Nine metering and receipt cases and six queue admission cases passed. |
| [Frontend](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937538) | 708 tests across 107 files passed. Three browser groups passed 6, 50 and 35 cases. Linux screenshot references remain missing. |
| [Windows visuals](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937294) | All 16 comparisons passed. |

The [skip register](#skip-register) describes the outstanding coverage,
including schema generation, graph writes and database-specific behavior.
[Windows packaging](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162350937409),
[Docker](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696569/job/162365052985)
and [security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52479696603)
passed. GitHub reported 20 successes and two skips across the draft.
The skipped jobs were artifact signing and the crash reporting probe.
The draft had zero open code-scanning alerts at verification. High
[Dependabot alert #798](https://github.com/kherrera6219/DataLogicEngine/security/dependabot/798)
remained open on `main` for a manifest removed in the draft.
No alert was dismissed.

## Phase A review inputs

**December 29, 2026 · Source `f3775f60` · Owner disposition open.**
The [original baseline](../reports/remediation/BASELINE.md) had 3,553
cases including 18 skips. The [December 24 diagnostic run](../reports/remediation/2026-12-24-CR-A0-local/BASELINE.md)
had 4,101 cases. Neither run is evidence for an installed 4.6.0 build.

**CR-A2.** The effective rules API returned [ruleset 30682441](https://github.com/kherrera6219/DataLogicEngine/settings/rules/30682441)
as active for `refs/heads/main` only, with zero bypass actors. GitHub
Actions must supply Windows Backend Tests, backend-test and Python
Coverage Gate. Ruleset 10796575 still blocks force pushes on both
branches. It was the only effective rule on the draft branch.
All seven workflow files parsed. The [Windows job](../.github/workflows/ci.yml)
uses strict markers, checks the test exit code and rejects error lines
and missing passing summaries. [Pytest](../pyproject.toml) treats
unraisable exception warnings as errors. The Linux job remains active.

**CR-A3.** Each target in the [November triage](../reports/remediation/A3_TRIAGE.md)
ran in a separate Python 3.11 process on Windows with disposable data.
The counts below describe the current groups. The original review
recorded 40 setup errors on an earlier revision.

| Target | Passed |
|---|---:|
| [Anonymous mutation denial](../tests/security/test_phase1_anonymous_mutations.py) | 19 |
| [Session security](../tests/security/test_session_security.py) | 5 |
| [Secret boundaries](../tests/security/test_phase1_secret_boundaries.py) | 11 |
| [Public error handling](../tests/security/test_phase1_public_error_sentinels.py) | 3 |
| [Profile export class](../tests/compliance/test_gdpr_comprehensive.py) | 11 |
| [Knowledge input cases](../tests/security/test_fuzzing.py) | 20 |

All 69 cases passed without failures, errors or skips. The combined
CR-A3 gate repeated the first four groups and passed all 38. Session
checks reported a Flask-Session deprecation warning for `use_signer`.
No new defect surfaced in these groups. The profile export test name
is historical. US-only scope remains unchanged.

## PR90 December 29 verification

**4.6.0 · Draft #153 · Release blocked.** These checks used disposable
Windows data. Match the [GitHub checks](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
to the commit under review. The unsigned installer predates this work.

At `fc704a98`, 376 focused backend cases passed together with no skips,
failures or errors. This run combined the audit, reporting, retrieval,
transcript and release safeguard suites. The individual totals below
overlap. The documentation and authority checks passed 41 cases.
Ruff, formatting and the locked mypy baseline passed with zero errors.
Both previously approved local full-suite runs were already used.

### Windows transcript order

The [December 28 passing revision](#pr90-hosted-verification-at-4e65ec25)
cleared the original readiness error. Two later revisions failed the same
[stale-history assertion](../tests/integration/test_gateway_chat_sessions.py).
Each run reported zero setup or collection errors. Both pushes were
already on GitHub when the first failure became known.

| Revision and Windows log | Passed | Skipped | Failed | Linux | Coverage and Docker |
|---|---:|---:|---:|---|---|
| [17712b02](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52450557330/job/162255354337) | 5,265 | 19 | 1 | 5,259 passed, 26 skipped | Skipped |
| [17b4c281](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52452210270/job/162260827188) | 5,301 | 19 | 1 | 5,295 passed, 26 skipped | Skipped |

**TST-02 and PER-02.** The reply appeared before the question.
The fixture saved both messages in one flush, with default times and
random IDs. The [reader](../backend/llm_gateway/api.py) breaks timestamp
ties by UUID. In one synthetic batch, 198 of 200 pairs tied and 98 of
those had a lower assistant ID. Equal timestamps and a lower assistant
ID reproduced the failure. A one-microsecond separation restored the
expected order with either ID order. Neither runner logged stored times
or IDs. Production writes save messages separately.

At `655cd34e` the fixture supplies UTC times one second apart.
All 35 assertions in that file were unchanged. All 38 focused cases
passed, including the original readiness test and [tied histories](../tests/integration/test_pr90_chat_history.py)
of 50, 500 and 5,000 pairs. The display and continuation queries retain
their shared tie rule. That rule cannot infer arrival order for a tie.

### Retrieval and budget admission

**ARC-04.** At `17b4c281` the [retrieval write](#source-trust-and-the-budget-ledger)
blocked a second SQLite connection before dispatch. At `ebff1a14`
[source validation](../backend/governed_execution/retrieval.py) reads the
committed authority and completes the access write in a short session.
A memory recheck stays read-only. The budget ledger still reserves
usage independently. When a shared SQLite connection is already writing,
retrieval refuses the source and leaves that transaction to its owner.

All 137 focused checks passed at `28d0601d` with zero failures, errors
or skips. [Nine new cases](../tests/governed_execution/test_pr90_retrieval_budget.py)
include a real SQLite usage reservation and a simulated provider.
The file access record was visible at dispatch. The completed receipt
matched the run and owner. Two concurrent requests for the last slot
produced one reservation and one denial. Unrelated pending changes
rolled back independently. Changed ownership, the wrong tenant and
an injected write failure prevented access. This run used no live
provider, PostgreSQL service or customer data.

### Owner audit exports and dated evidence

**PRV-03.** A fresh logger could return an empty result for a populated
application log. Using naive bounds against aware events produced HTTP
500. At `414e3703` the [CSV route](../backend/routes/compliance_routes.py)
uses the active application's verified logger, UTC bounds and an isolated
temporary directory per export. It removes the temporary file before
returning the attachment. [Owner checks](../tests/integration/test_pr90_audit_custody.py)
at `5192682c` included both endpoints, excluded records just outside,
refused a damaged replica and verified cleanup after a partial write.

The initial repair still missed events when the local file date differed
from the UTC day. At `3ba39af3` the [reader](../backend/security/audit_logger.py)
also examines adjacent files. It verifies integrity before applying the
exact UTC bounds. At `fc704a98`, 84 checks passed with zero skips or
errors, including negative and positive offsets and delayed midnight
rotation. A JUnit warning concerned test metadata in the MCP case.

**Initial overflow observation.** A synthetic reader supplied
100,001 events and the existing export returned 100,000 CSV rows.
The CSV does not signal truncation. A download at that limit cannot
establish completeness on that revision. See the [subsequent correction
and measurements](#audit-export-capacity). The attachment is buffered in memory.

**PRV-05.** At `7e3b6168` the [generator](../backend/reports/compliance.py)
rejects records outside an explicit inclusive interval before writing
a file. The authenticated PDF route uses the earliest and latest
observations. Empty input records only the generation instant and remains
unmeasured. The [PDF](../backend/reports/pdf_evidence.py) prints both
bounds on each page and repeats execution times on continued records.
[Tests](../tests/unit/test_pr90_assurance_boundaries.py) at `1c743074`
covered offsets, missing zones, a repeated hour and microsecond bounds.
A separate 1,000-record check recovered all timestamps and control IDs
across 92 pages. Neither the interval nor the results establish an
independently audited operating period.

The focused audit suites passed 27 cases and the reporting suites passed
50. Both runs had zero errors, skips or failures. They share route checks.

### Chat time display

**UX-06.** Before `72809f80`, 08:30 and 09:30 UTC on November 1, 2026
both displayed as 1:30 AM in Los Angeles. The [formatter](../frontend/components/Chat/chatOperations.ts)
now includes the local offset for full instants. Those labels ended
in GMT-7 and GMT-8. Clock-only legacy values retain their original text.
The [regression checks](../frontend/components/Chat/chatOperations.test.ts)
at `d268dbbd` ran with the chat suite. All 174 cases passed.

Chromium reloaded five saved instants expressed first in UTC, then with
equivalent offsets. All 40 pairs matched across Los Angeles, New York,
Phoenix and Honolulu in en-US and es-US. At widths of 320, 390, 1,024
and 1,450 CSS pixels, all 160 timestamp positions stayed inside their
rows and the English OCR notice stayed in view. These checks used a
mock gateway without a live socket service. Translation review,
in-session system time-zone changes and installed accessibility remain open.

### Release safeguards and score compatibility

At `655cd34e`, 72 focused source checks passed without errors or skips.

| Finding | Observed result | Evidence still needed |
|---|---|---|
| [OPS-01](../tests/unit/test_data_plane_delivery.py) | The candidate lock refused production planning. The [Podman tests](../tests/unit/test_podman_data_plane.py) checked all five service definitions and stopped failed preflight before mutation. | Approved service identities, rights and digests, then signed clean-host acceptance |
| [OPS-02](../tests/unit/test_release_trust_policy.py) | The [policy check](../scripts/verify_release_trust_policy.py) accepted the schema and reported signing, updates and distribution blocked. The [integrity tests](../tests/unit/test_installer_integrity.py) rejected a stale alias and missing version authority. | Approved publisher and timestamp, distribution authority, installation, upgrade and interrupted rollback on the same signed build |
| [SEC-10](../tests/security/test_airgap_mode.py) | A governed request reached a loopback mock. [Configuration](../tests/security/test_egress_configuration.py) and [guard](../tests/security/test_egress_guard.py) checks exercised restrictions in process. | Independent traffic and DNS observation, child processes, approved provider matrix, hosted search, denial and disconnected runs |

**QUA-05.** At `655cd34e` the [SDK client](../sdk/UKG_Python_SDK/tests/test_gateway_client.py)
and [score compatibility](../sdk/UKG_Python_SDK/tests/test_pr90_score_aliases.py)
suites passed 23 cases, including conflicting values, missing values
and zero. The approved aliases and scoring formulas remain unchanged.

## PR90 step 10 assurance checks

**December 28, 2026 · 4.6.0 · Draft only.** The step 10 work started
from [`17712b02`](https://github.com/kherrera6219/DataLogicEngine/commit/17712b02c5ba582bc1216fa6188a332afed3a3c2).
The checks below used disposable Windows fixtures. Each result applies
to a single source run. No deployment operating period was evaluated.
The three findings below led to the [December 29 repairs](#pr90-december-29-verification).
Production and public release remain **NO-GO**.

### Source trust and the budget ledger

**ARC-04.** [Seven cases](../tests/governed_execution/test_pr90_evidence_authority.py)
at `967f3aa7` held the proposed answer fixed and changed its evidence.
The test used a provider and budget double, SQL evidence and citation
rows, and memory reopened from disk. It checked the labels, exact spans,
source identity and policy digest.

| Evidence | Observed decision | Validated memory after reopen |
|---|---|---|
| Current policy and corroborating procedure | Answer released | One record linked to the source run |
| Uncited conflict, stale policy or identical web copy with low authority | Abstained in each case | Empty |
| Withdrawn file, superseded ingestion or retrieval disabled | Rejected unresolved citations during validation | Empty |

A separate run with a real SQLite budget ledger stopped before the
provider call. The [retrieval code](../backend/governed_execution/retrieval.py)
flushed the file access time and trace ID. Before that transaction
committed, [budget reservation](../backend/llm_gateway/provider_budget.py)
on a second connection failed at `BEGIN IMMEDIATE` with
`database is locked`. The synthetic comparison does not clear that
failure. The [December 29 checks](#pr90-december-29-verification) cover
the subsequent repair with the budget ledger enabled.

### Evaluation scope and missing measurements

**ARC-06 and TST-06.** [The offline run](../reports/evals/pr90-preflight-17712b02.json)
used the [repository corpus](evaluation/golden_corpus_v1.json) at
`17712b02`, tree `57443a09e688d4f47028a82daff724326dbefe6e`.
The 11 recorded file digests matched. The outcome data matched the
[earlier report](../reports/evals/stage4-preflight.json). Only the commit
and tree identifiers changed. The generated report at `9321ae66` has
LF-normalized SHA-256 `08b8e111c6e0361f82b3853fce8f86c997f5fbd173d477c0940de7d356a57c5a`.
The first attempt stopped during the final
Git check after Windows lost empty process configuration values. A fresh
offline child without inherited command-line Git options verified the
same clean source before and after execution.

- All 110 harness tests and 54 synthetic release controls passed.
  The in-process model and fixed lookup produced all ten expected outcomes
  with no cases excluded. Three runs completed, four abstained, one was
  blocked by policy, one failed validation and one refused provider use.
- **Zero of ten scores were measured.** No held-out human labels, blinded
  ratings or paired component comparisons were supplied. Accuracy,
  calibration, confidence intervals, subgroup performance and improvement
  from individual stages remain unmeasured.
- The [matrix](evaluation/provider_model_matrix_v1.json) covers 13 cloud
  models and one deterministic local control. It remains blocked on the
  local review, installed evaluations for three providers, blinded human
  acceptance and owner approval. No provider requests ran. Preserve CR-F2
  and CP19-M for the approved cases and signed candidate.

### Audit custody and report periods

**PRV-03.** [Custody checks](../tests/integration/test_pr90_audit_custody.py)
at `2fc81144` detected a missing interval in the replica and preserved the
incident files. An unavailable replica produced a pending receipt without
event contents. The missing record remained detectable on restart.
Direct CSV export with UTC bounds preserved append order and timestamps
across a simulated 15-minute clock rollback. This does not demonstrate
automatic clock anomaly detection. Anonymous and gateway reader requests
received 401 before the audit log opened.

A separate owner request for a nonempty [audit export](../backend/routes/compliance_routes.py)
returned HTTP 500. The route passed local timestamps without offsets to
a reader comparing UTC-aware events. The direct UTC control returned one
record. The route also constructs a logger from the working directory.
See the [owner export repair](#owner-audit-exports-and-dated-evidence)
for the later result.

**PRV-05 and PRV-06.** [Framework checks](../tests/unit/test_pr90_assurance_boundaries.py)
at `2de62363` covered all five existing maps. Generated reports and PDFs
identified self-assessment. Unsupported independent assessment and
certification claims were refused. One passing and one unmeasured check
showed 100% of **one** measured check and an overall unmeasured result.

A separate interval check found that [the report generator](../backend/reports/compliance.py)
counted a passing observation one second before the declared start or
one second after the end. The PDF omitted the period and execution times.
The route supplies the generation instant for both bounds. Do not use
these reports as operating-period evidence. The [interval repair](#owner-audit-exports-and-dated-evidence)
addresses the later source revision.

### Synthetic privacy and deployment review

**PRV-04.** At `f8412340`, [two local profiles](../tests/integration/test_pr90_synthetic_privacy.py)
exported only their own fictional simulation and chat records. Anonymous
requests to the profile, chat and diagnostics paths received 401. The
public stage event, diagnostic summary, preview, confirmed ZIP, sidecar
and receipt excluded the test markers. The projected log retained two
trace IDs. No real patient data, installed sessions, screenshots,
supplier services or healthcare deployment were evaluated.

**Review responsibilities for PRV-03 through PRV-06.** The following
table describes what a reviewer still needs for a US installation.

| Scope | Evidence available on December 28 | Responsible reviewer and evidence still needed |
|---|---|---|
| Application and distribution | Source checks, report labels and [release record](RELEASE_READINESS_RECORD.md#current-decision) | Product owner to approve support duration, patch process, service rights and signed artifact identity |
| Customer operations | Synthetic export, replica and clock exercises | Customer owner to designate custodians, define the review interval and exercise restricted access, escalation, reconciliation and incident closure |
| Provider and use case | [Processing notice](PRIVACY_AI_NOTICE.md#data-the-application-may-process-or-retain) and unapproved model matrix | Deployment owner and counsel to review actual flows, terms, supplier access, location, incident responsibilities and any proposed healthcare use |
| Independent assurance | Self-assessment maps only | Independent reviewer or responsible agency to determine scope, operating period, evidence sufficiency and any applicable authorization |

The framework names describe reference maps. US market scope remains
unchanged. A customer exercise, independent reports and signed decisions
are still required before making deployment-specific claims.

### Keyboard access at high zoom

**UX-05.** Before `b96e32b2`, the privacy page exposed two main landmarks.
With forced colors the export button had no visible outline. The content
area at 320 by 256 CSS pixels had zero visible height when the disclosure
and navigation filled the window. Keyboard export could run offscreen.

Chromium with synthetic API responses verified one main landmark,
keyboard navigation, Escape returning focus to the sidebar toggle, a
solid focus outline and a visible export confirmation at that size.
The privacy page had no horizontal overflow at widths of 320, 640 and
1,280 CSS pixels. Reduced motion suppressed the entrance animation and
smooth scrolling. All 24 focused component tests at `e27ba455` and six
keyboard scenarios passed. No screenshot references changed.

### Step 10 verification scope

The combined Windows set passed 328 focused backend tests with zero
failures, errors or skips. Ruff, frontend lint and type checking passed.
The [remaining qualification](../TODO.md#pr90-follow-up) includes
installed onboarding, provider setup, recovery, keyboard traversal,
NVDA, visual review and a reviewed accessibility report. Browser
emulation cannot establish those results.

## PR90 hosted verification at 4e65ec25

**December 28, 2026, Pacific time · Draft PR #153.** All three required
checks passed at [`4e65ec25`](https://github.com/kherrera6219/DataLogicEngine/commit/4e65ec2555345feb28fc92e793a0de8032d6ad95).
The [CI pipeline](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737)
and [security workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706754)
completed successfully. GitHub reported 20 successful checks and two
skips, artifact signing and the crash reporting probe. Keep the release
decision at **NO-GO**. A later commit needs its own check results.

| Hosted backend suite | Passed | Skipped | Failed | Setup or collection errors | Warnings |
|---|---:|---:|---:|---:|---:|
| [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737/job/162128446636) | 5,266 | 19 | 0 | 0 | 45 |
| [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737/job/162128446572) | 5,259 | 26 | 0 | 0 | 45 |

The [combined coverage gate](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737/job/162142728402)
required 80% for each scope. Backend reached 84.30%, backend security
83.26% and core 81.42%. PostgreSQL metering and concurrent admission,
Windows visual checks, all 704 frontend component tests, Docker and
[Windows packaging](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737/job/162128446712)
passed. Packaging exercised the installer build and portable launch.
The [frontend job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52412706737/job/162128446584)
reported missing Linux screenshot references. Independent visual review
and signed installation remain open.

The draft had no open code-scanning alerts at verification. The high
[Dependabot alert #798](https://github.com/kherrera6219/DataLogicEngine/security/dependabot/798)
remained open on `main` for a manifest removed in the draft.
No alert was dismissed.

### Algorithm evidence refresh

At [`c2176c76`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52390083179)
the [SQLite setup error](#hosted-checks-at-89dd61be) had cleared. Windows
passed 5,263 tests and Linux passed 5,256. Both failed the same three
CR-D5 checks. The recorded observations predated changes to
`orchestrator.py`, `knowledge_lifecycle.py` and `test_orchestrator.py`.

Kevin authorized one evidence-only correction if classifications matched.
The [offline workflow](../evals/README.md#algorithm-usage-evidence) ran
537 tests at the exact source revision and regenerated the
[observations](../reports/evals/algorithm_observations.json) and
[usage matrix](../reports/evals/algorithm_matrix.json). The same 213
algorithms kept their classifications. The default workflow exercised
36, 175 ran conditionally and two remained disabled. All test IDs,
selection reasons, execution states and trace relationships matched.
Only the three expected inputs changed among 248 recorded digests.

All 34 distinct focused checks passed with zero skips or errors. The four
classification cases were part of the 33-case CR-D5 suite. The additional
runtime authority case also passed. The evidence commit changed only the
two generated files and their source reference. No full local suite ran.
Usage counts establish which code executed. Measuring answer quality and
the contribution of each stage still requires the step 10 review.

## PR90 operational checks

**December 28, 2026 · 4.6.0 · Draft PR #153.** Kevin approved a UUID
repair for new ORM tables and one corrected push with the tested phases.
He also approved refusal on unreadable preferences, separate lifecycle
and SQL diagnostics, and a publication prerequisite for saving an answer.
The following checks used disposable Windows fixtures and synthetic data.
Production and public release remain **NO-GO**.

### UUID storage in new tables

**TST-02.** After the [Linux setup error](#hosted-checks-at-89dd61be),
`c517b76f` switched [ORM declarations](../models.py) to SQLAlchemy's
portable UUID type. At `9c1e500e`, [storage checks](../tests/storage/test_pr90_uuid_storage.py)
round-tripped two exponent-shaped and two digits-only version 4 identifiers
through a fresh session. SQLite stored four distinct text values and all
three rotation links resolved. ORM UUID columns compiled to SQLite
`CHAR(32)` and PostgreSQL `UUID`. The 65-case focused set included the
original [confirmed deletion retry](../tests/storage/test_pr90_gateway_result_deletion.py)
and upgrade cases. Existing SQLite schemas may retain numeric affinity.
No migration or recovery of damaged values was attempted.

### Account and publication decisions

**QUA-02.** Before `508e4b35`, a synthetic preference read error allowed
provider selection, one usage record and both chat writes. At `0e5036c5`,
[preference checks](../tests/governed_execution/test_pr90_decision_order.py)
and [gateway cases](../tests/integration/test_pr90_gateway_stage_failures.py)
observed no provider selection, usage or chat writes on that error.
Native chat and job results retained HTTP 500. Streaming retained HTTP
200 with the failure event. Missing preference rows still used the
existing defaults. Account tests that formerly triggered a missing
application context now perform a real query against disposable SQL.
A second session then demonstrated a stale preference between persona work
and main provider selection. At `3703b721` and `e89c573a`, a fresh query
for the four preference fields observed that opt-out and stopped the call.

**QUA-01.** Earlier publisher failures produced a false trace-write warning.
When the first failure occurred at persistence, SQL could also store a
completed answer eligible for capture despite the caller receiving a
failure. At `869fe55b` and `1b795c07`, [transaction checks](../tests/governed_execution/test_pr90_decision_order.py)
verified internal publication before SQL commit. The internal transition
records preparation. On rollback the client saw a failed stage without
a completion event. On commit a separate reader could see the terminal
row by the time the client received completion.

- Failures during provider-stage publication and at both ends of
  persistence produced a failure record with no answer, claims or
  capture eligibility. A simultaneous Layer 8 refusal kept its policy
  code and omitted candidate-bearing details. The settled usage receipt
  remained intact. Session quarantine stayed in force.
- `LIFECYCLE_PUBLICATION_FAILURE` and `lifecycle_transition_publication_failed`
  identify publication failure on an otherwise successful run. Actual
  rollback produced `TRACE_PERSISTENCE_FAILURE` and
  `trace_persistence_failed`. A successful eligible control still
  produced a capture row. A [memory test](../tests/governed_execution/test_orchestrator.py)
  reopened storage after terminal publication failure and confirmed
  withdrawal of the pending record. No historical records changed.

### Dependency and connector recovery

- **ARC-03 · `0212a044`.** [Dependency loss](../tests/integration/test_pr90_dependency_loss.py)
  covered individual and combined outages, delayed startup and version
  checks with simulated services. Liveness returned 200 and readiness
  returned 503. Refused submissions reached neither SQL admission nor
  dispatch. After two successful probes one request returned 202.
  Simulated disk exhaustion preserved the migration ledger bytes.
- **ARC-05 · `bae420e7`.** [Connector checks](../tests/mcp/test_pr90_connector_lifecycle.py)
  preserved the read-only grant on restart, refused writes and blocked
  revoked access across replacement. A failed stop prevented a second
  start. The 1,024-byte untrusted result retained its digest. A 1,025-byte
  result was rejected without its body. Real process isolation, expiry,
  service permissions and the five-service recovery drill remain open.

### Support and operator checks

- **OBS-05 · `8c11d19c`.** [Rotated log checks](../tests/integration/test_pr90_support_rotation.py)
  exercised text and JSON logs, chained exceptions, public traces, console
  output, authenticated preview and ZIP export. Synthetic private markers
  were absent. JSON retained correlation identifiers. Text had a more
  limited diagnostic projection. Installed logs require separate review.
- **OBS-06 · `a03f1cde`.** [Operator checks](../tests/integration/test_pr90_operator_recovery.py)
  used the audit CLI against a lagging replica. Verification exited 1
  at line 2, then exited 0 on the complete copy. Queue samples showed
  1, 2, 3, 3, 1 and 0 outstanding jobs with one dispatch each after
  recovery. Timed operator response and stale-backup detection remain open.

### Synthetic governed queue

**PER-06 · `a49192aa`.** The [workload](../tests/integration/test_pr90_governed_workload.py)
used one HTTP submitter, two workers, two waiting places and six inputs
per wave. Across three waves, six requests received 429 and were accepted
after drain. All 18 jobs matched completed SQL traces and usage receipts.
The Windows run measured 7.98 answers per second over 2.256 seconds.
Submission to readback took 240.90 ms at the median and 483.79 ms at
p95. Refusal took 3.37 ms at p95 across six attempts.
Provider waits were controlled by the fixture. These timings cannot
establish installed capacity, minimum hardware or sustained throughput.

### Storage and installer preflight

- **CFG-06 · `fefb79d8`.** [Volume cases](../tests/storage/test_pr90_volume_diagnostics.py)
  simulated responses in four locales. Only the positive access check and
  both required volume states passed. Partial, suspended and unknown
  states refused production startup. Unknown numeric states still share
  `not_protected`. Permission and timeout errors share `probe_failed`.
- **SEC-08 · `aa260974`.** [Recovery cases](../tests/storage/test_pr90_recovery_residue.py)
  exercised encrypted archives with six synthetic stores. After rejection
  or success no plaintext markers were found outside expected restored
  records. Abrupt interruption, physical volumes, key custody and a
  second recovery host remain unverified.
- **TST-05 · `2b207600`.** [Bootstrap cases](../tests/packaging/test_pr90_lifecycle_preflight.py)
  refused missing or truncated checksums, wrong digests and mixed builds.
  Configuration and ledger interruptions preserved retained bytes on
  restart. Signed installation, upgrades, repair, rollback and removal
  on two clean hosts remain open.

### Scope of the Windows checks

At `1b795c07`, 822 focused tests passed with zero failures, errors or
skips. The local JUnit record has SHA-256
`295e1d760304394c1eb74b442d0e9a4ee12855ab4e4a4085ca8b8b03a30c7816`.
The 17 changed source and test files matched the disposable
checkout after normalizing Git line endings. Ruff lint and formatting
passed and the locked mypy ratchet reported zero errors. Both prior
local full-run approvals remain spent. Check [GitHub](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
for the exact draft revision including this checkpoint. The eight step 9
follow-ups add evidence without closing the installed acceptance gates.

## PR90 keyboard and quality checks

**December 28, 2026 · 4.6.0 · Draft work only.** The [load and recovery
revision](https://github.com/kherrera6219/DataLogicEngine/commit/89dd61be2c2e8cb772478ccde6082d3addcf5841)
and the following steps 7 and 8 have separate evidence. Production and
public release remain blocked.

### Hosted checks at 89dd61be

[Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52371587189/job/161988930456)
passed 5,159 tests with 19 skips and zero failures or errors. The
[security workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52371587151),
frontend, PostgreSQL metering and admission, packaging and portable launch
passed. The [CI workflow](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52371587189)
failed on Linux. Combined coverage and Docker were skipped. Signing and
the crash reporting probe also did not run.

The [Linux job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52371587189/job/161988929907)
collected 5,178 tests. It reported 5,151 passes, 26 skips, no assertion
failures and one **setup error**. The [confirmed retry test](../tests/storage/test_pr90_gateway_result_deletion.py)
never reached its deletion assertions. After commit, reading `token.id`
called the SQLAlchemy UUID processor with `inf`. This is a storage
conversion defect. Preserve all deletion assertions.

A disposable in-memory SQLite check used the type of `ExternalAPIKey.id`.
SQLite interpreted the valid version 4 identifier
`12345678-9012-4123-8123-4567890e1234` as an exponent after the driver
removed the hyphens. It stored a floating-point infinity. A digits-only
identifier became a finite float. Both failed the UUID reload. A third
identifier with letters remained text and reloaded correctly.
SQLAlchemy's portable `Uuid` compiled to SQLite `CHAR(32)` and native
PostgreSQL `UUID` and preserved all three in memory. This comparison
did not access an installed database or recover any earlier values.
Kevin later approved the [mapping change](#uuid-storage-in-new-tables)
and one corrected draft push. Existing schemas and migrations remain unchanged.

### Keyboard navigation and cancellation

- **UX-04.** At `89dd61be` Escape closed the replay dialog and sent focus
  to the document body. The next Tab restarted at the skip link.
  At `bdbc42c5` the [queue button](../frontend/components/Chat/OfflineQueueManager.tsx)
  uses the dialog trigger. Escape returned focus to the button and Tab
  reached the composer. A terminal HTTP 409 `REQUEST_CANCELLED` previously
  displayed only a generic replay warning. [Chat](../frontend/components/Chat/ChatInterface.tsx)
  now identifies cancellation and advises checking provider usage.
- At `c4a86521` all six [keyboard cases](../frontend/tests/e2e/keyboard-navigation-evidence.spec.ts)
  passed on Windows. They include a single main landmark, the named chat
  region, keyboard access to the skip link, focus order through the queue,
  attachment, Standard and Enhanced pressed states, Send, Cancel, one
  terminal notice, warning dismissal, prompt recovery and deliberate retry.
  The two chat component suites passed 82 cases.
- Chrome refused the disposable debugging profile before page load.
  The run used the available Chromium headless shell (build 1260), the
  loopback Next server and intercepted API responses. The page submits to
  `/gateway/chat`. Its keyboard checks cover an interrupted request.
- At `696c6e2f` a [native stream case](../tests/integration/test_pr90_gateway_stage_failures.py)
  closed the response during provider selection. It left one cancelled
  trace with no answer, usage entry or provider call. A fresh request
  completed under a different run ID and recorded one usage entry.
  The first disposable test observed the eligibility callback and mistook
  it for capture. Every committed trace triggers the check. The corrected
  instrumentation verified both calls and that only the completed answer
  was eligible. Writes were mocked. Installed assistive technology,
  audible announcement count and live provider interruption remain open.

### Worker correlation and receipts

- **OBS-01.** At `32b79c8d` [two concurrent jobs and one recovered row](../tests/integration/test_pr90_gateway_correlation.py)
  produced three SQL usage entries, three saved traces and six verified
  journal events. Request, job and run identifiers matched through
  terminal updates, result URLs and authenticated trace reads. One
  simulated provider outage returned HTTP 503 with a bounded public
  reason. The outer context survived worker exit.
- **OBS-02.** At `afdd463c` [six audit cases](../tests/security/test_pr90_egress_capacity.py)
  used the opt-in setting and an in-memory transport. Missing writer,
  disabled replica and missing correlation prevented dispatch. Simulated
  storage exhaustion on start or denial prevented transmission. A failed
  terminal append after one send left the attempt pending across reload
  and later requests with the same correlation ID. The focused run also
  covered [abrupt child exit on loopback](../tests/security/test_egress_audit_durability.py).
  Audit defaults remain unchanged. Installed trace display, real disk
  exhaustion, an owner-selected assurance profile and independent CR-B
  observations remain open.
- **QUA-03.** At `78cc044c` the [four-runner checks](../tests/integration/test_pr90_runner_lifecycle.py)
  used real single-worker executors and disposable SQLite. Four simultaneous
  submissions of the same identifier dispatched once per runner. Backup
  excluded active work. Stop refused new admission. Fresh workers honored
  pending gateway and algorithm cancellations, left ingestion paused and
  dispatched the simulation once to a synthetic execution boundary.

### Decision order and exception handling

**QUA-01.** At `1972b47f` [12 standard-run checks](../tests/governed_execution/test_pr90_decision_order.py)
compared the returned stages with committed SQL. A successful run had 14
stages. Policy refusal avoided spend. The worker reserved usage before
dispatch. Cancellation, provider failure and unconfirmed usage retained
their distinct outcomes. A failed trace commit rolled back one run,
14 stages and four decisions while retaining completed usage. Failure
of post-commit capture emitted a warning and preserved the result.
This is a behavioral baseline. CU-3 remains deferred.

**QUA-02.** Repeating the [original census](../reports/production-readiness/2026/pr90/metrics.json)
over tracked Python in `backend`, `core`, `app.py`, `extensions.py`,
`main.py` and `models.py` gave the following counts.

| Measure | `2ab5866e` | `89dd61be` |
|---|---:|---:|
| Files | 665 | 673 |
| Functions over 200 lines | 25 | 25 |
| Bare handlers or direct `Exception` catches | 922 | 910 |
| Handlers with a direct return | 506 | 503 |
| Handlers containing only pass | 21 | 21 |

The three large functions spanned 889, 667 and 596 lines at `89dd61be`.
Matching direct-return and pass-only handler bodies by file and normalized
Python syntax, including multiplicity, found seven removals and four
additions. [Worker cases](../tests/integration/test_pr90_gateway_worker.py)
cover unreadable requests and uncertain result writes. At `c4b2f707`
[additional cases](../tests/integration/test_pr90_exception_outcomes.py)
verified claim rollback, loss of commit acknowledgement and the fixed
video error before and after global sanitization. Neither the counts
nor these cases classify every handler.

Before the [approved corrections](#account-and-publication-decisions),
the [preference lookup](../backend/governed_execution/orchestrator.py)
logged an exception and proceeded to provider selection using the request's
history default. Separately, a synthetic lifecycle publisher failure correctly
blocked release with `LIFECYCLE_PUBLICATION_FAILURE`. The stored failure
trace showed a completed persistence stage while the result reported
`trace_persistence_failed`. The additional timing tests above cover
publication failures that first occur during persistence.

### Build identity and local qualification

**QUA-06.** At `a7b15604` the [generated index](generated/PRODUCTION_CONTRACT_INDEX.md#product-and-installer)
distinguishes matching version labels from exact source and package
identity. From a clean checkout at `ce593d5c`, the read-only check matched
both local copies of `DataLogicEngine Setup 4.6.0.exe` to the registered
363,248,853 bytes and SHA-256
`a0bff46133075ab10ed839f1daa801090421029f478b30a90e021d6d23719cf8`.
The commit and Git tree matched the [engineering record](../reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json)
for `b700ecff`. [Tests](../tests/unit/test_pr90_candidate_identity.py)
rejected a stale index, wrong filename, wrong size and same-size substitution.
No installer ran. The unsigned package predates the repairs. Independent
selection, publisher signature and installed acceptance remain open.

Two disjoint focused Windows runs through `ce593d5c` passed 407 cases.
The 29 stream and cancellation cases at `696c6e2f` overlapped 26 of
those cases. Across all three runs **410 distinct cases passed** with
strict markers, zero failures, skips, setup errors or collection errors.
Ruff, formatting, the zero-error mypy check, ESLint and frontend type
checking passed. No additional full local test run was performed.

| JUnit cases | SHA-256 |
|---:|---|
| 363 | `63adbda6c014cf95528e4611c043f3e2e6ccc9720a2d55945948e402b3efdff0` |
| 44 | `3b6cfc543ca3f3a29043f37dda8fef8e81558afcccdc1b0105aad8d8b8dc55ac` |
| 29 | `2cde0498e260d32495250c18f4ca2fa46d563aa6da013f3100f184e0ee57ea11` |

## PR90 load and recovery

**December 28, 2026 · 4.6.0 · Draft only.** The preceding boundary
phase at [`99ee70bb`](https://github.com/kherrera6219/DataLogicEngine/commit/99ee70bbfd6ac96953465a673c1d453b54ef7c59)
passed [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52362780997/job/161958739627) with 5,134 passes
and 19 skips and [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52362780997/job/161958739306) with
5,127 passes and 26 skips. There were no failures or setup or collection
errors. The skipped cases matched `1c9c4c53`. [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52362780997/job/161974677076)
reached 83.98% backend, 83.22% backend/security and 81.42% core.
[CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52362780997) and [security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52362781019) passed.
The 20 successes included Windows packaging and portable launch.
Signing and the crash reporting probe did not run.

### Job admission and history

- **CON-05.** With one blocked worker and two SQL slots, two queue
  and cancel cycles left three unfinished tasks for one active job.
  At `a3845156` the [runner](../backend/llm_gateway/jobs.py) caps
  submitted work at twice the worker count. SQL holds the excess.
  A cap alone would let new arrivals repeatedly take the next slot.
  [Recovery checks](../tests/integration/test_pr90_gateway_worker.py)
  at `c1884e71` verified priority for waiting rows, six jobs
  completing once each, and no immediate retry on a failed lease.
- **PER-01.** The [foreground test](../tests/integration/test_pr90_foreground_load.py)
  delivered two events in each of 20 cycles per group. With 20 and 200
  completed jobs, each cycle issued 22 SQL statements and loaded one
  affected job. SQLite p95 cycle times were 8.88 and 6.93 ms. Commit
  to handler p95 was 4.25 and 3.94 ms. Separately, all 20 excess
  submissions returned HTTP 429 with retry guidance, p95 5.77 ms.
  Replay, readiness, cancellation, refill and shutdown passed. SQL
  connections checked out after shutdown returned to zero.
- **PER-02, CON-06.** With tied timestamps, the next turn received
  a different order from displayed history at 50, 500 and 5,000 pairs.
  At `f9ff6b0a` [continuation](../backend/llm_gateway/api.py) uses
  the same message ID tie-breaker. [Tests](../tests/integration/test_pr90_chat_history.py)
  at `d7c807fa` verified all turns, isolation from another owner's trace
  and batches of at most 400 trace IDs. The original probes used 1, 2
  and 13 trace queries. An active owner saved a turn between two slow
  deletions. The stale write left no indexed message. The lock was
  available after cleanup. Full transcripts still grow with history.
- **PER-03.** Changing the configured revision alone reused the
  previous projection. At `db65344f` the [cache](../backend/services/rag_service.py)
  includes the effective revision in the key. [Tests](../tests/unit/test_pr90_embedding_cache.py)
  at `dec3e167` checked misses on revision and dimension changes,
  one lookup per request, no pings, one shared client with an eight
  connection limit and a one-hour expiry. Redis was a test double.

### Storage and provider recovery

- **PER-04, PER-05.** At `48c55c4d` [offline adapters](../tests/storage/test_pr90_recovery_load.py)
  rejected interrupted graph exports. Fresh exports restored 64 and 640
  synthetic nodes, as many edges, the schema marker, a constraint and
  an index. Two concurrent object deliveries at each size detected a
  same-length final-byte change. Both staged files remained available
  before acknowledgement. Reclaiming the stale leases produced two
  verified receipts and removed both files. A repeat scan claimed none.
- **ERR-02, ERR-03.** At `ba853e34`, [controlled retries](../tests/unit/test_pr90_circuit_leases.py)
  exercised staggered delays, a provider-directed delay and cancellation.
  Invalid credentials, a delay beyond the deadline and an unconfirmed
  usage receipt caused no second call. Of 20 callers at a recovering
  circuit, one reached the adapter. The other 19 received an open-circuit
  decision. Success closed the circuit and failure reopened it.
- **UX-03.** The [authenticated cancellation check](../tests/integration/test_pr90_active_cancellation.py)
  started two turns under one synthetic owner. Each cancellation returned
  202 after dispatch, left a cancelled trace and returned 404 on repeat.
  The second turn stayed active until separately cancelled. The test
  shields each task from the observer's timeout. See the earlier
  [pre-dispatch checks](#source-repairs-and-regression-checks) for
  cancellation during session creation.
- **CFG-04, OBS-04.** The [runtime checks](../tests/unit/test_pr90_runtime.py)
  gave a simulated inspection 3.75 seconds of a four-second stop
  budget. The remaining 0.25 seconds applied to a sleeping Python child,
  which timed out. JSON and text files matched the reported formats.
  With a required Redis probe down, readiness and diagnostics both
  degraded. Both recovered on the second healthy probe.

The separate Windows memory sample used `99ee70bb` and the recovery
test file above. It measured traced Python allocations and sampled
the process working set about every two milliseconds after warm-up.

| Synthetic case | Final file bytes | Peak traced bytes | Sampled working-set increase in bytes |
|---|---:|---:|---:|
| Graph, 64 nodes | 1,059,065 | 146,652 | 0 |
| Graph, 640 nodes | 10,588,841 | 145,326 | 36,864 |
| Two 1 MiB objects | 2,097,152 | 4,579,360 | 712,704 |
| Two 10 MiB objects | 20,971,520 | 4,577,485 | 2,453,504 |

Sampling can miss peaks and reuse allocated memory. JUnit SHA-256 for
the seven-case memory run was
`176fc65eae6d8d0789d35071228266770da33203dbab7ceb38569bd5cf77599f`.
Timings and memory measurements describe these fixtures only.

On Windows with Python 3.11.14 and strict markers, the disposable
checkout through `b4a7f4f1` passed **412 focused cases** with zero
failures, skips, setup errors or collection errors. Flask-Session emitted
one deprecation warning. JUnit SHA-256 was
`aaf2057be2607b1097a4be64e11e5cbb48e7c47996c16d366cd7d7ce15fdc7ac`.
Ruff, formatting, the zero-error mypy check, ESLint and frontend type
checking passed. No full local run or live service was used. Check
[GitHub](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
for the exact draft revision.

Keep PostgreSQL row scans and user contention, Redis key-list growth,
large individual records, maximum configured object sizes, long-history
rendering, sustained resource use, service stop and real provider
interruption open for qualification. The five-service restore drill
requires a separately authorized environment.

## PR90 local boundaries

**December 28, 2026 · 4.6.0 · Draft only.** The preceding ingestion
correction at [`1c9c4c53`](https://github.com/kherrera6219/DataLogicEngine/commit/1c9c4c53300d681282496acbdec95a184fa58cd6)
passed [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52310399842/job/161779274681) with 5,097 passes
and 19 skips and [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52310399842/job/161779274541) with
5,090 passes and 26 skips. Each collected 5,116 tests with zero failures
and zero collection or setup errors. [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52310399842/job/161794867812)
reached 83.94% backend, 82.94% backend/security and 81.42% core.
[CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52310399842) and [security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52310399758) passed.
GitHub reported 20 successes. Signing and the crash reporting probe
did not run. Check the [new draft head](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
separately.

A disposable Windows checkout with the source and tests through
`dbdab111` passed **364 focused cases** with Python 3.11.14, strict
markers, no skips, no failures and no collection or setup errors. There
were 31 warnings from Flask-Session and SQLAlchemy. JUnit SHA-256 was
`15878d1e28c1ce1e247332f1ea37a78cf532d1954e3126fc65e15661b7158953`.
Ruff, formatting, the zero-error mypy check, ESLint and frontend
type checking passed. No further full local run took place.

### Session and configuration checks

- **SEC-02.** At `1c9c4c53`, a ten-minute-old rotation timestamp
  advanced for `user_id` but the storage ID stayed the same. The
  Flask-Login `_user_id` case missed the timer entirely. Neither case
  deleted the old record. Kevin approved the bounded
  [rotation repair](../backend/security/session_manager.py) at
  `f030f989`. The existing Flask-Session interface now regenerates
  the ID for both identity forms. [Tests](../tests/unit/test_pr90_config.py)
  at `dbdab111` used an in-memory Redis double. The old record
  disappeared, session values survived, and a failed deletion raised
  without advancing the timer. Cookie policy, login, remember-me and
  timeouts stayed unchanged.
- **CFG-02, CFG-03, CFG-05, SEC-04.** Preflight and runtime configuration
  agreed on valid declarations. A configured file took precedence over
  a JSON store. A missing or empty file with a usable secondary value
  failed runtime validation. Reports omitted the synthetic values.
  Replacing the signing key invalidated the old cookie without changing
  the policy fingerprint. The test observed the 30-minute Flask default
  and the 15-minute effective session manager default. Desktop HTTP
  and same-host HTTPS produced the expected cookie flags, local content
  policy and no-store responses on success and refusal. Experimental
  flags did not grant verified status.
- **SEC-01, SEC-03, SEC-06.** Existing checks covered
  [desktop identity](../tests/integration_routes/test_gateway_keys_desktop_auth.py),
  [session origins and tokens](../tests/security/test_session_security.py),
  [gateway clients](../tests/integration/test_gateway_client_csrf.py),
  [key authorization](../tests/integration_routes/test_ka_route_auth_boundaries.py),
  [Windows connector permissions](../tests/security/test_connector_acl_preservation.py),
  [staged inputs](../tests/unit/test_phase9_secure_acquisition.py) and
  [linked logs](../tests/unit/test_pr90_support.py).

Confirm real Redis behavior during simultaneous requests, sign-out,
sleep, restart and revocation. Check all packaged roles and aliases,
Electron pages, least privilege, ACLs across upgrade, key recovery
and the signed configuration matrix on an authorized host.

### Document limits and provider fields

- **API-06, SEC-05.** At `1c9c4c53` ordinary text, Word and PDF
  fixtures above reduced parser limits returned generic HTTP 500.
  Kevin approved the [four specific HTTP 422 refusals](INTERFACE_INTEGRATION.md#document-processing-errors)
  at `0de2f2e6`. [Tests](../tests/integration/test_pr90_document_budgets.py)
  at `96343497` covered all six picker extensions, exact and
  over-budget inputs, HTTP 413 before parsing and the retained generic
  responses for encrypted PDFs, OCR and unexpected errors. Four
  ingestion refusals covered parser timeout, pages, entries and expanded
  bytes. The worker exited, the input survived and the rejection left
  no staged file, indexed chunks or outbox work. Verify packaged request
  limits, native OCR, peak memory and process termination separately.
- **PRV-01.** At `f48300f3`, six [offline cases](../tests/governed_execution/test_pr90_provider_disclosure.py)
  exercised the locked OpenAI, Google and Anthropic SDKs with hosted
  search enabled and disabled. The transport intercepted each serialized
  request before transmission. Instructions, prior turns, selected
  evidence, persona and tool output appeared in provider inputs.
  Synthetic credentials appeared only in the expected header. Local
  session and trace identifiers and private metadata stayed out of the
  request. SQL usage and effect receipts excluded the content markers.
  The index double received a title and URL with search citations,
  plus the returned quote for Anthropic. It received nothing with search
  disabled. These cases establish no live consent, retention, remote
  execution or independent egress evidence.

## PR90 ingestion status correction

**December 28, 2026.** At `68aebbb5`, [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52254399216/job/161592952675)
had 5,092 passes, 19 skips and one failure with no collection or setup
errors. [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52254399216/job/161592952524) had 5,086 passes and 26 skips.
GitHub skipped coverage and Docker. The [original test](../tests/unit/test_ki_local_ingestion.py#L509)
correctly expected `pending_outbox` when synchronization was requested
and new chunks were recorded.

A disposable Windows probe paused the worker at its final progress
callback. SQL already exposed `materialization_pending`, two new chunks
and two Neo4j events. The sync field was null. Releasing the worker
published `pending_outbox` in a second transaction. This confirmed an
application race. The original assertion and polling interval stand.

At `d77ff79c` the [ingestion service](../backend/ingestion/local_ingestion.py)
saves the sync outcome with the job status, attempt and outbox. The
[worker](../backend/ingestion/jobs.py) still cleans up staging and reports
the result. It no longer rewrites the summary. At `3a5f5810` the
[new tests](../tests/unit/test_phase9_ingestion_jobs.py) check a separate
reader at the first committed result. Requested sync with new chunks
reports pending. Disabled sync, duplicate content and a queued job
without a sync option retain explicit nulls. Direct synchronous history
keeps its previous shape.

On Windows, Python 3.11.14 passed all 155 focused ingestion, worker,
authority, ownership, outbox and backup tests with zero failures,
skips or errors. JUnit SHA-256 was
`06e9a112ec2046243a9acfa5d153beb8b6aba07bbecc8ca6f9bd48adb16bd540`.
Ruff, formatting and the zero-error mypy check passed. The fixture
checked queued events without contacting Neo4j. Kevin authorized one
corrected draft push. Check the [hosted results](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
for its exact revision. No new full local run was authorized or used.

## PR90 recovery and client checks

**December 28, 2026 · 4.6.0 · Draft only.** The preceding
[corrected push `c8d403d9`](https://github.com/kherrera6219/DataLogicEngine/commit/c8d403d9a240f8c015ef77db08a2fcc6fb14ed78)
passed [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52245848184/job/161565610740)
with 5,045 passes and 19 skips and [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52245848184/job/161565610786)
with 5,038 passes and 26 skips. Both had zero failures and zero collection
or setup errors. [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52245848184/job/161579166817)
reached 83.85% backend, 82.94% backend/security and 81.42% core.
[CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52245848184) and [security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52245848247)
passed. Signing and the crash reporting probe did not run.

For the next phase, a disposable Windows checkout with the source and
test changes through `0e2af366` passed **297 focused tests** under Python
3.11.14 with strict markers, zero skips and zero collection or setup
errors. One Flask-Session deprecation warning remains. The JUnit SHA-256
was `49315a7dacefda56cb82a5bc4f3cc1ede04f7ca3c892f087c6b25e0fc0206e5c`. Four frontend files
passed **100 tests**. Ruff, formatting, the zero-error mypy check, ESLint
and frontend type checking passed. These tests used synthetic records,
test-owned processes and provider doubles. Check the [draft checks](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
for the exact pushed revision. No further full local run was used.

### Storage recovery

- **DAT-05, DAT-03, OPS-05 and CON-02.** At `c8d403d9`, backup accepted
  a queued result with the wrong key. Backup and restore also accepted
  damaged bytes with a matching envelope digest. Delivery rejected
  those bytes. A separate fixture kept the content and receipt constant
  while SQL advanced its revision. Both graph and vector verification
  missed the mismatch. The [read-only checks](../backend/storage/restore_relationships.py)
  at `2cce73ba` now compare the actual queued bytes, operation, object
  reference, result metadata, job and delivery receipt. They compare
  active knowledge revisions when SQL records one. Historical rows
  without that field retain their earlier handling.
- At `ef9db6e6`, [14 discrepancies](../tests/storage/test_pr90_backup_outbox.py)
  each stopped export and failed restore verification. A held object
  write stopped backup before export and finished once on release.
  A valid encrypted archive restored into a separate SQLite database.
  One delivery produced the original readable synthetic answer and the
  second scan claimed nothing. The original event stayed pending.
  [Both knowledge destinations](../tests/storage/test_pr90_restore_materialization.py)
  rejected stale revisions for JSON text and object metadata.
  SQLite substituted for the PostgreSQL dump. Service doubles and a
  local object store leave the five-service and second-host drills open.
- **DAT-01 and DAT-02.** At `00656ab9`, a [fresh interpreter](../tests/integration/test_pr90_retention.py)
  read the administrator's 17-day setting. Dry run and cleanup selected
  one of two sessions. Required archival blocked deletion. A disposable
  foreign key outside the trace-owned relations forced rollback before
  file removal. After the fixture released its reference, one retry
  completed the pending cleanup. No retention or legal-hold decision changed.
- **SEC-07.** [Protected-secret tests](../frontend/electron/protected-secret.test.ts)
  retained the same bytes after an injected decryption failure and read
  the original value on recovery. The storage API was simulated.

### Worker and client recovery

- **CON-04 and ERR-01.** At `20734301`, a [test process](../tests/integration/test_pr90_gateway_restart.py)
  exited after the provider double recorded the claimed request. Two
  fresh starts left that request failed as unsafe to retry. The valid
  unclaimed request ran once and the unreadable request ran zero times.
- **ERR-05 and OPS-03.** The [shutdown test](../tests/unit/test_pr90_shutdown_restart.py)
  interrupted a shutdown while the instance held its lock. A failed
  service probe preserved the receipt byte for byte. Only the healthy
  restart archived it. [Electron timers](../frontend/electron/lifecycle.test.ts)
  simulated a four-second drain. Installed logoff, suspend and power
  loss remain unverified.
- **CFG-01 and CON-01.** [Runtime checks](../tests/unit/test_pr90_runtime.py)
  rejected blank, partial, unknown and duplicate required service
  declarations. [Four runners](../tests/unit/test_pr90_runner_callbacks.py)
  retained replacement jobs and released completed, cancelled, failed
  and delayed futures without blocking the submitter.
- **API-01 and API-02.** [Discovery](../tests/contract/test_pr90_wire_contracts.py)
  matched the published schema and both Python clients. At `0e2af366`,
  [each SDK](../tests/parity/test_stage3_client_parity.py) made one
  authenticated in-process Flask POST, received HTTP 202 and returned
  the matching encrypted queue receipt without an answer or automatic
  replay. The provider timed out once per case. This covers the
  source SDK and leaves the supported distribution window open.
- **ERR-04.** The [desktop client](../frontend/tests/unit/lib/api/client.test.ts)
  did not retry a rejected provider key. A genuine session recovery
  preserved HTTP 429 and its retry delay. The [chat interface](../frontend/components/Chat/ChatInterface.test.tsx)
  offered a provider-specific action.

## PR90 phased repairs

**December 27, 2026 (Pacific time).** Kevin approved phased pushes to
[draft PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153)
and the bounded changes below. Review base `2ab5866e` and the unsigned
build at `b700ecff` did not change. The [original review](../reports/production-readiness/2026/pr90/README.md)
and its 90-row register describe earlier revisions. This section
supersedes the local-only instructions in the [earlier fixture record](#pr90-gateway-fixture-follow-up).
The [release decision](RELEASE_READINESS_RECORD.md#current-decision) remains NO-GO.
No customer data or live model provider was used.

### Branch checks and hosted suites

**TST-01 and CR-A2.** Kevin approved [ruleset 30682441](https://github.com/kherrera6219/DataLogicEngine/settings/rules/30682441)
for `refs/heads/main` only. On December 27 the effective rules API
returned `Windows Backend Tests`, `backend-test` and `Python Coverage Gate`
from GitHub Actions (application 15368), with no bypass actors. The
original force-push block (10796575) still applied to both branches.
Only the force-push block applied on the draft branch. No merge was
attempted. Phase A disposition remains with Kevin.

| Hosted revision | Windows | Linux | Result |
|---|---|---|---|
| [Fixture repair `debf20a8`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52238784069) | [4,870 passed, 19 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52238784069/job/161543219667) | [4,863 passed, 26 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52238784069/job/161543219685) | Both passed the original readiness case. Coverage and Docker passed. The two CodeQL alerts still applied here. |
| [Pagination and PostgreSQL `37d6db98`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52239852689) | [4,907 passed, 19 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52239852689/job/161546617127) | [4,900 passed, 26 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52239852689/job/161546617322) | [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52239852689/job/161554000700) passed at 83.67% backend, 82.94% backend/security and 81.42% core. |
| [Confirmed deletion `c93d59ce`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52241141430) | [4,956 passed, 19 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52241141430/job/161550662551) | [4,949 passed, 26 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52241141430/job/161550662436) | [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52241141430/job/161561690771) passed at 83.77%, 82.94% and 81.42% respectively. Hosted CI did not set the local file URI used below. |
| [Tracking and cancellation `dea6267c`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52242445825) | [4,970 passed, 19 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52242445825/job/161554804783) | [4,963 passed, 26 skipped](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52242445825/job/161554804805) | [Coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52242445825/job/161564128865) passed at 83.78%, 82.94% and 81.42% respectively. This revision precedes the native error changes. |

Each listed suite had zero failures and zero setup or collection errors.
Each push starts separate checks. Verify the exact [head and checks](https://github.com/kherrera6219/DataLogicEngine/pull/153/checks)
before any disposition. CI success alone cannot qualify the unsigned installer.

### Skip register

Both complete hosted suites now request strict markers and skip reasons
at `dea6267c`. The [Linux log](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52242445825/job/161554804805)
and local Windows JUnit report identify each skip. The ordinary
suites use SQLite. The dedicated PostgreSQL job has a different selection.

| Accountable review area | Existing control | Windows skips | Linux skips | Outstanding qualification |
|---|---|---:|---:|---|
| API | [Schema property test](../tests/contract/test_api_contract.py) | 1 | 1 | Optional Schemathesis environment |
| Memory | [Live graph writes](../tests/memory/test_unified_memory_service.py) | 1 | 1 | Disposable Neo4j with matching application configuration |
| Identity | [Concurrent user writes](../tests/unit/test_user_model_concurrency.py) | 16 | 16 | Dedicated PostgreSQL user and lockout scenarios |
| Identity | [Username length](../tests/unit/test_user_model_comprehensive.py) | 1 | 1 | Review unconditional skip and exercise length enforcement on PostgreSQL |
| Windows platform | [DPAPI](../tests/security/test_dpapi_crypto.py), [platform](../tests/windows/test_windows_platform.py), [Job Object](../tests/mcp/test_phase11_malicious_stdio.py) | 0 | 7 | Retain the Windows executions |
| **Total** | | **19** | **26** | No skip added or relaxed |

### Local Windows qualification

Kevin authorized one full local run and then a second run
after review of the new failures. Both used Windows x64, Python 3.11.14,
strict markers, explicit error reporting and disposable test profiles.
Those permissions have been used. Stop before any further local full run.

At `c93d59ce`, the first run collected 4,975 cases. **4,931 passed,
25 failed, 19 skipped, zero setup or collection errors.** The original
[readiness case](../tests/unit/test_pr90_runtime.py) passed. The JUnit
report SHA-256 was `2a5e265ee7d0803326adf52ad7c9ec4ecf08d8d3bea7b5f525e328911331a6a5`.

- The disposable profile supplied a local `file:///C:/…` tracking URI.
  Thirteen cases directly raised WinError 123. Nine downstream routing
  and accounting checks also failed. Both JSONL trackers stripped the
  scheme and left an invalid drive path. Two URI controls failed while
  two native paths passed. At `34dc70d0`, local validation surrounds a
  single URI conversion. Literal paths retain spaces, percent signs
  and hashes. All 133 focused checks passed, including network denials.
- Two document checks need Git history and clean filters. The first
  fixture was an archive. The default Windows path assertion also
  conflicted with the fixture's redirected `PROGRAMDATA`. These were
  setup choices made during verification. Neither assertion changed.
- All 25 failures plus the readiness case passed in two clean disposable
  Git checkouts. `c93d59ce` used a native tracking path. `22f175e6`
  used the original file URI with the repair. Both used the Windows
  default for the configuration path test, with separate test runtime,
  temporary storage and keys.

The second local run used a clean Git checkout of `3b88961f` and the
same file URI. Of 5,052 collected cases **5,032 passed, 19 skipped,
one failed and zero errored**. After normalizing the temporary root in
398 parameter names, all 4,975 original cases remained and 77 were
added. The original readiness case and all 25 earlier failures passed.
The local coverage report measured 83.71% backend, 82.61% backend/security
and 81.26% core. Its passing thresholds cannot clear the test failure.
JUnit SHA-256 was `57c512af35f2149a8433503b0e5eb42fc8ccfcbc35c2b7375e73d271881a8024`.

**API-03 regression.** The [unchanged malformed JSON test](../tests/security/test_fuzzing.py)
failed locally and in [hosted Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52243538141/job/161558286753).
The native validation change used silent parsing and returned 422 for
unparseable chat bodies. This collapsed two different inputs into the
same value. Six new malformed or empty chat and stream cases reproduced
the problem. Valid JSON `null` produced the expected 422 in three controls.

Kevin approved retaining the work, focused restoration and one corrected
push after the already submitted revisions. At `22ad2a38` chat and stream
return the original 400 for unparseable bodies. Valid non-object JSON
retains a 422 validation response. The original fuzzing module, added
controls, stage, compatibility, contract and readiness checks passed
151 cases in a disposable Windows fixture with no errors or skips.
The local full result above remains a failure at its own revision.
Use the corrected head's hosted suites for subsequent verification.

### Source repairs and regression checks

- **TST-02, ERR-06 and ARC-01.** [The fixture](../tests/integration_routes/test_api_routers.py)
  restores both bindings at `debf20a8`. At that revision the new
  gateway-first subprocess failed through Windows ACL initialization.
  Moving the unchanged helper environment policy out of the runtime
  package at `7af92371` lets both fresh import orders reach registration.
  The original startup refusal, call count and identity assertions stand.
- **CodeQL and UX-01.** `139777e6` uses direct DOM ID lookup and fixed
  public video errors. The report test checked 90 findings, initial
  and subsequent navigation, missing IDs and a non-finding ID.
  [CodeQL](https://github.com/kherrera6219/DataLogicEngine/runs/161547234239)
  passed at `37d6db98`. GitHub marked both findings fixed without a dismissal.
  At `4ee0c502` chat retains the upload correlation ID when the HTTP 422
  body has no request ID. Flask echoed the same ID in both headers.
  The renderer showed corrective action and a reference without private
  exception text or a success message.
- **TST-03 and OPS-06.** In the first session after a synthetic upgrade
  the owner file still said 4.5.0 while the installation said 4.6.0.
  `7be3d5de` republishes the version under the existing lock. The process,
  acquisition time and installation identity stayed unchanged. The
  import, video, runtime, upgrade and related checks passed 112 cases.
  An installed soak remains outstanding.
- **DAT-05, OPS-05 and PRV-02.** Before `f8b96d6a` four real fixture
  archives admitted a host file path, a processing job, a failed job
  or a mismatched payload digest. Admission now applies the same
  read-only checks as restore before export. Valid inline pending work
  and acknowledged spool entries passed. At `f5e5a216` restore also
  verifies matching delete receipts and rejects stale vectors, child
  chunks and graph nodes before activation. The checks used disposable
  SQLite and store doubles. A five-service recovery drill is still due.
- **CON-04 and OPS-04.** At `c7568859` the [job runner](../backend/llm_gateway/jobs.py)
  checks runtime admission at dispatch and around the durable claim.
  Tests covered startup, all five required services, suspend, drain
  and same-process restart. No provider double ran during the blocked
  cases. An uncertain attempt stayed terminal. This does not establish
  power-loss behavior on an installed host.
- **SEC-09 and UX-02.** At `3574b8c0` chat reports local contention for
  `OWNER_BUSY` and keeps retry guidance. The fixture sent one request
  and queued none. The recovery and worker checks with parity covered
  86 passing cases. Chat and operation checks passed 80 cases.

**UX-03 and QUA-04.** During session creation the client previously
sent a cancelled prompt once the session became available. A second
case contacted the cancellation route before dispatch. At `a9cab680`
cancellation removes the pending turn, restores the prompt unless a
newer draft exists and returns focus to the composer. Delayed session
success and failure produced no dispatch or queue entry. A replacement
turn reused the session and sent once. After dispatch the server still
handles cancellation. The new session can finish creating and remain
empty. All 85 focused chat cases passed.

### Gateway client and database evidence

**API-04 and API-05.** Kevin approved distinct closed v1 responses.
At `92c1d009` plain and limit-only requests return only `jobs`.
`include_cursor=true`, `status` or `cursor` requests a page with
`next_cursor`. See the [developer guide](DEVELOPER_GUIDE.md) and
[contract](openapi.yaml). In 106 passing Windows integration, contract
and Python SDK cases, both sync and async clients exercised the opt-in.
The 223-row tied and mixed timestamp fixtures used a second session
to insert two newer entries during traversal. The original rows appeared
exactly once. New entries were visible on refresh. The compatibility
check rejected mutations that dropped or extended the old closed shape.

Six authenticated responses from the repaired handler covered empty
and populated lists with no parameter, `limit=1` or `limit=50`. The
old schema accepted all six and rejected an injected `next_cursor`.
HTTPX mock transports replayed these responses offline.

| Python SDK | Evidence |
|---|---|
| 0.9.0 from `2ab5866e` | A reconstructed test wheel used setuptools because Hatchling was unavailable. All 63 package files matched the source archive. Sync and async clients passed 20 reads including typed calls. SHA-256 `198807731eef5dc38786d4e18cbd1821b356cebebb0c922892d33512e123f3dd`. |
| Archived 0.6.0 | The [historical wheel](../reports/production-readiness/2026/phase-05/sdk-dist/ukg_sdk-0.6.0-py3-none-any.whl) passed 12 raw reads. It predates the typed gateway. SHA-256 `5a929ec0e251a400357d2895ab3affb25a85f71b3617410d39d07c6778a31b51`. |

**CON-03.** The [PostgreSQL job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52239852689/job/161546617564)
at `37d6db98` passed nine metering and receipt cases and all six new
gateway races on PostgreSQL 18.7. The private cluster accepted Unix
sockets only. A third connection held the owner row while two sessions
contended. Identical requests produced one job, changed inputs produced
a conflict, and competing jobs respected the one-slot limit. Each case
ran for session and client key principals. Dispatch used a double.

**QUA-05.** A synthetic reply with `governance_score=0.17` and
`confidence_score=0.93` yielded two typed values and a single overlay
value of 0.17. Kevin chose to reject conflicts without renaming either
field or changing the formula. Seven conflict probes failed and seven
positive controls passed before `df600751`. All 81 SDK tests and 29
[related checks](../tests/security/test_sdk_gate.py) passed afterward,
with overlap. [Fixtures](../sdk/UKG_Python_SDK/tests/test_pr90_score_aliases.py)
cover sync and async chat, events, job results, the overlay and TruthEngine.
Zero survives. Two missing values remain unmeasured. A conflict caused
no new request. This SDK change followed the full local Windows run's
source revision. Check [hosted CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52243969232)
for `bcd0824d` and the actual PR head.

### Native failure handling

**API-03 and ARC-02.** At `15af131d` native chat, stream and job
submissions include a top-level machine code. Validation details and
the OpenAI-compatible error shape were preserved. Non-object bodies
fail validation. The first 25 probes on the preceding revision had
20 failures. After the fix all 38 [HTTP cases](../tests/integration/test_pr90_gateway_failures.py)
passed, as did 125 existing cases. The HTTP checks covered 400, 401,
403, 409, 413, 422, 429 and 503 responses, queue admission, retry
headers and absence of execution on rejection.

At `93464d22` tighter key limits between acceptance and dispatch also
produce the corresponding provider, model or token code in the stored
job result. All three cases previously lacked that code. Native streams
retain `GATEWAY_STREAM_FAILED` and add a bounded `failure_code` after
headers. Six failure cases previously lacked this classification.
An unrecognized policy code containing a private marker resolved to
`POLICY_BLOCK`. Kevin retained existing statuses and retry behavior.

The [fault matrix](../tests/integration/test_pr90_gateway_stage_failures.py)
used an authenticated synthetic client, SQLite transactions, encrypted
jobs and provider, retrieval and capture doubles. Status refers to chat
and the job result. A job starts with 202. Streaming starts with 200
and ends with one error event or a validated answer and completion.

| Injected event | HTTP and public outcome | Provider attempts and usage | Durable trace |
|---|---|---|---|
| Policy denial | 403 `TRUTH_GATE_BLOCK` | None | Policy block |
| Reservation insert fails | 403 `BUDGET_LEDGER_UNAVAILABLE` | None | Provider failure |
| Price unknown under a monthly cap | 403 `MONTHLY_SPEND_USD_PRICE_UNKNOWN` | None | Provider failure |
| Provider rejects credentials | 401 `INVALID_API_KEY` | One failed receipt | Provider failure |
| Provider outage | 503 `PROVIDER_OUTAGE` | One failed receipt | Provider failure |
| Settlement update fails | 500 `PERSISTENCE_FAILED` | One attempt remains reserved | Provider failure |
| Trace insert fails | 500 `TRACE_PERSISTENCE_FAILURE` | One completed receipt | None |
| Optional capture fails after commit | 200 with answer | One completed receipt | Completed with answer |

Only the final case returned an answer. Idempotent replay of chat
and job creation did not repeat provider work. No automatic spend
retry is authorized by an HTTP status or stream code. The combined
selection passed 111 cases without skips or errors. Installed service
interruptions and independent reconciliation remain open.

An additional case at `b4273f00` blocked unpriced service use under a
monthly cap. The stream returned only `POLICY_BLOCK` where chat and jobs
identified the missing price. At `1d08d46f` the stream preserves this
known code. All 57 focused cases passed with provider doubles. The price
check, SDK alias validation and build changes followed the second local
full run's source snapshot.

### Additional qualification evidence

- **OBS-03.** At `cfb28b29` the aggregate AI and connector p95 and p99
  gauges reported insufficient samples at zero and 19 observations,
  a breach at 20 and insufficient samples after reset. Restore, video
  and latency checks passed 49 cases. The related frontend selection
  passed 101. Focused selections overlap. Installed dashboard behavior
  and sample age remain open.
- **TST-04.** In a disposable Windows copy, missing and damaged
  references blocked validation. The installed Chrome channel from
  CI passed the dark home control after the default Playwright shell
  proved unavailable. A deliberate 220-pixel shift failed with a diff
  of 264,849 pixels. The reference SHA-256 stayed
  `b4ee66d1e59b3eb0a9cc4c8a6a2f8cd88eda1d27e3dc0e8037acae4b1ecc6900`.
  No references changed. Linux baselines still need independent review.
- **SEC-11 and SEC-12.** Static inspection of the unsigned `b700ecff`
  installer matched 36 OCR files. Five DLLs lacked declared package
  licenses. The 12,811 frozen Python entries excluded Transformers
  and the seven unresolved imports from the build log. The [retired
  inventory](../reports/offline-embedding-candidate-observations.json)
  reproduced all 42 original entries. The locked Transformers version
  is 5.25.0. [Dependabot #798](https://github.com/kherrera6219/DataLogicEngine/security/dependabot/798)
  still names the old input on `main`. Recheck after integration.
  Native redistribution, static linkage, update ownership and
  frozen-import disposition remain open. This installer predates
  the source changes above.

### Confirmed profile deletion

**DAT-04, DAT-06 and PRV-02.** Before the repair a 100,000-byte synthetic
result was still present after a false-empty object-store check. SQL
then rejected deletion of the user before its dependent job. The overall
operation reported partial failure. At `03cef9be` the [verification helper](../backend/storage/gateway_result_deletion.py)
checks the principal, job, canonical bucket and key, digest, delivery
and receipt before the confirmed user operation. An incomplete listing
alone cannot prove absence. A retry requires a definite missing object.
The [SQL adapter](../backend/storage/user_deletion.py) orders dependents
before parents and retains ownership on unresolved work.

The focused selection passed 98 cases including 32 new deletion cases.
It covered withheld confirmation, execution expiry, a second owner,
conflicts and missing receipts, incomplete listings, inaccessible stores,
unsettled jobs, SQL rollback and retry. Tests used synthetic data and
doubles, including S3 responses. No customer data was accessed. Expiry
does not dispose of completed results. Tenant-wide policy, legal holds,
unattributed objects and historical backups remain outside this approval.
Separate tenant metadata matching still needs owner review.

At `db929f5b` backup and restore also check both successful deletion
receipts against the observed revision and the absence of the SQL node.
Four cases previously passed export and failed restore. An unfinished
pair now blocks export before any archive is created. Fully pending
portable work and fully reconciled deletions passed.

At `11e460fe` a conflicting queued delivery with a padded address or a
live object with a missing or different receipt or revision blocks
confirmed deletion. Four new controls reproduced these gaps before the
repair. The expanded deletion selection passed 102 cases. The combined
storage selection through `3ffe0210` passed 131 cases with no errors
or skips. These totals overlap.

### Windows packaging

**SEC-11.** The [packaging job on `3b88961f`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52243538141/job/161558286842)
received HTTP 503 from the existing GitHub model URL while preparing
OCR. At `23e9619a` the [build script](../scripts/windows/prepare_ocr.ps1)
retries HTTP 500, 502, 503 or 504 after two and four seconds, then
propagates the failure. Kevin approved that build-only change. The
URLs, input lock, offline option, runtime and hash verification remain
unchanged. A simulated 503 stopped the earlier script. All nine
[offline cases](../tests/windows/test_ocr_fetch.ps1) passed in PowerShell
7.7 and Windows PowerShell 5.1. They checked the target sequence, attempt
limit, immediate 403 and 404 rejection, offline mode and staging failure.
Seven existing OCR packaging tests also passed. Hosted packaging at
[`b4273f00`](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52244446932)
tests the combined source including the SDK changes.

## PR90 gateway fixture follow-up

This earlier record describes the stop before Kevin authorized the
[phased follow-up](#pr90-phased-repairs).

On December 27, 2026 (Pacific time), Kevin authorized focused diagnosis,
then a local fixture repair and checkpoint documentation. The three-run
stop remains in effect. No fourth full run, push or merge was authorized.

### TST-02 and ERR-06

At `ac1b859d` on Windows x64 with Python 3.11.14, two tests reproduced
the [original failure](#december-27-engineering-verification). In a fresh
process, running [the sessions test](../tests/integration_routes/test_api_routers.py)
before [the readiness test](../tests/unit/test_pr90_runtime.py) produced one
pass and one failure at line 269. Reversing the order gave two passes.
Both orders had zero skips and zero setup or collection errors.

The defect is in `router_app_client`. The fixture removes
`backend.llm_gateway.api` from `sys.modules` and imports it with mock
dependencies. Observation at setup and teardown showed the cache returning
to the original module while the package attribute still referenced the
module containing a mocked `LLMGateway`. The two fixtures repaired in
`a8aa70ec` restored both bindings in a separate three-test control.
Keep the readiness assertions for module identity, one registration call
and the exact `required_api_unavailable:gateway` error.

The local change wraps the mock import in a package attribute patch
outside the cache patch. The test input was `ac1b859d` with only
`tests/integration_routes/test_api_routers.py` replaced by Git blob
`35d72ee69189fc3143eae020989c197a49b507c0`. A syntax tree comparison
confirmed that only the fixture changed and all ten assertions stayed
intact. Each process used a disposable source copy, profile, runtime and
SQLite database. The installer was unused.

| Focused Windows check after repair | Observed result |
|---|---|
| `test_gateway_sessions` and `test_missing_gateway_routes_fail_before_readiness` | Both orders passed, two tests per process. Both bindings returned to the original object. |
| `test_gateway_api_coverage.py`, `test_gateway_extended.py`, `test_api_routers.py` and `test_pr90_runtime.py`, in that order | 59 passed, including all three router cases. The same selection passed with coverage enabled. |
| Routers followed by PR90 gateway and worker, async runs, chat sessions and the readiness case, without the observation plugin | 27 passed. This overlaps the 59 cases. |
| Separate fixture probes | The original bindings survived an injected setup error, an exception at the yield and ordinary close. |

The repaired pytest selections used `-p scripts.gateway_failure_diagnostics`,
`--strict-markers -q --tb=short -rEf` and JUnit output. Each had zero
skips, failures, setup or collection errors. Installed package versions
matched all applicable runtime, Chroma test and type-check pins.
Dependency consistency, Ruff lint, Ruff formatting and the zero-error
mypy baseline passed.

An initial diagnostic shell lacked the Windows user name and failed at
runtime lock setup. A socket guard then blocked Python's local asyncio
socket pair. The reported comparisons retain the user name and allow the
standard library's loopback socket pair. The guard blocked a loopback
Redis lookup in the diagnostics case. These are focused test results only.

### ARC-01

In fresh interpreters at `2ab5866e`, both import orders succeeded.
At `ac1b859d` importing `app` then `backend.llm_gateway.api` succeeds.
Importing the gateway API first fails through `runtime_settings`,
[`windows_acl`](../backend/security/windows_acl.py), `runtime.__init__`,
`podman_data_plane` and `data_plane_delivery`. The last import requests
`ensure_restricted_user_acl` while `windows_acl` is still initializing.
This remains open independently of the fixture repair.

### Review of draft PR #153

The [draft](https://github.com/kherrera6219/DataLogicEngine/pull/153)
at `ac1b859d` targets `main` at `2ab5866e`. Hosted checks for that head
exclude the local fixture repair. The effective [main rules](https://github.com/kherrera6219/DataLogicEngine/settings/rules)
blocked force pushes and required no status checks. TST-01 and Phase A
remain open. The 80% combined gate depends on both backend suites.

The existing [CI run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52235635664)
tested GitHub's temporary merge commit `dca91a9d`. Both jobs failed only
at the module identity assertion in `test_pr90_runtime.py` line 269.
Each reported 36 warnings and zero setup or collection errors.

| Hosted suite before the repair | Passed | Skipped | Failed |
|---|---:|---:|---:|
| [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52235635664/job/161533194323) | 4,869 | 19 | 1 |
| [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52235635664/job/161533194230) | 4,862 | 26 | 1 |

GitHub skipped combined coverage and the Docker build. Windows packaging
and visual checks, PostgreSQL metering and receipt races, frontend build,
documentation, governance, lint and mypy passed.

The [CodeQL check](https://github.com/kherrera6219/DataLogicEngine/runs/161533694712)
reported [#689](https://github.com/kherrera6219/DataLogicEngine/security/code-scanning/689)
on fragment lookup in the [interactive report](../reports/production-readiness/2026/pr90/Production-readiness.html) and
[#690](https://github.com/kherrera6219/DataLogicEngine/security/code-scanning/690)
on the [video error response](../backend/routes/multimodal_routes.py).
Both need owner review. The report helper
calls `getElementById` and the current `VideoAnalysisError` sites supply
fixed messages. The alerts remain open.

For API-04 and API-05, authenticated Flask clients with disposable empty
databases called [`GET /api/v1/gateway/runs`](../backend/llm_gateway/api.py).
Both returned HTTP 200. The [previous v1 schema](https://github.com/kherrera6219/DataLogicEngine/blob/2ab5866e577e2e054c85a07dd5832bcb1b1948b9/docs/openapi.yaml#L1491-L1499)
accepted `{"jobs":[]}` from `2ab5866e` and rejected
`{"jobs":[],"next_cursor":null}` from `ac1b859d`. The [PR checker](../scripts/check_gateway_openapi_compatibility.py)
reports an added field against the previous closed schema. Its
[updated baseline](contracts/gateway-v1-compatibility.json) already
includes the field and passes. Kevin must decide the compatibility
transition for strict v1 consumers. No previous SDK wheel was run.

Additional source review identified scenarios for disposable qualification.
These observations have no installed acceptance status.

- **DAT-05 and OPS-05.** [Backup](../backend/storage/managed_backup.py)
  counts outstanding deliveries. [Restore](../backend/storage/restore_relationships.py)
  refuses a pending file path or a failed event. Verify backup admission
  and recovery together before relying on an archive integrity result.
- **DAT-04, DAT-06 and PRV-02.** [Large job results](../backend/llm_gateway/jobs.py)
  carry encryption and request metadata. The [object deletion adapter](../backend/storage/user_deletion.py)
  looks for owner or tenant metadata to find and recount objects. Check
  for uncounted copies with a synthetic owner and a second owner as a
  control. Retain execution-only expiry and require a separate disposal decision.
- **CON-04 and OPS-04.** The [queue poller](../backend/llm_gateway/jobs.py)
  can submit previously committed work outside [HTTP admission](../backend/runtime/application.py).
  Verify dispatch during drain and required-service failure with a provider
  double. Never replay potentially charged requests.
- **TST-03 and OPS-06.** [Upgrade](../backend/runtime/ownership.py) advances
  the installation file and in-memory identity. The on-disk runtime owner
  record still carries the version from lock acquisition. Check the
  [soak observer](../backend/observability/soak.py) in the first upgraded
  session, when it requires both versions to match.
- **SEC-09 and UX-02.** [Chat](../frontend/components/Chat/ChatInterface.tsx)
  sends HTTP 429 to [quotaMessage](../frontend/components/Chat/chatOperations.ts).
  The local `OWNER_BUSY` response currently gets provider throttling copy.
  Verify the distinction while retaining retry guidance and navigation.

## December 27 engineering verification

The [PR90 report](../reports/production-readiness/2026/pr90/README.md) compares baseline `2ab5866e` with the
4.6.0 changes. Its [verification record](../reports/production-readiness/2026/pr90/Verification-4.6.0.json)
distinguishes the package revision from the later test-only correction.

The full Windows run on `a8aa70ec` collected 4,889 tests. **4,869 passed,
19 skipped, one failed and zero setup or collection errors.** The run
emitted 39 warnings. Sixteen concurrent-write cases require PostgreSQL.
The other skips concern SQLite length limits, local Neo4j and Schemathesis.
Use disposable services for those checks.

The earlier run on `b700ecff` failed a readiness test when mocks leaked from
two gateway fixtures. The follow-up restores both import bindings and
requires exactly one registration call and refusal of a missing gateway.
All 56 focused cases passed. The third full run failed earlier in that case,
at [the module identity assertion](https://github.com/kherrera6219/DataLogicEngine/blob/a8aa70ec0537a9258b06f05c74416985dc6d8358/tests/unit/test_pr90_runtime.py#L269).
The package attribute and the imported module named the same file but were
different objects. The missing-registration behavior was not reached.
This result leaves the complete gate open. It does not establish a production
startup failure. The owner retained the changes in a blocked draft and
stopped retries under AGENTS.md §4.

The table reports coverage from that **failed** run. It measures executed
statements independently of the test verdict.

| Windows coverage | Covered statements | Result | Minimum |
|---|---:|---:|---:|
| `backend` | 44,350 / 53,131 | 83.47% | 80% |
| `backend/security` | 1,990 / 2,409 | 82.61% | 80% |
| `core` | 8,537 / 10,506 | 81.26% | 80% |

All 698 frontend checks and 65 Python SDK cases passed. Windows matched all
16 visual references with automatic updates disabled. Linux references are
still missing. The 537 offline algorithm cases establish execution only.
Independent quality assessment and the combined hosted coverage gate remain open.

The [static installer check](../reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json)
matched all 5,207 extracted files against the unpacked application from
`b700ecff`. It provides no evidence of installed behavior or code signing.
See the [remaining gates](../TODO.md#pr90-follow-up).

## Purpose

The November 25 Phase B verification snapshot distinguishes the merged source,
the draft audit revision, and an unpublished observer prototype:

| Scope | Result |
|---|---|
| Main `ce5255e0` | [Post-merge CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/45343727984) passed, including 3,758 Windows tests with 19 skips and the combined 80% coverage gate. [Security scan](https://github.com/kherrera6219/DataLogicEngine/actions/runs/45343727973) passed. |
| Audit implementation `71dcd9e5` | Local Windows passed 3,806 tests with 18 skips and no failures or setup/collection errors. A focused 89-test selection passed on Windows and Linux. [Hosted Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/45352535298/job/138302262311) passed 3,805 tests with 19 skips, and security passed. [Hosted Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/45352535298/job/138302262265) failed one governed-execution test, with 3,797 passed and 26 skipped. Combined coverage and Docker checks were skipped. |
| Local observer prototype | Five focused tests passed. The local working tree with the prototype passed 3,811 Windows tests, with 18 skips and no failures or setup/collection errors. The privileged Windows observer and actual product traffic have yet to be observed by the hosted workflow. |

Source and CI results leave the Phase B exit gate and installed qualification
open. The [November 25 handoff](../docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md#november-25-restart-point) records the next
diagnostic and the audit, air-gap and network observation limits.

The October 29 R-3 Windows source run passed **3,534 tests, 19 skipped,
35 warnings, zero failures/setup/collection errors**, without coverage
collection (`reports/r3-final-windows-20261029.txt`). Focused tests exercise
SQL-backed span and citation verification, tampering, ownership and source
eligibility. The test environment differed from the dependency lock, including
Authlib and cryptography; the run is not a lock-synchronized gate. A synthetic
embedded-Chroma check blocks network connections.
The SQL staging prototype remains disabled, with PostgreSQL integration,
deletion, destination, recovery, coordinated cutover and installed testing
open. These results do not qualify the earlier 4.4.6 installer or authorize
production/public release.

The October 28 PR #101 checkpoint merged at `ff2a03b0`, with post-merge CI/CD,
Deploy and Security passing. The full Windows run at runtime `00dfebd6` reports
**3,481 passed, 19 skipped, 35 warnings, zero failures/setup/collection errors**;
no coverage was collected for that local run. Syntax-preserving formatting and
54 focused ownership/ingestion/materialization/documentation checks pass later.
Raw output and syntax comparison are `reports/owner-deletion-final-windows-20261028.txt`
and `reports/owner-deletion-format-check-20261028.json`. Frontend verification at
`e25170a9` passed 521 tests and the Electron-mode build; PR #101 and main also
pass their independent frontend/packaging gates. No installed acceptance is
inferred from those source/CI results.

Additional bounded qualification covers profiled short/long RAG queries,
competing-owner filtering/deletion, retained chat/index parity and an isolated
SQL logical restore. Aggregate evidence is `reports/r3-*20261028.json`, with
methods and limitations in the current retrieval candidate note. These checks
do not qualify general search accuracy, full multi-store recovery, live index
migration, model activation, a new full-app installer or installed provider/UI
behavior. Phase A and CP19-M remain open; production/public release is NO-GO.

The October 26 owner-approved 4.4.6 repair passes the full Windows coverage
suite: **3,373 passed, 19 skipped**, zero test/setup/collection errors. The
later PR #96 test-only correction passes **3,374 Windows tests**, 19 skipped,
with zero test/setup/collection errors (no coverage collected in that run).
Independent coverage is backend **80.45%**, backend/security **80.67%**, core
**81.07%** after fixture de-duplication. All **506 frontend tests** pass; statements **89.65%**, branches
**80.36%**, functions **86.68%**, lines **91.49%**. Local and GitHub Python/NPM
audits pass without exceptions. The affected 61-test group also passes after
the fixture cleanup idempotency correction. Build and final CI evidence are
tracked in `docs/audits/CI_CHAT_REPAIR_2026-10-26.md`; installed acceptance and
production release are not established by these source results.

The following 4.4.5 and earlier checkpoints are retained historical evidence.

CP19-K is complete at 213/213 individually qualified KAs and CP19-L passed. The
preceding 4.4.5 source gate records 3,364 Python tests passed with 18 skipped,
zero setup errors, and 504 frontend tests passed. Independent Python
coverage remains recorded from an earlier checkpoint at 80.29%
`backend/`, 80.67% `backend/security/`, and 81.07% `core/`; these percentages
were not refreshed for 4.4.5. Frontend lint, typecheck, production build, and
packaged-payload checks passed for that source. At historical commit
`43fd86df...`, Deploy run `33039993475`, Security run
`33039993480`, and CI/CD run `33039993472` all pass. The later Lob-detector
finding is closed: scheduled full-history
run `32093054806`, job `95578937904`, scanned 1,298 commits and
2,632,118,047 bytes with zero verified and zero unverified secrets. Future
exact-candidate secret scans remain required.

At the later PR #91 source checkpoint, a clean sequential Windows run with
updated Python dependencies passed 3,364 tests with 18 skipped and zero setup
errors; 504 frontend tests, route/browser checks, and the frontend build pass.
GitHub's frontend and Windows packaging checks passed, but its Python dependency
security scan and `backend-test` failed on transitive `nltk==3.10.3`
(`PYSEC-2026-3740` / `CVE-2026-81726`). No suppression or waiver is in place.
PR #91 merged into `main` at `39ba7e54`, whose post-merge Security Scan
failed at the same dependency audit. The existing local 4.4.5 installer was
built before this source checkpoint; neither source tests nor a repository
merge prove installed acceptance or GO.

The post-merge Deploy Linux suite independently reported one failing
refinement-workflow test, 3,355 passed, and 26 skipped in run `36378632388`.
The replacement PR #94 Linux backend job `121691827783` passes all three tests
in that refinement module and the full suite (3,366 passed, 26 skipped).
The original failure does not reproduce with the refreshed source/lock; its
individual root cause was not isolated. Historical negative evidence remains
retained, and the exact post-merge Deploy check must still run.

PR #98 contains the **New Chat** / Live Trace session-scoping fix and passing
source regression tests. Installed verification must still cover a fresh draft's
empty trace state and restoration of the selected saved session's trace without
deleting persisted run history.

The source Trace Explorer now renders the existing canonical nested refinement
receipt as named step detail. Earlier focused trace persistence/bundle tests
passed 4/4 and the Trace Detail page passed 3/3; the current complete frontend
suite passes 504 tests, plus TypeScript/lint and production-build gates.
The reviewed 213-row KA registry and axes 14-17 replacement also passed export
freshness tests 3/3 and were published to connected Google Drive with byte-count
readback. These results do not replace packaged accessibility validation; stale
external analysis cleanup remains blocked on Google file-scoped write access.

An older unsigned 4.4.3 payload had a narrow Program Files loopback
health/readiness observation. It cannot prove the 4.4.6 artifact's install,
upgrade, repair, uninstall, retained-data lifecycle, provider chat, or other
installed acceptance. CP19-M remains partial and release-blocking.

Define how DataLogicEngine 4.4.6 is verified against specifications and validated
for intended Windows use, summarize current evidence, and keep engineering/source
results distinct from signed installed, human, independent, and long-duration
acceptance. This report is not a production approval.

## V&V principles

1. Bind every result to requirement IDs, source commit, product/schema versions,
   configuration, environment, data set, provider/model, test identity, and exact
   artifact where applicable.
2. Test normal, boundary, adversarial, failure, cancellation, restart, recovery,
   upgrade/rollback, privacy/security, accessibility, and resource behavior.
3. Prefer deterministic local fixtures for verification; use owner-controlled
   live providers and installed systems only for named validation gates.
4. Never use source tests as proof of packaged/installed behavior or a short
   observation as proof of a 24/72-hour soak.
5. Record failures and negative evidence. Retest against the corrected artifact;
   do not rewrite the failed result into a pass.
6. Independent/manual acceptance remains independent/manual.

## Verification levels

| Level | Scope | Examples |
|---|---|---|
| Static/configuration | Source, types, syntax, dependencies, secrets, policies, docs | Ruff, ESLint, TypeScript, locks, schema/docs/route verifiers, security scans |
| Unit/component | Deterministic module/control behavior | Auth, policy, evidence, provider adapter, migration, memory, UI components |
| Contract/integration | Cross-module API/data/lifecycle semantics | Route/OpenAPI/schema, gateway/SDK, stores, ingestion, simulation, MCP, diagnostics |
| Packaged | Frozen backend, Electron/NSIS payload and runtime | Payload/integrity/signature/content, portable and installer smoke |
| Installed/system | Exact signed installer on supported Windows | Lifecycle, services/providers, gateway, failure/recovery, accessibility, security |
| Operational/human | Intended use and sustained behavior | Unfamiliar-user docs walkthrough, pilot, NVDA, independent review, load/soak |

## Test domains and acceptance

| Domain | Current engineering evidence | Required retained validation |
|---|---|---|
| Runtime/trust/readiness | Factory isolation, phased startup, truthful capabilities, supervisor/lock tests | Signed collision/lifecycle/Windows protection matrix |
| Data/migration/recovery | Five-service and populated migration/backup/restore/deletion drills | Exact installed delivery, 0.1.1 upgrade, clean restore/remnant/independent review |
| Governed path/evidence/KA | Single-path, causality, evidence/confidence/convergence, retained CP18-A/CP18-B authority/runtime, CP19-A owner/consumer authority, CP19-B typed parity, CP19-C 213-pair selector/bounded acyclic DAG evidence, CP19-D typed causal L1-L10/L10-release evidence, CP19-E complete fail-closed L9/L10 safety/trace/privacy proof, CP19-F causal axes 8-11 persona/prompt/dissent proof, CP19-G one trace-accounted 12-step/one-rewrite/L6-L10 refinement proof, CP19-H Truth/data/knowledge lifecycle, CP19-I simulation/MCP/provider/security/operations/effect proof, and CP19-J principal-owned API/SDK/desktop plan/confirm/execute/cancel/evidence proof | CP19-K/L per-KA, accessibility/security, and clean-source evidence; then CP19-M installed provider traces, per-KA samples/performance/effects, corpus rows, and blinded-human acceptance |
| Providers/privacy/offline | OpenAI/Google adapters, budgets, deadlines, ledger, replay contracts | Live installed provider failure/cancel/spend/privacy matrix |
| Gateway/SDK | Native, SSE, async/cancel, scopes, SDK/compatibility tests | Signed same-host/private TLS/firewall/two-machine/load/soak |
| Knowledge/memory | Hostile parser, reconciliation, provenance, retrieval, deletion, memory trust/recovery | Populated installed restart/recovery/remnant/visual acceptance |
| Simulation | Lifecycle/budget/checkpoint/artifact/failure tests | Installed provider/restart/event/UI/artifact/result validation |
| MCP | Registration/consent/scope/process/result/containment contracts | Installed OS isolation, lifecycle, store recovery, Electron walkthrough |
| UI/accessibility | Route/control inventory, axe/keyboard workflows, truthful state contracts, and named canonical nested-refinement source rendering | Packaged trace-detail visual/scaling/contrast and manual keyboard/NVDA/user acceptance |
| Observability/support | Correlation/error taxonomy/redacted logs/diagnostics/support/soak evaluator | Installed cross-process correlation, canary/no-egress, support, 24/72-hour soak |
| Packaging/supply chain | Versions/locks/SBOM/manifests/payload/integrity/update fail-closed | Reproducibility resolution, trusted signatures, legal/scans, lifecycle/update matrix |
| Documentation/review | CP16-A-E authority plus CP16-F closure and published current KA/axis exports; stale Google Docs remain write-blocked | External stale-file archive/de-rank, signed-RC walkthroughs, exact-artifact binding, independent/professional/Microsoft acceptance, and CP17-E clean-machine walkthrough |

## Current candidate evidence

This checkpoint retains the last completed installed qualification artifact as
historical evidence and separately records the 4.4.6 clean-source engineering
build. The engineering installer is unsigned and has not been installed, run through
portable smoke, or live-provider tested.

The last installed qualification artifact, built on 2026-08-10, is 283,890,413 bytes with SHA-256
`1b7bb3202f1ac320d266f1203e12956c152040c42ba015f405ca33c2425a018e`.
Payload, installer integrity, exact lock, version, workflow-pin, and governance
gates pass. It installed per-machine, launched from Program Files, reached
`/ready` with database `ok`, runtime `ready`, and no blockers, and used the
retained app-owned data across five managed services. The post-launch log window
contained no actual 429, analytics error, traceback, or fatal event.

That installed candidate is unsigned. Prior frozen candidate hashes and the earlier
`at_rest_protection_not_ready` result remain historical negative evidence, not
the current installed result. Reproducibility, signing, exact-artifact binding,
and the retained CP19-M/system/manual/external acceptance rows remain open.

The current engineering artifact was rebuilt from clean source commit
`0f0d51d1fea7aadfb1f739c98c1b1565063b880c`. It is 350,186,546 bytes
with SHA-256
`303148bf4f559937d1a49a8cd98c353e42d36e6c2f7b96bdd13a3a5d4f9b763e`.
Its packaged-payload check passes, but it is unsigned; portable smoke, full
installer/lifecycle, and installed live-provider acceptance were not run.
Earlier 4.4.3 portable and installed observations are historical, not 4.4.6
results. No provider-corpus/human, accessibility, recovery, independent-review,
pilot, or soak evidence transfers between artifact hashes.

## Phase evidence disposition

| Phase group | Current disposition |
|---|---|
| 0-2 | Scope/trust/runtime foundations complete at source checkpoint |
| 3-4 | Internal service and data lifecycle engineering checkpoints; installed delivery/recovery gates retained |
| 5-7 | Governed path, evidence/KA, provider/privacy engineering checkpoints; installed provider/human gates retained |
| 8-11 | Gateway, knowledge/memory, simulation, MCP engineering checkpoints; installed/system gates retained |
| 12-13 | UI/accessibility and observability/support engineering checkpoints; packaged/manual/soak gates retained |
| 14 | Packaging/supply-chain engineering checkpoint; signing/legal/reproducibility/lifecycle gates retained |
| 15 | Release-candidate engineering checkpoint; CP15-A through CP15-H retained |
| 16 | CP16-A complete; product/user and engineering/assurance content checkpoints active with signed walkthrough/review gates retained |
| 17 | CP17-A through CP17-D documentation authority/lock complete; CP17-E retained |
| 18 | Closed incomplete 2026-07-25: CP18-A/CP18-B and CP18-C source batches are retained at 213 unique implementation owners, zero source gaps, and 721 KA tests; CP18-D failed and CP18-C effect/pre-existing qualification plus CP18-E-H transferred without waiver |
| 19 | Active: CP19-A through CP19-L passed; all 213 KAs are individually qualified and the clean candidate rebuilt/installed engineering subset passed; CP19-M exact signed installed acceptance remains open |
| 20 | Production launch and maintenance remain blocked by every prior release gate |

## Phase 19 KA verification method

Phase 19 requires more than registry imports or a shared parameterized shape
test. Every canonical KA must have its own named functional test that exercises
the production entry point and asserts its semantic output or authoritative
effect receipt. The manifest gate also requires a selector fixture, real owning
call path, schemas, limitations, failure behavior, trace contract, and applicable
security/performance evidence for every preserved capability.

Cross-system validation covers selector/DAG behavior, all Layer-9 and Layer-10
KAs, TruthCore/refinement, DMRF/DSQP, governed chat, retrieval/graph/memory,
ingestion, simulation, MCP, providers, gateway, and operations. API/SDK/desktop
tests cover detail, typed plan/execute/cancel/history/trace, confirmation,
effects, failure states, and accessibility. CP19-L is the clean source gate that
permits rebuilding; CP19-M repeats representative behavior against the exact
signed installed artifact and does not replace the retained CP15/16/17 gates.

Detailed evidence resides in `reports/production-readiness/2026/phase-*/` and
must be read with the active plan/TODO. A summary cannot override a failed or
missing underlying result.

## Human and independent validation

The final signed candidate requires:

- unfamiliar supported user installation/configuration/use/recovery/update/
  uninstall walkthrough using only canonical public/user/operations documents;
- unfamiliar engineer build/test/architecture/recovery walkthrough;
- packaged keyboard, scaling, contrast, visual, and manual NVDA review;
- blinded provider/model answer-quality sample with recorded disagreements;
- multi-day pilot on two clean non-development Windows machines;
- independent architecture, security/privacy, API, accessibility/usability,
  operations/recovery, licensing/supply-chain, and documentation review;
- applicable Microsoft distribution policy/certification-kit evidence without
  implying Microsoft approval before it exists.

## Performance and reliability validation

Hardware/resource budgets must be owner-ratified from installed measurements.
Test startup/readiness, representative governed requests, concurrency/queueing,
provider latency/failure, ingestion/retrieval, simulation, MCP, gateway,
backup/restore, disk-full, log/support growth, memory/handle/thread/process growth,
and recovery. Complete a 24-hour stress run and 72-hour idle/normal-use run with
bounded resources, no silent degradation, and causal incident evidence.

## Finding and retest policy

Every failure records severity, affected requirement, environment/artifact,
reproduction, actual/expected, safe evidence, owner, correction or accepted
disposition/expiration, and retest. P0/P1 and unaccepted P2 findings block
release. Dependabot alert 389 is fixed through removal and qualification of the
vulnerable SDK replacement. A result is current only for the exact commit/
artifact and configuration it names.

## Release decision

Required signed installed, manual, independent, legal/distribution,
object-store installed acceptance, reproducibility, accessibility, pilot, and
soak evidence is incomplete. Alert 389 is fixed. Production/public release is **NO-GO**.
The future release-readiness record, not this report alone, records final
approval.
