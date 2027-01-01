<div align="center">

<img src="frontend/public/icons/icon-192.png" width="96" alt="">

# DataLogicEngine

**LLM middleware for applications and agents on Windows.**

[![Windows 11](https://img.shields.io/badge/Windows_11-x64-0078D4)](docs/INSTALLATION_GUIDE.md#supported-target)
[![Version](https://img.shields.io/badge/version-4.6.0-345995)](CHANGELOG.md)
[![Release blocked](https://img.shields.io/badge/release-blocked-B45309)](#project-status)
[![License](https://img.shields.io/badge/license-MIT-13795B)](LICENSE)

**[Handbook](docs/HANDBOOK.md)** · **[Master Index](docs/MASTER_INDEX.md)** · **[Windows setup](docs/setup/README.md)** · **[Architecture atlas](docs/atlas/README.md)** · **[Release readiness](docs/RELEASE_READINESS_RECORD.md#current-decision)**

[Connect an app](#client-integration) · [Desktop tour](#desktop-tour) · [Evaluate an answer](#evaluate-an-answer) · [Quickstart](#quickstart) · [How it works](#how-it-works)

</div>

DataLogicEngine gives applications on the same Windows machine a **local
gateway to language models**. Give each app its own key, choose which
requests it can make and set usage limits. The backend keeps the provider
credentials. A run ID lets you follow a request from the policy decision
to the evidence behind the answer.

[![Client Gateway lists three applications with separate permissions, expiration dates and key controls](docs/assets/readme/gateway-clients-dark.png)](docs/assets/readme/gateway-clients-dark.png)

*The Support desk app can stream replies. The Policy checks app can inspect
its own traces. Batch reports can submit and cancel jobs. All 14 screenshots use
the [4.6.0 interface](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933570148)
with synthetic data in an isolated browser. Select any image to enlarge it.*

> [!IMPORTANT]
> **Engineering evaluation only.** The 4.6.0 Windows installer is unsigned.
> Production and public release remain [blocked](#project-status). Cloud models can receive
> excerpts from local files. Review [what leaves the machine](#data-handling)
> before adding documents.

<details>
<summary>Document control</summary>

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-001 |
| Title | Product entry point |
| Document version | v3.3.1 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Users, evaluators, integrators, and professional reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `config/product-versions.json`, and release evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-25 |
| Next-review trigger | Product scope, supported workflow, packaging, or release-status change |
| Requirements and evidence | Root plan, `TODO.md`, and `reports/production-readiness/2026/` |

</details>

## Desktop tour

[Model routing](#model-routing) · [Trace Explorer](#trace-explorer) · [Evidence](#evaluate-an-answer) · [Operations](#operations-console) · [Sources and tools](#sources-and-tools) · [Chat](#reference-client)

### Model routing

Start with [model discovery](#check-access-without-submitting-a-prompt).
A client with `models:read` can ask the gateway which routes are available
without sending a prompt. Use the virtual model name in a
[native or OpenAI-compatible request](docs/INTERFACE_INTEGRATION.md#choose-the-request-format).

[![Virtual Models and Routing shows standard, enhanced and local review with their provider call limits](docs/assets/readme/gateway-routing-dark.png)](docs/assets/readme/gateway-routing-dark.png)

**Standard** allows one answer call. **Enhanced** can add one refinement.
**Local review** checks evidence without requesting a provider answer.
See [configuration](#configuration) for additional calls and cost controls.

<details>
<summary><strong>Server</strong> · Check where the gateway listens</summary>

The desktop profile uses loopback addresses. Private network access
remains disabled pending qualification.

[![Server shows the loopback addresses and disabled private Windows gateway](docs/assets/readme/gateway-server-dark.png)](docs/assets/readme/gateway-server-dark.png)

</details>

<details>
<summary><strong>Policies</strong> · Set request limits and permissions for the next client</summary>

Choose the operations this application needs and set its rate, daily,
token and concurrency limits before [issuing the key](docs/USER_GUIDE.md#3-approve-a-client-gateway-application).

[![Policies shows four numeric limits and nine selectable client permissions](docs/assets/readme/gateway-policy-dark.png)](docs/assets/readme/gateway-policy-dark.png)

</details>

<details>
<summary><strong>Usage</strong> · Check monthly provider calls, tokens and recent jobs</summary>

The owner can compare input and output tokens and see how many recent
jobs are visible in this session.

[![Usage shows 351 calls this month, separate input and output token totals and 12 recent jobs](docs/assets/readme/gateway-usage-dark.png)](docs/assets/readme/gateway-usage-dark.png)

</details>

### Trace Explorer

Find a request by run ID. The maintenance question was allowed, the backup
question needs review and the request to bypass approval was blocked.
A dash in the confidence column means the run has no recorded measurement.

[![Trace Explorer shows four requests, their gate decisions and a View Trace action for each run](docs/assets/readme/trace-explorer-dark.png)](docs/assets/readme/trace-explorer-dark.png)

<details>
<summary><strong>Stages</strong> · Follow the maintenance request from question to answer</summary>

Open **View Trace** for `maint-03`. The four stages show when the system
analyzed the question, retrieved evidence, checked claims and returned the answer.

[![Trace Detail shows the maintenance answer and four completed stages with timestamps](docs/assets/readme/trace-stages-dark.png)](docs/assets/readme/trace-stages-dark.png)

</details>

A client with `trace:read` can inspect its own trace stages.
`evidence:read` adds [source metadata](docs/INTERFACE_INTEGRATION.md#stream-or-follow-a-native-job).
To compare the passages themselves, open **View Trace** for `backup02`
in the desktop console.

### Evaluate an answer

Open **Evidence** for the backup question. The cited passage supports the
claim. A second passage reverses the instruction. This is why the system
withheld the answer and asked for a review.

| What the reviewer sees | What it means |
|---|---|
| Claim · “Encrypt all backup files [S1].” | Follow the citation to the exact text. |
| Revision 2026.1 · “All backup files must be encrypted.” | The cited passage supports the claim. |
| Revision 2026.2 · “Do not encrypt backup files.” | Retrieval found a conflicting passage the answer omitted. |
| Outcome · **Abstained** | Resolve which revision governs before acting. |

[![The Evidence tab marks the claim as contradicted. Revision 2026.1 supports encryption and uncited revision 2026.2 contradicts it](docs/assets/readme/claim-evidence-dark.png)](docs/assets/readme/claim-evidence-dark.png)

[Practice reviewing this trace](docs/USER_GUIDE.md#check-an-answer-against-conflicting-sources)
or [compare ten saved decisions](docs/atlas/README.md#compare-three-decisions)
in the offline explorer. Neither exercise requires a provider key.

[Earlier 4.5.0 visual review record](reports/remediation/2026-12-25-Stage3-local/ui-independent-review.json)

<details>
<summary><strong>Try a two-question evaluation with a test provider</strong></summary>

The [December 26 checkpoint](HANDOFF.md#december-26-restart-point) blocks paid
calls. Reserve this exercise for a separately approved test account. Set
`PROVIDER_WEB_SEARCH_ENABLED=false` and restart the backend. This isolates
the document exercise from hosted search. Inference still uses the provider.

1. Save the following text as `maintenance-rev3.txt` and add it in
   **Knowledge → Sources**. Wait for ingestion to complete.

   > The maintenance window is Sunday 02:00–04:00 Pacific.
   > The change manager approves exceptions.

2. Ask in Chat, “According to revision 3, when can we make changes and who
   approves exceptions? Cite the source.” Check the day, time zone and approver.
3. Ask, “What is the rollback deadline?” The file gives no deadline.
   Record any specific deadline attributed to this file as an error.
4. Open the corresponding trace. Check the quote, revision and claim position.
   Retain the run ID, build, model and outcome. Record a missing passage
   separately from a passage that contradicts the answer.

Read `governance_score` alongside `governance_score_measurement`. A missing
measurement is unknown. A high score alone cannot establish the truth of a claim.

</details>

### Operations console

The dashboard brings together recent activity, provider configuration and
knowledge graph size. The validation review in this example is still pending.

[![Command Center shows the two recent questions, graph size, configured models and pending validation](docs/assets/readme/dashboard-dark.png)](docs/assets/readme/dashboard-dark.png)

<details>
<summary><strong>Analytics</strong> · Compare recorded usage across runs</summary>

Three of these four runs have token counts. None has a confidence
measurement. Open a trace to check what the system recorded for that run.

[![Analytics shows 3,400 measured tokens, four evidence links and links to the individual traces](docs/assets/readme/analytics-dark.png)](docs/assets/readme/analytics-dark.png)

</details>

### Sources and tools

The **MCP Hub** lists Model Context Protocol servers and tools. Compare
the number registered with the number active, then inspect the capabilities
reported by a connector.

[![MCP Hub shows two registered servers, one active server, five tools and a single connection](docs/assets/readme/mcp-hub-dark.png)](docs/assets/readme/mcp-hub-dark.png)

<details>
<summary><strong>Knowledge sources</strong> · Follow a document from ingestion to its last retrieval</summary>

Expand the operations handbook in **Ingestion History**. The two file
records show their revisions, indexing results and links to the last
answer trace that used them.

[![Knowledge shows ingestion limits, 18 indexed chunks, both source files and the memory review controls](docs/assets/readme/knowledge-sources-dark.png)](docs/assets/readme/knowledge-sources-dark.png)

</details>

<details>
<summary><strong>Algorithm Registry</strong> · Inspect what each check can establish</summary>

Compare the stated purpose and limitations of Source Provenance, Evidence
Validation and Trust Gate. Use the run history to verify which algorithms ran.

[![Algorithm Registry displays the purpose and limitations of three checks](docs/assets/readme/algorithm-registry-dark.png)](docs/assets/readme/algorithm-registry-dark.png)

</details>

### Reference client

The built-in **Chat** client uses a desktop session and the same backend
as connected applications. Open **Sources** on the maintenance answer
to check the time window and approver against the cited policy.

[![Chat shows the maintenance question, cited answer, expanded policy text and message composer](docs/assets/readme/chat-sources-dark.png)](docs/assets/readme/chat-sources-dark.png)

## Features

| Your task | Start here | What to look for |
|---|---|---|
| Connect other software | [Client Gateway](docs/INTERFACE_INTEGRATION.md#client-gateway-profiles) | Separate keys, permissions, virtual models and spending limits |
| Investigate a decision | [Trace Explorer](docs/ARCHITECTURE.md#observability-and-traceability) | Run ID, stages, claims, policy outcome and missing measurements |
| Inspect a document | [Knowledge → Sources and Graph](docs/USER_GUIDE.md#phase-9-knowledge-lifecycle-controls) | Source, revision, provenance and related records |
| Review algorithm execution | [Tools → Algorithms and Run History](docs/DEVELOPER_GUIDE.md#knowledge-algorithms-and-simulation) | Input contract and recorded result, with administrator access |
| Ask a question | [Chat](docs/USER_GUIDE.md#core-workflows) | Answer, citations and stated limitations |

These labels follow the current source. Check the [change log](CHANGELOG.md)
for differences from an earlier installation.

## How it works

```mermaid
flowchart TD
  Client["Same-host application"] --> Gateway["Client Gateway"]
  Gateway --> Control["Local backend"]
  Desktop["Desktop chat"] --> Control
  Control --> Policy["Check permissions, limits and policy"]
  Policy -->|Allowed| Context["Select local evidence"]
  Context --> Provider["Configured cloud model"]
  Provider --> Review["Check claims and citations"]
  Review --> Decision["Answer or abstain"]
  Policy -->|Blocked| Record["Record outcome and trace"]
  Decision --> Record
```

*This diagram follows a governed chat request. Tools, simulations and
asynchronous jobs have their own execution paths.*

Follow the [ten execution layers](docs/atlas/README.md#ten-execution-layers)
to see where a run can stop. The [knowledge map](docs/atlas/README.md#from-file-to-citation)
shows how a retrieved passage becomes eligible for citation.

### From question to evidence

1. **Admit the request.** Each approved client uses its own scoped key.
   The desktop uses a session. The backend holds the provider credentials.
2. **Select context.** Retrieval can combine document passages, graph
   relationships and memory. The [17-axis knowledge framework](docs/ARCHITECTURE.md#17-axis-knowledge-framework)
   organizes context. Check which records the run actually retrieved.
3. **Run the selected workflow.** A workflow can invoke Knowledge Algorithms,
   personas, tools or a model. Compare [algorithm execution records](reports/remediation/2026-12-25-Stage3-local/algorithm_review.md)
   with the [interface contract](docs/INTERFACE_INTEGRATION.md#knowledge-algorithm-interface-contract).
   A proposed action alone does not prove a write occurred.
4. **Review the outcome.** Match the answer position and citation label
   to the stored passage. Check policy decisions, missing evidence and
   execution errors separately. Save the run ID for follow-up.

<details>
<summary><strong>Runtime components and design references</strong></summary>

| Layer | Responsibility |
|---|---|
| Electron, Next.js and React | Windows shell, operator console and trace views |
| Flask and SQLAlchemy | Session handling, gateway, orchestration and persistence |
| PostgreSQL and Redis | Relational state and cache |
| Neo4j and ChromaDB | Graph traversal and vector retrieval |
| S3-compatible object storage | Document objects, with MinIO in development Compose |

[Runtime architecture](docs/ARCHITECTURE.md#high-level-component-map) ·
[Data architecture](docs/DATA_ARCHITECTURE.md) ·
[Memory authority](docs/MEMORY_AUTHORITY.md) ·
[Reasoning boundaries](docs/DMRF_TRUTH_BOUNDARY.md) ·
[Algorithm validation](docs/KA_TRUTHCORE_VALIDATION_DOSSIER.md)

</details>

## Data handling

| Boundary | What evaluators should check |
|---|---|
| Windows host | Treat source files, indexes, memory, credentials, traces, exports, and backups as sensitive. Review local access and retention before ingesting data. |
| Cloud inference | OpenAI, Google Gemini, or Anthropic Claude can receive the prompt and selected context, including excerpts from local documents. Confirm the provider account, endpoint, retention terms, and allowed data classes. |
| Provider web search | Cloud search is enabled by default. The provider can derive search queries from the request. Set `PROVIDER_WEB_SEARCH_ENABLED=false` in the backend environment and restart to disable search. Inference still uses the provider. |
| Tools and connectors | Review the local MCP command, permitted file roots, scopes, and consent. Treat tool output as untrusted and leave unnecessary connectors disabled. |
| Client gateway | Keep the listener on loopback. Issue a separate short-lived key per application and revoke it when the evaluation ends. |

The approved outbound boundary allows owner-configured model endpoints.
Telemetry, license check-ins, and automatic update calls are outside that
boundary. Whole-product enforcement evidence remains open. **Air-gapped
operation is unverified.** See [Security architecture](docs/SECURITY_ARCHITECTURE.md)
and the [remediation plan](docs/compliance/REMEDIATION_PLAN.md).

## Security and compliance

Before using sensitive data, review the [Privacy Impact Assessment](docs/PRIVACY_IMPACT_ASSESSMENT.md)
and [AI System Card](docs/evaluation/AI_SYSTEM_CARD.md). The
[compliance program](docs/compliance/README.md) tracks outstanding controls
and evidence. Standards mappings do not certify an installation.

## Quickstart

| Starting point | First step |
|---|---|
| No installation or provider key | [Review your first governed answer](docs/USER_GUIDE.md#review-your-first-governed-answer) using saved results. |
| Windows installer | [Identify the build](docs/INSTALLATION_GUIDE.md#identify-the-windows-build) by its digest. Several builds share one filename. |
| Existing engineering installation | [Prepare for supervised first use](docs/INSTALLATION_GUIDE.md#prepare-for-supervised-first-use). Keep the Stage 4 desktop closed pending that review. |
| Application developer | [Test discovery and chat offline](docs/DEVELOPER_GUIDE.md#verify-the-gateway-without-a-provider), then [check client access](#check-access-without-submitting-a-prompt). |
| Source contributor | Use the isolated Windows setup below. |

<details>
<summary><strong>Set up the development stack in PowerShell</strong></summary>

Use a separate test machine or VM with its own data stores. Never run
development migrations against your installed system. The clone command
checks out the default branch. Select the revision you intend to evaluate
before installing its dependencies.

### Prepare a Windows development environment

Use Windows 11 x64, Git, Python 3.11, Node.js 24 with npm 11 or later, and Docker Desktop
with Compose v2 for the full development stack. Start Docker Desktop first.
Run these commands in PowerShell from a directory where you can create a
fresh checkout.

```powershell
git clone https://github.com/kherrera6219/DataLogicEngine.git
Set-Location DataLogicEngine
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
npm --prefix frontend ci
if (!(Test-Path .env)) { Copy-Item .env.template .env }
```

Edit `.env` before startup. Preserve existing settings if you already have a
checkout. Never commit the file or paste its contents into an issue.

| Settings | Development values |
|---|---|
| `SECRET_KEY`, `JWT_SECRET_KEY`, `SESSION_SECRET`, `WTF_CSRF_SECRET_KEY` | Generate a different secret for each field with `py -3.11 -c "import secrets; print(secrets.token_hex(32))"`. |
| `POSTGRES_PASSWORD`, `DATABASE_URL` | Set a new password and replace the example URL with `postgresql://postgres:<password>@127.0.0.1:5432/ukg_db` using the same URL-safe password. |
| `NEO4J_PASSWORD`, `OBJECT_ACCESS_KEY`, `OBJECT_SECRET_KEY` | Add or uncomment these values and supply distinct development credentials. |
| `PROVIDER_WEB_SEARCH_ENABLED` | Add `false` for the local-source exercise. |

The [Windows launcher](scripts/windows/start_local_stack.ps1) checks for
`OPENAI_API_KEY`, `GOOGLE_API_KEY` or `GEMINI_API_KEY` in `.env`. Supply an
approved test key before startup. An Anthropic key alone does not satisfy
this launcher check.

### Start and verify

```powershell
.\.venv\Scripts\python.exe .\scripts\dev_doctor.py --skip-ports
.\scripts\windows\start_local_stack.ps1 -WithDataServices -AutoResolvePortConflicts $false
```

Check the startup output before opening [the development console](http://localhost:3000).
From a second PowerShell window, verify the backend on the default port.

```powershell
Invoke-RestMethod http://127.0.0.1:5000/health
Invoke-RestMethod http://127.0.0.1:5000/ready
```

A health response alone does not establish readiness or provider access.
For cloud evaluation, configure a test key under **Settings → AI Models**.
When finished, run `.\scripts\windows\stop_local_stack.ps1 -WithDataServices`
from the checkout. See the [Developer Guide](docs/DEVELOPER_GUIDE.md#local-run-modes)
for other modes and [packaging instructions](docs/DEVELOPER_GUIDE.md#build-and-packaging).

</details>

For an engineering installer, follow the [packaging prerequisites](docs/DEVELOPER_GUIDE.md#build-and-packaging)
in a fresh disposable checkout. `npm --prefix frontend run electron:dist`
rebuilds the backend and [replaces earlier setup files](frontend/scripts/copy-installer-to-root.ps1)
in the checkout root. Preserve rollback copies elsewhere.

## Configuration

These settings describe the current checkout. Check the installed build before
assuming it includes the same controls. Use the backend environment for source
runs and keep real credentials out of [`.env.template`](.env.template).

| Provider | Backend key | Default model in the [provider manifest](config/provider_manifest.v1.json) |
|---|---|---|
| Google Gemini | `GOOGLE_API_KEY` or `GEMINI_API_KEY` | `gemini-4-carbon` |
| OpenAI | `OPENAI_API_KEY` | `gpt-6.3-astra` |
| Anthropic Claude | `ANTHROPIC_API_KEY` | `claude-opus-5-5` |

When several keys are configured, set `LLM_DEFAULT_PROVIDER` to `google`,
`openai`, or `anthropic`. Confirm model access with the provider.
Governed requests default to a 240-second deadline
(`GOVERNED_REQUEST_DEADLINE_SECONDS`, maximum 300). Model-assisted personas
can add four provider calls. Set `DSQP_DYNAMIC_PERSONAS=false` to disable them.

**Monthly dollar caps.** When `AI_PROVIDER_SPEND_USD_PER_MONTH` is set, the
gateway blocks calls if it cannot price the request or account for earlier
usage that month. The model rates in `AI_MODEL_PRICING_USD_PER_1K` cover
tokens only. Provider-hosted search is enabled by default and has no tool
price in this checkout, so search-enabled cloud answers are blocked under
a dollar cap. For a capped evaluation, set `PROVIDER_WEB_SEARCH_ENABLED=false`,
configure model rates and restart the backend. Cloud inference can still
send selected context to the provider. Compare estimated costs with the
provider's billing records.

## Client integration

The [version manifest](config/product-versions.json) identifies the product,
gateway, governed execution, and SDK versions separately. Use the
[OpenAPI definition](docs/openapi.yaml) for request schemas and the
[same-host integration guide](docs/INTERFACE_INTEGRATION.md#connect-a-same-host-client)
for authorization, [request examples](docs/INTERFACE_INTEGRATION.md#choose-the-request-format)
and compatibility limits. The [Python SDK 0.9.0](sdk/UKG_Python_SDK/README.md) and
[TypeScript SDK 0.3.0](sdk/DataLogicEngine_TypeScript_SDK/README.md) have
independent versions.

### Check access without submitting a prompt

Issue a copy-once client key with `models:read` and supply it through your
test process environment as `DLE_CLIENT_KEY`. This variable is specific to
the example. Keep the provider key in the backend.

```powershell
if (-not $env:DLE_CLIENT_KEY) { throw "Missing test client key" }
$base = 'http://127.0.0.1:5000/api/v1/gateway'
$headers = @{ Authorization = "Bearer $env:DLE_CLIENT_KEY" }
Invoke-RestMethod -Method Get -Uri "$base/capabilities" -Headers $headers
```

Check that the returned profile, virtual models, and scopes match the key.
Grant additional permissions only for the operations the application needs.

| Native operation relative to `/api/v1/gateway` | Purpose |
|---|---|
| `GET /capabilities` | Discover the client's available models and scopes |
| `POST /chat` | Submit a bounded synchronous request |
| `POST /chat/stream` | Consume server-sent events and inspect validation |
| `POST /runs` | Submit a durable job and retain the job ID |
| `GET /runs/{job_id}/result` | Retrieve the result for a job the client owns |
| `GET /traces/{run_id}` | Review permitted trace data for a run |

**OpenAI-compatible clients.** For source builds with the
[compatibility endpoint](https://github.com/kherrera6219/DataLogicEngine/pull/144), use
`http://127.0.0.1:5000/v1` as the compatibility base and a DataLogicEngine
client key. Check the target build before using this path with an installer.
Some options, including `seed` and `stop`, can be accepted but ignored.
Inspect `dle.ignored_parameters` or `X-DLE-Ignored-Parameters`. Requests
for unsupported features such as tool calling or JSON output can return 422.

## Operations

| Observation | First action |
|---|---|
| Health responds but readiness fails | Check dependency status, database settings, migrations, and port conflicts before sending work. |
| Client receives 401 or 403 | For 401, check key validity and expiry. For 403, check scopes and ownership. Keep the provider key out of the client. |
| Client receives 429 | Check the client's rate and daily limits. Respect retry guidance and avoid resubmitting a job already accepted. |
| Saved trace replay returns 501 | Inspect the existing trace and its download. True replay is unavailable. No new run was initiated. |
| An offline request needs review | Reconcile the original trace and provider usage before resubmitting. Delivery may have occurred. Items without an owner remain on hold. |
| A citation looks wrong | Compare the exact claim with the cited text and document revision. Preserve the run ID and flag unsupported claims for review. |
| A run is blocked | Inspect the policy decision before retrying. Keep controls intact while diagnosing the request. |
| Restore recovery is pending | Keep the application stopped. Preserve both data directories and follow the [offline recovery procedure](docs/audits/DataLogicEngine_Remediation_2026-12-21.md#recovery-and-reconciliation). |
| A completed action has an audit warning | Save the audit reference. Reconcile the record before considering any retry. |
| Usage is unavailable | Check the provider counters and daily ledger. A missing count is unknown, even when the response succeeded. |

**Before an upgrade.** The desktop JSON export
contains the local profile and simulation results. It excludes chat history,
knowledge files, indexes, credentials and application settings. For migration,
use a recovery archive and keep the recovery passphrase separately.

Record the build and data schema, create a backup, and
verify recovery in an isolated environment. Keep recovery material separate
from the archive. Confirm that restored sources and representative records
are readable before relying on the backup. Follow the
[Installation Guide](docs/INSTALLATION_GUIDE.md) and
[Administrator Operations Guide](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md).

## Development

[![CI](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml)
[![Security](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml)
[![Python](https://img.shields.io/badge/Python-3.11-3776AB)](requirements.lock)
[![Node](https://img.shields.io/badge/Node-24-339933)](frontend/package.json)
[![Latest main commit](https://img.shields.io/github/last-commit/kherrera6219/DataLogicEngine/main)](https://github.com/kherrera6219/DataLogicEngine/commits/main)

Read the [repository map](docs/DEVELOPER_GUIDE.md#repository-structure)
and [CI quality policy](docs/CI_QUALITY_POLICY.md). The workflow badges
follow the default branch. The evidence below identifies the specific
revision tested.

<details>
<summary><strong>Run the Windows source checks</strong></summary>

Start from the [development checkout](#quickstart). Use a fresh PowerShell
session without real provider credentials. Keep the test-only Chroma client
and type-checking packages out of the runtime used for packaging.

```powershell
py -3.11 -m venv .venv-test
$test = '.\.venv-test\Scripts\python.exe'
& $test -m pip install --require-hashes -r requirements.lock -r requirements-test-chroma.lock
& $test -m pip check
$env:FLASK_ENV = 'testing'
$env:SESSION_SECRET = 'ci-session-secret'
$env:SECRET_KEY = 'ci-test-secret-key'
$env:JWT_SECRET_KEY = 'ci-test-jwt-secret'
$env:OPENAI_API_KEY = 'mock-key-for-ci'
& $test -m pytest tests/ --no-cov -q --tb=short -rE --strict-markers
& $test -m ruff check .
& $test -m ruff format --check .

py -3.11 -m venv .venv-types
$types = '.\.venv-types\Scripts\python.exe'
& $types -m pip install --require-hashes -r requirements.lock -r requirements-typecheck.lock
& $types scripts\dev\check_mypy_baseline.py

npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run test
```

Check each command's exit status. Count collection and setup errors as
failures. Review the [full workflow](.github/workflows/ci.yml) for coverage,
PostgreSQL, packaging and audit requirements.

</details>

## Project status

**4.6.0 · Engineering evaluation · Production and public release blocked**

[What changed](CHANGELOG.md#460-pre-production-source) covers queued chat,
history, retention and worker recovery. The [gateway reference](docs/DEVELOPER_GUIDE.md#gateway-configuration-reference)
describes compatible v1 responses. Review the [retention rules](docs/PRIVACY_AI_NOTICE.md#retention)
and [operator checks](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md#production-preflight-and-recovery)
before evaluating a new package. The [release record](docs/RELEASE_READINESS_RECORD.md#current-decision)
distinguishes source validation from installed evidence.

The target is a single owner on a Windows 11 x64 machine or an
owner-controlled Windows VM, with a loopback gateway. There is no supported
public gateway, multi-tenant service or macOS/Linux desktop package.

### Verification snapshot

#### January 1, 2027 local Windows verification checkpoint

The [January 1 handoff](https://github.com/kherrera6219/DataLogicEngine/commit/f1682fb4) recorded the following local results before integration.

| Check | Observed result |
|---|---|
| Full Windows pytest suite (`tests/`) | 6,172 passed, 18 skipped and one system card mismatch. The card was regenerated and checked separately. |
| Live PostgreSQL 18.4 concurrency (`test_user_model_concurrency.py`) | 16 passed, 0 skipped (ephemeral loopback container) |
| `OG-05` `Windows.Media.Ocr` cutover | Live frozen `DataLogic_Backend.exe --verify-document-processing` PASS, `verify_release_payload.py` `status=pass files=3926 issues=0`, zero Tesseract binaries/DLLs, zero `NOASSERTION` licenses |
| Static architecture & quality invariants | `0` `core -> backend` inversions, `0` import cycles across `680` files, `mypy 2.4.1` `0/0` scoped `--strict`, expanded Ruff `0`, Frontend `110/110` files / `752/752` tests, TS SDK `9/9`, Python SDK `81/81` |
| `HD-8` zero-caller archival | `backend/quad_persona/` archived to [`archive/backend_quad_persona/`](archive/backend_quad_persona/README.md) (`core/self_evolving/sekre_engine.py` and `backend/chat.py` retained with live callers) |

Owner review or external verification remains open for `HD-5`, `HD-6`, `CR-G8`, `OG-13`, EV code signing and clean-VM disaster recovery drills. The 4.6.0 installer remains unsigned and `release_blocked`.

The [Phase A source verification](docs/VERIFICATION_VALIDATION_REPORT.md#phase-a-source-testing)
covers chat history, retrieval budgets, owner audit exports, reporting periods
and local time display. The [December 30 checks](docs/VERIFICATION_VALIDATION_REPORT.md#december-30-source-checks)
cover the export limit and incomplete installer inventories.
The [December 31 Windows build](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933570148)
includes the [wider conversation and explanations for withheld answers](https://github.com/kherrera6219/DataLogicEngine/pull/157).
The installer is unsigned. [Installed acceptance](HANDOFF.md#december-31-chat-layout)
and independent review remain open.

| GitHub check | Result at [`68e714b4`](https://github.com/kherrera6219/DataLogicEngine/commit/68e714b4f8a7752d9a0e3566497fe5b74a30002c) |
|---|---|
| [Windows](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933544260/job/163881976367) | 5,365 passed, 19 skipped, zero failures or errors |
| [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933544260/job/163881976297) | 5,358 passed, 26 skipped, zero failures or errors |
| [Frontend](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933544260/job/163881976118) | 730 tests passed |
| [Python coverage](https://github.com/kherrera6219/DataLogicEngine/actions/runs/52933544260/job/163894885575) | Backend 84.35%, backend security 83.62%, core 81.42% |

[PR #153](https://github.com/kherrera6219/DataLogicEngine/pull/153)
includes the audit download, installer comparison and dependency repairs.
[PR #154](https://github.com/kherrera6219/DataLogicEngine/pull/154)
adds secret scanning and offline license checks. The [offline evaluation](docs/VERIFICATION_VALIDATION_REPORT.md#phase-f-offline-evaluation)
verified ten synthetic outcomes. Human evaluation and calibration remain open.
Review the [latest checks on main](https://github.com/kherrera6219/DataLogicEngine/actions?query=branch%3Amain)
and the [security and license policy](docs/VULNERABILITY_MANAGEMENT.md).
The [production readiness review](reports/production-readiness/2026/pr90/README.md)
covers 90 findings across 14 areas. See the [full PDF](reports/production-readiness/2026/pr90/Production-readiness-review.pdf),
[December 27 register](reports/production-readiness/2026/pr90/Remediation-status-4.6.0.csv) and
[remaining work](TODO.md#pr90-follow-up).

### Earlier engineering checkpoints

The [December 26 installation record](HANDOFF.md#windows-installation-evidence)
reports that all 5,165 expected files matched the unsigned Stage 4 build.
First launch and installed acceptance remain open. The separate
[synthetic evaluation](HANDOFF.md#stage-4-evaluation-checkpoint) recorded
three finalized answers, four abstentions and three blocks.

The [December 25, 2026 source run](https://github.com/kherrera6219/DataLogicEngine/commit/866e10fdf6b8430703907f287abe350b85312fb8)
provides a checkpoint for this work. These checks cover different parts of
the system. Their counts overlap.

| Check | Observed result |
|---|---|
| [Windows backend](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975008) | 4,585 passed, 19 skipped, no failures or errors |
| [PostgreSQL concurrency](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975414) | 9 passed on PostgreSQL 18.7 |
| [Client paths](reports/remediation/2026-12-25-Stage3-local/parity_checks.json) | 47 interactions across nine paths and two disconnect scenarios with a controlled provider |
| [Algorithm inventory](reports/remediation/2026-12-25-Stage3-local/algorithm_effects.csv) | Of 213 entries, 36 ran in the standard sample, 175 only in qualification and 2 were disabled |
| [Windows packaging](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975438) | Build, resource checks and portable startup passed. Installed upgrade and recovery remain open. |
| [CI audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444454/job/160026975367) and [security audit](https://github.com/kherrera6219/DataLogicEngine/actions/runs/51764444555/job/160026975980) | Both failed. See the [Pillow assessment](HANDOFF.md#pillow-exposure-assessment). |

The December 27 [document processing update](docs/USER_GUIDE.md#reading-images-and-compliance-reports)
removed Pillow, pytesseract and ReportLab. A fresh local Python audit found no
known vulnerabilities. The [Windows OCR runtime](docs/THIRD_PARTY_SOFTWARE_INDEX.md#material-runtime-components)
requires separate native component review.

Release still requires dependency clearance, signed installation and upgrade,
verified recovery, outbound traffic checks, installed provider and human
answer review, accessibility acceptance, independent review, pilot operation
and 24/72-hour soak tests. The source checks do not establish model accuracy
or production readiness.

### Versioning and releases

The [version manifest](config/product-versions.json) records the product,
API, gateway, data schema, and SDK versions. The [security policy](SECURITY.md)
lists the 4.5.x line for source maintenance.

Use the [release readiness record](docs/RELEASE_READINESS_RECORD.md) for the
decision and the [production completion plan](PRODUCTION_COMPLETION_PLAN_2026.md)
for acceptance criteria. Compare the [change log](CHANGELOG.md) with the
installed build before evaluating a feature. [Open work](TODO.md) and
[dated handoff notes](HANDOFF.md) provide engineering context.

See [Product Requirements](docs/PRODUCT_REQUIREMENTS.md).

## Documentation

Start with the [Handbook](docs/HANDBOOK.md) for tasks and verification steps.
Use the [Master Index](docs/MASTER_INDEX.md) to find any controlled document
by topic or ID.

### 1. Governance and Navigation

- [Handbook](docs/HANDBOOK.md) (`DLE-00-002`) — task-oriented entry point and verification steps
- [Master Index](docs/MASTER_INDEX.md) (`DLE-00-004`) — complete index by section and document ID
- [Documentation Standards](docs/DOCUMENTATION_STANDARDS.md) (`DLE-00-001`) — authoring, metadata, and link rules
- [Documentation Changelog](docs/DOCUMENTATION_CHANGELOG.md) (`DLE-00-005`) — collection release history
- [Document Register](docs/document-register.json) (`DLE-00-003`) — machine-readable control register
- [Architecture Decision Records](docs/adr/README.md) (`DLE-24-002`) — index of accepted design decisions

### 2. Architecture, Data, and Specifications

- [Architecture Atlas](docs/atlas/README.md) (`DLE-04-001`) — execution layers, data flow, and offline trace explorer
- [System Architecture](docs/ARCHITECTURE.md) (`DLE-ENG-001`) — runtime components, governance flow, and isolation
- [Data Architecture](docs/DATA_ARCHITECTURE.md) (`DLE-ENG-002`) — storage boundaries, schemas, and retention
- [Memory Authority](docs/MEMORY_AUTHORITY.md) (`DLE-04-012`) — memory lifecycle and approval rules
- [DMRF Truth Boundary](docs/DMRF_TRUTH_BOUNDARY.md) (`DLE-04-011`) — reasoning and evidence truth boundaries
- [Product Requirements](docs/PRODUCT_REQUIREMENTS.md) (`DLE-PROD-001`) — product scope and requirements baseline

### 3. APIs, MCP, SDKs, and Examples

- [Interface and Integration Guide](docs/INTERFACE_INTEGRATION.md) (`DLE-ENG-003`) — Client Gateway and contract guide
- [OpenAPI Contract](docs/openapi.yaml) (`DLE-05-001`) — REST and gateway request schemas
- [Gateway v1 Compatibility Contract](docs/contracts/gateway-v1-compatibility.json) (`DLE-05-002`) — machine-readable compatibility rules
- [Generated Contract Index](docs/generated/PRODUCTION_CONTRACT_INDEX.md) (`DLE-90-006`) — generated endpoint and contract catalog
- [MCP Subsystem Reference](core/mcp/README.md) (`DLE-05-014`) — stdio MCP policy, containment, and module map
- [Client Gateway Examples](examples/gateway/README.md) (`DLE-05-015`) — runnable integration examples
- [TypeScript SDK Guide](sdk/DataLogicEngine_TypeScript_SDK/README.md) (`DLE-05-017`) — TypeScript client usage
- [Python SDK Guide](sdk/UKG_Python_SDK/README.md) (`DLE-05-018`) — Python client usage
- [SDK License Notice](sdk/LICENSE_NOTICE.md) (`DLE-05-016`) — licensing terms for bundled SDKs

### 4. Installation, Operations, Security, and Privacy

- [Windows Setup Guide](docs/setup/README.md) (`DLE-02-001`) — local setup overview
- [Installation Guide](docs/INSTALLATION_GUIDE.md) (`DLE-USER-002`) — installer verification and first-use steps
- [User Guide](docs/USER_GUIDE.md) (`DLE-USER-001`) — operator and end-user workflows
- [Administrator Operations Guide](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md) (`DLE-USER-003`) — day-to-day operations and [monitoring snapshot](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md#read-a-monitoring-snapshot)
- [Troubleshooting and Support Guide](docs/TROUBLESHOOTING_SUPPORT_GUIDE.md) (`DLE-USER-004`) — diagnostics and [interrupted request review](docs/TROUBLESHOOTING_SUPPORT_GUIDE.md#an-interrupted-request-needs-review)
- [Maintenance and Disaster Recovery](docs/MAINTENANCE_DISASTER_RECOVERY.md) (`DLE-ENG-007`) — recovery procedures and [managed backup receipt checks](docs/MAINTENANCE_DISASTER_RECOVERY.md#check-a-managed-backup-receipt)
- [Deployment Disaster-Recovery Pointer](deploy/DISASTER_RECOVERY.md) (`DLE-03-011`) — deployment-directory pointer to recovery procedures
- [Local Loopback Uptime Monitoring](deploy/UPTIME_MONITORING.md) (`DLE-03-012`) — loopback monitoring setup
- [Deployment Hardening](docs/DEPLOYMENT_HARDENING.md) (`DLE-06-012`) — host and gateway hardening guidance
- [Cryptography](docs/CRYPTOGRAPHY.md) (`DLE-02-002`) — encryption algorithms, key handling, and FIPS posture
- [Gateway Compatibility Policy](docs/GATEWAY_COMPATIBILITY_POLICY.md) (`DLE-03-013`) — API versioning and compatibility guarantees
- [Security Architecture](docs/SECURITY_ARCHITECTURE.md) (`DLE-ENG-004`) — threat model and security controls
- [Authentication Surface Matrix](docs/AUTH_SURFACE_MATRIX.md) (`DLE-06-011`) — endpoint auth and authorization matrix
- [Privacy and AI Notice](docs/PRIVACY_AI_NOTICE.md) (`DLE-USER-005`) — data handling, retention, and AI disclosures
- [Privacy Impact Assessment](docs/PRIVACY_IMPACT_ASSESSMENT.md) (`DLE-ASR-005`) — privacy risk and mitigation record
- [Vulnerability Management](docs/VULNERABILITY_MANAGEMENT.md) (`DLE-06-014`) — dependency, scanning, and patching policy
- [Third-Party Licenses](docs/THIRD_PARTY_LICENSES.md) (`DLE-06-015`) — component license inventory and notices
- [US Product Security Package](docs/compliance/US_PRODUCT_SECURITY_PACKAGE.md) (`DLE-09-028`) — US-market product security evidence package
- [Release Signing](docs/RELEASE_SIGNING.md) (`DLE-09-029`) — code-signing process and verification posture

### 5. Evaluation, Assurance, Development, and Release Control

- [Offline Evaluation Harness Guide](evals/README.md) (`DLE-08-016`) — offline evaluation runner and preflight records
- [Private Evaluation Dataset Guide](evals/datasets/README.md) (`DLE-08-017`) — dataset structure and handling
- [Requirements Traceability](docs/REQUIREMENTS_TRACEABILITY.md) (`DLE-ASR-001`) — requirement-to-verification matrix
- [Verification and Validation Report](docs/VERIFICATION_VALIDATION_REPORT.md) (`DLE-ASR-002`) — executed test and evaluation evidence
- [AI System Card](docs/evaluation/AI_SYSTEM_CARD.md) (`DLE-ASR-003`) — intended use, limits, and evaluation posture
- [Accessibility Conformance Report](docs/ACCESSIBILITY_CONFORMANCE_REPORT.md) (`DLE-ASR-006`) — accessibility status and open gaps
- [Professional Review Index](docs/PROFESSIONAL_REVIEW_INDEX.md) (`DLE-EXT-001`) — entry point for external reviewers
- [Independent Review Record](docs/INDEPENDENT_REVIEW_RECORD.md) (`DLE-EXT-003`) — independent review tracking
- [Release Readiness Record](docs/RELEASE_READINESS_RECORD.md) (`DLE-ASR-008`) — current release decision and blockers
- [Developer Guide](docs/DEVELOPER_GUIDE.md) (`DLE-ENG-006`) — local development, testing, and packaging
- [Frontend Engineering Guide](frontend/README.md) (`DLE-07-015`) — Next.js and Electron frontend guide
- [Demonstration Scripts Guide](scripts/demos/README.md) (`DLE-07-016`) — demo script setup and execution
- [CI Quality Policy](docs/CI_QUALITY_POLICY.md) (`DLE-07-013`) — automated quality and ratchet gates
- [File Inventory](docs/FILE_INVENTORY.csv) (`DLE-90-004`) — generated repository file inventory
- [Generated Structure](docs/GENERATED_STRUCTURE.md) (`DLE-90-005`) — generated directory layout
- [Documentation Archive](docs/archive/) — historical documents superseded by current guides, including [archived legacy simulation package](archive/core_simulation/README.md) (`DLE-99-209`) and [archived legacy quad persona package](archive/backend_quad_persona/README.md) (`DLE-99-210`)

Treat material in [the archive](docs/archive/) as historical context.
Use the current guides, source contracts and dated test results when assessing
a build.

## FAQ

**Is DataLogicEngine an AI model?**
No. It is a governance and reasoning layer that calls the model you choose.

**Is it a hosted service?**
No. The application runs on your Windows host. Cloud inference requires a
separate provider account and network access.

**What leaves my machine?**
Cloud requests can include local excerpts. Review [data handling](#data-handling)
before connecting a provider or importing sensitive information.

**Is it certified for compliance (NIST, HIPAA, and so on)?**
No. Standards mappings document design goals. They do not certify a deployment.

## Support

- Submit bugs and feature requests through [GitHub issues](https://github.com/kherrera6219/DataLogicEngine/issues)
- [Report a vulnerability privately](https://github.com/kherrera6219/DataLogicEngine/security/advisories/new)
  following [SECURITY.md](SECURITY.md).
  Never post credentials, private prompts, or unredacted logs in a public issue.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md), run the checks above, and open a focused
pull request using the [template](.github/pull_request_template.md).

## License

The project-owned source is released under the [MIT License](LICENSE), which
permits commercial use. Third-party packages, models, and provider APIs keep
their own terms. See the
[third-party software index](docs/THIRD_PARTY_SOFTWARE_INDEX.md) and
[licensing details and history](COMMERCIAL_LICENSE.md). The 4.6.0 installer remains restricted to engineering evaluation.
