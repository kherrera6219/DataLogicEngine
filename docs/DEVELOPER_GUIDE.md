# DataLogicEngine Developer Guide

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ENG-006 |
| Title | Developer build, test, packaging, and reproducibility guide |
| Document version | v3.10.4 |
| Last updated | 2026-12-27 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | active |
| Audience | Contributors, maintainers, quality engineers, release engineers, and reviewers |
| Owner | Platform Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Build scripts, exact dependency locks, CI workflows, and release controls |
| Confidentiality | Public |
| Last reviewed | 2026-12-25 |
| Next-review trigger | Toolchain, build, test, packaging, reproducibility, or CI-policy change |
| Requirements and evidence | Source tree, workflows, release locks, root plan, and phase evidence |

## Purpose

Provide the developer onboarding path and daily engineering workflow for DataLogicEngine.

Version 4.6.0 is the current pre-production source. Its source offers
owner-selected Google Gemini (default), OpenAI, and Anthropic Claude model
lineups from `config/provider_manifest.v1.json`, provider-hosted web search with
`[S#]` citations, and dynamic L4 personas. CI runs the full backend suite on
Linux and Windows, the frontend suite, ruff check and format, the mypy ratchet
gate (zero errors), and the documentation reference check on every pull
request. See [Documentation maintenance](#documentation-maintenance) for local
checks. The [December 26 checkpoint](../HANDOFF.md#december-26-restart-point)
records file verification of an earlier unsigned 4.5.0 installation. It
provides no installed evidence for this revision. Paid model runs remain blocked. CP19-M still requires acceptance of the exact
signed artifact. Earlier 4.4.x results and evidence (for example
`audits/CI_CHAT_REPAIR_2026-10-26.md`) belong to other artifacts.

This version aligns onboarding with the current local-first architecture, DMRF control plane, Truth Engine v7.3, canonical `/api/v1/*` route policy, multi-store data architecture, testing/release gates, and versioned documentation standard.

**2026-08-12 slow-audit remediation (Phases 1–7):** engineering hygiene is in
tree. Default boot is **legacy API mirrors off** (`DLE_LEGACY_API_PREFIXES`);
prefer `/api/v1/*` in tests and clients. Generative locality is **cloud BYOK**
only. CI hard-fails on orphan `.pyc` and route uniqueness collisions; a11y is
soft. See `docs/CI_QUALITY_POLICY.md`, `docs/AUTH_SURFACE_MATRIX.md`, and
`docs/audits/DataLogicEngine_Consolidated_Update_Plan_2026-08-18.md`. Phase 8
signing remains owner-gated; production release is still **NO-GO**.

## Audience

1. New contributors
2. Backend engineers
3. Frontend engineers
4. QA/release engineers
5. AI architecture reviewers
6. Technical judges inspecting the repository

## Knowledge algorithms and simulation

The governed answer path uses the controller and typed contracts in
`backend.knowledge_algorithms`. The separate `core.knowledge_algorithm`
package provides the core loader adapter. Its singular name belongs under
`core` only. Use the Phase 19 contract and integration checks for caller parity.

Simulation routes invoke `backend.simulation.jobs.SimulationJobRunner` and
`backend.simulation.multi_agent_engine.MultiAgentSimulationEngine`. Location,
layer and refinement helpers used by the master workflow live in
`core.orchestration`. Its legacy memory writer remains unavailable. The legacy engines and their historical tools are
[archived](../archive/core_simulation/README.md) for compatibility testing.
Do not use archived engines for governed answers or new simulation jobs.

## Prerequisites

Required:

1. Python `3.11.5` or newer in the 3.11 series for release builds.
2. Node.js `24`.
3. npm compatible with the checked-in `frontend/package-lock.json`.
4. Windows PowerShell for Windows local stack and packaging scripts.
5. Git with hooks support.

Optional:

1. Docker Desktop for container/build verification.
2. Provider API key for end-to-end LLM provider testing.
3. Local data services where testing full storage behavior.

Provider keys are not required for most deterministic unit/contract/parity tests.

## Initial setup

```powershell
git clone https://github.com/kherrera6219/DataLogicEngine.git
cd DataLogicEngine

python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock

if (-not (Test-Path -LiteralPath .env)) {
    Copy-Item -LiteralPath .env.template -Destination .env
}
git config core.hooksPath .githooks

cd frontend
npm ci
cd ..
```

Run readiness checks before starting services:

```powershell
.\.venv\Scripts\python.exe .\scripts\dev_doctor.py --skip-ports
python .\scripts\runtime_precheck.py --strict --skip-ports --allow-env-from-process
python .\scripts\verify_lockfiles.py
python .\scripts\verify_environment_parity.py --strict
```

## Required environment values

Set in `.env`:

1. `SESSION_SECRET` — required for persistent sessions. Development may generate an ephemeral secret, but production refuses unsafe startup. Generate a value with:
   ```powershell
   python scripts/generate_secrets.py
   ```
2. Provider keys only when testing provider-backed flows:
   - `GEMINI_API_KEY` / `GOOGLE_API_KEY`
   - `OPENAI_API_KEY`
   - `ANTHROPIC_API_KEY` (optional `ANTHROPIC_BASE_URL`, still egress-guarded)
   - `LLM_DEFAULT_PROVIDER=google|openai|anthropic` picks the env fallback when several keys are present; Google is used when it is unset
   - The app uses one user-selected cloud model from the manifest lineups (defaults: `gemini-4-carbon`, `gpt-6.3-astra`, `claude-opus-5-5`). Set a key here or save one in Settings → AI Models. Reasoning requires an API key and internet.
   - Leave provider keys unset for the [gateway exercise](#verify-the-gateway-without-a-provider).
3. Runtime mode/storage values only when overriding defaults. The current supported data modes are local, VM, and auto internal service modes.

Do not carry `AUTO_CREATE_SCHEMA=true` into shared or production environments.

## Gateway configuration reference

Start with the source defaults when reproducing a client issue. The owner's
provider credentials belong in the backend. A client application uses its own
scoped key as described in [Connect a same-host client](INTERFACE_INTEGRATION.md#connect-a-same-host-client).

| Environment variable | Default | Effect and source |
|---|---|---|
| `DLE_LEGACY_API_PREFIXES` | `false` | [Startup policy](../backend/runtime/startup_contract.py) controls legacy `/api/*` mirrors. Use `/api/v1/*` for new native clients. |
| `DLE_GATEWAY_CORS_ORIGINS` | `loopback` | [Application configuration](../app.py) accepts a comma-separated list for `/v1` browser origins. The default allows loopback origins on local ports. Browser clients send the bearer header without cookies. |
| `PROVIDER_WEB_SEARCH_ENABLED` | `true` | [Web grounding](../backend/llm_gateway/web_grounding.py) reads this switch for provider-hosted search. |
| `DSQP_DYNAMIC_PERSONAS` | `true` | [Persona selection](../backend/governed_execution/dynamic_personas.py) reads this switch for dynamic personas. |

Setting both feature switches to `false` still allows model inference. Use
the fixtures below to exercise the contract without sending a prompt to a
provider. These checks establish no air-gap guarantee.

The [job handler](../backend/llm_gateway/api.py) reads the following integer
settings from Flask's `current_app.config`. Set them on the test app when
exercising a limit. A value in `.env` alone does not configure the handler.

| Flask setting | Default | Effective range and behavior |
|---|---|---|
| `DLE_GATEWAY_JOB_QUEUE_LIMIT` | 100 jobs | Clamped to 1–10,000. Counts queued and running jobs for the client. At capacity, expect HTTP 429 `CLIENT_JOB_QUEUE_FULL` with `Retry-After: 5`. |
| `DLE_GATEWAY_JOB_RETENTION_HOURS` | 24 hours | Clamped to 1–720. A new job's expiry is computed from creation time. |

The deadline stops a queued job from starting. A completed result remains
readable to its authorized caller after that time. The setting performs no
purge and confers no retention or legal hold guarantee. Retry an interrupted
submission with the same idempotency key and identical inputs. A different
request with that key receives 409.

For `GET /api/v1/gateway/runs`, a plain or `limit`-only request returns
only `jobs`. The Python SDK's `runs()` returns this list. Use
`runs_page()` or `include_cursor=true` to start pagination. Supplying a
`status` filter or a `cursor` also requests a page. Keep the same credentials
and filter, passing each `next_cursor` back unchanged as the URL-encoded
`cursor` parameter. Stop on an explicit null. A missing cursor field on a
paged request means the server did not supply a valid page. Each page has
at most 200 jobs in descending creation time and ID order. Refresh from
the beginning to see newer jobs.

A queued receipt carries a job reference.
Wait for completion and fetch its result before displaying an answer.

Clients should use the native `code` to distinguish `AUTHENTICATION_REQUIRED`
and `INVALID_CLIENT_KEY` from an upstream credential error. Do not sign
the owner out for a provider error. The compatibility endpoint retains the
previous null authentication code. See the [OpenAPI contract](openapi.yaml).

### Interpreting the governance score

| Field or term | Meaning on the v1 surface |
|---|---|
| Governance score | The [quality calculation](../backend/governed_execution/quality.py) combines applicable claim, evidence and validator measurements. A threshold is a decision rule, never a probability of correctness. |
| `confidence_measurement` | Legacy measurement field. `dle-confidence.v1` identifies the persisted formula. A missing value means unmeasured. Preserve the reason and source evidence. |
| `confidence_display` | Presentation metadata for the same measurement. Never infer a numeric value from the label or substitute zero for a missing measurement. |
| `unsupported_claim_count` | Number of unsupported claim IDs on a saved trace when available. Absence supplies no evidence of complete support. |

Preserve historical names in v1. No removal date or calibration claim is
approved. A later contract change requires owner review and migration tests.

The Python SDK treats `governance_score` and the older `confidence_score`
as the same measurement. Either field can supply a value, including zero.
If both are missing or null, the score remains unmeasured. Conflicting
non-null scores raise a validation error. Check the original result
and its trace before acting on it. Do not repeat a paid request to resolve
an inconsistent measurement.

## Verify the gateway without a provider

Run this exercise in PowerShell from the repository root after installing the
locked dependencies. It uses the checked-in specification and Flask test
clients. It requires neither a running desktop service nor a real client key.

1. Check the [OpenAPI contract](openapi.yaml) against the
   [published compatibility baseline](contracts/gateway-v1-compatibility.json).

   ```powershell
   .\.venv\Scripts\python.exe scripts/check_gateway_openapi_compatibility.py
   ```

   Expect exit code 0 and `dle-gateway.v1 compatibility baseline passed`.
   On a reported removal or change, compare the named route or schema with
   the previous contract before editing the baseline.

2. Exercise discovery, both chat formats, browser access, jobs and trace
   ownership against the handlers.

   ```powershell
   $gatewayTests = @(
       'tests/integration/test_gateway_api_coverage.py'
       'tests/integration/test_gateway_openai_compatibility.py'
       'tests/integration/test_gateway_openai_client_fields.py'
       'tests/integration/test_gateway_client_cors.py'
       'tests/integration/test_gateway_async_runs.py'
       'tests/integration/test_gateway_trace_access.py'
   )
   .\.venv\Scripts\python.exe -m pytest @gatewayTests --no-cov -q --tb=short -rE
   ```

   Expect all selected tests to pass with zero collection or setup errors.
   If collection fails, check the interpreter and locked test dependencies
   before diagnosing a route. For a failed assertion, use the table below.

| Check | Expected observation | Where to investigate |
|---|---|---|
| Native discovery and denial | The fixture lists three virtual models. A read-only key gets 403 on chat before execution. | Check the key's granted scopes and the [native request schema](../backend/llm_gateway/schemas.py). |
| Compatible chat | An identical retry runs the mocked gateway once. Unsupported `tools` returns 422 with `error.param=tools`. | Compare the [paired request bodies](INTERFACE_INTEGRATION.md#choose-the-request-format) and the compatibility field policy. |
| Browser preflight | Loopback origins receive an allow-origin header without allow-credentials. The remote fixture receives no allow-origin header. | Check the configured origin and `/v1` CORS rules in [app.py](../app.py). |
| Durable job | The same payload and key return the original job ID. A changed payload with the same key returns 409. | Inspect the [async job fixture](../tests/integration/test_gateway_async_runs.py) and request fingerprint. |
| Client-owned trace | A second client's key receives 404. The authorized key sees source metadata without snippets. | Check key ownership and evidence scopes in the [trace fixture](../tests/integration/test_gateway_trace_access.py). |

Passing these checks covers the source contract. Provider availability,
installed authentication and signed Windows qualification require separate
evidence.

## Architecture orientation for developers

Read these first:

1. `docs/ARCHITECTURE.md`
2. `docs/INTERFACE_INTEGRATION.md`
3. `docs/DATA_ARCHITECTURE.md`
4. `docs/SECURITY_ARCHITECTURE.md`
5. `docs/PRODUCT_REQUIREMENTS.md`
6. `docs/KA_TRUTHCORE_VALIDATION_DOSSIER.md`
7. `docs/VERIFICATION_VALIDATION_REPORT.md`
8. `docs/generated/PRODUCTION_CONTRACT_INDEX.md`

The current request lifecycle is:

```text
frontend prompt
  -> Flask API/security envelope
  -> DMRF control plane
  -> TruthGate
  -> tier classification
  -> 17-axis routing
  -> DSQP persona construction
  -> TruthCore workflow planning
  -> model/tool execution when required
  -> evidence/convergence policy
  -> memory/audit/artifact persistence
  -> trace review/export
```

### Historical 4.4.3 installed qualification identity

The earlier 4.4.3 engineering installer was built from source commit
`171ba1db39a915aacc5a2ca1c108d03d4d9cb15b`. The 359,111,112-byte artifact
has SHA-256
`a9c803808dad8c7b552737a068bbbbd53dea421d33d170808ec3d11d6d377c5a`.
It is unsigned. Integrity, NSIS, 6,100-file payload, packaging-resource, and
package-owned portable `/ready` checks pass; readiness completed in 56,001 ms
with verified descendant ownership. Core files in the running Program Files
copy match the extracted payload and loopback health/readiness pass. The
install action, upgrade, repair, uninstall, provider chat, and all other
retained CP19-M acceptance remain open. Use
`docs/RELEASE_READINESS_RECORD.md` for the separate last-installed
qualification identity. Never transfer installed results between artifact
hashes.

### Phase 19 KA integration boundary

Retained CP18-B work replaced the conflicting KA registries/engines with one
generated manifest and canonical controller. Phase 18 subsequently reached 213
unique implementation owners and zero source gaps, but
CP18-D failed the whole-application wiring audit. Phase 19 is therefore the
active integration authority; CP19-L passed and CP19-M exact-artifact installed
acceptance remains open. Before changing a KA identity or purpose, update the reviewed CP18-A
crosswalk and preserve compatible aliases. Do not join historical metadata to
an implementation by numeric ID unless the manifest proves semantic identity.

CP19-A passed on 2026-07-25. Run
`python scripts/build_ka_integration_authority.py --check` and
`python scripts/verify_ka_integration_authority.py` after changing owner,
consumer, stage, selector, effect-port, workflow-disposition, or evidence
metadata. The generated 213-row JSON/CSV authority under
`reports/production-readiness/2026/phase-19/` is planning and verification
metadata carried by the one runtime manifest, not another executable registry.
The Trace Explorer likewise treats `TraceStage.outputs.refinement` with schema
`dle.canonical-refinement-result.v1` as the sole nested refinement receipt. UI
work may render selected governance fields from that object, but must not create
a second persistence model or competing trace route. Run the Trace Detail page,
trace persistence, aggregate bundle, TypeScript, and lint gates after changing
this presentation path.
The CP19-A checkpoint baseline was 726 passing KA tests. CP19-B then migrated
all existing production callers to the typed result boundary: 621 production
Python files scanned, 18 caller/API/SDK surfaces verified, 32 typed call sites,
and zero legacy result calls. CP19-C adds
`backend/knowledge_algorithms/selection.py`, generated fixtures under
`tests/knowledge_algorithms/phase19/`, and
`scripts/verify_ka_selector_dag.py`. It verifies 213 positive and 213 negative
cases, a base 119-edge zero-cycle graph, bounded concurrency/budgets/cancellation,
and proposal-only effects. The KA/Python-SDK suite passes 781 and the full
CP19-C source suite passes 2,499 with 18 skipped. CP19-D adds typed
`GovernedReasoningState`, transport-neutral L1-L10 stage executors, a
production-mode selector-backed L1 recipe, causal/release regressions, and
durable layer/KA trace binding inside the one governed orchestrator. CP19-E
registers and production-admits all 14 L9/L10 KAs, derives invocation lists
from committed child traces,
redacts PII from release and trace state, and fails closed on required
failure/timeout, containment, confidence, recursion, promotion, and false
effect receipts. Its focused set passes 104 and the full source suite passes
2,522 with 18 skipped. CP19-F then production-admits the deterministic
`KA-012` -> `KA-013` -> `KA-030` persona chain, corrected the CP19-F graph to
132 edges/zero cycles, consumes all four axes 8-11 profiles, preserves dissent
and measured sufficiency without inventing confidence, and makes the result
causal to the one provider prompt. CP19-G canonical 12-step refinement is
also complete: one manifest registry accounts for all 12 steps, executes new
applicable KAs through the selector/DAG, makes zero provider subcalls, permits
one rewrite, revalidates L6-L10, and leaves memory/lifecycle work as an
unapplied proposal. The CP19-G manifest had 29 production-enabled
capabilities and 131 dependency edges with zero cycles. CP19-H then connects
the Truth/data/knowledge lifecycle. CP19-I connects bounded simulation,
MCP/security/operations, provider monitoring, durable jobs, and authoritative
effect receipts, and enforces `max_effects` before execution. The CP19-I
manifest production-enabled 149 capabilities with 136 zero-cycle dependency
edges. CP19-J adds the authenticated `/api/v1/ka/runs` plan, status, execute,
cancel, result, trace, artifact, and effect contract plus matching Python,
TypeScript, and desktop clients. Requests and results are encrypted at rest;
list/status data are content-free; idempotency and visibility are bound to the
exact session-or-key principal. High/critical and effect-oriented plans require
the copy-once exact-plan token. Compatibility one-shot execution still routes
through the selector and rejects work that requires review. Production workers
coordinate each run with a content-free Redis lease, renew it while executing,
and fail an unleased interrupted run without replaying it.

Implement Phase 19 in its required order: result-contract parity; manifest
selector and bounded dependency DAG; the canonical ten-layer path; corrected
fail-closed L9/L10; causal KA-backed Quad Persona/DSQP; one production 12-step
refinement workflow; Truth/data/knowledge and extended-subsystem service ports;
API/SDK/desktop workflow; and the 213-row per-KA proof matrix. Every KA has one
implementation owner and one primary owning subsystem. All other consumers use
the canonical controller; none may create a second implementation, registry,
selector, private execution path, or competing refinement workflow.

The following CP18-C batch notes are retained historical source-completion
evidence, not proof of current application integration. Batch 01 qualified 11
existing implementations by replacing unrecorded-random/mock outputs with
bounded deterministic behavior or honest
effect proposals. Its full KA regression is 469 passed. Continue in semantic
batches, retain one individually named test per KA, and never convert a proposed
effect into an applied-effect claim without the authoritative service receipt.

CP18-C Batch 02 restored eight original-design analysis capabilities under
canonical 1000-series IDs. Restored files follow
`ka_<canonical-number>_<capability>.py`; the inventory resolver accepts exactly
one such source per restored ID and fails on multiple owners. Add a bounded JSON
Schema example to every new top-level input model so API/UI tooling and the
generic contract harness can construct a valid representative request. Current
authority is 140 implementations and 73 gaps; the KA suite is 493 passed.

CP18-C Batch 03 restores eight governed decision-support KAs. Keep admission,
measurement, and coverage algorithms read-only: they return a decision and
limitations, never start work, mutate state, or convert agreement/statistical
deviation into truth. Current authority is 148 implementations and 65 gaps; the
KA suite is 517 passed.

CP18-C Batch 04 restores the final six missing original-design
knowledge-evolution KAs. Drift/alignment/lineage algorithms evaluate
caller-supplied snapshots and graphs; composition outputs remain unverified
evidence-linked candidates; memory patches and ontology resolutions remain
versioned proposals for owning-service authorization. Each canonical ID has one
source owner and one named semantic test. Current authority is 154
implementations and 59 gaps; the KA suite is 536 passed.

CP18-C Batch 05 restores ten lifecycle-governance KAs. Keep provenance,
privacy, scoring, drift, and usage algorithms observational; keep graph,
schedule, tier, and lifecycle outputs as owning-service proposals. The
authority is 164 implementations and 49 gaps; the KA suite is 567 passed.

CP18-C Batch 06 restores eight policy/release KAs. Policy and compliance
algorithms compare declared versions/results; archive, trust, quarantine,
review, and release outputs remain owning-service proposals. The authority is
172 implementations and 41 gaps; the KA suite is 592 passed.

Run both `python scripts/verify_ka_capability_inventory.py` and
`python scripts/verify_ka_runtime_authority.py` after any manifest, controller,
adapter, SDK catalog, or KA identity change. These gates reject duplicate
canonical semantics, multiple owners for one implementation, stale generated
catalogs, and private runtime bypasses.

All production KA work uses the canonical typed execution context/result/effect/
trace contract. Pure algorithms return typed values or proposals. Effectful
algorithms call only approved app-owned service ports after policy,
authorization, confirmation, idempotency, and transaction checks and must return
the authoritative receipt. Do not add direct provider/database/queue/network
paths, SDK-local handlers, generic success fallbacks, or silent exception skips.

Every canonical KA requires:

1. strict input/output schemas, version, limitations, prerequisites,
   determinism/seed policy, risk, budgets, and stable failures;
2. a selector fixture proving when it is and is not chosen;
3. at least one real owning-subsystem call path;
4. one individually named functional test of its production entry point;
5. applicable boundary, failure, security, cancellation, idempotency,
   side-effect/recovery, and performance tests;
6. causal trace assertions covering ID/version/input/output/dependencies/status/
   duration/evidence/effect receipt.

Run the focused KA/manifest/call-path tests before the full backend, SDK,
frontend, Electron/browser, security, documentation, and packaging-smoke gates.
Phase evidence belongs under
`reports/production-readiness/2026/phase-19/`; retained Phase 18 identity and
source evidence remains under its historical phase directory.

## Candidate training-dataset export tooling

`backend/dataset_exporter/` converts caller-supplied or persisted, explicitly
released traces into candidate SFT or status-labelled PRM records. It is an
owner-operated export tool, not a background training pipeline. Redaction is
mandatory. The database/API does not expose DPO because current trace storage
does not persist a governed rejected candidate.

The CLI accepts JSONL trace dictionaries rather than generating sample evidence:

```powershell
python -m backend.dataset_exporter.cli --input-jsonl .\datasets\released-traces.jsonl --type sft --format jsonl --out .\datasets\sft-export.jsonl
```

Optional runtime usage capture is owner-controlled and default-off through the
`training_data_capture_enabled` feature flag. When enabled, only committed,
release-authorized, non-quarantined traces are redacted and staged under the
app-owned `runtime_root/datasets/capture/` directory. Capture is export-only:
it never trains a model, never authorizes DPO, and a capture failure does not
alter the already-committed governed result.

The owner may inspect or change the setting in **Settings → Dataset exporter**
or through the authenticated admin route:

```http
PUT /api/v1/dataset/capture-settings
{"enabled": true, "reason": "owner_enable_runtime_capture"}
```

Exports using `source=capture` reapply the same release, confidence, redaction,
and output-path controls as database-backed exports.

Run the focused verification with:

```powershell
python -m pytest tests/backend/test_dataset_exporter.py tests/backend/test_runtime_capture.py --no-cov -q --tb=short -rE
cd frontend
npx vitest run components/settings/DatasetExporterSettings.test.tsx
npx eslint components/settings/DatasetExporterSettings.tsx components/settings/DatasetExporterSettings.test.tsx
```

Do not reinterpret PRM stage-status labels as externally validated rewards or
enable DPO without durable chosen/rejected provenance.

## Local run modes

### Fast local mode

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\start_local_stack.ps1
```

### Full local data stack

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\start_local_stack.ps1 -WithDataServices
```

### Docker Compose data services

```powershell
docker compose up -d db redis neo4j minio
```

`docker-compose.yml` publishes every port on `127.0.0.1` only, and
`tests/unit/test_cloud_dockerfile.py` fails if a service publishes on all
interfaces. It is a developer convenience; the packaged desktop app starts its
own app-owned services.

### Stop local stack

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\windows\stop_local_stack.ps1
```

## Build and packaging

### Frontend build

```powershell
npm --prefix frontend run build
```

### Electron compile

```powershell
npm --prefix frontend run electron:build
```

### Desktop installer

Use the locked Python build environment and 7-Zip on a Windows x64 build host.
Set `DLE_BACKEND_BUILD_PYTHON` to the interpreter used for the locked environment
if it differs from the default. The preparation step retrieves the upstream
Windows archive, its software inventory and the English model. It checks the
hashes in [the OCR lock](../config/windows-ocr.json) before extraction. It
does not launch the upstream installer.

```powershell
.\scripts\windows\prepare_ocr.ps1 -Fetch
npm --prefix frontend run electron:dist
```

For an offline build, put the two files named by `installer` and `inventory`
in the lock alongside `eng.traineddata` in a local directory. Use
`./scripts/windows/prepare_ocr.ps1 -Inputs C:\build-inputs\ocr` instead
of the fetch command. Use `-SevenZip` to specify a non-default 7-Zip path.
The cached directory `.build-tools/ocr` must match the lock. Move a stale
cache aside before staging a different revision.

The backend build checks the packaged engine and English model under
`ocr` beside the executable. Repeat the document check without starting the
server or requesting a model response.

```powershell
.\dist\DataLogic_Backend\DataLogic_Backend.exe --verify-document-processing
```

For source development on another platform, provide a local `tesseract`
executable on PATH and the English language data. The packaged Windows app
only uses its adjacent runtime. Missing files and timeouts are errors.

### Packaging smoke, integrity, and NSIS governance

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\verify_nsis_governance.ps1 -RepoRoot (Get-Location).Path
.\.venv\Scripts\python.exe scripts\verify_installer_integrity.py --require-artifacts
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\run_packaging_smoke.ps1 -RepoRoot (Get-Location).Path
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\windows\run_packaging_smoke.ps1 -RepoRoot (Get-Location).Path -Mode installer
```

## Daily testing workflow

### Bootstrap smoke check

```powershell
.\.venv\Scripts\python.exe .\scripts\test_smoke.py
```

### Developer environment doctor

```powershell
.\.venv\Scripts\python.exe .\scripts\dev_doctor.py --skip-ports
```

### Backend suite

```powershell
.\.venv\Scripts\python.exe -m pytest tests --maxfail=20 -rE
```

### Coverage measurement

Coverage is a hard CI gate. Keep the Python and frontend denominators separate:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q --cov=backend --cov=core --cov-report=term --cov-report=json:coverage-python.json
python scripts/verify_python_coverage.py --report coverage-python.json --minimum 80
npm --prefix frontend run test:coverage
```

The clean 2026-08-27 qualification is 80.29% for `backend/`, 80.67% for
`backend/security/`, and 81.07% for `core/`. Frontend V8 coverage is 89.54%
statements, 80.69% branches, 86.11% functions, and 91.36% lines. The Python
verifier and Vitest thresholds independently require every result to be at
least 80.00%; these figures are not blended into a whole-app percentage.

### Backend contract, parity, and security sweeps

```powershell
.\.venv\Scripts\python.exe -m pytest -q --no-cov tests\contract\test_api_contract.py
.\.venv\Scripts\python.exe -m pytest -q --no-cov tests\parity\test_local_mode_parity.py
.\.venv\Scripts\python.exe -m pytest -q --no-cov tests\security\test_security_headers.py tests\security\test_request_limits.py
```

### Frontend tests

```powershell
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
```

### Frontend E2E and visual regression

```powershell
cd frontend
npm run test:e2e -- tests/e2e/route-sidebar-smoke.spec.ts
npm run test:e2e:visual
cd ..
```

### Provider/model validation

This owner-run script makes live availability checks with configured keys.
Keep it out of the offline exercise and defer it while paid runs are blocked.

```powershell
.venv\Scripts\python.exe .\scripts\verify_api_keys.py
```

### Local data plane validation

```powershell
.venv\Scripts\python.exe .\scripts\verify_local_data_stack.py
python .\scripts\validate_schema_parity.py --report reports\schema_parity_report_local.json
```

### Documentation reference validation

```powershell
.venv\Scripts\python.exe .\scripts\verify_docs_references.py
```

### Governance checks

```powershell
python .\scripts\verify_environment_parity.py --strict --json-report reports\environment_parity_report_local.json
python .\scripts\verify_lockfiles.py --json-report reports\lockfile_governance_report_local.json
python .\scripts\dev\run_precommit_checks.py
```

## Repository structure

```text
DataLogicEngine/
├── app.py                 # Flask app assembly, middleware, route registration
├── backend/               # Backend services, DMRF, Truth Engine, storage, security, APIs
├── core/                  # Core axes, FROST, knowledge framework primitives
├── frontend/              # Next.js UI and Electron runtime
├── scripts/               # Local ops, validation, packaging, governance scripts
├── tests/                 # Backend tests
├── docs/                  # Active docs, diagrams, ADRs, archived material
├── sdk/                   # SDKs
├── models.py              # SQLAlchemy model layer
└── .github/workflows/     # CI, deploy, and release signing workflows
```

## Important backend areas

| Area | Path | Purpose |
|---|---|---|
| App assembly | `app.py` | Flask app, middleware, route registration, health/metrics. |
| DMRF | `backend/dmrf/` | AI control plane. |
| Truth Engine | `backend/truth_engine/` | TruthGate, TruthCore, TruthMemory, TruthLink. |
| DSQP | `backend/dsqp/` | Seven-part personas for axes 8-11, generated per query by the cloud model with a deterministic fallback. |
| Axes | `core/axes/` | 17-axis model and Axis 17 FROST mode. |
| Storage | `backend/storage/` | connection manager, graph, vector, object, USKD memory graph. |
| Memory | `backend/memory/` | UnifiedMemory structured reasoning memory. |
| Security | `backend/security/` | desktop auth, DPAPI, encryption, export integrity, guardrails. |
| LLM Gateway | `backend/llm_gateway/` | provider routing and model access. |
| Tracing | `backend/tracing/` | trace/run surfaces. |

## Important frontend areas

| Area | Path | Purpose |
|---|---|---|
| Root layout | `frontend/app/layout.tsx` | Provider stack, sidebar, nav, disclosure, desktop status. |
| Chat | `frontend/app/chat/`, `frontend/components/Chat/` | Enterprise AI interaction surface. |
| Trace | `frontend/app/runs/`, `frontend/lib/api/trace.ts` | Trace Explorer and run review/export. |
| Knowledge | `frontend/app/knowledge/`, `frontend/components/knowledge/` | Sources tab (ingestion, memory) and Graph tab (node/edge review). `/graph` redirects here. |
| Trace review | `frontend/app/runs/` | Trace Explorer with gate verdicts and confidence summaries. `/truth-engine` redirects here. |
| MCP hub | `frontend/app/mcp/`, `frontend/components/mcp/` | Connector/server management. |
| Admin | `frontend/app/admin/` | Admin compliance/provider/MCP views (single owner; no user management). |
| Runtime policy | `frontend/lib/runtime/policy.ts` | local/hybrid/cloud runtime behavior. |
| Electron | `frontend/electron/` | desktop shell and safe IPC bridge. |

## API development rules

1. New application routes should use canonical `/api/v1/*` paths.
2. Legacy `/api/*` aliases are compatibility-only and must emit transition/deprecation headers where applicable.
3. Canonical API auth failures must return JSON-native `401`, not browser redirects.
4. Malformed canonical API requests should return deterministic validation errors.
5. Route changes require contract tests.
6. High-risk route changes require integration and security regression tests.
7. Update `docs/INTERFACE_INTEGRATION.md` when public route behavior changes.

## Data development rules

1. Keep SQL schema changes migration-controlled.
2. Do not use `AUTO_CREATE_SCHEMA=true` outside disposable local workflows.
3. Run schema parity validation after model/migration changes.
4. Use app-owned storage modes unless architecture explicitly approves a different runtime model.
5. Object-store keys must not allow absolute paths, null bytes, or traversal.
6. ChromaDB/Neo4j/USKD/UnifiedMemory changes should update `docs/DATA_ARCHITECTURE.md` when behavior changes.

## Documentation maintenance

Follow the [documentation standards](DOCUMENTATION_STANDARDS.md) for
headers, revisions, review, archive moves and collection updates. Record
product changes in the [application changelog](../CHANGELOG.md). Run the
collection check from the repository root before opening a pull request.

   ```powershell
   .venv\Scripts\python.exe .\scripts\document_control.py check --base HEAD
   .venv\Scripts\python.exe .\scripts\verify_doc_authority.py
   .venv\Scripts\python.exe .\scripts\verify_documentation_bom.py
   .venv\Scripts\python.exe .\scripts\verify_product_user_docs.py
   .venv\Scripts\python.exe .\scripts\verify_engineering_assurance_docs.py
   .venv\Scripts\python.exe .\scripts\verify_document_replacement_closure.py
   .venv\Scripts\python.exe .\scripts\verify_submission_dossier.py
   .venv\Scripts\python.exe .\scripts\verify_documentation_truth.py
   ```

   The verifiers rewrite evidence JSON under `reports/production-readiness/`;
   commit those only when their content, not just a timestamp, changed.
Keep `AGENTS.md` under 8 KiB.

## Local workflow notes

1. `/api/v1/*` is the supported REST surface for application integrations.
2. Older `/api/*` aliases are compatibility-only.
3. `AUTO_CREATE_SCHEMA=true` is local-only.
4. Run `dev_doctor` before escalating local setup issues.
5. Keep Python/Node versions aligned with CI.
6. Prefer deterministic tests without external network calls unless specifically validating provider integration.
7. Update docs and diagrams when code changes architecture, routes, storage, security, or release behavior.

## Related documents

1. `docs/ARCHITECTURE.md`
2. `docs/INTERFACE_INTEGRATION.md`
3. `docs/DATA_ARCHITECTURE.md`
4. `docs/VERIFICATION_VALIDATION_REPORT.md`
5. `docs/ADMINISTRATOR_OPERATIONS_GUIDE.md`
6. `docs/VERIFICATION_VALIDATION_REPORT.md`
7. `docs/INSTALLATION_GUIDE.md`
8. `docs/DEVELOPER_GUIDE.md`

## Change notes for v2.7.0

1. Updated version/date for the July 2026 rebuild documentation refresh.
2. Made the backend-before-installer packaging order explicit for local developers.
3. Added installer integrity plus installer-mode smoke validation to the daily packaging workflow.
4. Removed Anthropic from the user-facing provider setup list; current app settings support OpenAI and Google/Gemini.

## Change notes for v2.6.0

1. Added document metadata with explicit version and update date.
2. Updated setup to use `npm ci` and current readiness checks.
3. Added architecture orientation for DMRF, Truth Engine, 17-axis, DSQP, memory, and trace/export lifecycle.
4. Added current backend/frontend area maps.
5. Added API and data development rules.
6. Expanded daily testing workflow to include contract, parity, security, schema, docs, environment, lockfile, packaging, and governance checks.
7. Added documentation metadata standard for future document updates.
