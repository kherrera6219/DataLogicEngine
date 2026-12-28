# DataLogicEngine verification and validation plan and report

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-002 |
| Title | Verification and validation plan and report |
| Document version | v1.9.1 |
| Last updated | 2026-12-27 |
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

## PR90 gateway fixture follow-up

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
