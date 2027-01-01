# DataLogicEngine interface and client-integration specification

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ENG-003 |
| Title | Interface and client-integration specification |
| Document version | v1.11.5 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | active |
| Audience | API/client engineers, application integrators, security, quality, operators, and professional reviewers |
| Owner | API Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Registered routes, OpenAPI/schema contracts, gateway/MCP implementation, ADRs, and contract tests |
| Confidentiality | Public |
| Last reviewed | 2026-12-25 |
| Next-review trigger | Route, schema, auth, version, streaming, SDK, gateway profile, MCP, or compatibility change |
| Requirements and evidence | Product requirements, generated contracts, route inventory, SDK tests, and Phase 5/8/11 evidence |

## Interface boundary

The versioned DataLogicEngine API Gateway is the primary integration surface for
approved applications, agents, and chatbots. Built-in chat is a reference client
of the same backend-owned governed path. The renderer, SDKs, and clients do not
call model providers or internal data services directly.

The default listener is loopback-only. Same-host clients are supported at the
engineering checkpoint. `private_windows_gateway` remains disabled until the
signed two-machine TLS/firewall qualification passes. Browser apps on the same
machine may call the `/v1` client API for engineering use only (see "OpenAI
compatibility" below). Public-internet exposure is outside the contract.

This specification reflects the 4.6.0 engineering baseline, carrying forward
the December 21 review (originally performed against 4.5.0 at `eeab648` with
the data-rights and backup changes from #142 under evaluation). The October 26
[installer evidence](audits/CI_CHAT_REPAIR_2026-10-26.md) applies only to the earlier
build. The unsigned 4.6.0 engineering build still requires installed gateway,
provider, authenticated-client, load, lifecycle and two-machine qualification.
Production and public release remain **NO-GO**.

## Connect a same-host client

Start with the [offline gateway checks](DEVELOPER_GUIDE.md#verify-the-gateway-without-a-provider).
They use synthetic requests and keep the installed application closed. A live
chat request can reach a configured provider and incur charges. The
[December 26 checkpoint](../HANDOFF.md#december-26-restart-point) keeps paid
runs blocked.

### Discover access

For an approved development service, have the owner
[issue a client key](USER_GUIDE.md#3-approve-a-client-gateway-application)
with `models:read`. Use `Authorization: Bearer <client-key>` on the loopback
service. Keep provider credentials in the backend. Follow the
[PowerShell discovery example](../README.md#check-access-without-submitting-a-prompt)
to inspect the key without sending a prompt.

| Request | What to check on HTTP 200 |
|---|---|
| `GET /api/v1/gateway/capabilities` | Check `contract_version`, `profile`, `scopes` and the keys of `virtual_models`. The discovery fixture returns `dle-gateway.v1` and `desktop_loopback`. |
| `GET /v1/models` | Read `data[].id` for the virtual model names. The compatibility fixture reports `dle.provider_credentials_exposed=false`. |

Discovery alone gives no assurance of provider availability. A key with
`models:read` alone cannot submit chat. Request each additional scope only
for a feature the application needs.

### Choose the request format

Both examples require `chat`, the client key and `Content-Type: application/json`.
These are request bodies for comparison with the [OpenAPI contract](openapi.yaml).

**Native** `POST /api/v1/gateway/chat`

```json
{
  "virtual_model": "dle-standard",
  "messages": [{"role": "user", "content": "hello"}]
}
```

Read `response`, `run_id` and `governance_score` from the native result.
Use `virtual_model` for the published name. A native `model` override requires
`routing:override` and a server allowlist.

**OpenAI-compatible** `POST /v1/chat/completions`

```json
{
  "model": "dle-standard",
  "messages": [{"role": "user", "content": "hello"}]
}
```

Read `choices[0].message.content`, `dle.run_id` and `dle.governance_score`.
Inspect `dle.ignored_parameters` before relying on an optional setting. The
[compatibility test](../tests/integration/test_gateway_openai_compatibility.py)
submits this body twice with `Idempotency-Key: compat-retry-key-123` and
`X-Request-ID: compat-request-123`. The fixture returns
`Governed compatibility answer` and score `0.9`. The replay carries
`Idempotent-Replay: true` and the test checks that the gateway ran once.
Choose a fresh idempotency key for each new operation.

### Handle a rejected request

| Symptom | Client action |
|---|---|
| Compatible 401, `error.type=authentication_error` | Check that the client key is valid and present in the bearer header. Keep the header out of logs. |
| Native 403, `code=INSUFFICIENT_SCOPE`, or compatible 403, `error.type=permission_error` | Compare the approved scopes with the operation. For native chat, check `required_scope` for `chat`. Stop automatic retries. |
| Native 422, `error.code=VALIDATION_ERROR` | Check the submitted fields against the native schema. Remove unknown fields. |
| Compatible 422, `error.type=invalid_request_error` | Inspect `error.param`. For example, `tools` requires a feature this endpoint does not support. Surface that limitation to the caller. |
| Native stream 422, `code=STREAM_IDEMPOTENCY_UNAVAILABLE` | Stream resumption is unavailable. Use a durable job when safe replay is required. |

### Stream or follow a native job

All paths in this table are relative to `/api/v1/gateway`. Keep the job ID
for queue operations and the run ID for trace review. Use the same client
identity throughout.

| Operation | Scope | What to retain |
|---|---|---|
| `POST /chat/stream` | `stream` | Consume the event stream instead of polling a job. Omit `idempotency_key`. |
| `POST /runs` | `run:create` | Include an `idempotency_key` of 8–128 characters in the body. On initial HTTP 202, save `job_id` and `Location` and observe `Retry-After`. |
| `GET /runs/{job_id}` and `GET /runs/{job_id}/result` | `run:read` | Check job state before requesting the result. Preserve the resulting `run_id`. |
| `POST /runs/{job_id}/cancel` | `run:cancel` | Check the returned state before reporting cancellation. |
| `GET /traces/{run_id}` | `trace:read` | Inspect trace stages. Add `evidence:read` for source metadata. The summary omits snippets even with both scopes. |

Reusing the same job key with the same payload returns the existing job.
A changed payload under that key produces HTTP 409 `IDEMPOTENCY_CONFLICT`.
Reconcile the original job before submitting new work.

## Version and route policy

- Canonical application endpoints use `/api/v1/*`.
- `/live`, `/ready`, and safe health surfaces have explicit operational contracts.
- **Legacy `/api/*` blueprint mirrors are hard-off by default** (owner gate
  G-API). They register only when `DLE_LEGACY_API_PREFIXES` is enabled and then
  emit `Deprecation` / `Sunset` / successor `Link` headers. New clients must
  not depend on legacy prefixes.
- Gateway owner admin for keys/providers is namespaced at
  **`/api/v1/admin/gateway/*`** (distinct from ops `/api/v1/admin/*`).
- Knowledge pillar levels are at **`/api/v1/knowledge/pillar-levels`**.
  UKG resources mount under `/api/v1/pillars`, `/api/v1/sectors`, etc.
- Compatibility aliases may remain only when inventoried, tested, non-conflicting,
  and assigned a deprecation/removal policy (see above).
- A breaking request/response, auth, ownership, error, streaming, lifecycle, or
  side-effect change requires a major interface version or an explicitly approved
  compatibility transition.
- Additive optional fields and new endpoints may remain within the current major
  version when old clients preserve defined behavior.
- Responses and trace/export records identify product/interface/schema versions
  where the contract requires them.

Generated OpenAPI and schemas are machine authorities where present; prose
explains boundaries and acceptance but must not contradict generated contracts.

`docs/openapi.yaml` is the supported product integration contract. The former
`backend/api/specs/ukg_api_v3_2.yaml` described a nonimplemented `/ukg/*`
roadmap surface and is archived as
`docs/archive/api/ukg_api_v3_2-roadmap-2026-01.yaml`. It is not bundled, callable,
or a compatibility promise. `docs/spec-exports/api_delta.md` is a historical
comparison only; candidate mappings do not assert request or response parity.

## Authentication and authorization

| Context | Credential/control | Boundary |
|---|---|---|
| Electron desktop | Installation secret, nonce/HMAC, timestamp skew, loopback/Electron policy, Windows owner context | Local desktop only; no renderer secret exposure |
| Owner web session | Flask session, CSRF, trusted host/CORS, authenticated owner checks | Single-owner administrative/user routes |
| Same-host application | Copy-once `ukg_` client key with scopes, limits, expiry, revocation, and client ownership | Gateway routes only; no provider/data-service credentials |
| Private Windows client | DataLogicEngine key plus approved TLS and optional separately recorded mTLS identity | Disabled until CP8-B/CP8-I qualification |
| MCP connector | Owner consent bound to command fingerprint, file root, scopes, and encrypted credentials | Local stdio process; result remains untrusted |

New JSON/API routes use the API-native authentication decorator and return JSON
errors rather than redirects. Owner/admin routes require explicit owner checks;
single-owner mode does not justify omitting authorization. Caller-supplied user,
tenant, provider, policy, trace, store, connector, or tool authority is rejected.

## Document processing errors

Send one multipart `file` to `POST /api/v1/multimodal/document/process`
with an authenticated application session. The [picker policy](../frontend/lib/chat-upload-policy.json)
lists the supported extensions and media types. Keep the total request
within the server limit as well as the per-file limit.

| Response | Client action |
|---|---|
| 200 | Read the processed document in `result`. |
| 413 | Reduce the upload. A file over 10 MiB triggers the file check, which returns `max_size_bytes`. The server can also reject the entire multipart request. |
| 415 | Check the file type and content against the supported formats. |
| 422 with `code` equal to `DOCUMENT_LIMIT_EXCEEDED` | Display `error`. Reduce the indicated part of the document before resubmitting. |

The owner approved moving four known refusals from HTTP 500 to 422.
The [reader](../backend/services/document_processor.py) limits PDFs to
500 pages, Word archives to 10,000 entries and 100 MiB expanded, and
extracted text to four million characters. The [route](../backend/routes/multimodal_routes.py)
returns fixed instructions. Encrypted PDFs, OCR failures and unexpected
processing errors keep the existing generic 500 response. See the
[request tests](../tests/integration/test_pr90_document_budgets.py).

## Governed request contract

Every accepted AI request binds one causal identity through admission, policy,
routing, persona/context construction, provider/tool execution where needed,
evidence/claim validation, convergence, memory/audit, trace, and response.
Supported outcomes include completed, blocked, failed, cancelled, capability-
unavailable, and offline/queued where explicitly allowed.

Responses must report only executed stages and measured values. Null confidence
or quality remains `not measured`.
Read `governance_score` together with `governance_score_measurement`.
A missing measurement or a `not_measured` result can produce a null score.
Preserve measured zero. Native confidence aliases remain deprecated.

| Response | Where to read scores | Usage |
|---|---|---|
| Native chat | Governed response or failure payload | Use available counters only |
| Native stream | Validation event | Completion event |
| Compatible JSON | Completion `dle` extension | Top-level `usage` is null for incomplete counters |
| Compatible stream | Finish chunk in `dle` | Request `stream_options.include_usage` for a separate usage chunk. Its value can be null. |
| Compatible failure | Read `dle` when governed evidence exists | Admission failures can precede measurement |

Safe error envelopes contain a stable code/
class, correlation/trace identity when available, retry guidance, and no secret
or private content. Validation, policy, provider, rate/quota, timeout,
cancellation, internal, readiness, and capability errors remain distinguishable.

### Canonical v1 response envelope

New and canonical `/api/v1/*` routes use a consistent JSON envelope:

```json
{
  "success": true,
  "data": {},
  "message": "optional summary",
  "correlation_id": "optional-request-correlation-id"
}
```

Error responses use:

```json
{
  "success": false,
  "error": "Public error message or structured {code, message, details} object",
  "code": "STABLE_ERROR_CODE",
  "correlation_id": "optional-request-correlation-id"
}
```

Existing pinned `dle-gateway.v1` endpoints (such as `GET /api/v1/gateway/runs`,
`GET /api/v1/gateway/capabilities`, and OpenAI-compatible `/v1/*`) keep their
published v1 shapes verbatim.

### v1 deprecation notices (wire-compatible until v2)

| Field / enum value | Status | Canonical / reserved replacement |
|---|---|---|
| `GatewayJob.result_storage`: `"minio_ciphertext"` | Deprecated | Reserved v2 value `"object_store_ciphertext"` (wire-compatible in v1) |
| `ChatResponse.confidence_score` | Deprecated | `governance_score` |
| `ChatResponse.confidence_measurement` | Deprecated | `governance_score_measurement` |
| `TraceRun.confidence` (GraphQL) | Deprecated | `governance_score` |

Since 4.5.0 the native gateway response, the OpenAI-compatible response
(`dle.sources`) and the stream's `evidence.ready` event also carry an additive
`sources` array: the cited sources in `[S#]` label order, each with `label`,
`source_id`, `title`, `url`, `source_type`, `provider_reported` and
`independently_verified`. Web pages found by the provider's hosted web search
are `provider_reported: true` and `independently_verified: false`; they never
raise the governance score.

## Client Gateway profiles

| Gateway profile | Client and evidence | Approval |
|---|---|---|
| `desktop_loopback` | Built-in client, source and factory tests | Installed qualification open |
| `same_host_gateway` | Local applications, native and compatible API fixtures | Engineering only |
| Same-host browser | Client key on this PC, cookie-free `/v1/*`, CORS and CSRF tests | Engineering only |
| `private_windows_gateway` | Separate two-machine TLS and firewall test required | Disabled and unqualified |
| Public gateway | Outside the deployment boundary | Unsupported |

The owner issues each client one copy-once key and minimum scopes. Durable state
records protected verification material, never the original key. Rotation may
use a bounded overlap; revocation and deletion take effect according to the
audited lifecycle. Client A cannot read or cancel Client B's job or trace.

## Native request modes

- Synchronous: bounded request/response with one causal trace.
- Streaming: native governed server-sent events; only committed/defined events
  are emitted, cancellation is explicit, and buffered delivery is labeled.
- Durable asynchronous: encrypted request/result state, bounded expiry,
  idempotency, poll/result/cancel, and restart-safe ownership.
- Trace read: stage metadata within the client boundary. The
  [ownership test](../tests/integration/test_gateway_trace_access.py)
  checks that a different client's key receives HTTP 404 and that an
  authorized evidence reader sees source identifiers without snippets.
- OpenAI compatibility: intentionally bounded translation, not full OpenAI API
  parity; unsupported fields/features fail explicitly. Base URL
  `http://127.0.0.1:5000/v1`, models `dle-standard`, `dle-enhanced`,
  `dle-local-review`, client key as `Authorization: Bearer ukg_...`.
  - Accepted and applied: `messages` (roles `system`, `developer` (treated as
    `system`), `user`, `assistant`; `name` is dropped), `stream`,
    `stream_options.include_usage`, `temperature`, one output-token limit,
    `user`, `n=1`, `logprobs=false`, `response_format={"type":"text"}`.
  - Accepted, not applied (the governed pipeline owns sampling): `top_p`,
    `presence_penalty`, `frequency_penalty`, `seed`, `stop`. They are listed in
    `dle.ignored_parameters` and the `X-DLE-Ignored-Parameters` header.
  - Rejected with 422: anything else, including `tools`, `functions`,
    `logit_bias`, `logprobs=true`, and JSON response formats.
  - Every `/v1` error, including auth, CSRF, scope and rate-limit errors, uses
    OpenAI's `{"error": {"message", "type", "param", "code"}}` envelope.
  - Browser origins: `DLE_GATEWAY_CORS_ORIGINS` (comma list; default
    `loopback` = any localhost origin on any port). `/v1` CORS never allows
    credentials.

Python and TypeScript SDKs must preserve the native error, streaming,
cancellation, idempotency, and trace contracts. The current SDK versions are
Python `0.9.0` and TypeScript `0.3.0` (see `config/product-versions.json`); both
expose `governance_score` and `sources`, and keep `confidence_score` as a
deprecated alias. SDK convenience must not create
authority or hide unsupported behavior.

### Saved traces and offline requests

An authenticated desktop session can review an existing decision through
`GET /api/v1/trace/runs/{run_id}/bundle` or request a saved export through
`POST /api/v1/trace/runs/{run_id}/export`. Reading these records does not
start a new execution.

For an accessible run, `POST /api/v1/trace/runs/{run_id}/replay` returns
HTTP 501 with `status=unavailable`, the original `run_id`, error code
`TRACE_REPLAY_UNAVAILABLE` and `error.retryable=false`. No new run starts.
The synchronous and asynchronous Python SDKs raise `ServerError` once.
Inspect the original evidence instead of retrying this endpoint.

The separate `POST /api/v1/gateway/offline-queue/replay` operation submits
pending desktop requests through the gateway and may incur provider costs.
Check each result in `data.results`. HTTP 200 describes the batch and does
not guarantee that every item succeeded. A completed item links to a saved
decision, which can include an abstention. If the application cannot verify
a successful provider result against the saved run, it marks the item
failed. Review usage and the original request before submitting it again.

A queue retry first saves a durable claim. During the call the record
shows `review_required`. It stays in that state if delivery is uncertain,
the process stops or the final write fails. Other workers cannot send it
again. Review saved traces and provider usage before deleting the record
or creating a new request. Deletion does not cancel an in-flight call.
A rejected or unverifiable result can appear as `failed`. Neither held nor
failed records are eligible for another automatic dispatch.

Listing, retry and deletion apply to the authenticated account. The queue
binds each new encrypted request to its account and item identifier.
Older records without a known account stay encrypted for local review and
are excluded from every account's list. Never assign them to the first
user who signs in. An operator should reconcile the original provider
history and preserve the queue file before deciding on recovery.

## Rate, budget, retry, and cancellation

PostgreSQL owns durable request/job identity; Redis provides atomic content-free
rate/concurrency, coordination, event, and cancellation functions. A provider
call has a bounded deadline, call/token/spend policy, and one attempt identity.
Retries apply only to approved transient classes, remain within the original
budget/deadline, and do not silently switch providers or duplicate spend.

Client-key requests on `/v1/*` and `/api/v1/gateway/*` are admitted by each
key's own minute, daily and concurrency limits, not by the global per-IP limit
(`GLOBAL_RATE_LIMIT`), because every local client shares 127.0.0.1. Requests
signed by the desktop shell or carrying the owner's session are also outside the
global limit; anonymous requests and unknown keys remain under it.

Cancellation propagates through gateway, governed execution, provider/tool call,
durable job, and trace state where applicable. A cancelled operation must not be
reported completed merely because a late result arrived.

## Knowledge Algorithm interface contract

The `/api/v1/ka` surface is an authenticated canonical catalog plus one durable
plan/execute lifecycle. Phase 18 closed incomplete after CP18-D failed; Phase
19 owns the corrected execution model. CP19-L's source gate passed; CP19-M's
exact signed installed acceptance remains open.
CP19-A supplies the verified one-primary-owner and governed-consumer authority
for all 213 KAs through the canonical generated manifest. CP19-B passed after
migrating every existing production caller to the typed canonical result
variants: 18 internal/API/SDK surfaces, 32 typed sites, and zero legacy result
calls across 621 scanned production Python files. The compatibility envelope
remains an external boundary only; missing required values raise or fail closed
and missing confidence is unmeasured/zero. CP19-C now passes with one typed
selector/plan/executor, 213 positive and 213
negative generated fixtures, and a corrected base dependency
graph. Its effectful nodes produce proposals only; CP19-I now enforces their
explicit proposal budget and keeps effect application in authoritative
services. CP19-D ten-layer integration
inside the canonical governed lifecycle now passes with typed causal L1-L10
state, selector-backed L1 execution, bounded L6-L9 revalidation, and L10-gated
success persistence. CP19-E full correct-ID fail-closed L9/L10 safety passed
with all 14 algorithms registered and selected, committed-child-trace
invocation authority, trace-safe PII redaction,
and adversarial failure/containment/recursion/promotion/effect proof. CP19-F
causal Quad Persona/DSQP passed with the manifest-selected
`KA-012` -> `KA-013` -> `KA-030` chain, one provider candidate, retained
dissent, truthful sufficiency, zero persona-provider subcalls, and a then-current
132-edge zero-cycle graph. CP19-G canonical 12-step refinement passed with one
manifest registry, 12 trace-accounted steps, zero step-level provider
subcalls, one rewrite ceiling, L6-L10 revalidation, and proposal-only
lifecycle output. The CP19-G graph was 131 edges/zero cycles with 29
production-enabled capabilities. CP19-H Truth/data/knowledge and CP19-I
simulation/MCP/provider/security/operations/effect integration now pass. The
CP19-I manifest production-enabled 149 capabilities with 136 acyclic edges;
CP19-J now passes its source product-workflow gate.

CP19-K subsequently qualified all 213 capabilities. The current manifest
version `2026.08.11-al10.2` production-enables 211 capabilities with 112
dependency edges and zero cycles; CP19-L passed and CP19-M installed acceptance
remains open.

The versioned interface consumes the canonical KA manifest and provides
list/search, canonical detail, public runtime contract, dependency/side-effect
plan, governed execute, cancel, principal-owned history, result,
artifact/effect records, trace, and health. Canonical and approved alias IDs
resolve to the same manifest entry; unknown, ambiguous, or retired aliases
fail with a stable public error. Python and TypeScript SDKs and the desktop
Algorithms/history views call this contract; they do not own private handlers
or registries.

`GET /api/v1/ka/algorithms/{ka_id}` includes an additive `input_contract`
object (`dle-ka-input-contract.v1`): the JSON Schema of the KA's typed input
model, a filled-in example, and whether that example validates. KAs whose
input model publishes no schema, or whose example does not validate, say so in
the object instead of omitting it.

Direct execution derives principal and scope on the server, applies per-KA risk,
policy, confirmation, budget, idempotency, deadline, cancellation, and service-
capability rules, and cannot bypass the canonical controller. High-risk or
effectful operations require their named confirmation contract. Responses
distinguish planned, selected, executed, blocked, unavailable, failed,
cancelled, and applied-effect states and never report a simulated service action
as success. Python and TypeScript SDKs are clients for this contract, not
alternate local KA runtimes.

The durable record binds idempotency and visibility to the exact authenticated
desktop session or external client key. Request and result content are
encrypted at rest; list/status records expose only content-free metadata.
High/critical or effect-oriented work requires an expiring confirmation digest
bound to the exact plan and request fingerprint. The retained one-shot route
uses the same selector/executor and rejects work that requires confirmation.

## Training dataset exporter endpoints

The owner-only dataset surface is not available to external gateway keys:

- `GET /api/v1/dataset/stats` returns content-free counts, supported formats,
  redaction enforcement, and PyArrow availability.
- `POST /api/v1/dataset/export` accepts `export_type` (`sft` or `prm`),
  `format_type` (`parquet` or `jsonl`), a finite confidence threshold from
  zero through one, and a limit from 1 through 10,000. The server generates
  the filename and confines output below the app-owned runtime dataset root;
  caller-supplied paths and DPO requests are rejected.

The response returns an artifact name, never the server's absolute path. All
records pass mandatory redaction and explicit release screening.

## MCP integration contract

The supported protocol candidate is MCP `2025-11-25` over local stdio. One exact
absolute command is registered without execution. First start requires owner
consent bound to executable/argument SHA-256 fingerprint, approved file root,
granular scopes, credentials, and expected capabilities. Shell/package runners,
network targets, repository hot-start, subscriptions, sampling, and caller-owned
UKG/KA/graph defaults are absent or rejected.

The backend owns the durable process loop, timeout/cancellation, and Windows Job
Object process-tree termination. Discovery and calls are size/time bounded.
Every result is untrusted, hashed, redacted, secret/prompt-injection checked, and
retained under the approved PostgreSQL/Redis/object lifecycle. Execution history
omits retained content by default.

## Private Windows gateway qualification boundary

The profile may be enabled only for the exact signed release after validating
certificate subject/SAN/chain/purpose/expiry/revocation, private-key ACLs,
approved address/port, restrictive Windows Firewall rule, client identity,
scope/isolation, native/SSE/async/SDK/compatibility, provider/service/network/
disk/restart failures, backup/restore, upgrade/rollback/repair/uninstall,
redaction/no-egress, diagnostics, and two-machine owner approval. Internal
service/supervisor/diagnostic ports remain unreachable.

## Unimplemented and retired endpoints

Endpoints that cannot do what their name says answer with an explicit error
instead of a success they did not earn:

| Endpoint | Response | Reason |
|---|---|---|
| `POST /api/v1/gdpr/delete`, `GET`/`POST /api/v1/gdpr/consent`, `POST /api/v1/gdpr/access-request` | `501 DATA_RIGHTS_REQUEST_NOT_IMPLEMENTED` | No data-rights request workflow exists yet. Use the desktop **Settings > Privacy** export and delete controls. |
| `POST /api/v1/gdpr/export` | `500 DATA_EXPORT_FAILED` when any section cannot be read | The export fails rather than silently omitting a section. |
| `/api/contextual/*` (5 routes) | `401` when signed out, `501` when signed in | Context experts are not implemented. |
| `/api-docs`, `/about`, `/contact`, `/terms`, `/privacy` (Flask pages) | Removed | Their templates no longer existed. The API contract is `docs/openapi.yaml`. |

The legacy `rest_api` blueprint requires authentication, and anonymous reads
are limited to the recorded probe and sign-in allowlist; a route counts as
protected only when it answers `401` or `403`.

## Integration acceptance

Contract, route, auth, SDK, gateway, streaming, durable-job, cancellation,
idempotency, compatibility, MCP policy, redaction, and causal trace tests pass at
the engineering checkpoint. Signed-installed same-host/private two-machine
acceptance, TLS/firewall/certificate lifecycle, provider/five-service recovery,
load/soak, backup/restore, UI administration, and independent security/API review
remain release gates. Production/public release is **NO-GO**.

The generated `docs/generated/PRODUCTION_CONTRACT_INDEX.md` is the parity view
for product/API versions, provider/model IDs, internal service candidates, live
route counts, environment keys, and installer artifact naming. Hand-maintained
tables must not override that generated authority.
