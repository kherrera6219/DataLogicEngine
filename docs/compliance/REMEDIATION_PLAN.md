# DataLogicEngine — Compliance Remediation Plan (Agent-Executed)

**Version:** 1.0.4 *(rev. — US-only market decision 2026-08-18; Phase 0 governance & ADR-0012 update, 2026-12-31; UP-2.23 dead-dependency pruning & disposition, 2026-12-31; UP-3.6 stale `config/master_orchestration_registry.yaml` ref cleanup, 2026-12-31)*
**Date:** August 17, 2026
**Original target:** `C:\software\DataLogicEngine` @ main, v4.4.4 (`release_blocked`)
**Executor:** Codex (autonomous coding agent), reviewed by Kevin Herrera
**Source findings:** `DataLogicEngine_External_Review_2026-08-16.md`, `UKG_Standards_Compliance_Blueprint_2026-08-17.md`
**Conventions:** extends `DataLogicEngine_Audit_Sprint_Plan_v2.md` (task IDs, exit gates, one-task-one-commit)
**Verification update:** the source review was refreshed at `fd24536d`, but the
2026-08-27 4.4.3 qualification subsequently completed 3,317 Windows tests with
19 skipped and zero failures or setup errors. A later 4.4.5 Windows source
run passed 3,364 tests with 18 skipped and zero setup errors, but the
post-merge Linux Deploy run independently failed one refinement-workflow test
and the Python security scan was red on `nltk==3.10.3` at that checkpoint.
CR-A0 must capture a new commit-bound baseline before CR-A1 is treated as
open work. Other findings retain their task-level verify-first requirements;
CR-E1 was found already satisfied; CR-E4 was reopened 2026-12-31 (`config/release-trust-policy.json` has `production_authorized: false` and `Setup 4.6.0.exe` is unsigned; `HD-5` resolved to Azure Trusted Signing + Sigstore `cosign`).

**October 26 checkpoint:** owner-approved 4.4.6 maintenance passes 3,373 Windows
tests (19 skipped; zero test/setup/collection errors), all 506 frontend tests,
and local/GitHub Python/NPM security scans without exceptions. LlamaIndex/NLTK
are removed. Exact build/CI evidence is in
`docs/audits/CI_CHAT_REPAIR_2026-10-26.md`. This does not disposition Phase A or
replace CR-A0's required commit-bound remediation baseline.

**November 16 owner sequencing decision:** Kevin authorized Phase B to proceed
while Phase A remains open. This is an exception to the Phase A prerequisite for
executing Phase B, not a disposition of Phase A or a relaxation of either phase's
exit gates. The required Windows status check on `main` and formal Phase A
disposition remain open. Other phase dependencies and human gates are unchanged.

