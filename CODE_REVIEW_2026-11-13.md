# DataLogicEngine Code Review — 2026-11-13

| Field | Value |
|---|---|
| Type | Read-only code review (coordinating summary) |
| Repository state | `main` @ `c18ae6a9`, product 4.4.6, status `release_blocked` |
| Method | 12 parallel area reviews covering every tracked folder to the lowest level, plus current docs, `docs/archive/` and `reports/`. Top claims re-verified in code by the coordinating reviewer. |
| Changes made | None. No repository source, git history, or network destinations were touched by the review. |
| Published page | https://claude.ai/artifact/SzUkP2noPewABgz12ZKZ9H (private to the owner) |

## How to read this

- This file is the summary. Each area has a full sub-report next to it (index below).
- **[RE-VERIFIED]** means the coordinating reviewer re-read the cited code and confirmed the claim. Everything else comes from the sub-reports, which mark their own claims VERIFIED (read the code) or INFERRED (reasoned, not executed).
- Per `AGENTS.md` §5, the security defects in "Owner decisions" are not in the remediation plan and need Kevin's decision before any fix. Nothing here authorizes a change.

## Sub-report index

| # | File | Area |
|---|---|---|
| 01 | `CODE_REVIEW_2026-11-13_01_entry-points-and-gateway.md` | `app.py`, routes, `llm_gateway`, auth, middleware, runtime |
| 02 | `CODE_REVIEW_2026-11-13_02_governed-pipeline.md` | `governed_execution`, `truth_engine`, `dmrf`, `dsqp`, tracing, observability |
| 03 | `CODE_REVIEW_2026-11-13_03_knowledge-algorithms.md` | `backend/knowledge_algorithms`, `core/knowledge_algorithm` |
| 04 | `CODE_REVIEW_2026-11-13_04_storage-and-knowledge-graph.md` | storage, ingestion, memory, migrations, `core/axes`, UKG |
| 05 | `CODE_REVIEW_2026-11-13_05_core-liveness.md` | `core/` liveness, legacy simulation, `inversion:ok` audit |
| 06 | `CODE_REVIEW_2026-11-13_06_sdk-security-mcp-egress.md` | `sdk/`, `backend/security`, MCP, repo-wide egress inventory |
| 07 | `CODE_REVIEW_2026-11-13_07_frontend-and-electron.md` | `frontend/` incl. Electron, stories, tests, telemetry |
| 08 | `CODE_REVIEW_2026-11-13_08_backend-remaining-and-root.md` | loose `backend/*.py`, services, utils, `models.py`, `backend.spec` |
| 09 | `CODE_REVIEW_2026-11-13_09_test-suite.md` | `tests/` (593 files) |
| 10 | `CODE_REVIEW_2026-11-13_10_build-ci-deploy-scripts.md` | scripts, `.github`, deploy, config, data, dependencies |
| 11 | `CODE_REVIEW_2026-11-13_11_current-documentation.md` | root docs and non-archive `docs/` |
| 12 | `CODE_REVIEW_2026-11-13_12_archive-and-evidence.md` | `docs/archive/` and `reports/` |

## Bottom line

The architecture is real: one governed path for every request, typed contracts, honest "not measured" confidence reporting, strong provenance checks on retrieved evidence, and fail-closed boundaries. But three things that give the product its value don't work yet, and the documentation doesn't say so:

1. Retrieval only matches identical text.
2. Several gates either can't fail or can be switched off by the caller.
3. Client keys reach far beyond the gateway.

All of it is fixable, and the engineering underneath is solid.

## How a request actually flows

For a client calling `POST /api/v1/gateway/chat` with a `ukg_` key:

1. **Admission**: key check, scopes, limits, budgets, regex prompt-injection screen, entry TruthGate KAs.
2. **DMRF**: keyword router assigns a tier and a 17-axis vector. The vector goes into the prompt and trace only; it does not drive retrieval.
3. **L1–L5**: KA-004/061 normalize and screen the query; retrieval with provenance checks; DSQP template personas; prompt plan.
4. **One provider call** to OpenAI or Google (at most two in enhanced mode).
5. **L6–L10**: citation checks by word overlap, policy and trust gates, convergence and optional refinement, PII redaction of the answer.
6. **Persistence**: trace, evidence, claims, usage ledger.

About 44–60 of the 213 KAs run per request. None calls an LLM. Roughly a dozen change the outcome; the most influential are keyword and regex checks.

## Top findings

