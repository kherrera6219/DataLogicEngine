<div align="center">

# DataLogicEngine

**Governed AI for organizations that need evidence, control, and
accountability, not just a model response.**

[![CI](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/ci.yml)
[![Security](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml/badge.svg)](https://github.com/kherrera6219/DataLogicEngine/actions/workflows/security.yml)
[![Version](https://img.shields.io/badge/version-4.5.0-informational)](CHANGELOG.md)
[![Status](https://img.shields.io/badge/status-engineering%20evaluation-orange)](#project-status)
[![Python](https://img.shields.io/badge/python-3.11-3776AB)](requirements.txt)
[![Node](https://img.shields.io/badge/node-24-339933)](frontend/package.json)
[![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D4)](docs/PRODUCT_REQUIREMENTS.md)
[![License](https://img.shields.io/badge/license-MIT-blue)](LICENSE)
[![Last commit](https://img.shields.io/github/last-commit/kherrera6219/DataLogicEngine)](https://github.com/kherrera6219/DataLogicEngine/commits/main)

[Features](#features) ·
[How it works](#how-it-works) ·
[Quickstart](#quickstart) ·
[Configuration](#configuration) ·
[Security](#security-and-compliance) ·
[Documentation](#documentation) ·
[Support](#support) ·
[Contributing](#contributing)

![DataLogicEngine governed chat with its trace panel](frontend/public/screenshots/chat-1440x900.png)

</div>

DataLogicEngine is local-first Windows software that sits between people or
applications and cloud AI models. Every request, from the built-in chat or from
an approved app or agent, takes one governed path: it is authenticated,
checked against policy, grounded in your own knowledge, reasoned over,
validated, and recorded with a trace you can inspect afterward.

You bring your own OpenAI, Google, or Anthropic key. Your knowledge, traces,
memory, credentials, and policy stay on a Windows machine you control.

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
| Document version | v2.1.0 |
| Product version | 4.5.0 |
| Status | release_blocked |
| Audience | Users, evaluators, integrators, and professional reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `config/product-versions.json`, and release evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Product scope, supported workflow, packaging, or release-status change |
| Requirements and evidence | Root plan, `TODO.md`, and `reports/production-readiness/2026/` |

</details>

## Features

- **One governed path.** The desktop chat and approved API clients use the
  same backend orchestration, so there is no ungoverned side door.
- **Bring your own model.** Owner-selected OpenAI, Google Gemini, or Anthropic
  Claude, with keys held by the backend and never handed to clients.
- **Cited answers.** Answers can use the provider's hosted web search and mark
  supported passages with `[S#]` citations, alongside your local sources.
- **Evidence over assertions.** Each request carries a causal trace across
  policy, retrieval, reasoning, provider calls, validation, and effects, plus a
  `governance_score` that blocks weak answers on high-stakes requests.
- **Knowledge-aware reasoning.** A Universal Knowledge Graph with a 17-axis
  framework, graph and vector retrieval, provenance, and 213 Knowledge
  Algorithms.
- **Controlled tools.** Owner-approved MCP connectors and budgeted simulations
  with explicit scope, consent, and checkpoints.
- **Built for integration.** A versioned REST API with an OpenAPI contract and
  generated Python and TypeScript SDKs.
- **Local data plane.** App-owned PostgreSQL, Redis, Neo4j, ChromaDB, and
  S3-compatible storage. No telemetry, license check-in, or phone-home.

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
flowchart LR
  Owner["Windows owner"] --> Desktop["Electron + Next.js desktop"]
  Client["Approved app or agent"] --> Gateway["Versioned API gateway"]
  Desktop --> Policy["Identity, scope, policy, quotas"]
  Gateway --> Policy
  Policy --> Governed["Governed request orchestrator"]
  Governed --> Reasoning["Retrieval, UKG, Knowledge Algorithms, TruthCore"]
  Governed --> Provider["OpenAI, Google or Anthropic"]
  Governed --> Stores["Local data plane: PostgreSQL, Redis, Neo4j, ChromaDB, object store"]
```

1. A user, app, or agent sends a request through the desktop client or the API.
2. DataLogicEngine authenticates the caller and applies scopes, quotas, and policy.
3. It retrieves relevant records, graph context, vector matches, and memory.
4. The reasoning pipeline builds personas, runs allowed Knowledge Algorithms,
   tools, or simulations, and calls the model provider only if permitted.
5. Truth, evidence, and policy checks decide whether the result is completed,
   blocked, failed, or unmeasured.
6. The response comes back with a trace of every decision, source, and effect.

| Layer | Technology |
|---|---|
| Desktop | Electron 43, Next.js 16, React 18 |
| Backend | Python 3.11, Flask 3.1, SQLAlchemy, Socket.IO |
| Data | PostgreSQL, Redis, Neo4j, ChromaDB, and an S3-compatible object store (SeaweedFS in the packaged app, MinIO in the development Compose file) |
| AI providers | Google Gemini (default `gemini-4-carbon`), OpenAI (default `gpt-6.3-astra`), Anthropic Claude (default `claude-opus-5-5`) |
| Integration | Versioned REST API (`/api/v1`), OpenAPI 3, Python SDK 0.9.0, TypeScript SDK 0.3.0 |

Read [Architecture](docs/ARCHITECTURE.md) and
[Data Architecture](docs/DATA_ARCHITECTURE.md) for the full design.

## Quickstart

### System requirements

| Component | Supported |
|---|---|
| Operating system | Windows 11 x64, or an owner-controlled Windows 11 VM |
| Python | 3.11 (dependencies pinned with hashes in `requirements.lock`) |
| Node.js | 24, with the npm version that matches `frontend/package-lock.json` |
| Containers (development only) | Docker Desktop with Compose v2 |
| Model access | A Google Gemini, OpenAI, or Anthropic API key and internet access |

### Run from source

```powershell
# 1. Get the source
git clone https://github.com/kherrera6219/DataLogicEngine.git C:\software\DataLogicEngine
Set-Location C:\software\DataLogicEngine

# 2. Configure (fill SECRET_KEY, JWT_SECRET_KEY, SESSION_SECRET, WTF_CSRF_SECRET_KEY)
Copy-Item .env.template .env
py -3.11 -c "import secrets; print(secrets.token_hex(32))"   # run once per secret

# 3. Install locked dependencies
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
npm --prefix frontend ci

# 4. Start data services, migrate, and run
docker compose up -d db redis neo4j minio
.\.venv\Scripts\python.exe -m flask db upgrade
.\.venv\Scripts\python.exe main.py        # backend on http://localhost:5000
npm --prefix frontend run dev             # web console on http://localhost:3000
```

Add your model key under **Settings → AI Models**. Health checks are at
`/health` and `/ready`, and the API contract is
[`docs/openapi.yaml`](docs/openapi.yaml). The Compose file publishes every
port on `127.0.0.1` only. Never commit `.env` or provider keys.

### Build the Windows installer

```powershell
npm --prefix frontend run electron:dist
```

The installer is unsigned until release signing is authorized. Packaging
verification, signing, and upgrade steps are in the
[Developer Guide](docs/DEVELOPER_GUIDE.md#build-and-packaging) and the
[Installation Guide](docs/INSTALLATION_GUIDE.md).

## Usage

**Desktop.** Use governed chat, review traces and evidence, manage knowledge
sources and the graph, run Knowledge Algorithms and simulations, and handle
privacy, backups, and diagnostics from one control center.

**API.** Approved clients authenticate with DataLogicEngine-issued credentials
and never receive the underlying provider key. Start with the
[interface contract](docs/INTERFACE_INTEGRATION.md), the
[OpenAPI specification](docs/openapi.yaml), and the SDKs in [`sdk/`](sdk/).

```powershell
Invoke-RestMethod http://localhost:5000/health
```

## Configuration

Every setting is documented in [`.env.template`](.env.template). Model keys are
normally saved encrypted in the app under **Settings → AI Models**; the
environment variables below are for headless and development runs.

| Variable | Purpose | Default |
|---|---|---|
| `GOOGLE_API_KEY` / `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | Provider keys, held by the backend only | Unset |
| `LLM_DEFAULT_PROVIDER` | `google`, `openai`, or `anthropic` when several keys are set | `google` |
| `PROVIDER_WEB_SEARCH_ENABLED` | Provider-hosted web search with `[S#]` citations | `true` |
| `DSQP_DYNAMIC_PERSONAS` | Model-assisted reasoning personas (four short calls per request) | `true` |
| `GOVERNED_REQUEST_DEADLINE_SECONDS` | Deadline for one governed request (maximum 300) | `240` |
| `DLE_LEGACY_API_PREFIXES` | Re-enable the retired `/api/*` mirrors | Off |

## Development

```powershell
.\.venv\Scripts\python.exe -m pytest tests/ --no-cov -q
.\.venv\Scripts\python.exe -m ruff check . ; .\.venv\Scripts\python.exe -m ruff format --check .
.\.venv\Scripts\python.exe scripts\dev\check_mypy_baseline.py
npm --prefix frontend run lint ; npm --prefix frontend run typecheck ; npm --prefix frontend run test
```

CI runs these on Linux and Windows, plus coverage gates (80% per scope),
security scans, documentation checks, SDK checks, and Windows packaging. The
full test matrix, repository layout, and coding rules are in the
[Developer Guide](docs/DEVELOPER_GUIDE.md).

## Security and compliance

- **Local by design.** The gateway listens on loopback only, anonymous reads
  are limited to a recorded allowlist of probe and sign-in routes, and the
  audit log is hash-chained (`--verify-audit-log` checks it).
- **Secrets stay in the backend.** Provider and connector keys are encrypted
  with Windows DPAPI and never reach the renderer, SDKs, or API clients.
- **Controlled egress.** Outbound calls go only to the configured model
  endpoint and owner-approved connectors through an egress guard. Telemetry,
  crash reporting, and update checks are not product behavior.
- **Encrypted recovery.** Backups require a recovery passphrase that is never
  stored and are written as AES-256-GCM archives.
- **Supply chain.** Hash-pinned Python and npm locks, `pip-audit`, `npm audit`,
  Bandit, TruffleHog, CodeQL, and Cosign-signed SBOMs run in CI.
- **Honest APIs.** Endpoints that are not implemented, such as the data-rights
  request endpoints, answer `501` rather than reporting work they did not do.

Compliance mappings (NIST CSF 2.0, SP 800-53 Rev. 5, NIST AI RMF, WCAG 2.2)
are design references, not certifications. See the
[Security Architecture](docs/SECURITY_ARCHITECTURE.md),
[Privacy and AI Notice](docs/PRIVACY_AI_NOTICE.md),
[Privacy Impact Assessment](docs/PRIVACY_IMPACT_ASSESSMENT.md),
[AI System Card](docs/evaluation/AI_SYSTEM_CARD.md), and the
[compliance program](docs/compliance/README.md).

## Project status

DataLogicEngine 4.5.0 is an **engineering candidate**, and the release decision
is **NO-GO** until the remaining gates pass: a signed rebuilt installer,
clean-install and retained-data acceptance, provider and human review,
packaged accessibility checks, upgrade and recovery tests, independent
professional review, pilot operation, and 24/72-hour soak testing. Whole-product
egress evidence (Phase B) is also still open.

- What changed: [CHANGELOG.md](CHANGELOG.md)
- Roadmap and phases: [Production completion plan](PRODUCTION_COMPLETION_PLAN_2026.md)
- Open work: [TODO.md](TODO.md) and the latest restart point in [HANDOFF.md](HANDOFF.md)
- Release gates: [Release readiness record](docs/RELEASE_READINESS_RECORD.md)

**Supported scope for 4.5.0:** one owner/operator on Windows 11 x64 or an
owner-controlled Windows VM, with a loopback-only gateway. Out of scope:
public-internet exposure, multi-tenancy, hosted SaaS, Kubernetes, mobile, and
macOS/Linux packaging. See [Product Requirements](docs/PRODUCT_REQUIREMENTS.md).

## Documentation

| Guide | For |
|---|---|
| [Documentation portal](docs/README.md) | Index of every active document |
| [Installation Guide](docs/INSTALLATION_GUIDE.md) | Installing, upgrading, backup, and recovery |
| [Administrator Operations Guide](docs/ADMINISTRATOR_OPERATIONS_GUIDE.md) | Running the app day to day |
| [Developer Guide](docs/DEVELOPER_GUIDE.md) | Setup, testing, packaging, and repository layout |
| [Architecture](docs/ARCHITECTURE.md) | System design and runtime boundaries |
| [Interface Integration](docs/INTERFACE_INTEGRATION.md) | Building an app or agent on the API |
| [User Guide](docs/USER_GUIDE.md) | Using the desktop app, page by page |
| [Security Architecture](docs/SECURITY_ARCHITECTURE.md) | Trust boundaries and controls |
| [Privacy and AI Notice](docs/PRIVACY_AI_NOTICE.md) | What data is processed, where it goes, and AI limits |
| [Maintenance and Disaster Recovery](docs/MAINTENANCE_DISASTER_RECOVERY.md) | Backup, restore, and upgrade procedures |
| [Troubleshooting and Support](docs/TROUBLESHOOTING_SUPPORT_GUIDE.md) | Diagnosing problems |
| [Verification and Validation Report](docs/VERIFICATION_VALIDATION_REPORT.md) | Test and evidence summary |

Archived whitepapers in `docs/archive/` are historical research and may contain
unverified claims. The previous long-form README is kept in
[`docs/archive/session-history/`](docs/archive/session-history/README_v1.14.0_2026-12-13.md).

## FAQ

**Is DataLogicEngine an AI model?**
No. It is a governance and reasoning layer that calls the model you choose.

**Is it a hosted service?**
No. It runs on a Windows machine you own. There is no vendor-hosted data,
telemetry, update check, or phone-home.

**What leaves my machine?**
Only calls to the model endpoint you configure and to connectors you enable.
When provider web search is on, the provider runs searches derived from your
prompt; turn it off with `PROVIDER_WEB_SEARCH_ENABLED=false`. End-to-end egress
enforcement proof is still an open release gate.

**Is it certified for compliance (NIST, HIPAA, and so on)?**
No. Compliance mappings are design references, not certifications.

## Support

DataLogicEngine is an engineering candidate maintained by its product owner;
there is no commercial support agreement or response-time commitment.

| Need | Where |
|---|---|
| How-to questions and diagnostics | [Troubleshooting and Support Guide](docs/TROUBLESHOOTING_SUPPORT_GUIDE.md) and **Tools → Diagnostics** in the app |
| Bugs and feature requests | [GitHub issues](https://github.com/kherrera6219/DataLogicEngine/issues) using the issue templates |
| Security vulnerabilities | [Private vulnerability report](https://github.com/kherrera6219/DataLogicEngine/security/advisories/new), never a public issue ([SECURITY.md](SECURITY.md)) |

Attach a previewed, redacted support bundle from Diagnostics rather than raw
logs, and never post credentials or private prompts.

## Versioning and releases

The product follows semantic versioning; the single source of truth is
[`config/product-versions.json`](config/product-versions.json), which also
pins the API (`v1`), gateway, schema, and SDK versions. Every change is
recorded in [CHANGELOG.md](CHANGELOG.md). Only the current 4.5.x line receives
fixes. A release requires a signed installer built from a recorded commit and
the gates in the [release readiness record](docs/RELEASE_READINESS_RECORD.md).

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the
[Code of Conduct](CODE_OF_CONDUCT.md), run the checks above, and open a focused
pull request using the [template](.github/pull_request_template.md).


## License

The project-owned source is released under the [MIT License](LICENSE), which
permits commercial use. Third-party packages, models, and provider APIs keep
their own terms; see the
[third-party software index](docs/THIRD_PARTY_SOFTWARE_INDEX.md) and
[licensing details and history](COMMERCIAL_LICENSE.md). An open-source license
is not release approval: the 4.5.0 installer remains engineering-evaluation only.
