# DataLogicEngine privacy, provider, retention, and AI limitations notice

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-USER-005 |
| Title | Privacy, provider, retention, and AI limitations notice |
| Document version | v1.3.5 |
| Last updated | 2026-12-28 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Users, evaluators, administrators, privacy/security reviewers, and release authority |
| Owner | Privacy Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Implemented data paths, provider/connector controls, retention/deletion contracts, and AI evaluation records |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Data category, storage, provider, connector, gateway, telemetry, retention, deletion, AI limitation, or legal change |
| Requirements and evidence | Product requirements, architecture, privacy/security tests, AI system card, and Phase 7/9/11/13 evidence |

## Important current status

DataLogicEngine 4.6.0 is not approved for production or public distribution.
This notice describes the implemented and approved local-first contract while
clearly retaining installed, independent, legal, security, provider, deletion,
backup/restore, and release evidence that remains open. It is not a claim of
certification, regulatory approval, or legal suitability for a particular use.

The available 4.6.0 engineering installer is unsigned, and no installed or
provider acceptance is recorded for it. Earlier 4.4.x Program Files evidence is
historical and cannot establish 4.6.0 all-output redaction/no-egress, provider,
deletion/recovery, independent privacy, lifecycle, or exact signed-artifact
acceptance; those gates remain open. Source integration does not alter the
production/public release **NO-GO**.

## Local-first does not mean air-gapped

The approved product runs on a user-controlled Windows 11 system or Windows VM.
Application databases and services are app-owned and local by default. Selected
data can leave the device when the owner initiates a request to a configured
OpenAI, Google or Anthropic provider, starts an approved MCP connector operation, uses an
approved Client Gateway application, or exports/shares data. External telemetry,
license check-in, update-check egress, crash-reporting egress, and phone-home are
not approved product behavior.

The product owner/vendor does not normally host customer data, control customer
provider accounts, or centrally manage customer API spend. The customer/owner is
responsible for the endpoint, provider and connector accounts, local retention,
backups, exports, and operating policy.

## Data the application may process or retain

Depending on enabled workflows, local app-owned stores may contain:

- local identity, installation, session, configuration, and preference data;
- prompts, chat messages, uploaded/ingested documents, normalized content,
  chunks, hashes, knowledge records, graph and vector materializations;
- selected retrieved evidence, persona/context material, tool inputs/results,
  provider/model metadata, and AI responses;
- causal runs, executed stages, policy decisions, claims, citations, confidence/
  quality components, convergence, memory, trace, audit, and export records;
- simulation requests, checkpoints, artifacts, budgets, and outcomes;
- MCP registry, fingerprint, scope, consent, lifecycle, safe error, and governed
  result records;
- Client Gateway identity, protected key-verification material, scopes, limits,
  jobs, request/result references, usage, and audit state;
- content-free diagnostics, resource/health state, redacted logs, crash IDs,
  support-bundle manifests, and update/release state;
- when the owner explicitly enables runtime training-data capture (default off),
  redacted released query/answer/confidence/stage-status rows staged under the
  app-owned datasets capture directory for later export only (no in-app training).

Production responsibilities span PostgreSQL, Redis, Neo4j, ChromaDB, app-owned S3-compatible object store,
app-owned memory/local records, and approved log/export/backup locations.
ADR-0010 selects SeaweedFS 4.40-dle.1 as the implementation of the app-owned
S3-compatible object-store capability for rebuilt installed qualification.
Production use remains disabled until installed privacy/security acceptance.

### Disclosure map for an evaluation

| Operation | Data to review before consent | Destination and residual copies |
|---|---|---|
| Chat and refinement | User text, selected history, system instructions, retrieved excerpts and selected model | Owner-configured provider when remote inference is selected. Check provider terms separately. |
| Document and media analysis | Extracted text, selected pages or sampled video frames | Local parsing may precede a provider request. Inspect selected content, saved history and derived indexes. |
| Provider-hosted search | Query context and tool request, returned sources and citations | The configured provider performs search. Review its processing policy and preserve source provenance. |
| Client and connector activity | Authorized arguments, result content, identifiers and tool outputs | Client or approved connector boundary. Treat output as untrusted and review downstream retention separately. |
| Troubleshooting | Safe request references, status, redacted logs and selected diagnostics | Local support archive. Preview it, restrict sharing and remove copies under the approved support schedule. |

Keep real patient information outside evaluation. Review third-party terms,
obligations, incident response, data location and support access before any
change of use. The supported market remains the United States.