1. **Retrieval isn't semantic.** [RE-VERIFIED] The only runtime embedding repeats the 32 bytes of a SHA-256 hash of the text out to 384 dimensions (`backend/services/rag_service.py:170-177`). No production code calls `set_embedding_provider`, the Chroma wrapper rejects embedding functions, and `backend.spec:108-117` excludes sentence-transformers. Related text scores below `RAG_MIN_SCORE=0.15`, so only near-identical text is retrieved. Docs still say "semantic retrieval" (`docs/DATA_ARCHITECTURE.md:56`, `docs/ADMINISTRATOR_OPERATIONS_GUIDE.md:81`). Sources: 04, 08.
2. **Callers can switch off governance through `meta`.** [RE-VERIFIED] `backend/llm_gateway/api.py:532` merges the client's `meta` into governed metadata unfiltered. `risk_domain` overrides the router (`backend/dmrf/router.py:109`), turning off the 0.995 regulated-domain gate; `human_reviewed`, `risk_score`, `denied_ka_ids`, `use_rag`, `tenant_id`, and an unbounded `daily_token_budget` are also caller-controlled. Source: 02.
3. **The confidence gate works backwards.** [RE-VERIFIED] When confidence isn't measured (the usual case), L8 falls back to the binary 1.0/0.0 policy signal (`ten_layers.py:760, 884-889`) and passes; L10 can release with `allow_not_measured`. A measured answer needs about 0.969 or more to be released. Source: 02.
4. **Client keys reach beyond the gateway.** [RE-VERIFIED] `check_api_auth` (`backend/auth/api_decorators.py:204-218`) accepts any valid `ukg_` key as the owner with no scope, rate or concurrency check; about 80 routes use `@api_login_required`. `/api/v1/query` hardcodes `principal_kind="desktop"` (`backend/routes/api_routes.py:333`); `/api/v1/simulations` calls the provider directly, skipping L1–L10. Source: 01.
5. **The key-encryption key can be overwritten.** [RE-VERIFIED] In `frontend/electron/main.ts:217-223`, any read error falls into a `catch` that generates a new secret and writes it over the existing file. A transient DPAPI failure would destroy `ENCRYPTION_KEK_SECRET` and make encrypted data unrecoverable. Source: 07.
6. **Ordinary requests get blocked.** [RE-VERIFIED] KA-004 rejects prompts over 2,000 characters or containing "DELETE FROM"/"DROP TABLE" (`backend/knowledge_algorithms/config/ka_04_config.json`). The prompt-injection "base64" regex `[A-Za-z0-9+/]{20,}` matches any 20-character word such as "internationalization" (`backend/security/prompt_injection_shield.py:38`); `act\s+as\s+if` is also flagged. Answers containing any email or phone number are withheld. Sources: 03, 06.
7. **The egress claim isn't backed by the code.** [RE-VERIFIED for syslog and CI] No central chokepoint; `backend/security/ssrf.py` is used only by tests. Paths outside the stated boundary:
   - `LOG_AGGREGATION_HOST` syslog forwarding with no telemetry gate (`backend/logging_config.py:173-185`)
   - unvalidated provider `endpoint` and `OPENAI_BASE_URL`
   - legacy `/test-connection` reaching Pinecone, S3 or arbitrary hosts (`backend/routes/storage_routes.py:477-680`)
   - MCP connectors with full network access
   - environment-triggered LangSmith tracing
   - a CI job that sends a Sentry event when a `SENTRY_DSN` secret exists (`.github/workflows/security.yml:318-354`)

   App Sentry and the Electron updater are correctly gated off. The HIBP call in `backend/security/password_security.py:100` has no product caller (only `scripts/create_admin_user.py`). Sources: 06, 08, 10.
8. **The daily token budget fails open.** [RE-VERIFIED] `backend/llm_gateway/governance.py:111-130` returns 0 used tokens on import or query failure. Sources: 01, 02.
9. **Traces can be overwritten; audit isn't tamper-evident.** A reused caller-supplied `request_id` upserts and prunes the earlier run (`trace_persistence.py:59-64`, `contracts.py:659`). Main audit-log hashes aren't chained, entries with no hash pass verification, the chained replica is off by default and reports false tampering after a same-day restart (`backend/security/audit_logger.py:61, 551-553`). `/replay` is a placeholder. Sources: 02, 06.
10. **No end-to-end test of the real product path.** No test sends a `ukg_`-keyed request through the real gateway, orchestrator and governance with only the provider faked. Around 200+ of the 3,549 passes check little (`test_ka_bulk.py` smoke checks, autouse `MagicMock` DB, tests accepting 500). No suite-wide network guard. Source: 09.

