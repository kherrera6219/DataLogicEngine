# DataLogicEngine system architecture

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ENG-001 |
| Title | System architecture description |
| Document version | v5.4.7 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | active |
| Audience | Architecture, engineering, security, operations, quality, and professional reviewers |
| Owner | Architecture |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Approved product boundary, implemented runtime, ADRs, and qualification evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-31 |
| Next-review trigger | Runtime boundary, service, interface, data-flow, or deployment-architecture change |
| Requirements and evidence | Root plan, source tree, ADRs, diagrams, and production-readiness reports |

## Purpose

Start with the [architecture atlas](atlas/README.md) for a system context
map, the ten execution layers and a file’s path to a citation. The
[recorded cases](atlas/README.md#compare-three-decisions) show how two runs
can complete the same stages and still return different decisions.

The October 29 R-3 source repair verifies model-sized knowledge spans against
canonical SQL content and emits the approved exact-span locator. The active
search factory remains hash-based. Semantic staging is disabled pending
deletion, managed-destination, recovery and coordinated-cutover qualification;
neither customer migration nor model activation has run.

The 2026-08-10 clean unsigned qualification candidate installed and reached readiness with
the real app-owned PostgreSQL, Redis, Neo4j, ChromaDB, and SeaweedFS services.
The frozen backend retained dynamic access to all generated KA modules. Existing
local data was adopted once with a verified recovery receipt; no new or fallback
user database became authoritative. This is installed engineering evidence, not
production release authorization.

The 4.6.0 source offers an owner-selected model lineup from three providers in
`config/provider_manifest.v1.json`: Google Gemini (default `gemini-4-carbon`),
OpenAI (default `gpt-6.3-astra` with High reasoning) and Anthropic Claude
(default `claude-opus-5-5`), with forward migrations for retired saved
defaults. Cloud answers can use the provider's hosted search. L4 can
request persona profiles from the selected model. See [model selection](#model-selection)
for the conditions. The [Stage 4 installation record](../HANDOFF.md#windows-installation-evidence)
establishes file identity. Supervised launch, CP19-M installed acceptance
and live-provider qualification remain open. The unsigned candidate is
restricted to engineering evaluation.

Define the current logical and runtime architecture of DataLogicEngine for engineering, security, operations, and technical-review stakeholders.

This version reflects the current code-backed architecture: an isolated
application factory and owned runtime, the Phase 5 `governed.v1` execution
contract, one backend-owned causal orchestrator, app-owned data services,
frontend trace review, Phase 6 typed evidence-quality decisions, Phase 7 bounded
provider execution/privacy accounting, and release-governed validation.

## Audience

1. Platform engineers
2. Security engineers
3. SRE/operations teams
4. Technical architects
5. QA/release engineers
6. Technical judges and external reviewers

## Related documents

1. `docs/INTERFACE_INTEGRATION.md`
2. `docs/DATA_ARCHITECTURE.md`
3. `docs/SECURITY_ARCHITECTURE.md`
4. `docs/KA_TRUTHCORE_VALIDATION_DOSSIER.md`
5. `docs/VERIFICATION_VALIDATION_REPORT.md`
6. `docs/RELEASE_READINESS_RECORD.md`

## Architecture overview

### Phase 6 evidence-quality engineering checkpoint

All approved answer-producing surfaces now enter one transport-neutral
`GovernedRequest` and one backend-owned `GovernedExecutionOrchestrator`.
Transport routes own authentication and server-derived principal context; the
orchestrator owns admission, cancellation, DMRF/TruthGate, bounded retrieval,
DSQP context, TruthCore/KA preflight, prompt construction, bounded provider
execution, validation, and transactional trace persistence.

`LLMGateway.execute()` remains the canonical gateway entry. `process()` is a thin
compatibility adapter. The public TruthCore entry is also an adapter, and SDK
0.6 is a service client rather than a second reasoning implementation.
Direct answer-mode simulation returns `SIMULATION_DURABLE_JOB_REQUIRED` after
admission and points to the separate durable simulation API. ADR-0007 selects
the backend multi-agent engine as the sole user-triggered authority; core/FROST
and legacy engines are reference-only and are absent from production entry
points.

The Phase 6 contract adds typed `SourceRecord`, trace-bound `EvidenceRecord`,
stable claim offsets, persisted claim/evidence relationships, citations,
validators, `ConfidenceMeasurement`, and `ConvergenceDecision`. Retrieval
relevance is never reused as source quality. Missing source quality/freshness or
unmeasured validators keep the versioned evidence-support result null. Enhanced
mode performs at most one refinement cycle, then finalizes, abstains, or blocks.

The product path no longer uses the former two-KA TruthCore preflight. L1
publishes a production-mode manifest selection plan and typed KA results inside
`GovernedReasoningState`; the older `truthcore-preflight.v1` method remains a
direct compatibility test surface only. Experimental and placeholder KAs are
disabled in governed production traces. Legacy hash-vector DRL output is not a
production convergence signal.

### Phase 19 Knowledge Algorithm target architecture

Phase 18 retained one 213-capability authority, 213 unique implementation
owners, zero source gaps, and one generated manifest/controller. It closed
incomplete after CP18-D proved the application does
not yet use that authority as the documented dynamic system. Only 42 KAs had a
statically detected call site, 41 lacked a detected individually named test,
only 11 were production enabled, and the public preflight ran one KA in standard
mode or two in enhanced mode. The ten-layer, L9/L10, refinement, persona, and
simulation paths were disconnected or contract-incompatible. Phase 19 owns the
integration. Phase 19 has since completed CP19-K/L and rebuilt the unsigned
candidate; exact signed installed acceptance remains blocked through CP19-M.

CP19-A passed on 2026-07-25. Integration authority
`2026.07.25-cp19a.1` assigns each of the 213 KAs exactly one primary subsystem
owner and declares governed consumers, lifecycle stage, selector policy,
effect/transaction boundary, evidence destinations, and later qualification
owners. Sixteen orchestrator/workflow variants have explicit canonical,
compatibility, reference, migration, or prohibited-path dispositions. This
metadata is carried by the one generated backend/Python/TypeScript manifest;
it is not a second runtime registry. CP19-B subsequently migrated every
existing production caller to the typed canonical result. CP19-C added one
typed manifest selector for all 213 KAs, 213 positive and 213 negative fixtures,
and a corrected base dependency graph. CP19-E registered and
production-admitted the complete L9/L10 suites. CP19-F corrected the applicable
persona chain to `KA-012` -> `KA-013` -> `KA-030`, bringing the CP19-F checkpoint graph
to 132 edges with zero cycles. Independent pure work
uses bounded structured concurrency; required failure and parent cancellation
propagate; effect proposals serialize and cannot claim application. The
KA/Python-SDK suite is 781 passed and the CP19-C full source suite is 2,499
passed with 18 skipped. CP19-D now places explicit causal L1-L10 stages inside
the one governed product lifecycle. CP19-E now executes all 14 L9/L10 KAs from
committed child traces, fails closed on incomplete safety evidence, redacts PII
from release and trace state, and prevents the retained controller from
applying store effects. CP19-F now executes the axes 8-11 DSQP/persona chain
once through the same selector/DAG, preserves dissent without invented
confidence, and makes the measured result causal to the one candidate prompt.
CP19-G now owns one manifest-defined 12-step workflow entered only from the
committed L9 refine decision. It accounts for every step, makes zero provider
subcalls, permits one rewrite, re-enters L6-L10, and emits only an unapplied
lifecycle proposal. At CP19-G the graph was 131 edges/zero cycles with 29
production-enabled capabilities. CP19-H then connects the Truth/data/knowledge
lifecycle. CP19-I connects bounded simulation planning/outcomes, MCP
security/operations plans, provider context/monitoring, durable jobs, explicit
effect-proposal budgets, and owning-service SHA-256/idempotency receipts. The
CP19-I checkpoint manifest production-enabled 149 capabilities and had 136 dependency
edges with zero cycles. CP19-J now adds one principal-bound durable product
workflow on top of the same selector, plan executor, and controller. It stores
encrypted request/result payloads in `ka_product_runs`, exposes only
content-free status metadata, binds idempotency and visibility to the exact
desktop-or-client-key principal, requires an expiring digest-bound exact-plan
confirmation for high/critical or effect-oriented work, supports cooperative
cancellation, uses content-free Redis leases plus periodic stale-run
reconciliation to prevent cross-worker duplicate execution, and exposes
integrity-checked result, trace, artifact, and effect evidence. It is not
another KA runtime and it cannot apply an effect.

The retained architecture has one versioned KA manifest and one controller. The
manifest owns canonical identity and aliases, purpose, schemas, version,
layer/persona/subsystem, dependencies, selector triggers, determinism/seed,
evidence and service requirements, risk, confirmation, budgets, side-effect
class, implementation, limitation, test, and documentation references. API,
desktop, SDK, trace, and generated catalogs consume that manifest rather than
joining historical metadata by numeric ID.

The controller receives server-owned governed context and selects only
applicable KAs using intent, domain, risk, tier/layer/persona, evidence state,
policy, budget, dependency DAG, and live service capability. Pure KAs return
typed results or state-change proposals. Effectful KAs use approved app-owned
service ports after authorization, confirmation, idempotency, and transaction
checks and return authoritative receipts. The orchestrator remains the single
writer. Planned, selected, dependency, executed, skipped-with-reason, blocked,
failed, cancelled, unavailable, and applied-effect states are trace-distinct.

Layer 9, Layer 10, TruthCore/refinement, DMRF, DSQP/personas, retrieval/graph/
memory, ingestion, simulation, MCP, providers, gateway, and operations reuse the
same controller. Compatibility adapters may preserve older callers, but no
private engine, SDK handler map, unmanaged Celery queue, or direct provider/
store path is a production authority. Every canonical KA must have a real
owning call path and its own named functional test before CP19-L permits the
rebuild.

The Phase 19 canonical lifecycle treats Layers 1-5 as candidate preparation and
Layers 6-10 as candidate validation/release. L1 normalizes, clarifies,
classifies, and routes the request; L2 retrieves bounded evidence/graph/memory
(graph context is on by default for ingested knowledge items, and pages that
earlier answers cited from the web come back as low-authority `web_search`
evidence); L3 plans authorized research, including the provider-hosted web
search when enabled. L4 can use the selected cloud model to generate
query-specific DSQP axes 8-11 profiles (up to four `persona` sub-calls,
deterministic fallback per component) and applicable persona analysis through
`KA-012`; L5 executes `KA-013`/`KA-030`
and records measured weighting, retained dissent, sufficiency, conflict
constraints, and the candidate prompt plan. Required persona failure blocks
before the provider and the canonical gateway then performs one bounded
candidate execution. With search enabled, the answer call carries the
provider's own hosted web search tool; the search runs on the configured model
endpoint, so the application opens no new egress destination. Pages the
provider ties to passages of the answer become `web_search` evidence labelled
after the local sources, `[S#]` markers are written at each supported passage,
and the records are marked provider-reported and not independently verified,
with quality, freshness and provenance left unmeasured so they cannot raise
the governance score. The released answer's cited pages are then saved to the
local `web_sources` vector collection; validated memory stays behind the
KA-1079 promotion gate. L6 measures evidence/provenance/contradiction/confidence,
L7 performs applicable causal/planning/boundary review, L8 applies trust/risk/
ethics/privacy/compliance, L9 makes the bounded convergence decision, and L10
owns containment and release. The one 12-step KA refinement subgraph is entered
only when L9 selects refinement. CP19-D's existing bounded rewrite already
re-enters L6-L9; CP19-E now adds the complete fail-closed L9/L10 suites and
CP19-G replaces the direct retry with the canonical 12-step KA subgraph. The
subgraph collects all committed findings before the sole provider rewrite;
the rewritten candidate re-enters L6-L9 and reaches L10 only afterward.

Every canonical ID has exactly one implementation owner and one primary owning
subsystem. Other subsystems may consume it through declared governed edges but
may not copy the handler or load a private registry. TruthCore executes
transport-neutral stages; `GovernedExecutionOrchestrator` remains the only
answer/provider/persistence lifecycle. Only executed output may influence state,
and effect proposals become applied effects only after an authorized app-owned
service returns an idempotent receipt.

### Phase 10 durable simulation architecture

`dle-simulation.v1` owns versioned scenarios, participants, corpus references,
plans, budgets, expected artifacts, and results. Quick, standard, and deep plans
declare exact 4/5/7 provider-call ceilings. The simulation adapter exposes only
`generate_simulation_turn`; it cannot call the full governed pipeline and
enforces call/token/tool/cost/deadline/cancellation/pause limits.

PostgreSQL is authoritative for sessions, steps, events, provider attempts,
evidence, checkpoints, artifact records, controls, and terminal state. Redis is
content-free coordination and progress only. Required transcript/result objects
use the `simulation-artifacts` authority. Approved live measured summaries may
be indexed in Chroma and relationships in Neo4j; deterministic fixed-seed
qualification results are not promoted as measured knowledge.

Every completed provider turn has a durable usage record and verified checkpoint
before the next turn. Restart resumes only from verified state and fails safely
after an ambiguous uncheckpointed provider call. Numeric confidence exists only
when cited evidence and explicit validators support it; otherwise the API and UI
report Not measured.

### Phase 11 governed MCP connector architecture

ADR-0008 selects MCP `2025-11-25` over local stdio as the only external
connector transport candidate. The authenticated REST/JSON-RPC layer is an
app control plane, not a public MCP HTTP transport. Registration validates one
absolute executable, arguments, working folder, file roots, environment/
credential references, granular scopes, and limits without starting it. Owner
consent binds an exact SHA-256 fingerprint and scope subset; any definition
change invalidates authority.

The backend owns a durable asyncio loop and launches Windows stdio connectors
suspended inside a network-isolated Windows AppContainer (`core/mcp/isolated_process.py`),
with explicit path-scoped ACL access leases journaled for cleanup and recovery
(`core/mcp/process_containment.py`) and a Windows Job Object enforcing kill-on-
close and a memory ceiling before the process resumes. Named execution IDs
support timeout and explicit cancellation. PostgreSQL owns connector definition,
consent, discovery, lifecycle, and execution records; Redis mirrors content-free
live state; large governed results use the required `mcp-results` object bucket.
Connector output is untrusted, bounded, hashed, redacted, and checked for
prompt-injection signals before any later governed workflow can treat it as
evidence.

Streamable HTTP, WebSocket, network-capable connectors, caller-selected
subscriptions, sampling, repository hot-start, and default UKG/KA/graph tools are
absent. Production process start is qualification-gated. Installed OS file-
isolation qualification, lifecycle/Electron acceptance, and backup/restore remain
open until verified on the signed release build.

### Phase 3 internal data-plane checkpoint

The application now has one app-owned rootless Podman delivery profile for the
five required data-plane capabilities. `PodmanDataPlaneManager` derives
installation-specific container/network/volume/secret names and loopback ports,
verifies immutable image identity and app labels, applies rootless/read-only/
capability/resource controls, and exposes lifecycle/probe state through the
Phase 2 supervisor. Production construction fails closed when its candidate lock
is not authorized or when PostgreSQL, Redis, Neo4j, ChromaDB, or the object
contract is unavailable.

The 2026-07-13 live engineering run passed real operations, restart durability,
truthful identity/status, and cleanup for the complete profile. This is not a
clean installed-production qualification. Exact runtime packaging, independent
review, coordinated recovery, and final installed-system gates remain open.

ADR-0010 defines the capability requirement **app-owned S3-compatible object
store** and selects SeaweedFS 4.40-dle.1 for rebuilt installed qualification.
The service remains production-disabled until the retained installed and
independent release gates pass.

**Five-service operational trade-off (`ADR-0010`, UP-6.1):** Running five
app-owned rootless Podman services (PostgreSQL, Redis, Neo4j, ChromaDB, and
SeaweedFS `4.40-dle.1`) delivers production-parity transactional, graph,
vector, coordination, and S3-compatible object semantics with crash isolation,
read-only root filesystems, dropped capabilities, loopback-only publishing, and
vendor-neutral S3 swapability (no SeaweedFS-specific APIs in business logic).
On a Windows 11 desktop, the trade-off is higher operational overhead: a
one-time administrator WSL2/Podman prerequisite, greater memory/disk footprint
and startup/probe latency, ongoing pinned-image CVE rebuild maintenance (e.g.,
the `google.golang.org/grpc` upgrade in `4.40-dle.1`), and cross-store backup
coordination requiring a single encrypted 6-component `.dlebackup` archive
(`postgresql`, `redis`, `neo4j`, `chroma`, `minio` key, `retained`) rather than
per-store file copies.

#### Windows 11 five-service resource budget (`UP-7.13`)

The table below separates **configured container ceilings** enforced in code
([`data_plane_delivery.py`](../backend/runtime/data_plane_delivery.py) and
[`podman_data_plane.py`](../backend/runtime/podman_data_plane.py)) from
**unmeasured host runtime metrics**. Configured ceilings are hard Podman flags
(`--memory`, `--cpus`, `--pids-limit`, `--tmpfs`), not measured idle/peak RSS
or disk usage benchmarks.

| Service | Memory ceiling (configured) | CPU ceiling (configured) | PIDs limit (configured) | `tmpfs` budget (configured) | Notable service-level limits (configured) |
|---|---:|---:|---:|---:|---|
| PostgreSQL (`postgresql`) | 1,024 MiB (1.0 GiB) | 1.0 vCPU | 256 | 80 MiB (`/var/run/postgresql` 16 MiB, `/tmp` 64 MiB) | `scram-sha-256` local/host auth |
| Redis (`redis`) | 512 MiB (0.5 GiB) | 0.5 vCPU | 128 | 32 MiB (`/tmp` 32 MiB) | Content-free coordination and rate limiting |
| Neo4j (`neo4j`) | 2,048 MiB (2.0 GiB) | 1.5 vCPU | 512 | 256 MiB (`/tmp` 256 MiB) | Heap `384m` init / `768m` max; pagecache `384m` |
| ChromaDB (`chroma`) | 1,536 MiB (1.5 GiB) | 1.0 vCPU | 256 | 128 MiB (`/tmp` 128 MiB) | `ANONYMIZED_TELEMETRY=FALSE`; persistent `/data` |
| SeaweedFS `4.40-dle.1` (`object_store_candidate`) | 1,024 MiB (1.0 GiB) | 1.0 vCPU | 256 | 64 MiB (`/tmp` 64 MiB) | `volumeSizeLimitMB=1024`; `fileSizeLimitMB=64`; `concurrentUploadLimitMB=64`; `concurrentFileUploadLimit=8` |
| **Total configured ceiling** | **6,144 MiB (6.0 GiB)** | **5.0 vCPU** | **1,408** | **560 MiB** | Enforced per installation container group |

**Measurement status:**

- **Configured / enforced:** All memory, CPU, PID, `tmpfs`, JVM heap/pagecache,
  and SeaweedFS volume/upload limits above come directly from source code.
- **Measured (scoped test artifact only):** SeaweedFS disposable volume
  disk-full failure and recovery was exercised on a `512 MiB` disposable
  `tmpfs` mount during Windows qualification
  ([seaweedfs-qualification-summary.md](../reports/production-readiness/2026/phase-03/seaweedfs-qualification-summary.md)).
- **Not yet measured (open release requirement):** Clean-host Windows 11 WSL2
  VM idle/peak working-set RAM, per-container steady-state RSS, cold-start and
  warm-start probe latency, and minimum/recommended host disk footprint remain
  unmeasured and must be captured on the target hardware profile before release
  authorization (see [INSTALLATION_GUIDE.md](INSTALLATION_GUIDE.md)).

DataLogicEngine is a local-first AI governance and knowledge-reasoning platform. It is not centered on a single LLM call. The architecture is built around a governed request lifecycle:

```text
authenticated request
  -> governed.v1 admission/cancellation
  -> DMRF defense, TruthGate, tier, and 17-axis route
  -> bounded source-identified retrieval
  -> DSQP context + TruthCore/KA preflight
  -> local review or bounded provider execution
  -> output/claim/citation/policy validation
  -> transactional run/stage/evidence/claim persistence
  -> stable trace ID and explicit result/failure
```

The major architecture planes are:

1. **Experience plane** — Next.js/Electron frontend, dashboard, chat, knowledge (sources and graph), trace explorer with gate verdicts, MCP hub, tools, admin, privacy/disclosures.
2. **Runtime ownership plane** — app factory, installation identity, runtime lock,
   startup phases, service supervisor, readiness/capabilities, admission drain,
   and Windows lifecycle coordination.
3. **API/security plane** — Flask API, sessions, CSRF, CORS, trusted hosts, rate limits, desktop local auth, middleware, operational health.
4. **AI control plane** — the `governed.v1` contract and canonical orchestrator,
   DMRF defense/tiering/axes, bounded retrieval, DSQP context,
   TruthCore/KA preflight, prompt construction, validation, and trace truth.
5. **Truth Engine plane** — TruthGate and the canonical TruthCore adapter;
   legacy private workflow helpers do not own a public answer path.
6. **Data and memory plane** — PostgreSQL, Redis, Neo4j, ChromaDB, app-owned S3
   object storage, USKD NetworkX working graph, UnifiedMemory, and TruthMemory.
7. **Governance plane** — tests, CI, release gates, trace export integrity, docs/versioning, compliance and audit controls.

## High-level component map

```mermaid
flowchart TD
    User[User / Judge / Operator]
    FE[Next.js + Electron Frontend]
    API[Flask API and Security Envelope]
    Governed[governed.v1 Orchestrator]
    DMRF[DMRF / TruthGate / Routing]
    Truth[TruthCore / KA Preflight]
    LLM[LLM Gateway / MCP Tools]
    Data[Data and Memory Stores]
    Trace[Trace Explorer and Export Integrity]
    Ops[Testing / CI / Release Governance]

    User --> FE
    FE --> API
    API --> Governed
    Governed --> DMRF
    DMRF --> Truth
    Truth --> Governed
    Governed --> LLM
    Governed --> Data
    Data --> Trace
    DMRF --> Trace
    Truth --> Trace
    Ops --> API
    Ops --> FE
    Ops --> Data

    subgraph Frontend
        Dashboard["/dashboard"]
        Chat["/chat"]
        Runs["/runs"]
        Graph["/knowledge sources + graph"]
        Monitor["/runs gate verdicts"]
        MCP["/mcp"]
        Admin["/admin"]
    end

    FE --> Dashboard
    FE --> Chat
    FE --> Runs
    FE --> Graph
    FE --> Monitor
    FE --> MCP
    FE --> Admin

    subgraph DMRFSteps[DMRF Execution]
        Inject[InjectionDefense]
        Gate[TruthGate Adapter]
        Tier[TierClassifier]
        Axis[17-Axis Router]
        DSQP[DSQP Personas]
        Plan[TruthCore Plan]
        Conv[Evidence + Convergence]
        Frost[FROST Snapshots]
    end

    DMRF --> Inject --> Gate --> Tier --> Axis --> DSQP --> Plan --> Conv
    DMRF -. every step .-> Frost

    subgraph TruthModules[Truth Engine Modules]
        TruthGate[TruthGate]
        TruthCore[TruthCore]
        TruthMemory[TruthMemory]
        TruthLink[TruthLink]
    end

    Truth --> TruthGate
    Truth --> TruthCore
    Truth --> TruthMemory
    Truth --> TruthLink

    subgraph Stores[Storage]
        SQL[SQLAlchemy / PostgreSQL or SQLite]
        Redis[Redis]
        Neo4j[Neo4j]
        Chroma[ChromaDB]
        ObjectStore[Local Object Store]
        USKD[USKD NetworkX Graph]
        UnifiedMemory[UnifiedMemoryService]
    end

    Data --> SQL
    Data --> Redis
    Data --> Neo4j
    Data --> Chroma
    Data --> ObjectStore
    Data --> USKD
    Data --> UnifiedMemory
```

## Core runtime stack

| Layer | Current implementation | Role |
|---|---|---|
| Frontend | Next.js App Router, React, TypeScript, Tailwind, Shadcn/Radix, Electron optional shell | Product UI, trace review, graph views, chat, admin, MCP, disclosures. |
| Backend | Flask 3.x, Python 3.11+, blueprints, SQLAlchemy | API gateway, security envelope, route registry, service orchestration. |
| Runtime ownership | `backend/runtime/` plus `create_app()` | Per-application state, startup phases, installation/runtime lock, service supervision, readiness, drain, and shutdown. |
| Control plane | `backend/dmrf/` | Governed AI lifecycle orchestration. |
| Truth Engine | `backend/truth_engine/` | Security gate, workflow engine, memory/audit, event bus. |
| Persona engine | `backend/dsqp/` and [dynamic profiles](../backend/governed_execution/dynamic_personas.py) | Seven-component profiles for axes 8-11 with a deterministic scaffold. |
| Knowledge axes | `core/axes/`, `backend/dmrf/router.py` | 17-axis coordinate routing and FROST mode selection. |
| Model access | `backend/llm_gateway/`, MCP server modules | [Configured models](#model-selection), tool execution and connector integration. |
| Relational store | PostgreSQL production authority; SQLite bootstrap/development/repair only | Users, sessions, traces, artifacts, graph rows, audit records. |
| Graph store | Neo4j + USKD NetworkX memory graph | Durable and RAM-resident graph reasoning context. |
| Vector store | App-owned managed ChromaDB; embedded mode is development/repair only | Derived vector indexing and retrieval; the active source factory uses a hash projection. |
| Object store | app-owned S3-compatible object store production authority; filesystem bootstrap/development/repair only | Deliverables, graphs, eval data, audit logs, trace exports. |
| Cache/queue | Required Redis production service | Session/cache/rate-limit/streams/queue behavior. |
| Governance | GitHub Actions, pytest, Vitest, Playwright, packaging smoke, release checks | Validation and release safety. |

## Application factory and runtime ownership

`app.py` exports `create_app()` as the authoritative construction path. Importing
the module does not construct a Flask application or start stores, threads,
event loops, network clients, managed services, logging handlers, or key
initialization. A deprecated lazy `app` proxy remains only for compatibility;
`main.py`, `wsgi.py`, `scripts/run_ukg_server.py`, and Electron-launched backend
execution construct and shut down an explicit application.

Every application instance owns these objects through `app.extensions`:

1. `ApplicationRuntime` and per-app request metrics;
2. one `ServiceSupervisor` and one `DatabaseLifecycleManager` adapter;
3. Socket.IO, SQLAlchemy engines, audit/encryption services, MCP state, and
   optional audio/video/document/simulation integrations;
4. connection, graph, vector, object, USKD, and unified-memory stores.

Startup order is deterministic:

```text
configuration
  -> paths and ACL
  -> installation identity and runtime lock
  -> service supervisor
  -> service identity/version verification
  -> migrations
  -> stores
  -> routes and workers
  -> readiness
```

Production startup fails closed when SQLite is selected, automatic schema
creation is requested, the runtime root belongs to another Windows user, an
incompatible installation version is found, a required service is absent or
unhealthy, or a listener has an unverified identity. Development/testing may use
explicit local fallbacks, but those modes do not satisfy production readiness.

Service state is one of `not_installed`, `stopped`, `starting`, `migrating`,
`ready`, `degraded`, `failed`, `stopping`, or `blocked`. `/live` answers process
liveness, `/ready` answers core readiness with safe blockers, and authenticated
`/api/v1/system/capabilities` publishes per-service state. Mutations are rejected
while the runtime is starting, draining, migrating, backing up, restoring,
updating, or stopping.

Electron waits for `/ready` before opening the main shell. It sends signed
suspend, resume, time-change, logoff, and shutdown events and uses bounded
graceful cleanup. Check the [Client Gateway profile](INTERFACE_INTEGRATION.md#client-gateway-profiles)
separately. The same-host path uses loopback. The private Windows profile
still requires qualification.

### Desktop WSGI server evaluation (Werkzeug `make_server` vs. Waitress, UP-6.1)

The packaged backend (`main.py` -> `backend/desktop_server.py`) serves HTTP and
Flask-SocketIO (`threading` mode) via `werkzeug.serving.make_server` (Werkzeug
`3.1.8`) bound strictly to loopback through `resolve_loopback_listener_host`.

| Dimension | Current: Werkzeug `make_server` | Candidate: Waitress |
|---|---|---|
| Thread pool | `threaded=True` (`daemon_threads=True`, `request_queue_size=128`); spawns one thread per accepted socket | Bounded worker thread pool with async channel queue (reduces thread-exhaustion risk under local bursts) |
| Slowloris / header limits | `TimeoutRequestHandler` sets `CONNECTION_TIMEOUT_SECONDS = 120` per socket (works on Windows without `SIGALRM`); relies on stdlib `BaseHTTPRequestHandler` for header parsing and Flask/route limits for body size | Adds dedicated `channel_timeout`, `max_request_header_size`, and `max_request_body_size` controls |
| WebSocket / Socket.IO | Verified with Flask-SocketIO `threading` mode | Requires separate Socket.IO WebSocket compatibility qualification on Windows 11 |
| Dependency / approval posture | Already bundled with Flask (no new dependency) | **Not added**; adding `waitress` requires owner approval (`AGENTS.md` §5) |
| Debugger safety | Disabled unconditionally on frozen builds (`debugger_enabled(environ, frozen=True)`) | N/A (no built-in interactive debugger) |

Because `CR-C1` refuses all non-loopback binds and `CR-C2` authenticates every
request (including localhost), external network slowloris exposure is absent.
Werkzeug `make_server` remains the 4.6.0 desktop server pending any future
owner decision to approve `waitress` and qualify WebSocket behavior.

**9-phase startup and bounded shutdown coordination:** `ApplicationRuntime`
(`backend/runtime/application.py`) executes nine deterministic startup phases
(`configuration` -> `paths_and_acl` -> `runtime_lock` -> `service_supervisor`
-> `service_verification` -> `migrations` -> `stores` -> `routes_and_workers`
-> `readiness`). On `SIGINT`/`SIGTERM` or server exit, `main.py` closes the
listening socket (`server.server_close()`) and calls `runtime.shutdown()`,
which transitions to `DRAINING`, writes `shutdown-pending.json`, waits up to
`drain_timeout_seconds` for in-flight requests, joins the health-monitor thread
(up to 5 s), runs shutdown callbacks in reverse order, calls
`supervisor.stop_all()`, enforces the total deadline
(`drain_timeout_seconds + 10 + 5 * stop_timeout`), removes or updates the
shutdown receipt, and releases `runtime.lock`.

## 2026-06-08 architecture baseline

This list retains the June review structure. For current execution order,
follow the [layer map](atlas/README.md#ten-execution-layers).

1. **DMRF control plane** — `backend/dmrf/orchestrator.py` coordinates injection defense, TruthGate, tiering, 17-axis routing, DSQP, TruthCore planning, evidence/convergence, memory, tracking, TruthLink, and observability.
2. **17-axis model** — `core/axes/` and `backend/dmrf/router.py` convert user context into an `AxisVector` with active axes, confidence, FROST depth, and Truth Engine mode.
3. **Axis 17 FROST mode selector** — `core/axes/axis17_frost_mode.py` maps reasoning tier to FROST layer depth and TruthCore mode.
4. **DSQP persona construction** — `backend/dsqp/` builds seven-part personas for axes 8-11. On the governed path the chat's cloud model answers the seven role-construction questions for each axis (`backend/governed_execution/dynamic_personas.py`); the chain validates each component and fills anything missing from the deterministic scaffold, and the L4 trace records which path each persona took. Deliverables persist to object storage when available.
5. **Truth Engine v7.3** — `backend/truth_engine/` exposes TruthGate, TruthCore, TruthMemory, and TruthLink through API and DMRF adapters.
6. **Multi-store memory** — Neo4j/SQL graph, USKD NetworkX graph, ChromaDB vectors, UnifiedMemory structured graph, TruthMemory audit memory, and local object store all serve distinct roles.
7. **Local-first runtime** — desktop/local/hybrid behavior uses loopback auth, per-install secret, nonce/HMAC signatures, DPAPI helper, and app-owned storage services.
8. **Frontend review surface** — `/chat`, `/runs`, `/knowledge`, `/mcp`, `/algorithms`, `/admin`, and disclosure pages expose system operation to users and reviewers.
9. **Testing/release governance** — CI validates backend, frontend, contract, parity, security, packaging, environment, lockfile, Docker, and release governance gates.
10. **Cloud AI model** — `backend/llm_gateway/` handles [provider-backed requests](#cloud-model-selection). Admission can stop a request before inference. Local review has its own path.

## DMRF control plane

DMRF is the operational brain of the AI architecture.

Runtime order:

```text
DMRFResult creation
  -> InjectionDefense.detect()
  -> TruthGateDMRFAdapter.evaluate()
  -> DMRFTierClassifier.classify()
  -> DMRFRouter.route()
  -> await DSQPOrchestrator.construct_all()
  -> TruthCoreDMRFAdapter.workflow_steps()
  -> EvidenceModel.score()
  -> ConvergencePolicy.should_refine() [legacy DMRF telemetry only]
  -> TruthMemoryDMRFAdapter.persist()
  -> DMRFMLflowTracker.record()
  -> TruthLinkDMRFAdapter.publish()
  -> DMRFObservability.record()
```

Every DMRF step is recorded as a `DMRFStep` and passed through the FROST snapshot bridge. This creates a step-level trace instead of only retaining input/output pairs.

The DMRF `ConvergencePolicy` result is retained as routing telemetry; it does
not decide whether an answer is finalized. The canonical `governed.v1`
orchestrator binds claims to persisted evidence and uses
`backend/governed_execution/quality.py` (`dle-confidence.v1`) for the bounded
`refine`, `finalize`, `abstain`, or `block` decision. Missing measurements stay
`null/not_measured`, and refinement is limited to one additional provider call.

In the packaged desktop runtime, enhanced chat enables DMRF by default. DMRF constructs axes 8-11 concurrently, and the SDK overlay reuses that persona chain rather than issuing a second DSQP construction pass. The gateway merges DMRF and SDK records into one run ID before persisting the final trace.

Key files:

- `backend/dmrf/orchestrator.py`
- `backend/dmrf/models.py`
- `backend/dmrf/injection_defense.py`
- `backend/dmrf/tier_classifier.py`
- `backend/dmrf/router.py`
- `backend/dmrf/evidence_model.py`
- `backend/dmrf/convergence_policy.py`
- `backend/dmrf/frost_bridge.py`
- `backend/dmrf/truth_integration/`

## 17-axis knowledge framework

The 17-axis model converts natural-language requests into explicit routing coordinates.

Axis groups:

1. Axes 1-7 — knowledge context: domain, sector, semantic bridges, branch, nodes, regulatory aggregation, compliance mesh.
2. Axes 8-11 — expert personas: knowledge, sector, regulatory, compliance.
3. Axes 12-13 — location/jurisdiction and time/version context.
4. Axes 14-16 — live routing modules:
   - **Axis 14 (`AcquisitionLifecycleAxis`)** — `core/axes/axis14_acquisition_lifecycle.py` detects `AL1`–`AL7` acquisition lifecycle stages (`market_research`, `solicitation`, `evaluation`, `award`, `performance`, `closeout`, `dispute_or_protest`) using word-boundary keyword matching and returns `ka_hooks` (`KA-024`, `KA-029`).
   - **Axis 15 (`RiskThreatAxis`)** — `core/axes/axis15_risk_threat.py` scores six risk dimensions (`technical`, `security`, `compliance`, `financial`, `schedule`, `reputational`) and returns `composite_score` and `dominant_dimension`.
   - **Axis 16 (`EthicsTrustAxis`)** — `core/axes/axis16_ethics_trust.py` assigns criticality tiers (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`), sets `requires_human_review` for `HIGH`/`CRITICAL`, and routes US-market ethics/compliance frameworks (`HIPAA`, `NIST_AI_RMF`, `SOC2`, `ISO_42001`, `GENERAL`; out-of-scope EU labels removed per HD-3).
5. Axis 17 — FROST mode selector (`FrostModeAxis`, `core/axes/axis17_frost_mode.py`): maps reasoning tier to FROST depth and TruthCore mode. Unrecognized tiers fail closed to `high_stakes` with `unrecognized_tier: true`, `confidence: 0.0`, and `requires_human_review: true`.

Axis 17 currently maps:

| Tier | FROST depth | TruthCore mode |
|---|---:|---|
| `trivial` | 2 | `direct` |
| `moderate` | 4 | `standard` |
| `high_stakes` | 7 | `regulatory_strict` |
| `extreme` | 10 | `full_refinement` |
| `autonomous` | 10 | `governed_agentic` |

Key files:

- `core/axes/axis_system.py`
- `core/axes/axis14_acquisition_lifecycle.py`
- `core/axes/axis15_risk_threat.py`
- `core/axes/axis16_ethics_trust.py`
- `core/axes/axis17_frost_mode.py`
- `backend/dmrf/router.py`

## DSQP persona architecture

DSQP constructs persona axes 8-11 as structured profiles rather than simple role prompts.

Each DSQP persona contains seven components:

1. `job_role`
2. `education`
3. `certifications`
4. `skills`
5. `training`
6. `career_path`
7. `related_jobs`

The original Phase 5 design used deterministic profiles. In the 4.5.0
[persona builder](../backend/governed_execution/dynamic_personas.py),
eligible L4 runs can use additional calls to the selected model. The
builder validates the returned fields and fills gaps from the deterministic
profile. Check the L4 trace and attempt records before counting calls.
The [persona tests](../tests/governed_execution/test_dynamic_personas.py)
exercise this distinction with controlled providers.

Key files:

- `backend/dsqp/dsqp_chain.py`
- `backend/dsqp/dsqp_orchestrator.py`
- `backend/dsqp/dsqp_validator.py`
- `backend/dsqp/dsqp_registry.py`
- `backend/dsqp/templates/`

## Truth Engine architecture

Truth Engine is a four-module subsystem:

| Module | Role |
|---|---|
| TruthGate | Request gate for security, budget, priority, compliance, and trust checks. |
| TruthCore | Tiered reasoning/session engine with workflow steps. |
| TruthMemory | Audit, cache, metrics, artifact, explainability, and MLflow-style tracking layer. |
| TruthLink | Event bus with priority queue, optional Redis streams, SSE, and dead-letter handling. |

The private legacy TruthCore helper retains workflow-step implementations for
internal tests and Phase 6 migration:

```text
intent_parsing
hybrid_retrieval
deep_research
pov_expansion
multi_persona_reasoning
quant_validation
agi_planning
trust_validation
meta_reasoning
final_safety_gate
memory_patch
```

These steps are not independently claimed as executed by the public answer path.
The canonical orchestrator selects the bounded workflow and records only the
TruthCore/KAs that actually run.

Key files:

- `backend/truth_engine/api.py`
- `backend/truth_engine/truth_gate/gateway.py`
- `backend/truth_engine/truth_core/engine.py`
- `backend/truth_engine/truth_memory/manager.py`
- `backend/truth_engine/truth_link/bus.py`

## LLM Gateway architecture

The LLM Gateway (`backend/llm_gateway/`) is the provider boundary inside the
canonical orchestrator. `LLMGateway.execute()` accepts `GovernedRequest` and
owns the single orchestrator entry; `process()` only converts older gateway
callers/results. Each provider attempt uses one supported provider/model.
Deadline, cancellation, typed failure/retry, circuit, call/token/spend,
egress-ledger, and replay policy stay inside the request-wide governed bound.

The external Client Gateway is an admission and transport layer above that same
orchestrator, not a second provider path. `dle-gateway.v1` supports named client
principals, explicit scopes, server-owned virtual models, strict schemas, sync,
live governed SSE, durable jobs, trace summaries, and a bounded OpenAI shape.
Loopback is the default. The private Windows profile fails startup until its
certificate/firewall/two-machine qualification is accepted.

```text
Approved client + ukg_ key
  -> strict dle-gateway.v1 contract
  -> PostgreSQL client/virtual-model/idempotency/job policy
  -> atomic Redis minute/day/concurrency admission + job lease/cancel state
  -> one GovernedRequest with immutable external-client principal
  -> GovernedExecutionOrchestrator
  -> retrieval / KAs / TruthCore / validation / trace
  -> bounded LLMGateway provider execution when the virtual model permits
  -> governed result, validated-output SSE, or durable encrypted result
```

The [gateway worker pool](../backend/llm_gateway/jobs.py) limits the sum
of active and waiting tasks to twice its worker count. The SQL queue
retains accepted work beyond this limit.
The reconciler selects the oldest queued rows with no prior attempt,
using the job ID to break timestamp ties. It can wake on completion.
An unavailable coordination lease leaves the normal polling interval
in place. Client admission, retry and idempotency rules still apply.

The [chat API](../backend/llm_gateway/api.py) orders both saved history
and the transcript for the next turn by creation time and message ID.
The [local projection cache](../backend/services/rag_service.py) separates
entries by revision, dimensions and input. Entries without a revision
expire under their existing lifetime. See the [load and recovery checks](VERIFICATION_VALIDATION_REPORT.md#pr90-load-and-recovery).

Client keys contain only protected verification material and are returned once.
Provider keys remain a separate outbound provider boundary, managed in Settings > AI Models. Large
retained job results are encrypted, hash-verified, and materialized into the
app-owned `gateway-results` S3 bucket; clients never receive object-store
credentials or direct object URLs.

### Knowledge lifecycle authority

Electron picker capabilities are consumed before the backend acquires a source
into bounded app-owned staging. PostgreSQL is authoritative for ingestion jobs,
files, chunks, attempts, hashes, checkpoints, and source revisions. Redis carries
content-free queue/lease/state/progress data. Neo4j and Chroma are rebuildable
revisioned materializations. The app-owned `knowledge-sources` S3 bucket is
authoritative for the required hashed original and normalized artifacts.

A corpus revision is complete only when PostgreSQL, Neo4j, Chroma, and both
required objects agree. Governed retrieval validates those authorities plus
permission, retention, defense, embedding, and deletion state before context is
eligible. ADR-0006 keeps working memory distinct from validated trust and limits
promotion to validated governed outcomes.

### Provider routing

The answer prompt includes the approved policy, persona, evidence and
algorithm context. The following sequence describes one answer attempt.
See [cloud model selection](#cloud-model-selection) for the desktop exception.

```text
GovernedExecutionOrchestrator
  -> construct approved provider messages
  -> LLMGateway bounded provider method
  -> _get_eligible_providers()   (DB first, supported env fallback)
  -> select exactly one OpenAI, Google or Anthropic provider/model
  -> enforce request/session/day/month call, token, and known-spend budgets
  -> CircuitBreaker.can_execute()?
  -> backend async provider.complete()
  -> persist content-free attempt/egress ledger record
  -> on success: return only after ledger persistence
  -> on failure: typed retry/replay/status policy inside remaining deadline
  -> on terminal failure: finalize governed trace and typed error
```

### Circuit breaker

The circuit breaker is **class-level** (`LLMGateway._circuit_breakers: dict[str, CircuitBreaker] = {}`), persisting across per-request `LLMGateway()` instantiations within the same process:

- `failure_threshold = 5` — circuit opens after 5 counted failures.
- `recovery_timeout = 60` — circuit resets after 60 seconds.
- Rate-limit/quota/billing/auth/model/policy failures do not represent a network
  outage. Only network, provider-outage, timeout, and unknown transport failures
  affect circuit state.

### Typed failure and replay handling

Provider exceptions and responses normalize to invalid key, unauthorized model,
invalid model, quota exhausted, billing suspended, rate limited, network,
provider outage, timeout, policy block, malformed response, cancellation,
persistence, internal, or unknown. Retry occurs only for a typed idempotent
transient failure, consumes the same provider-call budget, honors bounded
`Retry-After` when available, and never switches silently to the other provider.

Only `network`, `provider_outage`, and `timeout` are replayable. The Windows
production offline queue requires DPAPI, bounds items/bytes/expiry, deduplicates
by request identity, and re-runs current policy and budget checks at replay.

### API key encryption

New provider API keys are DPAPI-protected in the `llm_provider` SQL table on
Windows. Desktop production fails closed if DPAPI is unavailable. Legacy Fernet
values remain readable for migration and nonproduction/test fallback; keys are
never serialized through provider, status, ledger, trace, or export responses.

### Model selection

Check the stored `LLMProvider.model_id` in **Settings → AI Models**.
The [provider manifest](../config/provider_manifest.v1.json) lists defaults
and permitted models. A listed model still requires a configured account.

| Provider | Default model |
|---|---|
| OpenAI | `gpt-6.3-astra` |
| Google / Gemini | `gemini-4-carbon` |
| Anthropic | `claude-opus-5-5` |

OpenAI `gpt-6.3-astra` requests use the Responses API with explicit `high`
reasoning effort. Google `gemini-4-carbon` requests use the pinned SDK's
`generate_content` surface. Check stored preferences against the manifest
after a migration, especially when the owner pinned a model.

### Cloud model selection

When a governed request reaches the provider boundary, it uses the caller-pinned
provider/model when policy permits, the owner's saved preference/default, or one
deterministically selected supported active provider. A cloud answer
requires an owner-configured key and network access. The `local_review`
path summarizes local evidence without requesting a model answer.

The [orchestrator](../backend/governed_execution/orchestrator.py) considers
an alternate provider only for an authenticated desktop user with no API
key principal and `desktop_fallback_enabled` explicitly true. An eligible
alternate must also satisfy model, budget and failure policy. Inspect the
`provider_fallback_used` warning and attempt history when diagnosing a
provider change. Client Gateway keys cannot opt into this desktop behavior.
See the [orchestrator tests](../tests/governed_execution/test_orchestrator.py).

### Key files

- `backend/governed_execution/` — canonical contracts, orchestration, retrieval,
  prompt construction, validation, and trace persistence
- `backend/llm_gateway/gateway.py` — `execute()` adapter/orchestrator entry,
  bounded provider handling, eligibility, error classification, circuit breaker,
  and usage persistence
- `backend/llm_gateway/providers/` — backend-owned async OpenAI, Google and Anthropic adapters
- `backend/llm_gateway/provider_budget.py` — server-owned budget policy
- `backend/llm_gateway/provider_errors.py` — typed retry/replay/failure policy
- `backend/llm_gateway/api.py` — gateway, cancellation, queue, status, and ledger routes
- `backend/llm_gateway/external_contract.py` — profiles, scopes, and virtual models
- `backend/llm_gateway/admission_limiter.py` — atomic Redis admission/concurrency
- `backend/llm_gateway/jobs.py` and `job_coordination.py` — bounded durable jobs
- `config/provider_manifest.v1.json` — provider/model capability authority
- `models.py` — provider credentials, client keys, virtual models, idempotency,
  jobs, traces, audit, and usage authorities

---

## Data, storage, and memory architecture

The platform uses a multi-store architecture with clear separation of responsibilities.

| Store | Role |
|---|---|
| SQLAlchemy database | Durable application state, users, sessions, traces, graph rows, artifacts, audit records. |
| Redis | Required production cache, sessions, atomic client limits/concurrency, gateway job coordination/cancellation state, queues, and TruthLink streams. |
| Neo4j | Durable graph store for knowledge graph relationships. |
| USKD NetworkX graph | RAM-resident graph for fast reasoning traversal. |
| ChromaDB | Local vector/embedding storage. |
| app-owned S3-compatible object store | Required production S3-compatible artifacts, exports, evidence, retained large gateway results, and backups. |
| Local object store | Bootstrap/development/repair role only; not the production app-owned S3-compatible object store substitute. |
| UnifiedMemoryService | Structured reasoning memory graph persisted to JSON. |
| TruthMemory | Audit/explainability memory for Truth Engine and DMRF sessions. |

Current storage mode is local/app-owned by default. `backend/storage/connection_manager.py` treats `local`, `vm`, and `auto` as supported modes and deprecates external cloud database mode in favor of internal app-owned storage services.

Key files:

- `backend/storage/connection_manager.py`
- `backend/storage/object_store.py`
- `backend/storage/vector_store.py`
- `backend/storage/graph_store.py`
- `backend/storage/uskd_memory_graph.py`
- `backend/memory/unified_memory_service.py`
- `backend/truth_engine/truth_memory/manager.py`

## Frontend product architecture

The frontend is a Next.js App Router application with an optional Electron desktop shell.

Primary product surfaces:

1. `/dashboard` — system overview.
2. `/chat` — Enterprise AI interface.
3. `/runs` and `/runs/view` — Trace Explorer and run detail review.
4. `/knowledge` — knowledge sources and the graph tab for node inspection (`/graph` redirects here).
5. `/runs` — Trace Explorer with truth-gate verdicts and confidence (`/truth-engine` redirects here).
6. `/mcp` — MCP connector hub.
7. `/projects` — project management.
8. `/admin` — governance, compliance, provider, and audit views (single authenticated owner).
9. `/settings`, `/settings/privacy`, `/legal/privacy`, `/about/cloud-services`, `/about/ai-limitations` — configuration and transparency surfaces.

Root provider stack:

```text
FeatureFlagProvider
  ClientErrorBootstrap
  ThemeProvider
    SWRConfig
      AuthProvider
        AppInitializer
          ToastProvider
            ApiErrorBoundary
              AppSidebar
              CloudDisclosureBanner
              NavBar
              main content
              DesktopStatus
```

Key files:

- `frontend/app/layout.tsx`
- `frontend/components/layout/AppSidebar.tsx`
- `frontend/contexts/AuthContext.tsx`
- `frontend/lib/api/`
- `frontend/electron/`

## Local-first and desktop architecture

The local-first architecture supports:

1. Electron desktop runtime.
2. Flask backend on loopback.
3. Next.js frontend or exported Electron frontend.
4. App-owned internal databases and stores.
5. Desktop local auth using per-install secret, nonce challenge, HMAC signatures, and timestamp skew checks.
6. Windows DPAPI helper for local protected data.
7. Local trace export hashing/signing/encryption options.
8. Windows backend rebuild, installer integrity, packaging smoke, installer-mode smoke, and NSIS governance checks.

Supported deployment patterns:

- desktop deployment;
- Windows VM deployment using the same app-owned stack.

Public web/cloud SaaS is excluded from the active completion program. A private
Windows gateway profile remains disabled until Phase 8 qualification.

Key files:

- `backend/security/desktop_local_auth.py`
- `backend/security/dpapi_store.py`
- `backend/security/encryption_manager.py`
- `backend/security/export_integrity.py`
- `frontend/lib/runtime/policy.ts`
- `scripts/windows/`

Implementation note: the current `EncryptionManager` writes new field-level encrypted payloads with AES-256-GCM and records `AES-256-GCM` in the key registry. Legacy `Fernet-AES-128-CBC` entries remain decryptable for backward compatibility. DPAPI uses Windows platform crypto through `win32crypt`.

## API and route architecture

Canonical APIs live under `/api/v1/*`. Legacy aliases remain only for transition coverage and emit deprecation headers.

Major API families:

1. `/api/v1/auth/*`
2. `/api/v1/gateway/*`
3. `/api/v1/truth/*`
4. `/api/v1/trace/*`
5. `/api/v1/ka/*`
6. `/api/v1/mcp/*`
7. `/api/v1/compliance/*`
8. `/api/v1/privacy/*`
9. `/api/v1/gdpr/*`
10. `/api/v1/retention/*`
11. `/api/v1/storage/*`
12. `/api/v1/simulations/*`
13. `/api/v1/ingestion/*`
14. `/api/v1/{pillars,sectors,domains,knowledge,nodes,edges}`

See `docs/INTERFACE_INTEGRATION.md` for endpoint-level guidance.

## Security architecture

Security controls include:

1. session hardening;
2. CSRF and origin checks;
3. CORS allowlist;
4. trusted-host validation;
5. rate limiting;
6. desktop loopback authentication;
7. DPAPI local protection helper;
8. field-level encryption manager;
9. export integrity hashing/signing/encryption;
10. TruthGate input sanitization, budget checks, and compliance markers;
11. injection defense in DMRF;
12. desktop local-auth gating in the frontend (single OS-level user);
13. contract-tested JSON error behavior for canonical API routes.

## Observability and traceability

Observability surfaces include:

- correlation IDs;
- `/metrics` Prometheus output;
- exact governed stages with start/end time, measured duration, status, and
  stable trace ID;
- local `TraceSpan` records (non-OTLP, zero outbound egress) persisted for
  L1-L10 transitions;
- redacted persisted trace prompts, answers, and evidence with preserved
  SHA-256 digests and principal-scoped trace filtering;
- DMRF tier, axes, DSQP, TruthCore, KA, policy, provider, evidence, and claim
  records only when those activities execute;
- Truth Engine status/stats endpoints;
- Trace Explorer;
- TruthMemory audit and explainability data;
- TruthLink events and SSE;
- CI-generated reports;
- runtime precheck and readiness reports.

Trace exports can include section hashes, bundle hash, optional HMAC signatures, optional encryption, and manifest metadata.

## Testing and release governance

The current validation architecture includes:

1. Python/pytest unit and integration tests.
2. API contract tests.
3. Local-mode parity tests.
4. Security regression tests.
5. Truth Engine, KA, axes, compliance, simulation, and Windows tests.
6. Frontend Vitest, Playwright E2E, visual regression, accessibility sweep, lint, typecheck, and build.
7. Windows packaging smoke tests.
8. NSIS governance checks.
9. Environment parity and lockfile governance.
10. Docker image build verification.
11. Release checklist and branch protection policies.

`docs/VERIFICATION_VALIDATION_REPORT.md` records the quality baseline and required release gates.

### Modularization status (`UP-7.13`) and `CU-3` split roadmap

Wave 7C extracts cohesive, side-effect-free helpers with zero behavior changes
and full re-export compatibility for existing imports and test patch targets:

| Source module | Before | After | Extracted helper module | Lines |
|---|---:|---:|---|---:|
| [`frontend/electron/main.ts`](../frontend/electron/main.ts) | 2,075 | 2,027 | [`frontend/electron/csp-hashes.ts`](../frontend/electron/csp-hashes.ts) | 61 |
| [`backend/routes/mcp_routes.py`](../backend/routes/mcp_routes.py) | 2,312 | 2,130 | [`backend/routes/mcp_schemas.py`](../backend/routes/mcp_schemas.py) | 234 |

- `frontend/electron/csp-hashes.ts` holds `extractInlineScriptHashes` and
  `desktopContentSecurityPolicyForBackendPort` with zero Electron `app` or
  `BrowserWindow` imports; both remain re-exported from `main.ts`.
- `backend/routes/mcp_schemas.py` holds the six Pydantic request DTOs
  (`_MCPServerCreateDTO`, `_MCPClientCreateDTO`, `_MCPConsentApproveDTO`,
  `_MCPToolCallDTO`, `_MCPPromptGetDTO`, `_MCPConsoleDTO`), `_SEMVER_RE`,
  `_CALLER_IDENTITY_CONTEXT_FIELDS`, `_validate_non_empty_schema`,
  `_validation_error_response`, `_caller_supplied_identity_context`,
  `_without_caller_context`, and `validate_server_create_schemas`; all
  existing private and public symbols remain re-exported from `mcp_routes.py`.

**Sequential 1-module-per-PR `CU-3` roadmap** for the remaining files over
1,500 lines (preserve public exports and `unittest.mock.patch` targets on each
PR):

| Order | File | Current lines | Planned extraction boundary |
|---:|---|---:|---|
| 1 | [`backend/governed_execution/orchestrator.py`](../backend/governed_execution/orchestrator.py) | 3,584 | Separate stage dispatch helpers, provider/refinement execution helpers, and finalization/trace-binding helpers behind `GovernedExecutionOrchestrator`. |
| 2 | [`app.py`](../app.py) | 2,689 | Separate middleware/security-header setup, blueprint registration, and compatibility error/health hooks out of `create_app()`. |
| 3 | [`backend/governed_execution/ten_layers.py`](../backend/governed_execution/ten_layers.py) | 2,426 | Split candidate-preparation stages (L1–L5) and validation/release stages (L6–L10) behind the existing layer facade. |
| 4 | [`core/orchestration/refinement_orchestrator.py`](../core/orchestration/refinement_orchestrator.py) | 2,133 | Split refinement step handlers and proposal/state builders behind the existing orchestrator API. |

**Owner gate (`HD-8`):** Legacy prototype modules and their associated tests
(`quad_engine`, `sekre_engine`) remain untouched pending explicit owner
disposition under `HD-8`.

## Reviewer architecture path

A technical reviewer should inspect these controlled documents first:

1. `docs/ARCHITECTURE.md`
2. `docs/DATA_ARCHITECTURE.md`
3. `docs/SECURITY_ARCHITECTURE.md`
4. `docs/PRODUCT_REQUIREMENTS.md`
5. `docs/KA_TRUTHCORE_VALIDATION_DOSSIER.md`
6. `docs/VERIFICATION_VALIDATION_REPORT.md`
7. `docs/RELEASE_READINESS_RECORD.md`

Then inspect these implementation files:

1. `app.py`
2. `backend/governed_execution/contracts.py`
3. `backend/governed_execution/orchestrator.py`
4. `backend/governed_execution/retrieval.py`
5. `backend/governed_execution/prompt.py`
6. `backend/governed_execution/validation.py`
7. `backend/governed_execution/trace_persistence.py`
8. `backend/llm_gateway/gateway.py`
9. `backend/dmrf/router.py`
10. `backend/truth_engine/truth_core/engine.py`
11. `backend/storage/connection_manager.py`
12. `frontend/components/Chat/LiveTracePanel.tsx`
13. `.github/workflows/ci.yml`

## Change notes for v5.4.7

1. Added the `UP-7.13` modularization summary (exact line counts before/after
   for `frontend/electron/main.ts` and `backend/routes/mcp_routes.py`) and the
   sequential 1-module-per-PR `CU-3` split roadmap for the remaining four
   `>1,500`-line modules, noting the `HD-8` owner gate for legacy prototype
   test retirements (`quad_engine`, `sekre_engine`).
2. Added the Windows 11 five-service resource-budget summary separating
   configured Podman container ceilings (6,144 MiB memory, 5.0 vCPU, 1,408
   PIDs, 560 MiB `tmpfs`) from unmeasured host runtime metrics.

## Change notes for v5.4.6

1. Documented the Windows 11 loopback WSGI server evaluation comparing
   Werkzeug `make_server` against Waitress (thread pool, slowloris/header
   limits, frozen debugger guard, 9-phase startup and bounded shutdown
   coordination; no `waitress` dependency added) (UP-6.1).
2. Added explicit `ADR-0010` five-service operational trade-off notes for the
   rootless Podman data plane (UP-6.1).

## Change notes for v5.4.5

1. Aligned Axes 14–17 descriptions and key files with live
   `core/axes/axis14_acquisition_lifecycle.py`, `core/axes/axis15_risk_threat.py`,
   `core/axes/axis16_ethics_trust.py` (US-only framework routing per HD-3), and
   `core/axes/axis17_frost_mode.py` (fail-closed unrecognized-tier handling).
2. Reconfirmed Windows MCP stdio containment references match live
   `core/mcp/isolated_process.py` (network-isolated AppContainer) and
   `core/mcp/process_containment.py` (path-scoped ACL leases and Job Object)
   (UP-3.6).

## Change notes for v5.4.4

1. Documented local `TraceSpan` records (non-OTLP, zero outbound egress) for
   L1-L10 transitions, redacted persisted trace payloads with preserved SHA-256
   digests, and principal-scoped trace filtering (UP-2.10). Confirmed no
   phantom external tracing/OTLP claims remain.

## Change notes for v4.4.0

1. Added ADR-0007's sole simulation authority, exact plan budgets, non-recursive
   adapter, durable store responsibilities, verified restart, and confidence
   truth boundary.

## Change notes for v4.2.0

1. Replaced legacy multi-provider/Fernet routing detail with the Phase 7
   generated manifest, one selected provider, backend async adapters, typed
   failure/replay, DPAPI-first secrets, and usage/budget architecture.
2. Recorded that successful output is released only after durable content-free
   attempt persistence and current SSE remains buffered.

## Change notes for v4.0.0

1. Recorded `governed.v1`, the single backend-owned orchestrator, the thin SDK
   and compatibility adapters, exact trace semantics, and simulation boundary.
2. Separated Phase 5 causal execution proof from the Phase 6 evidence,
   confidence, convergence, and KA-validity program.

## Change notes for v3.3.0

1. Recorded the qualified five-service Podman engineering profile, supervisor-
   owned fail-closed adapters, and retained installed-production gates.
2. Replaced the product-specific object-store target with the capability
   requirement and selected SeaweedFS 4.40-dle.1 under ADR-0010 while retaining
   production authorization false.

## Change notes for v3.2.0

1. Replaced the implicit global-startup description with the implemented
   application factory, app-owned runtime, nine startup phases, service-state
   model, installation lock, readiness, drain, and Windows lifecycle contract.
2. Clarified that production refuses SQLite/automatic schema fallback and that
   concrete five-service delivery remains the Phase 3 boundary.

## Change notes for v3.1.0

1. Reviewed the architecture source of truth during the production top-level documentation pass; the current DMRF, Truth Engine, local-first data, and cloud BYOK model remains authoritative.
2. Updated metadata so the architecture reference reflects the July 2026 production documentation pass.

## Change notes for v2.7.0

1. Added dedicated LLM Gateway architecture section: multi-provider routing, class-level circuit breaker, rate-limit protection (Sprint 5f — commit `7c27a64c`), Fernet API key encryption, and model selection from DB.
2. Updated document version to v2.7.0 and last-updated date to 2026-06-08.

## Change notes for v2.6.0

1. Added document metadata with explicit version and update date.
2. Reframed architecture around the current DMRF control plane rather than older generic middleware language.
3. Added current 17-axis, Axis 17/FROST, and DSQP persona architecture.
4. Updated Truth Engine description to the current TruthGate, TruthCore, TruthMemory, and TruthLink modules.
5. Added multi-store memory architecture covering SQL, Redis, Neo4j, USKD, ChromaDB, object store, UnifiedMemory, and TruthMemory.
6. Added frontend product surface and trace-review architecture.
7. Added local-first/desktop architecture and updated field-encryption notes for AES-256-GCM with legacy Fernet decrypt compatibility.
8. Added security, observability, testing, and reviewer verification paths tied to implementation files and the new diagram set.