The [synthetic privacy checks](VERIFICATION_VALIDATION_REPORT.md#synthetic-privacy-and-deployment-review)
used two fictional profiles. They cover specific export and support
paths in a test fixture. Installed access, screenshots, incident response
and supplier handling still need review. Do not use patient records to
repeat these checks.

Framework names in self-assessment reports are reference labels.
They do not establish certification, independent review or approval for
a deployment. The [reporting-period check](VERIFICATION_VALIDATION_REPORT.md#audit-custody-and-report-periods)
found that out-of-period observations can count toward a pass rate.
Verify each source record and its execution time before using a report.

## OpenAI, Google, and Anthropic processing

For an owner-initiated governed request, the backend may send selected prompt or
message content, retrieved text or document chunks, persona/context material,
tool results, and provider/model metadata to one configured provider. The chat
preflight identifies applicable data categories before external processing. The
renderer does not directly call model providers and does not receive provider
credentials.

With search enabled, a cloud answer can use the provider's hosted web search
(Google Search grounding for Gemini, the `web_search` tool for OpenAI and
Claude). The provider, not the application, runs the search, so the provider
may send search queries derived from the question to its search service under
its own terms. The pages it cites are shown with the answer, and their title,
link and any quoted page text are kept in the local `web_sources` index; the
question is not stored there. Eligible requests can also make up to four
persona calls to the selected model with the question text, recorded in
the usage ledger as `persona`. Operators can turn these off with
`PROVIDER_WEB_SEARCH_ENABLED=false` and `DSQP_DYNAMIC_PERSONAS=false`.

An owner-requested candidate adds an optional desktop-chat fallback to the
other configured provider after certain availability failures. When enabled,
the same question and selected context may be sent to both providers in
separate attempts, with separate billing and retention terms. This candidate
has not completed replacement-install acceptance; review both provider
accounts before enabling it.

Provider processing is governed by the owner's provider account, API terms,
region, enterprise agreement, retention settings, and billing controls. A key
may be stored locally but is not reported available until a bounded live test
passes. The application keeps content-free usage/egress metadata such as
provider/model, purpose, stage, attempt, tokens, latency, status/failure class,
disclosed categories, time, and request/session reference. It does not put
prompt/response content or credentials in that ledger. Unknown price is shown
as unknown, never zero.

## MCP connectors and external tools

The initial supported connector is an owner-approved local stdio process.
Registration does not execute it. Before first use, the owner reviews the exact
executable/arguments fingerprint, file root, scopes, credentials, and expected
capabilities. Credentials are protected with Windows DPAPI and are not returned
to the UI.

A local connector may process selected tool input, request context, or retrieved
material and may itself communicate externally according to its code and
configuration. Connector output is untrusted, bounded, hashed, redacted, and
checked for secret disclosure and prompt-injection indicators. Network MCP
targets are outside the initial approved contract.

## Client Gateway

Approved same-host applications may submit prompts/messages to the local
versioned gateway. They receive a least-privilege copy-once DataLogicEngine key,
not provider credentials or direct database/object-store access.
[Client trace summaries](INTERFACE_INTEGRATION.md#connect-a-same-host-client)
omit stored evidence snippets. The `evidence:read` scope adds source metadata.
Logs, metrics, errors, support output, and lifecycle audit omit authorization
headers and request/result content.

The private Windows gateway remains disabled until signed two-machine TLS,
certificate, firewall, identity, recovery, logging, update, and owner-approval
qualification passes. [Same-host browser tests](INTERFACE_INTEGRATION.md#client-gateway-profiles)
use a client key without cookies and remain limited to engineering evaluation.
Public-internet exposure is unsupported.

## Data protection

Implemented protections include installation-bound local authentication,
loopback/trusted-host/CORS/CSRF/session/rate controls, Windows DPAPI protection,
field encryption where specified, restricted paths and ACLs, production
protected-volume checks, backend-owned provider calls, opaque file-picker tokens,
bounded encrypted offline replay, governed connector scope/consent, trace/export
integrity, and fail-closed readiness.

Portable coordinated backups use a user-supplied recovery passphrase, encryption,
and an integrity-verified manifest. They exclude environment files, settings/
secret files, logs, and key material. Support bundles require preview and
confirmation, contain only allowlisted content-free/sanitized records, are
re-redacted, hashed, and created locally. The app does not upload them.

No control eliminates all risk. Installed protected-volume/ACL, canary/no-egress,
penetration, backup/restore, remnant, and independent security/privacy evidence
remain release gates.

## Retention

Explicit local settings are stored in `config/retention-policies.json`
under the managed runtime root. Access requires the owner administration
boundary. The backup includes this policy file. Inspect the restored
settings before resuming scheduled work. Unreadable settings block cleanup.
Preview with `dry_run=true`. Only an explicit `dry_run=false` on the HTTP
cleanup operation requests deletion. An archive prerequisite blocks the
operation when archival is unavailable. Selecting a duration alone never
proves erasure.

| Store and purpose | Start and owner action | What remains to verify |
|---|---|---|
| Chat transcripts and search index for history | Session creation. Default 90 days, archive required. Check the selected batch and index before authorizing removal. | Reconcile failed index work, restored sessions and copied exports. |
| Trace and staged capture for review | Trace creation. Default 180 days, archive required. Committed removal records a retryable capture receipt. | Inspect partial results. Reconcile outstanding receipts before claiming completion. |
| Client jobs and object payloads for delivery | Job creation. Default 24-hour execution deadline. Access to completed results continues. | Set a separate approved disposal and hold schedule covering all stores. |
| Knowledge, derived vectors, graphs and caches | Ingestion or cache insertion. The deployment owner controls source withdrawal. | Confirm source ownership, derived deletion and cache invalidation after restore. |
| Audit, API logs, temporary files and archives | Creation or archival. Configurable categories exist. Session and trace cleanup do not sweep these categories. | Assign a custodian, retention clock, hold procedure and verified disposal for each class. |
| Support copies, exports and backup media | Export or snapshot time. Recipient and deployment owner control each copy. | Record custody, expiry, hold release, restore reconciliation and removal evidence. |

Before a hold, disable affected automated policies and restrict manual
deletion. No automated legal hold workflow is asserted. Reconcile pending
deletions and withdrawn consent before releasing a restored system for use.

The owner must define retention for each deployment. Unless an approved policy
states otherwise:

- chats, sessions, ingested content, knowledge, traces, simulations, and local
  artifacts remain until the owner deletes them or a configured policy expires;
- provider copies follow provider terms and account settings;
- connector or external-service copies follow that service's policy;
- a queued gateway job cannot start after its execution deadline. The owner
  chose to keep completed results available to authorized callers. Expiry
  does not remove SQL results, object copies, traces or backups.
- exports remain wherever the owner saves or shares them;
- support bundles remain in the selected local location until removed;
- backups may outlive active-data deletion until their approved retention ends;
- non-secret lifecycle/tombstone identity may remain for audit or incident needs
  after key verification material or active content is destroyed.

Specific time periods must come from the deployment's approved retention record,
not old examples in historical documents.

## User and owner controls

Where supported, the owner can review or control provider/model configuration,
AI processing preferences, session/history state, local usage metadata, ingested
sources, memory, traces, simulations, connectors, client keys/jobs, exports,
support bundles, and deletion operations.

The canonical deletion path reconciles every applicable PostgreSQL, Redis,
Neo4j, ChromaDB, app-owned S3-compatible object store, memory/local, and log surface and reports partial failure.
Shared chunks remain only while an active source still references them. Exported
files, provider/connector copies, backups, snapshots, immutable media, and legal/
security holds may require separate action. Secure deletion cannot be guaranteed
on every SSD, VM snapshot, retained backup, or external system.

## External telemetry

Backend and renderer external telemetry are not approved product behavior and
must remain disabled. A DSN, provider object, or configuration toggle does not
authorize telemetry egress. Local crash identifiers and diagnostics remain
available without external telemetry. Installed no-egress proof is still
required before release.

## AI purpose and limitations

DataLogicEngine helps a human examine supplied information, controlled reasoning
steps, sources, evidence support, and system decisions. It is not an autonomous
authority and is not approved to replace qualified medical, legal, financial,
safety, employment, security, or regulatory judgment.

AI and retrieval output can be incomplete, stale, biased, ambiguous, unsupported,
or wrong. Failure modes include source gaps, retrieval misses, prompt injection,
provider drift/outage, ambiguous claims, imperfect evidence matching, tool or
connector error, and human disagreement. A displayed numeric value is evidence-
support coverage from named components, not a probability that an answer is
correct. Missing quality, freshness, provenance, claim-support, validation, or
confidence inputs are `not measured`.

The system may abstain, block, fail, cancel, or return an unavailable/offline
outcome. Review the trace, executed stages, provider/model identity, evidence,
claims, citations, limitations, and safe failure class. Human oversight is
mandatory for high-risk use and production release approval. OpenAI/Google
installed evaluations and blinded human acceptance remain pending.

## Children and prohibited reliance

The product is intended for professional, technical, and owner-controlled use,
not for children. Do not use it as the sole basis for decisions that materially
affect a person's rights, health, safety, employment, credit, housing, legal
status, or access to essential services.

## Questions, requests, and incidents

Use the deployment administrator or the support route in
`docs/TROUBLESHOOTING_SUPPORT_GUIDE.md` for privacy questions, access/export/
deletion requests, or retention clarification. Suspected vulnerability, secret
exposure, unauthorized access, or privacy incident must follow the private
reporting process in `SECURITY.md`, never a public issue.

The `/api/v1/gdpr/delete`, `/consent` and `/access-request` API endpoints do
not yet run a data-rights request workflow, so they answer
`501 DATA_RIGHTS_REQUEST_NOT_IMPLEMENTED` instead of reporting success. Use the
desktop **Settings > Privacy** export and delete controls, or the deployment
administrator, for those requests.