## Owner decisions (AGENTS.md §5)

New security defects not recorded in the remediation plan. No code was changed.

| Defect | Where | Severity |
|---|---|---|
| Unfiltered `meta` passthrough into governed metadata | `backend/llm_gateway/api.py:532` | Critical |
| Client-key boundary: unscoped access to ~80 routes | `backend/auth/api_decorators.py:204` | Critical |
| Key-encryption-key overwrite on read error | `frontend/electron/main.ts:217` | Critical |
| Egress paths outside the stated boundary | `backend/logging_config.py:173`, `backend/routes/storage_routes.py:477` | High |
| Daily token budget fails open | `backend/llm_gateway/governance.py:111` | High |
| Trace overwrite by reused request ID | `backend/governed_execution/trace_persistence.py:59` | High |
| Path check uses string prefix (sibling-prefix bypass) [RE-VERIFIED] | `backend/utils/safe_path.py:17` | Medium |
| Socket.IO: no auth on connect, any room joinable | `backend/websocket.py:76-133` | Medium |
| Same-user process can forge desktop HMAC (DPAPI CurrentUser, fixed entropy, body unsigned) | `backend/security/dpapi_store.py:14-35` | Medium |
| MCP: denylist admits interpreters; scope guessed from tool name; no network containment | `backend/mcp_server/policy.py:23-43` | Medium |

## Dead and unreachable code

- **27,877 lines** in 58 `core/` modules are never imported by production code, including all of `core/simulation/`. Its 12-step loop still runs zero steps because of the August broken imports (`core/simulation/simulation_engine.py:45-63, 629`) [RE-VERIFIED]. 31 tests depend on these modules. Source: 05.
- **~112 of 213 KAs** never run in any governed or subsystem flow; 41 more run only in non-chat features. Source: 03.
- **29 live routes** (regulatory, pillar, methods, honeycomb) return 500 because `DB_MANAGER`-style config is never set [RE-VERIFIED: no production assignment]. Tests hide it with MagicMocks. Source: 08.
- **TruthCore `_execute_workflow`** has no production caller [RE-VERIFIED]; about 3,000 lines of its controllers are constructed per request and unused. `confidence_calculator.py` (with the forbidden `0.5` fallbacks) is dead; the live formula in `governed_execution/quality.py` is honest. Sources: 02, 05.

## Documentation and evidence

- **CR-B4 requires a local-model air-gap mode** (Ollama, vLLM) [RE-VERIFIED: `docs/compliance/REMEDIATION_PLAN.md:347, 879`], contradicting the locked cloud-only decision. AGENTS.md sends agents straight to this plan.
- `docs/compliance/remediation_tasks.json` has no status field, so "all `depends_on` complete" can't be computed from it.
- About 20 docs name the wrong build as current.
- `docs/ARCHITECTURE.md:753` says there is no cross-provider failover; the code has opt-in fallback.
- Not disclosed: 178 of 213 KAs are `deterministic_heuristic`; axis 5 has no implementation module; retrieval is hash-based. (Correction to sub-report 11: it lists hash-based retrieval as "Disclosed". The coordinating check found user-facing docs still describe semantic retrieval.)
- No integrator quickstart for calling the gateway from another application. OpenAPI covers 67 of 354 routes, with minor drift.
- Missing evidence: `reports/egress/`, `reports/sbom/`, `reports/evals/`, `reports/remediation/EGRESS_INVENTORY.md`, `reports/remediation/a1_pytest.txt`. No live acceptance for current manifest models. No installer has been signed or passed installed acceptance.
- CI ruff runs syntax checks only (`--select E9,F63,F7`, `.github/workflows/ci.yml:22`) [RE-VERIFIED]; mypy and format checks aren't in CI.

## Suggested order of work

1. **Close the `meta` passthrough and the client-key boundary.** Small changes with high impact on the governance claim.
2. **Wire in a local sentence-embedding model.** This keeps the no-egress guarantee and makes retrieval work; the hash-pinned loader already exists in `backend/services/local_sentence_embedding.py`, but packaging excludes its dependencies.
3. **Fix the not-measured confidence path at L8 and L10** so unmeasured answers are labelled and gated deliberately instead of passing by default.
4. **Correct CR-B4** to match the cloud-only decision before anyone executes it, and add a status field to `remediation_tasks.json`.
5. **Add one real end-to-end test**: `ukg_` key, real gateway, orchestrator and governance, only the provider faked, plus a suite-wide network guard.

Each of these is either a human-gated decision or outside the current task's `allowed_paths`. Confirm scope with Kevin before executing.
