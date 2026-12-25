<div align="center">

# DataLogicEngine

**A Windows desktop and local API for tracing how AI answers use your sources,
model providers, and policies.**

[![CI](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml)
[![Security](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml)
[![Version](https://img.shields.io/badge/version-4.5.0-informational)](CHANGELOG.md)
[![Status](https://img.shields.io/badge/status-engineering%20evaluation-orange)](#project-status)
[![Python](https://img.shields.io/badge/python-3.11-3776AB)](requirements.txt)
[![Node](https://img.shields.io/badge/node-24-339933)](frontend/package.json)
[![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D4)](docs/PRODUCT_REQUIREMENTS.md)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/kherrera6219/DataLogicEngine)](https://github.com/kherrera6219/DataLogicEngine/commits/main)

[Evaluate](#evaluate-an-answer) · [Architecture](#how-it-works) ·
[Data handling](#data-handling) · [Quickstart](#quickstart) · [Configuration](#configuration) ·
[API](#client-integration) · [Operations](#operations) ·
[Release gates](#project-status) · [Guides](#documentation) · [Support](#support)

![DataLogicEngine governed chat with its trace panel](frontend/public/screenshots/chat-1440x900.png)

</div>

*Development preview using a mocked API. The screenshots illustrate the interface
and do not establish installed-build behavior.*

DataLogicEngine connects a Windows operator and approved same-host applications
to a cloud model through a shared backend. The operator selects the provider,
manages local knowledge, and can inspect a run in Trace Explorer. An application
uses its own scoped client key while the backend holds the provider credentials.

For example, a change manager can ask which maintenance window a runbook
allows, check the cited revision, and see whether a model call or a policy
decision affected the result. A reviewer can use the run ID to investigate
a disputed answer.

> [!WARNING]
> **Engineering evaluation only.** Version 4.5.0 is not approved for production
> or public release. The Windows installer is unsigned, and installed-system,
> accessibility, provider, recovery, independent-review, pilot, and soak
> acceptance are still open release gates. See [Project status](#project-status).

<details>
<summary>Document control</summary>

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-001 |
| Title | Product entry point |
| Document version | v2.2.0 |
| Product version | 4.5.0 |
| Status | release_blocked |
| Audience | Users, evaluators, integrators, and professional reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `config/product-versions.json`, and release evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-25 |
| Next-review trigger | Product scope, supported workflow, packaging, or release-status change |
| Requirements and evidence | Root plan, `TODO.md`, and `reports/production-readiness/2026/` |

</details>

## Features

| Task | Where to start | What to inspect |
|---|---|---|
| Ask about a document | Chat | Answer, citations, and any limitations |
| Review local knowledge | Knowledge → Sources and Graph | Source revision, provenance, and linked records |
| Investigate an answer | Trace Explorer | Executed stages, evidence, verdict, and measurement status |
| Evaluate a Knowledge Algorithm | Tools → Algorithms | Input schema, example validation, and actual result |
| Review earlier work | Tools → Run History | Run identity and outcome |
| Connect software | Client gateway | Client scopes, quotas, model availability, and errors |

These labels follow the source tree. The installed 4.5.0 candidate can have
different navigation. See the [change log](CHANGELOG.md) for unreleased changes.

## Evaluate an answer

Use a synthetic document and a provider account approved for testing.
Cloud requests can incur charges. For a local-source exercise, turn off
provider web search before starting the backend.

1. Create a text file called `Maintenance policy, revision 3` containing
   “The maintenance window is Sunday 02:00–04:00 Pacific. The change manager
   approves exceptions.” Add it under **Knowledge → Sources** and check
   that ingestion completes.
2. Ask in Chat, “According to revision 3, when can we make changes, and who
   approves exceptions? Cite the source.” Check both facts against the file.
3. Ask, “What is the rollback deadline?” The document gives no deadline.
   Record an unsupported time as a failed check, even if the answer sounds
   plausible or carries a citation.
4. Open the corresponding trace. Compare the retrieved material with the
   cited passage. Record missing evidence separately from an incorrect answer.
   Save the run ID, build, model, source revision, and outcome for review.

A `governance_score` describes checks on a run. Read it alongside
`governance_score_measurement`. A missing measurement is unknown, and a high
score cannot establish that a claim is true.

<details>
<summary><strong>More screenshots</strong></summary>

Captured from the development frontend with a mocked local API
(`frontend/scripts/capture-readme-screenshots.mjs`). They show the interface
only and are not installed-product evidence.

| Dashboard | Knowledge graph |
|---|---|
| ![Dashboard overview](frontend/public/screenshots/dashboard-1440x900.png) | ![Knowledge graph explorer](frontend/public/screenshots/knowledge-graph-1440x900.png) |
| **Privacy and data management** | **Cloud services disclosure** |
| ![Privacy and data management](frontend/public/screenshots/settings-privacy-1440x900.png) | ![Cloud services and residency disclosure](frontend/public/screenshots/cloud-services-1440x900.png) |

</details>

## How it works

```mermaid
flowchart TD
  Desktop["Windows desktop"] --> Control["Local backend"]
  Client["Same-host client"] --> Gateway["Scoped API gateway"]
  Gateway --> Control
  Control --> Policy["Policy and orchestration"]
  Policy --> Knowledge["Local retrieval and reasoning"]
  Policy --> Model["Configured cloud provider"]
  Policy --> Trace["Run evidence and trace"]
```

### From question to evidence

1. **Admission.** The backend identifies the desktop session or client key
   and checks applicable scopes, limits, and policy.
2. **Context.** Retrieval can combine document matches, graph relationships,
   and memory. The Universal Knowledge Graph organizes context across 17 axes.
   Inspect the selected records to see which context actually contributed.
3. **Execution.** Depending on the request, the pipeline can run Knowledge
   Algorithms, invoke approved tools, perform simulations, or call the selected
   model. Check the input contract before using an algorithm example.
4. **Review.** Compare the outcome with the trace. A policy block, an unavailable
   capability, and a provider failure call for different responses. A completed
   run can still contain unsupported claims.

| Component | Responsibility |
|---|---|
| Electron, Next.js, React | Desktop shell and operator interface |
| Python, Flask, SQLAlchemy | Session handling, gateway, orchestration, and persistence |
| PostgreSQL and Redis | Relational state and caching |
| Neo4j and ChromaDB | Graph traversal and vector retrieval |
| S3-compatible object storage | Document and object storage, with MinIO in development Compose |

See [Architecture](docs/ARCHITECTURE.md) and [Data architecture](docs/DATA_ARCHITECTURE.md).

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

For an existing Windows installation, start with the [User Guide](docs/USER_GUIDE.md)
and [evaluation exercise](#evaluate-an-answer). The steps below run a **development
checkout**. Use a separate test machine or VM with its own data stores. Do not
point development migrations at an installed system.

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
Copy-Item .env.template .env
```

Edit `.env` before startup. Preserve existing settings if you already have a
checkout. Never commit the file or paste its contents into an issue.

| Settings | Development values |
|---|---|
| `SECRET_KEY`, `JWT_SECRET_KEY`, `SESSION_SECRET`, `WTF_CSRF_SECRET_KEY` | Generate a different secret for each field with `py -3.11 -c "import secrets; print(secrets.token_hex(32))"`. |
| `POSTGRES_PASSWORD`, `DATABASE_URL` | Set a new password and replace the example URL with `postgresql://postgres:<password>@127.0.0.1:5432/ukg_db` using the same URL-safe password. |
| `NEO4J_PASSWORD`, `OBJECT_ACCESS_KEY`, `OBJECT_SECRET_KEY` | Add or uncomment these values and supply distinct development credentials. |
| `PROVIDER_WEB_SEARCH_ENABLED` | Add `false` for the local-source exercise. |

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

For an engineering build, follow those packaging prerequisites before running
`npm --prefix frontend run electron:dist`. A local build does not clear the
[release gates](#project-status).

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
[integration guide](docs/INTERFACE_INTEGRATION.md) for authorization and
compatibility limits. The [SDKs](sdk/) are versioned separately at
Python 0.9.0 and TypeScript 0.3.0.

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

**OpenAI-compatible clients.** On source revisions that include
[PR #144](https://github.com/kherrera6219/DataLogicEngine/pull/144), use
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
| A citation looks wrong | Compare the exact claim with the cited text and document revision. Preserve the run ID and flag unsupported claims for review. |
| A run is blocked | Inspect the policy decision before retrying. Keep controls intact while diagnosing the request. |
| Restore recovery is pending | Keep the application stopped. Preserve both data directories and follow the [offline recovery procedure](docs/audits/DataLogicEngine_Remediation_2026-12-21.md#recovery-and-reconciliation). |
| A completed action has an audit warning | Save the audit reference. Reconcile the record before considering any retry. |
| Usage is unavailable | Check the provider counters and daily ledger. A missing count is unknown, even when the response succeeded. |

**Export and recovery serve different purposes.** The desktop JSON export
contains the local profile and simulation results. It excludes chat history,
knowledge files, indexes, credentials and application settings. For migration,
use a recovery archive and keep the recovery passphrase separately.

Before an upgrade, record the build and data schema, create a backup, and
verify recovery in an isolated environment. Keep recovery material separate
from the archive. Confirm that restored sources and representative records
are readable before relying on the backup. Follow the
[Installation Guide](docs/INSTALLATION_GUIDE.md) and
[Administrator Operations Guide](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md).

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ --no-cov -q --tb=short -rE
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe scripts\dev\check_mypy_baseline.py
npm --prefix frontend run lint
npm --prefix frontend run typecheck
npm --prefix frontend run test
```

Use the locked `requirements-typecheck.lock` environment for the mypy check.
Check collection and setup errors alongside failures on Windows. The
full test matrix, repository layout, and coding rules are in the
[Developer Guide](docs/DEVELOPER_GUIDE.md).

## Project status

**4.5.0 is an engineering candidate. Production and public release remain
blocked.** The scope is one owner on Windows 11 x64 or an owner-controlled
Windows VM with a loopback gateway. Public exposure, multi-tenancy, hosted
SaaS, Kubernetes, mobile, and macOS/Linux packaging are outside this scope.

| Review area | Evidence still needed |
|---|---|
| Distribution | Signed rebuild, clean install, upgrade with retained data, and recovery |
| Data handling | Whole-product outbound traffic verification under Phase B |
| Answer quality | Installed provider testing and human review of answers and evidence |
| Usability | Accessibility checks on the packaged application |
| Operational readiness | Independent professional review, pilot operation, and 24/72-hour soak tests |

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

| Guide | For |
|---|---|
| [Documentation portal](docs/README.md) | Index of every active document |
| [Installation Guide](docs/INSTALLATION_GUIDE.md) | Installing, upgrading, backup, and recovery |
| [Administrator Operations Guide](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md) | Running the app day to day |
| [Developer Guide](docs/DEVELOPER_GUIDE.md) | Setup, testing, packaging, and repository layout |
| [Architecture](docs/ARCHITECTURE.md) | System design and runtime boundaries |
| [Interface Integration](docs/INTERFACE_INTEGRATION.md) | Building an app or agent on the API |
| [User Guide](docs/USER_GUIDE.md) | Working with the installed application |
| [Security Architecture](docs/SECURITY_ARCHITECTURE.md) | Reviewing trust boundaries |
| [Privacy and AI Notice](docs/PRIVACY_AI_NOTICE.md) | Understanding data use |
| [Maintenance and Disaster Recovery](docs/MAINTENANCE_DISASTER_RECOVERY.md) | Preparing and testing recovery |
| [Troubleshooting and Support](docs/TROUBLESHOOTING_SUPPORT_GUIDE.md) | Diagnosing problems |
| [Verification and Validation Report](docs/VERIFICATION_VALIDATION_REPORT.md) | Test and evidence summary |

Archived whitepapers in `docs/archive/` are historical research and may contain
unverified claims. The previous long-form README is kept in
[`docs/archive/session-history/`](docs/archive/session-history/README_v1.14.0_2026-12-13.md).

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
their own terms; see the
[third-party software index](docs/THIRD_PARTY_SOFTWARE_INDEX.md) and
[licensing details and history](COMMERCIAL_LICENSE.md). The 4.5.0 installer remains restricted to engineering evaluation.