**November 25 restart:** Main includes the connector and CI repair and the
experimental loopback model restriction. The current audit work is in draft
PR #116, with a Linux failure at implementation commit `71dcd9e5`.
See the [November 25 handoff](../../docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md#november-25-restart-point) before
continuing. Phase A disposition and the Phase B exit gate remain open.

**December 31 Phase 0 governance update:** Kevin Herrera resolved `HD-1`
(`governance_score`, approved 2026-12-12), `HD-4` (Windows CNG FIPS mode),
`HD-5` (Azure Trusted Signing OIDC + Sigstore cosign; `production_authorized`
gated on Azure account enrollment), `HD-6` (private external held-out dataset
at `C:\Users\kevin\.datalogicengine-evals\heldout_v1\` plus deterministic CI
fixture profile), and `HD-8` (retire tests only for zero-caller dead modules
after migrating unique assertions with zero net coverage loss).
[ADR-0012](../adr/ADR-0012-cloud-byok-only-generative-boundary.md) locks
`G-GEN=B0` (Cloud-BYOK-only) and defers `CR-B4` local Ollama/vLLM/LM Studio
runtimes out of scope for this release track (rescoping egress-disabled proof
to loopback mock tests). `CR-E4` remains **OPEN** (`config/release-trust-policy.json`
has `production_authorized: false` and `Setup 4.6.0.exe` is unsigned). `CR-C3`
premise is corrected to **SHA-256** matching `backend/security/audit_logger.py`.

**December 19 status:** No CR item closed since December 13. The model
selector added Anthropic under the CR-B egress guard, so the CR-B4/CR-B5
proof must also cover `api.anthropic.com` and provider-hosted web search.
See the [December 19 restart point](../../HANDOFF.md#december-19-restart-point).

**December 13 status:** Phase C (CR-C1 to CR-C4) merged in PR #119.
CR-D1/CR-D2 merged in PRs #127 and #130: the score is `governance_score`, and
high-stakes requests that are unmeasured or below 0.995 are blocked. CR-D3 to
CR-D6 and the Phase B proof tasks remain open.

**December 12 Phase D checkpoint:** Kevin named the score `governance_score`.
A verify-first pass over CR-D1 to CR-D6 found that the live score is
`backend/governed_execution/quality.py`, not the unreferenced legacy
`confidence_calculator.py`, and that a not-measured score still passes the
0.995 high-stakes gate. See the
[Phase D checkpoint](#december-12-phase-d-verify-first-checkpoint).

**Assumption stated in the open:** this program remains a separate gate to
unblocking the current 4.4.6 release. The original v4.4.4 target above is
historical plan provenance, not a statement that the product is still at
v4.4.4. Phase 19 established substantial pipeline wiring evidence,
but CP19-M installed/provider/signing acceptance remains independently open.
The CR task IDs are namespaced to avoid collision with the release program.

---

## 0. How this plan is built for an agent rather than a person

A plan written for a human can say "clean up the simulation tree" and rely on judgment. A plan written for Codex cannot. Four properties are enforced throughout:

**Every task ends in a command, not an opinion.** Each exit gate is a shell command with a pass/fail exit code. The agent never decides whether its work is done; the gate decides. Where a gate cannot be fully automated, the task is explicitly marked `HUMAN-GATE` and the agent must stop.

**Every task is self-contained.** Each work order restates its own context, so it can run in a fresh agent session with no memory of prior tasks. Task IDs carry their dependencies explicitly.

**Every task declares its blast radius.** `ALLOWED PATHS` lists what may be modified. Anything outside is out of bounds; the agent must stop and report rather than widen scope. This is the single most important control in an agent plan — scope creep is the dominant failure mode.

**Discovery precedes modification.** The findings below were observed on August 16, 2026 against commit `d24273ff`. The original review tree had 91 uncommitted changes; the current tree has moved. Every task therefore begins with a verification step that confirms the finding still exists before acting on it. **If a task's premise no longer holds, the agent records that and closes the task — it does not invent adjacent work.**

### 0.1 The anti-patterns this codebase already has, which the agent must not reproduce

This matters more than any individual task. The repository's characteristic failure mode is **silent degradation dressed up as intent**, and it appears in at least three forms:

```python
except Exception:
    return 0.5                    # a failure and a moderate-confidence answer are now indistinguishable

try:
    from backend.knowledge_algorithm.axis_mapper import AxisMapper   # inversion:ok
except Exception as e:
    self.axis_mapper = None       # permanently None; downstream silently no-ops

# inversion:ok                    # an inline assertion of safety with no evidence behind it
```

An LLM fixing a failing import will reach for exactly these patterns, because they make the error go away. **They are forbidden in this plan.**

Hard rules for every task:

1. **Never add a bare `except Exception` that returns a default value.** If a subsystem fails, the failure propagates or is returned as an explicit error object. A caller must always be able to distinguish "this failed" from "this succeeded with a low score."
2. **Never add a `# inversion:ok`, `# type: ignore`, `# noqa`, or equivalent suppression** without a same-line reference to a task ID in this plan and a test that proves the suppressed condition is safe.
3. **Never set an attribute to `None` on import failure.** Either the import succeeds, or construction fails loudly.
4. **Never mark documentation as describing an implemented capability that you have not executed.** The gap between `UKG_Enterprise_Standards_Assessment.docx` and reality is the root cause of this entire plan.
5. **Never delete or weaken a test to make a gate pass.** If a test is wrong, that is a `HUMAN-GATE`.
6. **No behavior changes in refactor tasks.** If a fix requires changing business logic, stop and flag it.

### 0.2 Commit and branch discipline

- One task = one commit = one conventional-commit message prefixed with the task ID: `fix(test): [CR-A1] dispose engine in conftest teardown`
- One phase = one branch: `remediation/phase-a`, `remediation/phase-b`, …
- Never force-push. Never rebase a branch that has been pushed.
- If a gate fails after three attempts, stop, revert the working tree to the last green commit, and report. Do not keep trying variations.

### 0.3 Sizing

Estimates are in **agent sessions** (one focused Codex run ending at a gate), not human hours. Wall-clock is dominated by Kevin's review between tasks, not by generation.

---

## 1. Phase ordering and owner-approved exception

```
Phase A  Trustworthy test harness      ← OPEN; Phase B sequencing excepted
   │
   ├──▶ Phase B  Egress proof              (highest product value)
   ├──▶ Phase C  Local API hardening       (depends on A2 Windows CI)
   ├──▶ Phase D  Truth in claims           (independent of B/C)
   │
   └──▶ Phase E  Supply chain              (depends on A only)
            │
            └──▶ Phase F  Measurement       (depends on A; benefits from D1)
                     │
                     └──▶ Phase G  Documentation artifacts (depends on B, C, D, E, F)
```

**Phase A remains a prerequisite except for the owner-authorized Phase B sequencing exception above.** The review baseline reported forty Windows setup errors; subsequent Windows evidence does not reproduce that historical finding. CR-A0 and CR-A3 evidence is recorded under `reports/remediation/`; Phase A remains open pending the required check and owner disposition.

Phases B, C, D, and E are mutually independent once A is green and may be run concurrently in separate worktrees. Phase G is last because it documents what the others built; writing it earlier guarantees it documents intent rather than fact.

**Three exceptions may run in parallel with Phase A.** CR-D6 (retire or re-header the January assessment), CR-G1 (CVD policy + `security.txt`), and CR-G12 (Section 508 conformance report) touch no code and gate on no test.

**Decision HD-3 is resolved: the product is not being placed on the EU market.** That closes CR-G2 in its original form — there is no EU Cyber Resilience Act obligation, no September 11 reporting date, and no ENISA/CSIRT notification duty. CR-G2 is **replaced** by a US incident reporting runbook (DFARS 252.204-7012, CIRCIA when final, and customer contractual windows), and CR-G1 drops from urgent to routine — a published CVD process is still expected in federal procurement and still costs two pages.

**The consequence worth stating explicitly: this program now has no external deadline.** Every task below is justified by a buyer asking a question, not by a regulator setting a date. That is a weaker forcing function and a better reason — sequence by which deal you are chasing.

---

## PHASE A — Make the test harness trustworthy

**Blocks:** later phases except Phase B execution under the November 16 owner sequencing decision.
**Branch:** `remediation/phase-a`
**Sessions:** 3–5

### CR-A0 · Capture the verified baseline

**Depends on:** nothing
**Allowed paths:** `reports/remediation/` (new files only)

Nothing in this plan can be measured against an unknown starting point, and the tree has 91 uncommitted changes as of the review.

**Steps**

1. Report the working tree state — `git status --porcelain` and `git rev-parse HEAD`. **Do not commit or discard uncommitted changes.** Record them and stop for Kevin if the diff is non-trivial (`HUMAN-GATE`).
2. Run the full suite on Windows and capture verbatim output:
   `python -m pytest tests/ --no-cov -q --tb=no -rEf > reports/remediation/baseline_pytest.txt 2>&1`
3. Record the summary line, and separately enumerate every test that reports `ERROR` (setup failures) versus `FAILED`.
4. Capture `ruff check . --statistics`, `mypy backend/ sdk/ 2>&1 | tail -5`, and the first-party line counts.
5. Write `reports/remediation/BASELINE.md` with all of the above plus the commit SHA and timestamp.

**Exit gate**

```bash
test -f reports/remediation/BASELINE.md && \
test -f reports/remediation/baseline_pytest.txt && \
grep -qE "(error|passed)" reports/remediation/baseline_pytest.txt
```

**Non-goals:** fixing anything. This task only observes.

---

### CR-A1 · Fix the conftest database lock (the highest-value single change in this plan)

**Depends on:** CR-A0
**Allowed paths:** `tests/conftest.py`, `tests/**/conftest.py`
**Sessions:** 1

**Finding to verify first.** The review reported at `tests/conftest.py:150` that the fixture called `TEST_DB_PATH.unlink()` on a shared repo-root file `test_suite.sqlite3` while an engine remained open, producing `PermissionError: [WinError 32]`. The current full Windows run does not reproduce that result. Run the premise check before changing anything; if it remains absent, record and close the task rather than applying the historical proposed fix.

Confirm the mechanism before changing anything:

```bash
python -m pytest tests/ --no-cov -q --tb=line 2>&1 | grep -c "WinError 32"
```

**Required fix — both halves, not one**

1. **Dispose the engine in fixture teardown.** Find every place a SQLAlchemy `Engine` or `Session` is created in test fixtures and ensure `engine.dispose()` runs in teardown, including on the exception path (`try/finally` or a yield-fixture with teardown after the yield).
2. **Give each test a unique database path.** Replace the shared repo-root `test_suite.sqlite3` with a per-test path under pytest's `tmp_path`/`tmp_path_factory`. A shared file at the repo root is the root cause; disposing the engine alone treats the symptom and will regress.

**Explicitly forbidden:** retry loops around `unlink()`; `ignore_errors=True`; wrapping the unlink in `try/except PermissionError: pass`; `os.remove` with a sleep. Each of these makes the error message disappear while leaving tests sharing state.

**Exit gate**

```bash
python -m pytest tests/ --no-cov -q --tb=short -rE 2>&1 | tee reports/remediation/a1_pytest.txt
# Gate: zero lines matching "^ERROR" and zero "WinError 32"
! grep -qE "^ERROR" reports/remediation/a1_pytest.txt && \
! grep -q "WinError 32" reports/remediation/a1_pytest.txt
```

Collected-test count must be greater than or equal to the CR-A0 baseline (3,126 as reviewed). A gate that passes by collecting fewer tests is a failed gate.

---

### CR-A2 · Windows CI that fails the build on errors

**Depends on:** CR-A1
**Allowed paths:** `.github/workflows/`, `pyproject.toml` (pytest config only)
**Sessions:** 1

The security suite is green on the platform you do not ship to and unexecuted on the one you do. Fix the asymmetry structurally so it cannot recur.

**Steps**

1. Add a workflow running the full suite on `windows-latest` against the supported Python versions.
2. **The job must fail on collection errors, not only on test failures.** Add `-rEf` and assert on the summary; do not rely on pytest's exit code alone to distinguish the two.
3. Add `--strict-markers` and `filterwarnings = ["error::pytest.PytestUnraisableExceptionWarning"]` so undisposed resources surface as failures rather than warnings — this is what makes CR-A1 permanent.
4. Keep the Linux job. The point is parity, not replacement.
5. Add a required-status-check note to `docs/` for Kevin to enable in branch protection (`HUMAN-GATE` — repository settings are not the agent's to change).

**Exit gate**

```bash
python -c "import yaml,glob,sys; [yaml.safe_load(open(f)) for f in glob.glob('.github/workflows/*.yml')]" && \
grep -rq "windows-latest" .github/workflows/ && \
grep -rq -- "-rE" .github/workflows/
```

---

### CR-A3 · Triage and green the 40 previously-unexecuted tests

**Depends on:** CR-A1, CR-A2
**Allowed paths:** `tests/`, plus any source file a genuine test failure proves is broken — **but source changes require a separate commit and an explicit note in the task report**
**Sessions:** 1–2

The review baseline said these 40 tests had not run on Windows. They were part of the successful 2026-08-20 full Windows collection, but CR-A0/CR-A3 still require individual recorded dispositions against the new commit-bound baseline.

The affected files, per the review:

- `tests/security/test_phase1_anonymous_mutations.py` — anonymous mutation denial across 18 endpoints including `/api/v1/truth/gate/evaluate` and `/graphql`
- `tests/security/test_session_security.py` — CSRF enforcement, untrusted-origin blocking, desktop-auth precedence
- `tests/security/test_phase1_secret_boundaries.py` — `test_provider_credentials_use_dpapi_at_rest`
- `tests/security/test_phase1_public_error_sentinels.py` — error normalization / information disclosure
- `TestGDPRDataExport` — GDPR data export
- the `test_fuzz_ukg_knowledge` fuzz series

**Steps**

1. Run each file individually and record pass/fail.
2. For each failure, determine whether the **test** is wrong or the **code** is wrong. Write the determination down with the evidence.
3. Fix code defects. **Do not modify a test to make it pass** unless you can demonstrate the test asserts something incorrect — and that is a `HUMAN-GATE`.
4. Report the count of genuine security defects found. This number goes in `reports/remediation/A3_TRIAGE.md` and is the honest measure of what the Windows gap was hiding.

**Exit gate**

```bash
python -m pytest tests/security/test_phase1_anonymous_mutations.py \
  tests/security/test_session_security.py \
  tests/security/test_phase1_secret_boundaries.py \
  tests/security/test_phase1_public_error_sentinels.py --no-cov -q 2>&1 | tail -3
# Gate: all pass, zero errors, and reports/remediation/A3_TRIAGE.md exists
```

**PHASE A EXIT GATE.** Full suite green on Windows CI with zero collection errors; collected count ≥ baseline; `A3_TRIAGE.md` written. Phase B may proceed under the November 16 owner sequencing exception; Phase A remains open.

---

## PHASE B — Prove the egress claim

**Why this phase exists.** DataLogicEngine's compliance position rests on an enforceable boundary around owner-configured model endpoints and explicitly enabled connectors. Converting that boundary from an unproved claim into an enforced, tested, logged property is among the highest-value engineering work available: it supports US buyer security and privacy reviews, including HIPAA risk analysis where applicable and NIST 800-53 SC-7 and AC-4 for a customer's ATO. EU AI Act and GDPR obligations are out of scope under the recorded US-only market decision. Include packaged-renderer URL loads, such as the existing CSP `img-src https:` allowance, in discovery; this document does not approve that destination.

**Depends on:** Phase A complete for formal program disposition; execution may proceed under the November 16 owner sequencing exception.
**Branch:** `remediation/phase-b`
**Sessions:** 5–7

### CR-B0 · Map every outbound call site

**Allowed paths:** `reports/remediation/` (new files only)

Discovery only — no code changes.

Enumerate every place the process can open a network connection: direct `requests`/`httpx`/`aiohttp`/`urllib` calls, LLM provider SDKs (`openai`, `anthropic`, `google-generativeai`, Azure), MCP client transports, telemetry or update checks, package-manager or model-download calls at runtime, and anything in `scripts/` that runs in production.

Produce `reports/remediation/EGRESS_INVENTORY.md`: file, line, library, destination (literal or config-derived), and whether it executes on the governed request path.

**Exit gate:** `EGRESS_INVENTORY.md` exists and lists at least every module importing an HTTP client. Cross-check with:

```bash
grep -rEn "requests\.|httpx\.|aiohttp|urllib\.request|socket\.(create_connection|connect)" backend/ core/ sdk/ --include="*.py" | wc -l
```

The inventory's call-site count must be ≥ this number. **If any call site targets a destination other than a configured model endpoint or an MCP server, stop and report it as a finding** — it contradicts the product's central compliance claim and Kevin needs to know before anything is built on top of it.

---

### CR-B1 · Single egress chokepoint with a default-deny allowlist

**Depends on:** CR-B0
**Allowed paths:** `core/security/egress_guard.py`, the call sites the inventory identified, `core/mcp/process_containment.py`, `core/mcp/isolated_process.py`, `backend/routes/mcp_routes.py`, `tests/security/`, `tests/mcp/`, `tests/phase_g/`, `tests/fixtures/`, the Phase B plan and task definitions, and `HANDOFF.md`.
**Sessions:** 2

**Design requirements**

- One module through which all outbound HTTP must pass. Default deny. An empty allowlist means zero egress, not unrestricted egress — this inversion is a common and catastrophic default.
- Allowlist entries are host-based and configured explicitly. Wildcards are permitted only at the leftmost label and must be logged as such.
- A denied connection raises a typed, explicit exception. **It does not return `None`, an empty response, or a degraded result** (see §0.1).
- The guard is enforced at the lowest practical layer — a custom transport or session factory — so that a new call site added later is denied by default rather than silently permitted. If a developer can bypass the guard by importing `requests` directly, the guard is decorative. Add a lint rule or import hook that makes direct imports fail.
- Configuration is explicit and inspectable at runtime via an API endpoint or CLI command, so a customer's security team can read the effective allowlist without reading source.

**Non-goals:** proxy support, TLS interception, per-request policy engines. Keep it small enough to be obviously correct.

**Exit gate**

```bash
python -m pytest tests/security/test_egress_guard.py --no-cov -q && \
python -m pytest tests/ --no-cov -q 2>&1 | tail -2   # no regression
```

New tests must cover: allowed host succeeds; denied host raises the typed exception; empty allowlist denies everything; the exception is not swallowed anywhere on the governed path.

---

### CR-B2 · Route every call site through the guard

**Depends on:** CR-B1
**Allowed paths:** call sites from `EGRESS_INVENTORY.md`, `core/security/egress_guard.py`, `core/mcp/process_containment.py`, `core/mcp/isolated_process.py`, `backend/routes/mcp_routes.py`, `app.py` for access-journal recovery and database boundary enforcement, `tests/security/`, `tests/mcp/`, `tests/phase_g/`, `tests/unit/test_runtime_lifecycle.py`, `tests/fixtures/`, the Python SDK package and its tests, `.github/workflows/ci.yml` for the owner-approved cross-platform coverage gate, `scripts/verify_document_replacement_closure.py` and `tests/unit/test_documentation_authority.py` for the owner-approved Windows Git environment repair, `scripts/gateway_failure_diagnostics.py` and `tests/unit/test_gateway_failure_diagnostics.py` for bounded CI failure diagnostics, the Phase B plan and task definitions, and `HANDOFF.md`.
**Sessions:** 1–2

Migrate each inventoried call site to the guarded transport. Include MCP client transports — **each MCP server is a second egress path, and an unguarded one silently falsifies the product's one-outbound-flow claim.**

**Owner-authorized connector scope, 2026-11-16.** The owner directed autonomous completion of Phase B and authorized connector-specific Windows permission grants to approved files and folders. The additional paths above permit implementing and testing child-process network isolation, passing the actual approved scopes to containment, and preserving existing connector tests and cleanup guarantees. Grants must be limited to the connector identity and approved access, removed on shutdown, and recovered after interruption. This does not establish isolation, relax the exit gates, or authorize a new network destination.

**Legacy database finding, 2026-11-16.** A nonproduction legacy app could construct an SQLAlchemy engine for a non-loopback `DATABASE_URL`; a configuration-only check demonstrated the accepted host without connecting. Managed production requires the supervised local data plane. CR-B2 includes enforcing and testing the local database boundary for the legacy path as well.

**Owner-approved CI coverage scope, 2026-11-22.** Kevin authorized updating the CI workflow to combine the complete Windows and Linux coverage reports. Both suites must pass, the full measured source remains in the denominator, and the existing 80% threshold remains unchanged. This does not disposition the connector ACL failures or any Phase B gate.

**Owner-approved incompatible-ACL handling, 2026-11-22.** Kevin authorized refusing connector paths whose existing permissions cannot be updated without rewriting unrelated Windows access rules. Preserve successful access and cleanup tests for compatible paths, and add explicit tests proving incompatible paths are rejected without modification. Kevin also approved HTTP 409 for this specific connector-start refusal, retaining the existing response fields. A rejection must be visible to the caller; it is not evidence that every customer folder is supported.

**Owner-approved local Git check repair, 2026-11-23.** Kevin authorized updating the document replacement verifier and its tests after two full local Windows suites failed when empty Git configuration environment values were lost after an environment reset. GitHub's Windows suite passed. Preserve the effective Git configuration when invoking Git and test the empty-value case without weakening the document evidence check.

**Post-merge Windows failure, 2026-11-23.** The owner directed autonomous
completion and authorized proceeding past blockers. After PR #114 passed its
checks and merged, the Windows suite on main failed two retrieval/gateway
tests; both pass locally. The diagnostic plugin and its tests may be updated to
report bounded failure status and codes without exposing input or changing test
results. This instrumentation is not a fix or a waiver of the failed check.

**Owner-approved gate correction, 2026-11-16.** The installed application and the separately distributed SDK are different processes. The SDK wheel packages only `ukg_sdk`, so it cannot import the application's `core` module. Scan the installed backend and core for direct HTTP-client imports, and separately test the SDK's own client-to-DataLogicEngine boundary. Do not exclude any installed application path or relax the MCP, air-gap, audit, or full-suite requirements. Keep the SDK's existing tests. The SDK gate must verify its built wheel works without the application package, its owned clients contact only the explicitly configured API origin, and redirects and environment proxies cannot change that destination. If an SDK caller supplies its own HTTP client, document and test that its transport is controlled by that caller; do not claim the SDK enforces a policy over an injected transport.

**Exit gate**

```bash
# Installed application: no direct HTTP client imports outside the guard.
! grep -rEn "^[[:space:]]*(import requests|import httpx|from requests|from httpx|import aiohttp|from aiohttp)" \
  backend/ core/ --include="*.py" | grep -v "core/security/egress_guard.py"
# Separate SDK boundary and standalone wheel; these tests must exist and pass.
(cd sdk/UKG_Python_SDK && python -m pytest tests/ --no-cov -q --tb=short -rE && python tools/verify_standalone_wheel.py)
python -m pytest tests/ --no-cov -q --tb=short -rE
```

---

### CR-B3 · Egress events into the hash-chained audit log

**Depends on:** CR-B2
**Allowed paths:** `core/security/egress_guard.py`, `backend/security/audit_logger.py`, `backend/security/egress_audit_context.py`, `backend/llm_gateway/providers/`, `app.py`, `tests/security/`, the Phase B plan and task definitions, and `HANDOFF.md`.
**Sessions:** 1

The owner authorized autonomous Phase B completion and proceeding past
blocking sequencing and scope restrictions on 2026-11-23. Audit-chain recovery
can therefore proceed while CR-B2 remains open; its tests and the actual audit
and egress exit gates are not waived.

Partial source work verifies the daily immutable replica before appending and
serializes cooperating writers across threads and processes. The append method
reports integrity and write failures explicitly. It rereads the daily chain on
each append, so growth and throughput need qualification. The legacy
`log_audit_event` method still catches replica failures and the replica is
optional; neither this work nor the recovery tests integrate or qualify egress
events. CR-B3 remains open.

The candidate also has a strict metadata-only egress-event writer. It requires
an enabled replica, validates its host, byte counts, decision and correlation
ID, and propagates replica errors. With `DLE_EXPERIMENTAL_EGRESS_AUDIT=true`,
the application enables its owned replica and the OpenAI and Google adapters
bind the current correlation ID to the HTTPX audit sink. Tests cover real local
mock model requests and a governed request. Counts are body bytes presented to
or consumed from the transport, not network wire bytes. Other transport types,
unclosed streams, interrupted processes, policy rejection during provider
construction, and the legacy API's error handling remain unqualified. A write
failure after a request is sent is reported but cannot undo that request. This
does not close CR-B3.

Every outbound attempt — allowed or denied — becomes an audit event: timestamp, destination host, byte count out, byte count in, allow/deny, and the correlation ID of the governed request that caused it. **Content is never logged**; this is the metadata record that lets a customer verify the egress claim without exposing what was sent.

This converts "trust us" into "verify us," which is the product's own thesis applied to itself.

**Exit gate**

```bash
python -m pytest tests/security/test_egress_audit.py --no-cov -q
```

Tests must prove: an allowed call produces exactly one audit event; a denied call produces exactly one audit event with `result=deny`; no prompt or response body appears in any audit record.

**Scope decision, 2026-12-10 (owner-delegated).** Loopback-only clients
for the application's own local services (database, object store, vector
store, tracking) are not egress and are not audited per attempt: they cannot
leave the host, and the guard already refuses any non-loopback target for them
with `EgressDenied`. Auditing them would bury real egress in local traffic.
Egress audit covers clients that can reach a non-loopback origin, which today
are the model HTTP clients. An allowed attempt is one `egress` event that
references its `egress_start` journal record; a denied attempt is one `egress`
event with `status=deny` and no start record.

**Status, 2026-12-10.** `tests/security/test_egress_audit.py` now exists and
passes locally on Windows: real OpenAI and Google adapters against a local mock
model, an air-gap policy rejection, and a request outside the allowlist, with
every file the audit logger wrote scanned for prompt, response and API-key
text. Auditing remains opt-in (`DLE_EXPERIMENTAL_EGRESS_AUDIT`); making it the
default, abrupt-termination recovery on the installed product, and hosted CI on
this commit remain open, so CR-B3 is not closed.

---

### CR-B4 · Air-gap mode *(deferred per ADR-0012; loopback mock proof only)*

> **ADR-0012 decision (2026-12-31):** Under
> [ADR-0012](../adr/ADR-0012-cloud-byok-only-generative-boundary.md),
> **`G-GEN=B0` (Cloud-BYOK-only: OpenAI, Google Gemini, Anthropic Claude +
> provider-hosted web search)** is locked as the authoritative generative
> boundary. Support for local generative model servers (Ollama, vLLM, LM
> Studio, or customer-hosted OpenAI-compatible services) is **deferred out of
> scope for this release track**. The egress-disabled proof below is rescoped
> to loopback mock tests (`tests/security/test_airgap_mode.py`).

**Depends on:** CR-B1
**Allowed paths:** config module, `core/security/egress_guard.py`, `backend/llm_gateway/active_model.py`, `backend/llm_gateway/gateway.py`, `backend/llm_gateway/providers/google.py`, `backend/dsqp/dsqp_answer_generator.py`, docs, `tests/security/`, `HANDOFF.md`
**Sessions:** 1

A single explicit setting that disables all egress and requires a locally-reachable model endpoint (Ollama, vLLM, LM Studio, or a customer-hosted OpenAI-compatible service). In this mode the product must be fully functional against a local model, and any code path that would require a remote call must fail with a clear, actionable error rather than degrade.

The owner directed autonomous completion and authorized proceeding past
blocking scope restrictions on 2026-11-23. The two optional model-call files
above are included so that a policy denial cannot be converted into a silent
fallback. The experimental loopback-only model restriction is partial evidence:
it does not establish system-wide air-gap operation or the Phase B exit gate.
`DLE_EXPERIMENTAL_AIR_GAP=true` restricts guarded model origins to loopback IP
literals and denies invalid setting values; an existing remote policy is checked
again when used. A source test exercises one governed request against a local
mock model, with provider selection supplied by the fixture. Network observation,
all other egress paths, installed operation, and complete policy-denial handling
remain to be verified. The experimental setting is not a deployment claim.
Configuration-only review on 2026-11-23 found that the optional active-model
call dropped a saved provider endpoint and the Google gateway adapter did not
pass one through. No network request was made by that review. The owner
authorized autonomous remediation; preserve the existing public resolver tuple
while passing the selected saved endpoint to the corresponding guarded client.

This is the strongest single compliance feature the product has: it removes the HIPAA Business Associate question, the EU transfer question, and the federal data-egress objection in one move.

**Exit gate**

```bash
python -m pytest tests/security/test_airgap_mode.py --no-cov -q
```

Tests must prove a full governed request completes end-to-end with air-gap enabled and a local mock model, with the guard's allowlist empty for all non-loopback hosts.

---

### CR-B5 · CI egress test — the renewable evidence artifact

**Depends on:** CR-B2, CR-B4
**Allowed paths:** `.github/workflows/`, `tests/security/`, the Phase B plan and task definitions, and `HANDOFF.md`.
**Sessions:** 1–2

The owner authorized proceeding past Phase B sequencing restrictions on
2026-11-23. A Windows-only feasibility workflow tests whether system audit
events can observe two synthetic loopback connections, one from a parent and
one from a child. It is not a product egress test or attestation. The local
account could not read the system audit policy or Packet Monitor driver due to
missing privileges; the feasibility workflow uses an isolated hosted runner.
The prototype workflow and its tests are local to the checkout, and the
privileged runner portion has yet to run. The CR-B5 dependencies and exit
gate remain open until product-wide observation and the renewable attestation
are demonstrated.

This is the task that turns the egress claim into an artifact you can hand a customer's security team.

**Steps**

1. Add a CI job that runs the full governed execution path under network observation: a deny-all environment with a single logging proxy, or an equivalent socket-level recorder.
2. Assert that the set of contacted hosts is exactly the configured model endpoint — **no other host, including telemetry, analytics, package registries, crash reporters, or font/CDN fetches.**
3. Emit the observed host list as a dated build artifact (`reports/egress/egress-attestation-<sha>.json`). Dated, renewable, reproducible evidence is the strongest kind in any framework.
4. Fail the build on any unexpected host.

**Exit gate**

```bash
grep -rq "egress" .github/workflows/ && \
python -m pytest tests/security/test_egress_ci_harness.py --no-cov -q && \
test -f reports/egress/README.md
```

---

### CR-B6 · Publish the effective egress configuration

**Depends on:** CR-B3
**Allowed paths:** API layer, CLI, docs
**Sessions:** 1

Expose a read-only endpoint and CLI command that print the effective allowlist, air-gap state, and configured model endpoint. A customer's assessor must be able to verify the product's boundary claim on a running instance without reading source or trusting documentation.

**Exit gate:** endpoint returns the effective configuration; test asserts it reflects a runtime config change; no secrets (API keys, tokens) appear in the output.

**Status, 2026-12-10.** Source implementation added:
`GET /api/v1/admin/gateway/egress-configuration` (owner only) and the
`--print-egress-configuration` backend option report allowed model origins,
configured model endpoints, and the air-gap and egress-audit states.
`tests/security/test_egress_configuration.py` covers owner-only access, a
runtime configuration change, secret-free output including credential-bearing
endpoint URLs, fail-closed database errors, and agreement with the policy the
real provider adapters construct. The CLI needs a reachable local database and
fails with status 2 otherwise. Scope is model HTTP clients; MCP connectors and
loopback services are not represented. Hosted Windows CI and installed
verification remain open, so CR-B6 is not closed.

**PHASE B EXIT GATE.** CI egress job green and producing a dated attestation artifact; air-gap mode proven end-to-end; egress events in the audit chain; zero unguarded HTTP clients in first-party code.

---

## PHASE C — Harden the local API

**Why this phase exists.** With no cloud service, the local API to the client software is the entire remotely-reachable attack surface. It runs with the user's privileges on a workstation, server, or VM. The tests that cover it are exactly the ones Phase A resurrected.

**Depends on:** Phase A complete
**Branch:** `remediation/phase-c`
**Sessions:** 3–4

### CR-C1 · Verify and enforce loopback-default binding

**Allowed paths:** server startup/config modules, docs
**Sessions:** 1

Determine the default bind address. If it is anything other than loopback, that is a finding and must be changed.

Requirements: loopback by default; binding to `0.0.0.0` or a routable interface requires an explicit configuration value, logs a prominent warning at startup, and is documented in the hardening guide with the controls an operator must add. This is the most common finding in on-prem software penetration tests and it is trivially preventable.

**Exit gate**

```bash
python -m pytest tests/security/test_bind_address.py --no-cov -q
```

Tests must prove: default config binds loopback only; the non-loopback path requires the explicit flag; the warning is emitted.

**Status, 2026-12-10 (premise differs from the plan).** The packaged listener
is stricter than this task asks. `resolve_loopback_listener_host` refuses every
non-loopback host and the `private_windows_gateway` profile outright; there is
no opt-in flag, so there is no warning path to emit. Every `.run(host=...)` in
`main.py`, `app.py`, `wsgi.py`, and `scripts/run_ukg_server.py` goes through
that policy. `tests/security/test_bind_address.py` (14 tests) proves the
loopback default, fail-closed refusal of `0.0.0.0`, routable and unknown
profiles, and that `backend.spec` packages `main.py`. The data plane's
127.0.0.1-only publishing is covered by `tests/unit/test_podman_data_plane.py`.
Adding a non-loopback opt-in would widen the product boundary, so it was not
added. Finding, not fixed (outside the packaged path): legacy files still bind
`0.0.0.0` through gunicorn or Flask: `Dockerfile.cloud`, `backend/Dockerfile`,
`deploy/azure/startup.sh`, `scripts/*.sh`, `scripts/run_ukg.py`, and
`scripts/demos/`. They are not shipped by the installer; retiring them is a
Kevin decision.

---

### CR-C2 · Authenticate every request, including from localhost

**Depends on:** CR-C1, CR-A3
**Allowed paths:** API middleware/auth modules
**Sessions:** 1–2

Localhost is not a trust boundary. On a multi-user server, a Citrix/RDS host, or a VM running other workloads, any local process can reach a loopback listener.

Verify — and fix if needed — that every endpoint requires authentication, that CSRF and origin checks are enforced on anything browser-reachable, that no endpoint permits anonymous mutation, and that errors are normalized so internal state does not leak.

The tests for all four already exist. Phase A made them run. This task closes whatever they now reveal.

**Exit gate**

```bash
python -m pytest tests/security/test_phase1_anonymous_mutations.py \
  tests/security/test_session_security.py \
  tests/security/test_phase1_public_error_sentinels.py --no-cov -q
```

**Status, 2026-12-10.** The exit gate passes on Windows (27 tests) with no
source change: every mutation route refuses anonymous callers, CSRF and
untrusted-origin checks hold, and public errors are normalized. The gate did
not cover reads, so `tests/security/test_anonymous_read_allowlist.py` now
requests every live GET route without a session. Only seven endpoints answer:
`/live`, `/health`, `/ready`, `/api/v1/health`, `/api/v1/ka/health`,
`/api/v1/auth/check`, and `/api/v1/auth/csrf-token`. Each is a probe or a
sign-in prerequisite with its reason recorded, and none discloses secrets,
tracebacks, or paths. Any new public read route now fails that test until it
is added to the allowlist deliberately.

---

### CR-C3 · Verify the audit chain on read, not just on write

**Depends on:** CR-A1
**Allowed paths:** `backend/security/audit_logger.py`, `backend/truth_engine/truth_memory/`
**Sessions:** 1

The SHA-256 hash chain is written (per-record `hashlib.sha256` and optional HMAC-SHA-256 replica chain in `backend/security/audit_logger.py`; no SHA-512). Confirm that production code **verifies** it when reading, and that verification failure surfaces as a loud, explicit error.

An unverified chain is a data structure, not a control — and it is the control that carries EU AI Act Art. 12, NIST 800-53 AU-9, HIPAA §164.312(b), and SEC 17a-4 WORM-equivalence simultaneously.

Add a verification API/CLI so a customer can validate their own log.

**Exit gate**

```bash
python -m pytest tests/security/test_audit_chain_verification.py --no-cov -q
```

Tests must prove: a valid chain verifies; a chain with an altered entry fails verification with a specific error naming the broken link; a chain with a removed entry fails; verification runs on the production read path.

**Status, 2026-12-10 (premise differs from the plan).** No SHA-512 chain
exists. The security audit log has two integrity layers: a per-record SHA-256
`hash`, and the optional immutable replica, an HMAC-SHA-256 chain that is
enabled only with `DLE_EXPERIMENTAL_EGRESS_AUDIT`. Before this task the read
path (`AuditLogger.get_audit_events`, which backs the compliance CSV export)
read a hardcoded `logs/audit` path, verified nothing, and returned `[]` on any
error. It now reads the configured log directory, verifies the day's replica
chain when the replica is enabled, recomputes every record hash, and requires
every record to appear in the verified chain. Any failure raises
`AuditChainError`, which names the file, line, event ID, and reason. A customer
can run `DataLogic_Backend.exe --verify-audit-log` (exit 0 verified, 1 broken with
the broken link printed as JSON, 2 unavailable). The gate,
`tests/security/test_audit_chain_verification.py`, has 13 tests. One existing
test, `test_get_audit_events_handles_read_error`, asserted the old silent `[]`
fallback; it now asserts the loud `AuditChainError`. The CLI module
(`backend/security/audit_verify_cli.py`) and its `main.py` dispatch sit outside
the listed allowed paths because the task requires a customer-runnable command.
Follow-up fixed 2026-12-11 (approved by Kevin): the separate TruthMemory
reasoning chain (`backend/truth_engine/truth_memory/audit.py`, SHA-256) used to
log and drop database persistence failures, fall back to an in-memory chain
when the database read failed, and return trails unverified. It now raises
`TruthAuditPersistenceError` on a failed write, lets read failures propagate,
and `get_trail` (the `TruthMemoryManager` explainability read path) verifies
the chain and raises `TruthAuditChainError` naming the broken link. Stored
timestamps are normalized to the UTC form hashed at write time, and the test
proves a database round trip verifies. The compliance processing-integrity
check ordered by a nonexistent `created_at` column and logged the error at
debug level, so it never ran; it now orders by `id` and reports an
unverifiable chain as an issue. `tests/security/test_truth_memory_chain_verification.py`
has 7 tests. Residual: events written with no session (`session_id` NULL, as
the commit service and DMRF adapter do) each link to the genesis hash and are
not grouped into a verifiable chain.

**Premise verification, 2026-12-31 (note only; exit gate unchanged):** live
`backend/security/audit_logger.py` implements **SHA-256** (per-record
`hashlib.sha256` and optional HMAC-SHA-256 replica chain; no SHA-512) and
currently defaults `AUDIT_IMMUTABLE_REPLICA_ENABLED=false` (lines 163-170).
`backend/security_api.py`, which has an
`/audit/verify` route accepting a caller-supplied file path, is not registered
and is dead code.

---

### CR-C4 · Least-privilege runtime check

**Allowed paths:** startup checks, docs
**Sessions:** 1

Confirm the product does not require local administrator at runtime. Document the exact rights the service account needs. Add a startup check that warns when running with more privilege than required.

**Exit gate:** documented privilege requirements in planned output docs/DEPLOYMENT_HARDENING.md; startup check tested.

**Status, 2026-12-10.** Confirmed: the product needs local administrator only
to install (the NSIS installer is per-machine) and to set up WSL and Podman.
At runtime the backend runs as the signed-in user, writes only under that
user's `%APPDATA%\DataLogicEngine Desktop` folder, binds loopback only, and
uses rootless containers. There is no Windows service or service account.
`docs/DEPLOYMENT_HARDENING.md` records the exact rights. It is registered as a
supporting review input, because the canonical-document cap is full at 30.
`backend/security/privilege_check.py` runs from `main.py` before the runtime
starts. It logs a `SECURITY WARNING` when the token is elevated (Windows
`IsUserAnAdmin`, or effective UID 0 elsewhere) or when elevation cannot be
determined; it warns rather than refuses. `tests/security/test_privilege_check.py`
has 10 tests.

**PHASE C EXIT GATE.** All local-API security tests green on Windows CI; loopback default proven; audit chain verified on read.

---

## PHASE D — Make the claims true

**Why this phase exists.** As installed software, your documentation is a set of representations to a buyer rather than internal notes. Three claims currently outrun the code: a probabilistic confidence score that is not probabilistic, a "live pipeline engine" that is permanently disabled, and a manifest of 211 production-enabled capabilities against roughly 20 on the live path.

**Depends on:** Phase A complete
**Branch:** `remediation/phase-d`
**Sessions:** 4–6

### December 12 Phase D verify-first checkpoint

Every Phase D premise was re-checked against `main` at `da12385` on 2026-12-12
before any Phase D code change. Findings that differ from the August text below
take precedence over it; the task text is kept as written for provenance.

| Task | Premise still holds? | Current state on `main` |
|---|---|---|
| CR-D1 | **Partly.** Name decided. | Kevin chose **`governance_score`** on 2026-12-12 (section 2, decision 1). `backend/truth_engine/confidence_calculator.py` is unchanged (blanket `except Exception`, `0.5`/`0.8` defaults), but it has **no production caller**: only `tests/unit/test_backend_legacy_entrypoint_contracts.py` and `scripts/run_performance_benchmarks.py` import it. The score the product actually computes is `calculate_confidence()` in `backend/governed_execution/quality.py` (formula `dle-confidence.v1`, six weighted components). That function already returns `status="not_measured"` with `missing_components` instead of a default, and its explanation says it is not a probability. It reaches `TraceRun.confidence`, the API `confidence_measurement` field, and the L8 OPA gate. The rename therefore targets the live path first; the legacy calculator is a retirement candidate (retiring its test is a `HUMAN-GATE`). |
| CR-D1 finding (new) | — | **A not-measured score does not block the high-stakes gate.** In `backend/governed_execution/ten_layers.py` (the L8 OPA call in `l8()`), when `confidence_measurement.value` is `None` the gate falls back to the L8 binary policy signal, which is `1.0` whenever no validator failed, so `overall_confidence ≥ 0.995` passes for healthcare/finance/legal/safety. `quality.py` likewise finalizes with reason `finalize_with_not_measured_confidence`. This is the same "failure indistinguishable from success" defect CR-D1 targets, on the live path. Filed as a finding; not fixed in this checkpoint (section 3: no in-flight scope growth). |
| CR-D2 | **Yes.** | `0.995` is still hard-wired in `backend/governed_execution/l8_security_controls.py` (`risk_domain_threshold`), `backend/truth_engine/truth_gate/trust_validation_gateway.py`, `backend/truth_engine/truth_gate/opa_policy.py`, `policies/truthgate.rego`, `sdk/UKG_Python_SDK/ukg_sdk/data/openapi.yaml`, `core/persona/quad/` (4 files), `core/system/refinement_orchestrator.py`, and five `core/simulation/` files. *(Historical `config/master_orchestration_registry.yaml` deleted in commit `9c6fd72e`.)* |
| CR-D3 | **Yes, larger than stated.** | `core/simulation/simulation_engine.py` (1,444 lines) and `refinement_workflow.py` still import the nonexistent `backend.knowledge_algorithm` (singular; `backend.knowledge_algorithms` and `core.knowledge_algorithm` exist). The tree is imported by **24 test files** (not 3) and by three non-test modules: `backend/location_context_engine.py`, `core/orchestration/master_workflow.py`, `core/system/system_initializer.py`. Archiving needs those callers resolved first. Seven archived `scripts/archive/verify_*.py` files also import the singular package. |
| CR-D4 | **Yes, smaller than stated.** | 15 `# inversion:ok` suppressions across 8 files (not 19 across 8): `core/simulation/simulation_engine.py` (3), `core/simulation/refinement_workflow.py` (3), `core/system/persona_construction_service.py` (3), `core/system/frost_service.py` (2), `core/coordinate_system.py`, `core/mcp/mcp_client.py`, `core/simulation/agentic/simulation_graph.py`, `core/simulation/layer2_knowledge.py` (1 each). Two more occurrences in `scripts/find_core_backend_inversions.py` are the scanner itself. Six of the 15 disappear with CR-D3. |
| CR-D5 | **Half satisfied.** | The manifest is now generated from code: `backend/knowledge_algorithms/ka_manifest.v1.generated.json` is built by `scripts/build_ka_runtime_manifest.py`, which has a `--check` mode (the plan's `scripts/generate_ka_manifest.py` does not exist). Still open: 211 of 213 entries carry `admission.production_enabled: true`. The manifest does distinguish 16 `required_when_stage_applicable` from 141 `conditional` and 55 `conditional_effect_proposal` entries, so the honest states the task asks for can be derived from existing fields. |
| CR-D6 | **Cannot act in-repo.** | `UKG_Enterprise_Standards_Assessment.docx` is not in this repository or in the local clone at `C:\software\DataLogicEngine`. It is referenced only by this plan and `STANDARDS_BLUEPRINT.md`. Kevin's retire-versus-re-header decision (section 2, decision 7) applies wherever the file lives. |

### CR-D1 · Rename the confidence score and stop swallowing exceptions · `HUMAN-GATE` on the name

**Allowed paths:** `backend/truth_engine/confidence_calculator.py` and every referencing site
**Sessions:** 1–2

**The finding.** 147 lines computing `C = 0.35·evidence_quality + 0.30·ka_consensus + 0.20·persona_agreement + 0.15·gate_factor`, where each component is a heuristic ratio. Missing evidence returns `0.5`. Missing KA data returns `0.5`. Missing personas returns `0.5`. A missing gate decision returns `0.8`. The whole `calculate()` body is wrapped in `except Exception: return 0.5`. Meanwhile `0.995` is hard-wired as the healthcare/finance/legal/safety threshold across `trust_validation_gateway.py`, `opa_policy.py`, and roughly a dozen other sites.

A run in which four subsystems silently failed produces a number indistinguishable from a run that genuinely reached moderate confidence.

**Two changes, both required**

1. **Rename.** The current name asserts a probability the quantity does not carry. `governance_score` or `check_pass_ratio` are both honest. **Kevin picks the name — the agent stops here on the first run and proceeds once the name is supplied.** Update the docstring to describe what is actually computed and remove the citation to "spec Section 13," which describes a different formula (`C = σ(α·Σ(wᵢ·eᵢ) − β·conflicts − γ·H)` — sigmoid, conflict penalty, entropy term, none of which are implemented).
2. **Make failures visible.** Remove every default-on-failure return. A missing component yields an explicit, typed incomplete result naming which inputs were unavailable. Remove the blanket `except Exception`. Callers must be able to distinguish failure from moderate confidence.

**Explicitly forbidden:** implementing the sigmoid formula in this task. Changing the math before there is any way to measure whether the change is an improvement swaps one unvalidated number for another. That is Phase F's job, and only after F2 exists.

**Exit gate**

```bash
! grep -rn "except Exception" backend/truth_engine/confidence_calculator.py && \
! grep -rn "return 0\.5\|return 0\.8" backend/truth_engine/confidence_calculator.py && \
python -m pytest tests/ --no-cov -q 2>&1 | tail -2
```

---

### CR-D2 · Propagate the rename across all threshold sites

**Depends on:** CR-D1
**Allowed paths:** all referencing files, `docs/`
**Sessions:** 1

Update every consumer, including `trust_validation_gateway.py`, `opa_policy.py`, policy files, API response schemas, and documentation. Any external-facing schema change is a breaking API change and belongs in the changelog and the SDK version bump.

**Exit gate**

```bash
! grep -rn "confidence.*0\.995" --include="*.py" --include="*.yaml" --include="*.md" . | grep -v CHANGELOG && \
python -m pytest tests/ --no-cov -q 2>&1 | tail -2
```

---

### CR-D3 - Archive `core/simulation/` - `HUMAN-GATE`

**Depends on:** CR-A1

**Sessions:** 2

2026-12-24 G16 scope review of the modified local working tree based on 45f9baf4. CR-D3 remains open. Two modules under `core/simulation/` and six archived scripts reference the missing `backend.knowledge_algorithm` package. The original three-test estimate overlooked runtime, tooling and test dependencies.

**Premise verification, 2026-12-31 (note only; human gate and exit criteria unchanged):** `core/simulation/` is already absent from the working tree and archived at `archive/core_simulation/` (29 `.py` modules, 42 total files).

This scope supersedes the older work order for future edits. The August review identified failed imports in `core/simulation/simulation_engine.py` and `core/simulation/refinement_workflow.py`. The December 12 checkpoint counted 24 test files and seven archived scripts. The current count is 21 direct test imports, two dynamic test imports and one test reading source and checking forbidden imports. Six archived scripts contain seven singular import statements. Three runtime modules and 20 scripts import the legacy tree. Two more tools refer to its files by path.

The three original test names resolve under `tests/knowledge_algorithms/` (CP19-B), `tests/simulation/` (SEKRE) and `tests/unit/` (Phase 10). Retain the Phase 10 source checks and both CP19-G checks on legacy module disposition and product entry points. Review historical scripts separately from active routes. The shell checks below require grep status 1 for each empty scan so read errors also block the gate.

**Allowed paths**

Only the listed paths are in scope. Read-only checks can inspect their consumers.

**Source, archive and guide**

- `core/simulation/`
- `archive/core_simulation/`
- `docs/DEVELOPER_GUIDE.md`

**Runtime callers**

- `backend/location_context_engine.py`
- `core/orchestration/master_workflow.py`
- `core/system/system_initializer.py`

**Tools with source paths**

- `scripts/build_ka_integration_authority.py`
- `scripts/verify_ka_contract_parity.py`

**Script callers**

- `scripts/archive/verify_deep_logic.py`
- `scripts/archive/verify_final_integration.py`
- `scripts/archive/verify_phase4_workflow.py`
- `scripts/archive/verify_stack_integration.py`
- `scripts/archive/verify_updates.py`
- `scripts/create_simulation_database.py`
- `scripts/demos/compliance/run_refinement_workflow_demo.py`
- `scripts/demos/layers/run_layer1_demo.py`
- `scripts/demos/layers/run_layered_database_demo.py`
- `scripts/demos/layers/run_ukg_layer7_demo.py`
- `scripts/demos/layers/run_ukg_layer8_demo.py`
- `scripts/demos/layers/run_ukg_layer9_10_demo.py`
- `scripts/demos/simulation/quad_demo.py`
- `scripts/demos/simulation/run_quad_demo.py`
- `scripts/demos/simulation/run_ukg_simulation_demo.py`
- `scripts/demos/simulation/ukg_simulation_demo.py`
- `scripts/demos/standalone/run_ukg_demo.py`
- `scripts/profile_simulation.py`
- `scripts/verify_agentic_simulation.py`
- `scripts/verify_layer5_new.py`

**Archived singular imports**

- `scripts/archive/verify_axis_mapper.py`
- `scripts/archive/verify_batch_e.py`
- `scripts/archive/verify_ka_infra.py`
- `scripts/archive/verify_phase5_coordinates.py`
- `scripts/archive/verify_phase6_full_axes.py`
- `scripts/archive/verify_truth_engine.py`

**Direct test imports**

- `tests/knowledge_algorithms/test_phase19_cp19b_contract_parity.py`
- `tests/simulation/test_e2e_simulation_pipeline.py`
- `tests/simulation/test_sekre_wiring.py`
- `tests/simulation/test_simulation_layers.py`
- `tests/test_simulation_stack.py`
- `tests/unit/test_app_orchestrator_contracts.py`
- `tests/unit/test_core_simulation_engine_contracts.py`
- `tests/unit/test_gatekeeper_and_entry_contracts.py`
- `tests/unit/test_knowledge_expert_schema_contracts.py`
- `tests/unit/test_layer7_agi_helpers_contracts.py`
- `tests/unit/test_layer8_quantum_contracts.py`
- `tests/unit/test_legacy_memory_contracts.py`
- `tests/unit/test_location_context_contracts.py`
- `tests/unit/test_phase3_integrity_crash_controls.py`
- `tests/unit/test_pov_engine_contracts.py`
- `tests/unit/test_pov_policy_and_delta_contracts.py`
- `tests/unit/test_recursive_self_awareness_contracts.py`
- `tests/unit/test_refinement_loop_contracts.py`
- `tests/unit/test_sample_data_generator_contracts.py`
- `tests/unit/test_simulation_refinement_orchestrator_contracts.py`
- `tests/unit/test_viewpoint_query_neural_contracts.py`

**Dynamic test imports**

- `tests/knowledge_algorithms/test_phase19_cp19g_refinement_workflow.py`
- `tests/unit/test_optional_imports_fail_loudly.py`

**Source and negative assertions**

- `tests/unit/test_phase10_simulation_authority.py`

**Verify first**

```bash
python -c "import importlib.util as u, sys; sys.exit(u.find_spec('backend.knowledge_algorithm') is not None)"
python -c "import backend.knowledge_algorithms; print('ok')"
git grep -nE 'core[./]simulation\b|from core import .*simulation|backend\.knowledge_algorithm\b' -- '*.py'
```

**Steps**

1. Obtain Kevin's CR-D3 disposition before edits. Recheck all paths, imports, dynamic loads and file reads on the chosen revision. Stop on scope drift. HD-8 remains open for any proposed retirement.
2. Verify governed answers use `GovernedExecutionOrchestrator` in `backend/governed_execution/orchestrator.py`. Trace `backend/routes/simulation_routes.py` through `backend/simulation/jobs.py` to `backend/simulation/multi_agent_engine.py` and check `backend/truth_engine/api.py` stays independent of legacy engines. Preserve all active behavior.
3. Resolve the location wrapper and initializer, then the memory, refinement and layer imports in `core/orchestration/master_workflow.py`. Map each tool and script to a working owner or explicit archival disposition. Preserve CP19-B parity and CP19-G exclusions. Stop if generated authority files or other paths need separate approval.
4. Repoint current behavior tests to the governed path and retain equivalent coverage of historical contracts. Preserve the dynamic imports and source assertions against their correct targets. Do not delete, skip, weaken or silently retire tests. Record before and after collection and individual dispositions.
5. Move `core/simulation/` to `archive/core_simulation/` with README.md recording the date, reason and last live commit. Remove dead singular import blocks and stale references from all Python files including archived scripts. Document the distinction between `backend.knowledge_algorithms` and `core.knowledge_algorithm` in `docs/DEVELOPER_GUIDE.md`.
6. Run the exit gate in an isolated clean Windows checkout. Require zero failures, setup errors or collection errors and no unexplained collection loss. Keep Phase A, CU-3 and other release decisions separate.

**Exit gate**

```bash
test ! -e core/simulation && \
test -d archive/core_simulation && \
test -s archive/core_simulation/README.md && \
(grep -rnE 'backend\.knowledge_algorithm\b' --include='*.py' .; test "$?" -eq 1) && \
(grep -rnE '^[[:space:]]*(from|import)[[:space:]]+core\.simulation\b|^[[:space:]]*from[[:space:]]+core[[:space:]]+import[[:space:]]+.*\bsimulation\b' --include='*.py' .; test "$?" -eq 1) && \
python scripts/verify_ka_contract_parity.py --no-write && \
python scripts/verify_ka_integration_authority.py --no-write && \
python -m pytest tests/ --no-cov -q --tb=short -rE
```

---

### CR-D4 · Audit every suppression comment

**Depends on:** CR-D3
**Allowed paths:** the 8 files carrying suppressions, `reports/remediation/`
**Sessions:** 1

Nineteen `# inversion:ok` suppressions across 8 files assert that a layering violation is intentional and safe. At least three of them documented a permanently broken import as design intent. An inline annotation claiming safety is, to any assessor, a compensating-control claim — and compensating-control claims require evidence.

For each of the 19: either produce a test proving the suppressed condition is safe and add a reference to that test on the same line, or remove the suppression and fix the underlying inversion. There is no third option.

Record every verdict in `reports/remediation/D4_SUPPRESSIONS.md`.

**Exit gate**

```bash
# Every remaining suppression carries a test reference
grep -rn "inversion:ok" --include="*.py" . | grep -vE "inversion:ok \(see tests?/" | wc -l
# Gate: 0
test -f reports/remediation/D4_SUPPRESSIONS.md
```

---

### CR-D5 - Reconcile the capability manifest

**Depends on:** CR-A1

**Sessions:** 1

2026-12-24 G16 scope review of the modified local working tree based on 45f9baf4. CR-D5 remains open. The existing generator checks three catalogs. Of 213 canonical entries, 211 have `admission.production_enabled`. The declared integration split is 16 `required_when_stage_applicable`, 141 `conditional`, 55 `conditional_effect_proposal` and one `reserved_disabled`. These settings do not establish observed default execution.

This scope supersedes the older work order for future edits. The August estimate of about 20 default capabilities is historical. Reproduce usage from current owning workflows. The generator compares these three outputs without writing in `--check` mode.

- `backend/knowledge_algorithms/ka_manifest.v1.generated.json`
- `sdk/UKG_Python_SDK/ukg_sdk/data/ka_manifest.v1.generated.json`
- `sdk/DataLogicEngine_TypeScript_SDK/src/ka-manifest.generated.ts`

Use the existing selector and qualification tests as independent checks. The `cr_d5` selection below is required new coverage in the existing runtime manifest test file. The gate must fail if no classification tests run. Implementation and qualification remain open.

**Allowed paths**

Only the listed paths are in scope. Read-only checks can inspect their consumers.

**Generator and verification**

- `scripts/build_ka_runtime_manifest.py`
- `scripts/verify_ka_runtime_authority.py`

**Classification and parity tests**

- `tests/knowledge_algorithms/test_phase18_runtime_manifest.py`
- `tests/unit/test_ka_manifest_integrity.py`

**Verify first**

```bash
python scripts/build_ka_runtime_manifest.py --check
```

**Steps**

1. Recount canonical IDs and compare the server and both SDK catalogs. Preserve admission flags, public schemas and SDK behavior. Stop for Kevin's approval if a public field, metric, response or generated contract needs to change.
2. Trace `backend/governed_execution/ten_layers.py`, `backend/governed_execution/refinement.py` and `backend/governed_execution/knowledge_lifecycle.py` through `ManifestKASelector.plan` and `KAPlanExecutor.execute` in `backend/knowledge_algorithms/selection.py` to `CanonicalKAController.execute` in `backend/knowledge_algorithms/controller.py`. Separate selection, execution and committed effects.
3. Generate a reproducible internal usage classification from code and versioned evidence for every canonical ID. Record the revision, workflow, owning test or trace, stage and observed outcome. Require successful execution on an applicable default workflow for `live-default`. Require a valid selection plan for `selector-reachable`. Keep `implemented-untested`, disabled and unavailable entries explicit. Preserve evidence of `conditional` executions separately.
4. Extend verification to reject missing or duplicate IDs, stale or absent supporting evidence, and execution claims based only on imports, admission, proposals or selection. Include positive and negative `cr_d5` tests in `tests/knowledge_algorithms/test_phase18_runtime_manifest.py`. Emit the classification with the internal verification result for downstream use, without editing historical evidence.
5. Run the full exit gate. Catalog drift checks alone cannot close CR-D5. Require actual execution of the classification tests with no skips, failures, setup or collection errors.

**Exit gate**

```bash
python scripts/build_ka_runtime_manifest.py --check && \
python scripts/verify_ka_runtime_authority.py --no-write && \
python scripts/verify_ka_selector_dag.py --no-write && \
python -m pytest tests/knowledge_algorithms/test_phase18_runtime_manifest.py -k cr_d5 --no-cov -q --tb=short -rE && \
python -m pytest tests/knowledge_algorithms/test_phase18_runtime_manifest.py tests/unit/test_ka_manifest_integrity.py tests/knowledge_algorithms/test_phase19_cp19c_selector_dag.py tests/knowledge_algorithms/test_phase19_cp19k_qualification.py --no-cov -q --tb=short -rE
```

---

### CR-D6 · Retire or supersede the January standards assessment · `HUMAN-GATE`

**Allowed paths:** `docs/`

`UKG_Enterprise_Standards_Assessment.docx` scores the system at 86% enterprise-ready and marks "Confidence calibration (Brier)" as covered; no code computes it. As an internal design document that is a gap. As a claim shown to a buyer it is a representation.

Add a prominent header marking it as target-state design intent rather than an implementation status report, or supersede it with the blueprint. **Kevin decides which; the agent does not silently delete a document.**

**PHASE D EXIT GATE.** No default-on-failure returns in the score path; `core/simulation/` archived with zero dead imports; all suppressions evidenced or removed; manifest generated from code.

---

## PHASE E — Supply chain and manufacturer obligations

**Why this phase exists.** You ship code into environments your customers have accredited. Your build pipeline *is* the trust relationship. With the EU market out of scope there is no CRA conformity duty here — but SBOMs are requested at agency discretion under OMB M-26-05's risk-based regime, enterprise diligence expects them, and an unsigned Windows installer is a distribution blocker regardless of any regulation.

**Depends on:** Phase A complete
**Branch:** `remediation/phase-e`
**Sessions:** 4–6

### CR-E1 · SBOM generation per build — ✅ ALREADY SATISFIED (verified 2026-08-20)

> Implemented 2026-02-16 in `.github/workflows/release-installer-signing.yml`, step *"Generate release SBOMs and normalized content inventory"*. **Close this task.** Verify the emitted format is CycloneDX 1.6 and that the artifact is attached to releases; if both hold, no work remains.

**Allowed paths:** `.github/workflows/`, `scripts/build/`
**Sessions:** 1

CycloneDX 1.6 via `cdxgen` or `syft`, emitted on every build, attached to every release artifact, covering Python and any bundled JS/native dependencies. Store under `reports/sbom/` with the commit SHA in the filename.

**Exit gate**

```bash
test -f reports/sbom/*.cdx.json && \
python -c "import json,glob; d=json.load(open(glob.glob('reports/sbom/*.cdx.json')[0])); assert d['bomFormat']=='CycloneDX'; assert len(d['components'])>0; print(len(d['components']),'components')"
```

---

### CR-E2 · Security scanning gates in CI

**Allowed paths:** `.github/workflows/`, `.semgrep.yml`, `.gitleaks.toml`, `pyproject.toml`
**Sessions:** 1–2

Four required PR checks: SAST (Semgrep or CodeQL), dependency CVE scanning (`pip-audit`, Trivy, or Grype), secret scanning (`gitleaks`), and license compliance. Each needs a documented severity policy — what fails the build versus what files an issue. A scanner whose findings are all ignored is worse than no scanner, because it produces evidence of known-and-unaddressed defects.

**Exit gate**

```bash
grep -rq "semgrep\|codeql" .github/workflows/ && \
grep -rq "pip-audit\|trivy\|grype" .github/workflows/ && \
grep -rq "gitleaks" .github/workflows/ && \
test -f docs/VULNERABILITY_MANAGEMENT.md
```

---

### CR-E3 · Hermetic, reproducible build

**Allowed paths:** build config, `pyproject.toml`, lockfiles
**Sessions:** 1

Pinned toolchain, committed lockfile, no network access during build, deterministic outputs where achievable. Document any non-determinism that cannot be removed.

**Exit gate:** two consecutive clean builds produce byte-identical artifacts, or a documented explanation of each difference.

**UP-2.23 (`NN-R2-14`) dependency pruning & disposition (2026-12-31):**
- **Pruned from `requirements.txt` and `requirements.lock` (zero active Python runtime imports verified via `git grep`):** `Flask-Mail==0.10.0`, `flask-babel==4.0.0`, `flask-dance==7.1.0`, `pyotp==2.9.0`, `qrcode==8.2`, `gunicorn==24.1.1`, `sentry-sdk==2.51.0`.
  - `sentry-sdk`: explicitly disabled by policy (`backend/observability/crash_reporting.py` keeps `_SENTRY_SDK = None` and raises `EgressDenied` when `enabled=True` with a DSN; `tests/security/test_crash_reporting_egress.py` mocks `sys.modules["sentry_sdk"]`). Note: `deploy/validate_production.py:132` still checks for `"sentry-sdk"` in `requirements.txt` and emits a warning — follow-up outside UP-2.23 scope.
  - `pyotp` / `qrcode`: MFA module and `User` MFA columns were already removed (`migrations/versions/b4c5d6e7f8a9_drop_user_mfa_columns.py`).
  - `gunicorn`: zero Python runtime imports; Windows is the shipping platform. Non-Python/container/helper script references remain in `Dockerfile.cloud:64`, `backend/Dockerfile:42`, `deploy/azure/startup.sh:17`, `scripts/custom_start.sh:15`, `scripts/run_ukg.py:105`, `scripts/start_ukg.sh:14`, `scripts/deploy.py:301`, `backend/middleware/timeout.py` (comments/log helper), and `wsgi.py` docstring — follow-up required if Linux container deployments remain supported.
- **Kept — `flask-swagger-ui==5.32.6` (conditional import):** imported only inside `if swagger_url:` at `app.py:763`, which triggers only when `static/swagger.json` exists (`static/swagger.json` is currently absent; public contract is `docs/openapi.yaml`). Also listed in `pyproject.toml:37` mypy overrides. Retained pending explicit owner decision to either remove the conditional block or ship `static/swagger.json`.
- **Kept — `Flask-JWT-Extended==4.7.4` (active runtime dependency):** imported in `backend/__init__.py:3` (`JWTManager(app)` at line 61) and `backend/chat.py:11` (`jwt_required` / `get_jwt_identity` on 5 routes at lines 34, 42, 56, 77, 229), with live unit test coverage in `tests/unit/test_jwt_claim_verification.py:6`.

---

### CR-E4 · Signed installer and signed updates — **OPEN** (reopened 2026-12-31; `HD-5` resolved to Azure Trusted Signing + `cosign`)

> Signing workflow scaffolding was implemented 2026-02-16 (`release-installer-signing.yml`, `code-signing-governance.yml`), **but production signing is not yet active**: `config/release-trust-policy.json` has `production_authorized: false` (all 8 `updates.*` gates `false`) and `Setup 4.6.0.exe` is `NotSigned`. Reopened 2026-12-31 (`UP-0.4`); owner resolved `HD-5` to **Azure Trusted Signing (OIDC cloud Authenticode) + Sigstore `cosign`**, gating `production_authorized: true` on Azure account enrollment before GA. Remaining rollback protection on the update path is tracked alongside CR-E5.

**Allowed paths:** `scripts/build/`, `.github/workflows/`, docs
**Sessions:** 1–2

Authenticode signing on the Windows installer with an EV certificate. This is a practical distribution blocker before it is ever a compliance one — SmartScreen will flag an unsigned installer and most enterprise environments will refuse it outright.

Because there is no auto-update phone-home (a genuine privacy advantage), update *distribution* integrity matters more, not less: signed update packages, signature verification before applying, and rollback protection.

The agent implements the pipeline and stubs the signing step. **Certificate procurement is Kevin's; the agent stops at that boundary.**

**Exit gate:** signing step present and parameterized; verification logic tested against a self-signed test certificate; planned output docs/RELEASE_SIGNING.md written.

**Updated 2026-12-31 (UP-6.3):** Created [`docs/RELEASE_SIGNING.md`](../RELEASE_SIGNING.md) (`DLE-09-029`, pending register sync) documenting Azure Trusted Signing (`HD-5`), Sigstore `cosign` / `actions/attest` SLSA in-toto provenance, CycloneDX 1.6 SBOM generation, deterministic build flags (`SOURCE_DATE_EPOCH`, `PYTHONHASHSEED=0`, `TZ=UTC`, `NEXT_TELEMETRY_DISABLED=1`), Microsoft Store WACK items, and the open `CP19-M`/`CHAT-QC-06` checklist. Hardened `frontend/electron-builder.yml`, `frontend/build_installer.ps1`, and `.github/workflows/release-installer-signing.yml` (100% 40-char SHA pins preserved). `config/release-trust-policy.json` remains `production_authorized: false`; **CR-E4 stays OPEN** pending Azure Trusted Signing enrollment and clean-VM signed acceptance.

---

### CR-E5 · SLSA provenance attestations

**Depends on:** CR-E3, CR-E4
**Allowed paths:** `.github/workflows/`
**Sessions:** 1

Target SLSA Build Level 3. Emit in-toto provenance from the hermetic CI build; sign with Sigstore/cosign; attach to releases.

**Exit gate:** provenance attestation generated and verifiable with `cosign verify-attestation` against a test key.

---

### CR-E6 · FIPS-capable crypto abstraction · `HUMAN-GATE` on the module decision

**Allowed paths:** `backend/security/encryption_manager.py`, config
**Sessions:** 1–2

**The finding.** `EncryptionManager` implements real AES-256-GCM (`AESGCM.generate_key(bit_length=256)`, 12-byte nonce) with Fernet retained as the key-encryption-key wrapper — a correct envelope-encryption design. But AES-256-GCM is a FIPS-*approved algorithm*, and the default `cryptography` build is **not a FIPS-validated module**. For federal deployment the algorithm is not the question; module validation is. The same question applies to Windows DPAPI for the specific way it is used here.

The agent's job is not to pick a module — that is a procurement and platform decision. The agent's job is to make the choice pluggable: abstract the crypto provider behind an interface, add a FIPS-mode configuration flag, add a startup self-check that reports the active provider and its validation status, and document precisely what is and is not validated so nothing overclaims.

**Kevin decides** between FIPS-mode OpenSSL, Windows CNG in FIPS mode, or a validated HSM.

**Exit gate:** provider interface tested with at least two implementations; startup reports active provider; planned output docs/CRYPTOGRAPHY.md states validation status without overclaiming.

**PHASE E EXIT GATE.** SBOM, SAST, SCA, secret scanning, and license checks all gating PRs; hermetic build; signing pipeline present; crypto provider pluggable and honestly documented.

---

## PHASE F — Measure what the product claims

**Why this phase exists.** This is the only phase a *buyer* would notice. Three of the four load-bearing quality claims — calibrated confidence, sub-0.5% hallucination rate, 99.5% high-stakes accuracy — have no measurement apparatus, while the fourth (auditability) has 341,000 lines of evidence JSON behind it. The verification effort is real and pointed almost entirely inward.

One benchmark satisfies EU AI Act Art. 15 (declared accuracy metrics), ISO 42001 cl. 9.1 (performance evaluation), NIST AI RMF MEASURE 2.x, and SR 11-7 model validation — and it is the sales asset.

**Depends on:** Phase A complete; benefits from CR-D1
**Branch:** `remediation/phase-f`
**Sessions:** 5–8

### CR-F1 · Evaluation harness

**Allowed paths:** new `evals/`
**Sessions:** 2

Runs a fixed question set through the governed path, records answers with the governance score and full provenance, and writes results to `reports/evals/` with the commit SHA, model endpoint, and configuration. Deterministic where possible; seeds recorded where not.

**Exit gate:** harness runs end-to-end against a mock model and produces a structured result file.

---

### CR-F2 · Labeled evaluation set · `HUMAN-GATE` on content

**Allowed paths:** `evals/datasets/`
**Sessions:** 2

A held-out set with ground-truth labels. Domain content is Kevin's — the agent builds the schema, loaders, validation, and a documented provenance record for every item, then stops. Start small and real: 200 well-labeled items beat 2,000 synthetic ones, and synthetic ground truth generated by a model is not ground truth.

Recover the StrataMind benchmark referenced in the May plan (18 adversarial questions, 95.3/100) if its results still exist anywhere; the review could not find them in the tree.

**Exit gate:** schema validates; loader tested; provenance documented per item.

---

### CR-F3 · Calibration measurement

**Depends on:** CR-F1, CR-F2
**Allowed paths:** `evals/`
**Sessions:** 1–2

Compute expected calibration error and Brier score against the governance score; generate a reliability diagram. The current tree has zero hits for `expected_calibration_error`, `calibration_error`, `ECE`, and `brier`.

**Only after this exists** does re-implementing the spec'd formula (sigmoid, conflict penalty, entropy term) become a defensible change — because only then can you demonstrate it is an improvement rather than a different unvalidated number.

**Exit gate**

```bash
python -m evals.calibration --dataset evals/datasets/<set> --out reports/evals/calibration.json && \
python -c "import json; d=json.load(open('reports/evals/calibration.json')); assert 'ece' in d and 'brier' in d; print(d['ece'], d['brier'])"
```

---

### CR-F4 · Implement the hallucination-rate metric

**Depends on:** CR-F1, CR-F2
**Allowed paths:** `backend/truth_engine/truth_memory/metrics.py`, `evals/`
**Sessions:** 1–2

`hallucination_rate` currently exists as a key in a `METRIC_DEFINITIONS` dict — a slot to record a number into, with no code computing it. Implement the computation against the labeled set, with the measurement methodology documented explicitly enough that a third party could reproduce it.

This is LLM08 Misinformation, which OWASP moved up the 2026 list specifically because confidently-wrong output now drives automated business workflows — the pattern this product enables.

**Exit gate:** metric computed from the eval set; methodology documented; result written to `reports/evals/`.

---

### CR-F5 · Generate the system card from code

**Depends on:** CR-F3, CR-F4, CR-D5
**Allowed paths:** `docs/`, `scripts/`
**Sessions:** 1–2

The KA `limitations` pattern — capabilities returning explicit statements of what they did *not* establish — is the single best idea in this codebase and a code-level implementation of what ISO 42001 A.8.2 and NIST AI RMF MAP 3.4 ask for in prose. Most vendors write this in a PDF nobody reads; you compute it per invocation.

**This task also became the Colorado ADMTA compliance artifact.** Colorado repealed and replaced its AI Act on May 14, 2026 with the Automated Decision-Making Technology Act, effective **January 1, 2027**, which obliges *developers* of automated decision-making technology influencing consequential decisions in healthcare, lending, insurance, employment, education, housing, and government benefits to give deployers: documentation of intended use, known risks and **limitations**, categories of training data, instructions for meaningful human oversight, notice of material updates, and three-year record retention. The generated system card is five of those six. Build it to satisfy the statute and it satisfies ISO 42001 and NIST AI RMF at the same time — do not build three documents.

Aggregate it upward into a generated system card: intended use, out-of-scope uses, capability inventory with honest state values from CR-D5, measured accuracy and calibration from F3/F4, known limitations, and the measurement methodology.

**Generate it from the code, not by hand.** A hand-written system card drifts, and drift is what created this plan.

**Exit gate**

```bash
python scripts/generate_system_card.py --check   # nonzero if the card disagrees with code or eval results
```

**PHASE F EXIT GATE.** Measured ECE, Brier, and hallucination rate published in `reports/evals/`; system card generated from code and consistent with it.

---

## PHASE G — Ship the documentation artifacts

**Why last.** These describe what Phases A–F built. Written earlier, they document intent — which is exactly how the January assessment came to say things the code does not do.

**Depends on:** Phases B, C, D, E, F
**Branch:** `remediation/phase-g`
**Sessions:** 4–6

The deliverable is the **Product Security Package**: roughly 30 pages that answers most enterprise security questionnaires without a call, at a fraction of what a SOC 2 would cost — and SOC 2 does not apply to installed software anyway.

| ID | Artifact | Sourced from | Gate |
|---|---|---|---|
| CR-G1 | Coordinated Vulnerability Disclosure policy + `security.txt` (ISO 29147/30111) | — | Policy present; `security.txt` served at the well-known path; named contact. **Routine priority** — no longer CRA-driven, but federal procurement increasingly expects a published disclosure process. |
| CR-G2 | **US incident reporting runbook** *(replaces the withdrawn CRA runbook)* — DFARS 252.204-7012 72h reporting if handling CUI; CIRCIA 72h incident / 24h ransom-payment reporting once the final rule lands; customer contractual notification windows, which are usually tighter than statute | — | Runbook with named roles, destinations, and per-obligation clocks. Record the US-only market determination as the closing note on the withdrawn CRA scope. |
| CR-G3 | Data flow diagram + egress attestation | Phase B | Diagram matches `EGRESS_INVENTORY.md`; attestation cites the CI artifact from CR-B5 |
| CR-G4 | Planned output docs/DEPLOYMENT_HARDENING.md — CIS/STIG-aligned config, firewall rules, least-privilege service account, uninstall/decommission | Phase C, CR-C4 | Every setting referenced exists in the config schema (verify programmatically) |
| CR-G5 | NIST SSDF (SP 800-218 v1.1) mapping | Phases A, E | Every practice cites a file, workflow, or report path that exists. **Note:** OMB M-26-05 (Jan 23, 2026) rescinded the government-wide CISA Common Form attestation; agencies now validate on their own risk-based terms. Have the artifact ready on request rather than a form on file. |
| CR-G6 | NIST SP 800-218A (GenAI SSDF profile) mapping | Phases D, F | Same standard — every claim cites an artifact |
| CR-G7 | Customer Responsibility Matrix vs. NIST 800-53 Rev 5 | All | For each relevant control: product-provided / customer-provided / shared. **The single most valuable federal document you can write** — it makes an agency's ATO cheap. |
| CR-G8 | HIPAA Deployment Guide — Business Associate analysis, model-endpoint decision tree, PHI-safe diagnostics policy, §164.312 safeguard mapping | Phase B, CR-B4 | Guide present. `HUMAN-GATE`: **counsel reviews the BA determination before it goes to any customer.** |
| CR-G9 | PHI-safe support diagnostics | Phase B | Diagnostic bundles scrub content by default via `backend/observability/redaction.py`, `PrivacyRedactor` (`backend/dataset_exporter/privacy_redactor.py`), and `PIIRedactor` (`backend/security/pii_redaction.py`) — no Presidio dependency; synthetic PHI/secret corpus test proves zero leaks in a generated bundle |
| CR-G10 | Security update support period declaration | — | No longer a CRA duty, but buyers ask and federal ATOs need an end-of-support date. Stated in docs and surfaced in the installer. |
| CR-G11 | Incident response plan with AI-specific playbooks — prompt injection, model provider outage, confabulated-output harm, context leak | Phases B, D | Plan present with named roles and triggers |
| CR-G12 | Section 508 / WCAG 2.2 AA conformance report (ACR/VPAT) | — | Only if federal is in scope. Routinely forgotten until it blocks a deal at signature. |

**Updated 2026-12-31 (CR-G9, CR-C3, CR-G11 reconciliation):** The phantom Presidio premise was removed from CR-G9 (Presidio is not installed in `requirements.lock` or declared in `pyproject.toml`); `backend/observability/support_bundle.py` and `scripts/generate_support_bundle.py` now wire `backend/observability/redaction.py`, `PrivacyRedactor`, and `PIIRedactor` with synthetic PHI/secret zero-leak tests in `tests/unit/test_support_bundle.py`. CR-C3 is reconciled on `SHA-256` (no `SHA-512`). CR-G2, CR-G3..G7, CR-G8 (`pending_counsel_signoff`), CR-G10, and CR-G11 are consolidated in [`US_PRODUCT_SECURITY_PACKAGE.md`](US_PRODUCT_SECURITY_PACKAGE.md). Unapproved conformal-prediction and Common Criteria `EAL 1-5` claims are out of scope (`NN-R2-27`).

**PHASE G EXIT GATE.** Every document's factual claims trace to an artifact produced by Phases A–F. **A claim with no artifact is deleted, not softened.**

---

## 2. Decisions only Kevin can make

The agent must halt at each of these. None should be guessed.

| # | Decision | Blocks | Why the agent cannot decide |
|---|---|---|---|
| 1 | ~~Name for the renamed confidence score~~ | ~~CR-D1~~ | **RESOLVED 2026-12-12: `governance_score`.** See the December 12 Phase D checkpoint for where the live score is computed. |
| 2 | Disposition of the 91 uncommitted working-tree changes | CR-A0 | Only Kevin knows what is in flight |
| 3 | ~~Is the product placed on the EU market?~~ | ~~CR-G1, CR-G2~~ | **RESOLVED 2026-08-18: no. US market only.** CRA, EU AI Act, GDPR, NIS2, and DORA are all out of scope. CR-G2 replaced with a US incident reporting runbook. |
| 4 | ~~FIPS crypto module choice (OpenSSL FIPS / Windows CNG / HSM)~~ | ~~CR-E6~~ | **RESOLVED 2026-12-31: Windows CNG FIPS mode** (native Windows 11 x64). |
| 5 | ~~EV code-signing certificate procurement~~ | ~~CR-E4~~ | **RESOLVED 2026-12-31: Azure Trusted Signing** (OIDC cloud Authenticode) + Sigstore cosign; `production_authorized` gated on Azure account enrollment. |
| 6 | ~~Labeled evaluation set content and ground truth~~ | ~~CR-F2~~ | **RESOLVED 2026-12-31:** Private external held-out dataset at `C:\Users\kevin\.datalogicengine-evals\heldout_v1\` (`>=200` GA / `>=500` SOTA) + deterministic CI fixture profile. |
| 7 | Retire vs. re-header the January assessment | CR-D6 | Do not silently delete a document |
| 8 | ~~Retiring any test~~ | ~~CR-A3, CR-D3~~ | **RESOLVED 2026-12-31:** Retire tests only for zero-caller dead modules strictly after migrating unique assertions to live-path tests with zero net coverage loss. |
| 9 | Does this supersede Phase 19 or run parallel? | plan-wide | Release strategy |

---

## 3. Anti-goals for the whole program

Things that will look like progress and are not:

- **A fourteenth Phase 19 checkpoint.** Integration correctness is established. More internal evidence does not answer the open question.
- **More evidence JSON.** There are already 340,934 lines against 160,000 lines of source. Adding to that ratio is not remediation.
- **Certification prep before Phase F.** ISO 42001 and ISO 27001 are worth pursuing — after there is something true to certify. Starting the paperwork first produces a certificate describing a system that does not exist.
- **Re-implementing the sigmoid confidence formula early.** Without calibration measurement it is one unvalidated number swapped for another.
- **Rewriting the January assessment to be more accurate.** Supersede it. Do not maintain two assessments.
- **Broadening any task's scope because the agent noticed something adjacent.** File it as a finding; do not fix it in-flight.

---

## 4. Program exit criteria — what "done" means

1. Full test suite green on Windows CI with zero collection errors; collected count ≥ 3,126.
2. A dated CI egress attestation showing exactly one contacted host class, reproducible on demand.
3. Egress-disabled mode proven end-to-end against a loopback mock model (local Ollama/vLLM/LM Studio deferred per [ADR-0012](../adr/ADR-0012-cloud-byok-only-generative-boundary.md), `G-GEN=B0`).
4. Every local-API security test executing and passing on the shipping platform.
5. No default-on-failure return anywhere in the governance score path.
6. `core/simulation/` archived; zero references to the nonexistent `backend.knowledge_algorithm`.
7. Every suppression comment backed by a test or removed.
8. SBOM, SAST, SCA, secret scanning, and license checks gating every PR.
9. Signed installer and signed update path.
10. Published ECE, Brier, and hallucination rate against a real labeled set.
11. System card generated from code and consistent with it, and sufficient as the Colorado ADMTA developer-documentation package (effective January 1, 2027).
12. Product Security Package complete, with every claim tracing to an artifact.

When those twelve hold, `release_blocked` comes off — and, more usefully, the answer the system gives about itself is finally as strong as the answer it promises about everything else.

---

*Companion file: `ukg_remediation_tasks.json` — the same tasks as structured data with dependencies, gates, and allowed paths, suitable for driving an agent runner or importing as issues.*
