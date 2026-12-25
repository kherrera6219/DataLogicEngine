# DataLogicEngine User Guide

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-USER-001 |
| Title | User guide |
| Document version | v4.4.0 |
| Product version | 4.5.0 |
| Status | release_blocked |
| Audience | Analysts, operators, pilot users, evaluators, and professional reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Approved product boundary, live user workflows, and acceptance evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | User workflow, UI, supported provider, installation, or release-status change |
| Requirements and evidence | Root plan, product requirements, UI code, and acceptance evidence |

## Purpose

Provide task-focused instructions for day-to-day use of DataLogicEngine by analysts, operators, admins, pilot users, and technical evaluators.

This guide reflects the current local-first product: dashboard, chat, Session Library, traces and gate verdicts, knowledge sources and graph, simulations, MCP, settings, privacy, Diagnostics, and admin workflows.

The 4.4.6 source explains the refinement budget beside each answer. Standard
normally uses one provider attempt and does not enable the 12-step rewrite workflow;
this is not proof of high confidence. The visible **Enhanced** toggle allows
one conditional refinement cycle within two attempts. Open **Reasoning Trace**
for the recorded decision. Missing chat metrics do not mean a layer was skipped.
Mechanism questions (“how does … work”) request comprehensive breadth without
adding an attempt. Answers without governed sources remain allowed; review
the evidence-support disclosure before relying on their factual claims.

Each answer shows a **Governance score**. It measures how much of the answer
is supported by governed evidence; it is not a probability that the answer is
correct. For high-stakes requests (healthcare, finance, legal, safety, or high
or critical risk), the answer is blocked when the score is below 0.995 or
cannot be measured. Gemini (`gemini-4-carbon`) is the default model; OpenAI
(`gpt-6.3-astra`) is used when it is the only configured key or when you
select it.

The candidate chat/provider update adds an opt-in fallback for desktop chat.
In **AI Model Controls**, choose a configured primary provider, enable the
fallback checkbox, and save preferences. The other configured provider may be
used after an outage, network error, timeout, or rate limit, subject to the
displayed attempt and usage limits. Both providers may receive the question
and selected context. The updated engineering build is installed locally, but this behavior has not
yet been verified with a live provider in that installation.

The candidate answer view identifies the recorded provider and model, labels
fallback use, and can show recorded citations under **Sources**. Prior chat is
identified as conversation history rather than independent evidence. An
unsupported-claims warning means the recorded evidence check did not establish
support; it does not by itself prove a claim false. Equations shown as LaTeX
are text and are not yet typeset.

The 4.4.6 source selects OpenAI `gpt-6.3-astra` with High reasoning and Google
`gemini-4-carbon`. The unsigned 4.4.6 engineering installer includes the
provider migration and October dependency/chat repair; its payload checks pass.
Local and GitHub Python/NPM audits and replacement backend tests pass without
exceptions. The installer has not passed installed or live-provider acceptance.
Production/public release is **NO-GO** pending exact-artifact provider and
lifecycle acceptance, signing, accessibility, independent, pilot, and soak gates.
Earlier 4.4.3 installed observations do not transfer to 4.4.6. See
`docs/audits/CI_CHAT_REPAIR_2026-10-26.md` for exact evidence and historical
negative results.

## Audience

1. Analysts and operators
2. The single owner/operator (single-mode admin)
3. Pilot users validating workflows
4. Technical judges and reviewers
5. Sponsors or employers reviewing the product experience

## Prerequisites

1. Running local desktop or the Windows VM qualification profile.
2. Internet access for cloud provider inference.
3. At least one configured Google Gemini, OpenAI, or Anthropic Claude API key for provider-backed chat/reasoning.
4. Local storage services running when testing graph/vector/object/data features.

## Mode behavior

| Mode | Behavior |
|---|---|
| Desktop/local-first | App opens directly into the internal dashboard using desktop local-auth behavior. |
| Windows VM qualification | Same app stack inside a controlled VM with app-owned local services; this is a validation profile, not a public web service. |

Public web/cloud SaaS, web login, and self-service registration are outside the
active production-completion scope. The single owner is authenticated through
the local desktop trust boundary.

## Primary navigation

| Route | Use |
|---|---|
| `/dashboard` | Operational overview and quick actions. |
| `/chat` | Governed AI conversation and uploads. |
| `/projects` | Session/workspace list. |
| `/projects/view?id=<session_id>` | Session detail timeline. |
| `/simulations` | Simulation runs and scenario status. |
| `/runs` | Trace Explorer: recent runs with gate verdicts, confidence, and failed-run rate. |
| `/runs/view?id=<run_id>` | Trace detail, evidence, stages, and export path. |
| `/analytics` | Trace and run analytics where data is available. |
| `/knowledge` | Knowledge: **Sources** tab (ingestion, revisions, retrieval status, memory controls) and **Graph** tab (`/knowledge?tab=graph`, relationship explorer). |
| `/mcp` | MCP connector hub where enabled. |
| `/algorithms` | Tools › Algorithms: owner-visible Knowledge Algorithm catalog and execution plan, with each KA's expected input and a filled-in example. |
| `/tools/history` | Tools › Run History: owner-visible durable algorithm execution history. |
| `/settings` | General, Client Gateway, Storage, Security, AI Models (provider keys and model choice), and Dataset Exporter. |
| `/settings/privacy` | Export/delete profile data and manage privacy controls. |
| `/admin/diagnostics` | Content-free runtime diagnostics and previewed support-bundle export. |
| `/admin/compliance` | Owner-visible compliance status. |
| `/admin/mcp/servers` | MCP server registry management. |
| `/legal/privacy` | Privacy policy surface. |

Retired routes redirect so old links keep working: `/graph` opens
`/knowledge?tab=graph`, `/truth-engine` opens `/runs`, and
`/settings?tab=knowledge` opens `/knowledge?tab=sources`. The sidebar groups
Diagnostics, Algorithms, and Run History under **Tools** for owners and admins.

## First-run workflow

1. Launch the desktop app or local stack.
2. Open `/dashboard`.
3. Open `/settings`.
4. Configure at least one provider under **AI Models**.
5. Test the provider connection.
6. Open `/chat` and run a simple prompt.
7. Open `/runs` and inspect the trace/run record.
8. Open `/settings/privacy` and confirm export/delete controls are visible.
9. Open `/knowledge` (Sources or Graph tab) if graph/knowledge data is available.

## Core workflows

### 1. Configure provider access

1. Open `/settings`.
2. Select **AI Models**.
3. Choose provider and model.
4. Enter API key.
5. Select `Save Key` or `Save Model`.
6. Select `Test Connection` or `Test Model`.
7. Read the exact state: `not configured`, `stored`, `validating`, `available`,
   `limited`, `invalid`, or `unavailable`. A saved key is only `stored` until a
   bounded live test proves availability.
8. If the test fails, use the specific reason: invalid key, unauthorized/invalid
   model, quota/rate/billing, network/outage, or timeout.

**Choose a cloud model:** the app uses one user-selected cloud model. In
**Settings → AI Models**, pick a provider and one of its models from the
manifest lineup: **Google Gemini** (default `gemini-4-carbon`), **OpenAI**
(default `gpt-6.3-astra`, High reasoning), or **Anthropic Claude** (default
`claude-opus-5-5`), and save that provider's API key. Every request is then
served by that model; the app never switches provider silently. An API key and
internet connection are required for reasoning.

### 2. Start governed AI chat

1. Open `/chat`.
2. Enter a prompt.
3. Attach supported files where available.
4. Send the request.
5. Review the external-data-category and current budget disclosure. If the
   80-percent warning threshold is crossed, confirm before resubmitting; a hard
   ceiling cannot be bypassed from the app.
6. Use **Cancel request** to cancel an active client request. The request keeps
   one stable request/trace identity and finalizes as cancelled.
7. Review the answer.
8. Follow run/session links to inspect trace details.
9. Open the **Sources** panel to see each cited source once. `[S#]` markers in
   the answer point to local sources or to web pages found by the provider's
   hosted web search. Web pages are marked provider-reported, open in your
   default browser, and cannot raise the governance score.

Provider web search is on by default; an administrator can turn it off with
`PROVIDER_WEB_SEARCH_ENABLED=false`. When it is on, the provider receives
search queries derived from your prompt.

Behind the scenes, governed requests pass through the single `governed.v1`
path. The trace shows real sources/evidence, claims, citations, validators,
TruthCore/KA work, policy decisions, and convergence state that executed.

### 3. Approve a Client Gateway application

1. Open `/settings` and select **Client Gateway**. Provider keys under AI
   Models are for outbound model calls, never for inbound applications.
2. Review the loopback listener and required-service health. Private Windows
   access remains disabled until the separate qualification passes.
3. Set a client name, expiry, explicit scopes, requests-per-minute/day,
   token-per-request ceiling, and concurrency limit.
4. Create the client and copy the `ukg_` key immediately. It is never shown
   again. Never place a model provider key in the client application.
5. Use the Integration Examples view or a supported SDK. Start with the minimum
   scopes needed by that application.
6. Review per-client request count, last use, durable jobs, gateway health, and
   key lifecycle audit events.
7. Rotate with bounded overlap when planned. Revoke or expire immediately when
   access should stop; active jobs are cancelled. Delete verification material
   only after the key is inactive.

The supported client contract includes native sync, live governed SSE, durable
async/status/result/cancel, capabilities, and owned trace summaries. See
`docs/INTERFACE_INTEGRATION.md` for exact behavior.

If the trace shows **Evidence support: Not measured**, one or more required
source-quality, provenance, freshness, claim-support, or validator inputs was
unavailable. This is not an error to hide and is never replaced with a default
percentage. A percentage, when present, is evidence-support coverage with a
formula explanation; it is not a promise that the answer is correct.

An **Abstained** result means required claims remained unsupported or
contradicted after the one allowed enhanced refinement. Provide a newer or more
authoritative source and retry. The Algorithms page labels production-enabled,
experimental, presentation-only, and placeholder entries and states each
guarantee and limitation.

### 4. Review Knowledge Algorithms

The `/algorithms` view reads the live canonical catalog and provides the
source-qualified Phase 19 product workflow:

1. Select **Plan and run** on a KA.
2. Review **Expected input**: the field list (required fields are marked) comes
   from the KA's input model, and the editor starts with a filled-in example.
   Edit it, or select **Reset to example**. A few KAs have extra validation
   rules and say so; a few publish no schema and get an example built from
   their catalog field names.
3. Select **Review execution plan**. Review the selected dependencies, risk
   tier, proposal count, and validation state derived by the server.
4. If required, select **Confirm and execute** and confirm the exact plan. A
   manifest change invalidates the confirmation.
5. Review truthful planned, queued, running, succeeded, partial, blocked,
   failed, cancelled, timed-out, dry-run, or expired status.
6. Cancel planned/queued work or request cooperative running cancellation.
7. After completion, inspect the integrity-checked result, causal trace,
   artifact records, and effect proposals/authoritative receipts.

The **Run History** page (Tools › Run History) reads only the current desktop principal's
durable KA ledger. External client keys see only runs created by that exact key.
Inputs and results are encrypted at rest and are not included in list/status
records. Runs disappear after the configured retention period; expired
terminal/planned records and their encrypted payloads are purged.

This is source-qualified CP19-J behavior, not rebuilt-installed acceptance.
Until CP19-M passes, the signed rebuild and production release remain paused.

### 5. Review sessions and projects

1. Open `/projects`.
2. Search by title, session ID, or visible metadata.
3. Open `/projects/view?id=<session_id>`.
4. Review messages, run references, and session timeline.

### 6. Review traces and evidence

1. Open `/runs`.
2. Select a run.
3. Open `/runs/view?id=<run_id>`.
4. Review available stages, evidence, claims, personas, policy decisions, metrics, and artifacts.
5. Export trace data where enabled.

Trace review is one of the main ways to understand why the system answered the way it did.

### 7. Explore graph and knowledge data

1. Open `/knowledge` and select the **Graph** tab.
2. Inspect available nodes and relationships.
3. Use the **Sources** tab for knowledge records, ingestion, and memory controls.
4. Use graph context to validate reasoning inputs, evidence, or project knowledge.

Graph/knowledge features may depend on local SQL, Neo4j, ChromaDB, object-store, or ingestion state.

### 8. Run simulations

1. Open `/simulations`.
2. Select **New Simulation**, enter a scenario, choose Quick, Standard, or Deep,
   and choose Live or Fixed-seed local qualification mode.
3. Run **Preflight** and review the maximum provider calls, token/tool ceiling,
   provider availability, pricing/estimated-cost state, and admission result.
   Unknown price is not zero; a blocked preflight cannot be run.
4. Create the draft, then use **Run**. The list shows durable current/total
   progress and continues polling if live events are unavailable.
5. Use **Pause**, **Resume**, **Cancel**, or **Retry** only when the corresponding
   control is shown. Retry is refused after an ambiguous uncheckpointed provider
   call.
6. Review the conclusion, validation status, and artifact state. **Confidence:
   Not measured** means the required explicit evidence validators did not
   support a numeric value; it is not an error and must not be interpreted as
   zero confidence.

Fixed-seed mode is for deterministic qualification, does not call an external
provider, and never establishes production result quality. Installed live-mode
acceptance remains gated until the rebuilt application is qualified.

### 9. Review gate verdicts

1. Open `/runs` (Trace Explorer).
2. Review average run confidence, the number of runs the gate blocked, and the
   failed-run rate across the last 30 runs. Confidence is not a measure of
   factual accuracy; **Not measured** is not zero.
3. Each row shows its gate verdict (Allowed, Blocked, Review, or Not recorded)
   and confidence. Open a run for the full gate record.

### 10. Manage MCP connectors

1. Open `/admin/mcp/servers` and select **Register connector**.
2. Enter the connector name, absolute executable path, arguments (one per line),
   working folder, and approved file root. Registration validates and stores the
   definition but does not run it.
3. Request read access and add write access only if the connector needs it.
   Network-capable connectors are not currently supported.
4. If a credential is required, enter its environment variable, reference name,
   and value. The value is DPAPI-encrypted and will not appear again.
5. Review the exact command, SHA-256 fingerprint, file root, and every requested
   scope. Select **Approve exact command** only when they match your intent.
6. Select **Start**. Open `/mcp` to inspect only the tools, resources, and prompts
   actually discovered from the running connector.
7. Use **Stop**, **Restart**, **Revoke**, or **Delete** as needed. Revocation
   stops the process and removes approved scopes.

Connector results are untrusted data. A prompt-injection warning or scope,
timeout, output-size, malformed-protocol, containment, or qualification error is
a safety stop, not a prompt to bypass the control. Production Start remains
blocked until the installed Windows connector qualification passes.

### 11. Run storage checks and lifecycle actions

1. Open `/settings`.
2. Select `Storage`.
3. Use `Refresh` for current health.
4. Use `Test Connection` per service.
5. Use `Start All` / `Stop All` for local data services where available.
6. Use auto-start toggle for local launch behavior.

### 12. Use privacy tools

1. Open `/settings/privacy`.
2. Use `Export My Data` for JSON export where enabled.
3. Use delete action with confirmation for local data removal.
4. Review AI processing/history preferences where available.

### 13. Review provider usage and offline replay

1. Open `/settings` and select **AI Models** for provider usage or
   **Client Gateway** for inbound client state.
2. Review session/day/month call and token limits, remaining allowance, and
   pricing status. `Unknown` means no trusted price metadata is configured; it
   never means free.
3. Review recent content-free egress categories and provider attempts.
4. Export the redacted ledger when owner review evidence is needed.
5. Reset it only through the explicit owner confirmation flow.
6. Open `/chat` and select **Review Offline Replay Queue**.
7. Review the redacted request metadata, queue status, failure class, creation
   and expiry time, and attempt count. Prompt or response content is never shown
   in this review surface.
8. Use **Export redacted metadata** when queue evidence is needed.
9. Use **Replay** only for a pending item after confirming the action. Replay
   re-enters the governed provider path and re-applies current policy and budget
   controls; it is not a direct resend around those controls.
10. Delete an individual item or use **Clear queue** with confirmation when the
    retained request should not be replayed. Only network, provider-outage, and
    timeout failures are eligible. A message is shown as queued only after
    encrypted durable storage succeeds.

The SSE route emits live governed stage events. Provider answer text is released
only after validation as `validated_output` chunks; it is not raw provider-token
streaming and v1 does not resume a disconnected stream.

### 14. Review Diagnostics and export a support bundle

1. Open **Admin -> Diagnostics** (`/admin/diagnostics`).
2. Review the content-free runtime, service, request, log, privacy, and external-
   telemetry-disabled status. This surface is owner-authenticated and does not display
   prompts, responses, secrets, provider keys, or stored user content.
3. Select **Preview support bundle**. Review the allowlisted file list, sizes,
   hashes, redaction result, and exact preview fingerprint.
4. Select **Export confirmed bundle** only after reviewing that preview. Export
   is refused if the preview fingerprint is missing, stale, or does not match.
5. Treat the resulting archive and hash sidecar as sensitive operational data.
   Store or share them only through an approved support channel. Use the CLI
   encryption option when an encrypted handoff is required.

External crash reporting and telemetry are not approved product behavior and
must remain disabled. A DSN or other setting does not authorize egress. Local
crash identifiers and diagnostics remain available without external telemetry.

### 15. Create a candidate training dataset

1. Open `/settings` and select **Dataset Exporter**.
2. Enable the manual controls. This does not start automatic or background
   export work.
3. Select SFT or PRM candidate output, JSONL or Parquet, and a confidence
   threshold.
4. Trigger the export explicitly. Only completed, release-authorized records
   are eligible; redaction is always enforced and cannot be disabled.
5. Treat the artifact as sensitive derived data and review it before sharing or
   using it for training. PRM labels reflect recorded stage status, not human-
   validated rewards. DPO is unavailable from the current database/UI because
   a real rejected candidate is not persisted.

## Understanding local-first privacy

Local-first means application data is stored locally by default in desktop/VM mode. It does not mean data never leaves the machine.

Data may leave the machine when:

1. cloud AI providers are configured;
2. MCP connectors or external APIs are configured;
3. users export/share trace bundles or data archives;
4. logs/reports are manually shared for support.

Public web/cloud deployment is outside the approved product boundary.

Review `docs/PRIVACY_AI_NOTICE.md` for details.

## Validation checklist

1. Dashboard loads without route errors.
2. Provider test succeeds after key setup.
3. Chat returns provider response after key setup.
4. Session Library list and detail pages show durable chat-session data. The
   retained `/projects` route name is compatibility-only and does not represent
   an independent project/workspace model.
5. Runs and trace detail pages render successfully.
6. Storage status panel returns service state.
7. Privacy page shows export/delete controls.
8. Graph/knowledge pages render expected empty or populated states.
9. Admin route loads for the single owner.
10. MCP admin route loads where enabled.

## Known limitations

1. Manual NVDA accessibility evidence remains open in `TODO.md`; all 28
   production routes pass the automated axe sweep and ten keyboard/app-readiness
   workflows pass, with evidence tracked under `reports/app-readiness/`.
2. `/register` redirects to `/dashboard` in the current local-first build.
3. Release builds require trusted production code-signing evidence before public distribution.
4. Provider-backed features require valid provider credentials and network access.
5. Some graph/vector/object-store features require local data services to be started or initialized.
6. The 4.5.0 installer is unsigned and has no recorded installed or
   live-provider acceptance. Source scans and tests do not establish those
   gates; installed verification remains in root `TODO.md`.

## Change notes, 2026-12-18 navigation cleanup

1. Knowledge Base and Knowledge Graph are one **Knowledge** page with Sources
   and Graph tabs; the duplicate Settings > Knowledge tab is gone.
2. Truth Engine verdicts and confidence summaries moved into Trace Explorer.
3. Provider Connections merged into AI Models; Settings > Notifications was
   removed because nothing read those preferences.
4. Diagnostics, Algorithms, and Run History sit under **Tools** in the sidebar.
   Algorithms shows each KA's expected input with a filled-in example.
5. Profile is the single account summary; Security links to it.

## Change notes for v3.5.0

1. Added the owner-authenticated Diagnostics workflow and the preview-before-
   export support-bundle contract.
2. At that checkpoint, external crash reporting was described as opt-in. This
   is superseded by the current policy: external crash-reporting egress is not
   approved and must remain disabled; a configured DSN does not authorize it.
3. Updated the automated accessibility baseline to 28 routes while preserving
   installed NVDA acceptance as open.

## Change notes for v3.4.0

1. Documented the truthful Session Library model and the owner-visible offline
   replay review, redacted export, governed replay, delete, and clear workflow.
2. Recorded the Phase 12 automated accessibility and browser-workflow baseline
   without presenting it as manual assistive-technology acceptance.

## Change notes for v2.9.0

1. Added exact provider states, preflight budget/egress disclosure, request
   cancellation, owner usage-ledger controls, transient-only replay, and truthful
   buffered-delivery guidance.

## Change notes for v2.7.0

1. Updated prerequisites to remove stale local/offline-provider wording.
2. Clarified that the current user-facing provider choices are OpenAI and Google/Gemini.

## Troubleshooting

### API/provider test fails

1. Re-save key.
2. Confirm provider/model selection.
3. Check for `invalid_api_key`, `rate_limited`, `invalid_model`, or `network_error`.
4. Confirm internet access.
5. Try a different configured provider/model.

### Chat says no active providers found

1. Open Settings > AI Models.
2. Confirm at least one provider is saved and active.
3. Confirm the running desktop/backend is using the same local database.
4. Run the bounded live provider test; a stored key alone is not availability.
5. Restart the desktop app if configuration is still not reflected, then
   inspect the safe error and Diagnostics state.

### Desktop shows login unexpectedly

1. Verify the app is running in desktop/local mode.
2. Confirm loopback backend is reachable.
3. Confirm desktop local-auth path is active.
4. Restart the app.
5. See `docs/TROUBLESHOOTING_SUPPORT_GUIDE.md` for desktop-auth troubleshooting.

### Storage offline

1. Open Settings -> Storage.
2. Start local services.
3. Refresh status.
4. Run local data stack validation.
5. Check local permissions and antivirus/file locks.

### Trace page is empty

1. Run a chat or simulation first.
2. Open `/runs`.
3. Confirm run ID exists.
4. Confirm backend trace API is reachable.
5. Confirm user/session permissions.

## Related documents

1. `docs/PRODUCT_REQUIREMENTS.md`
2. `docs/INSTALLATION_GUIDE.md`
3. `docs/PRIVACY_AI_NOTICE.md`
4. `docs/INTERFACE_INTEGRATION.md`
5. `docs/ARCHITECTURE.md`
6. `docs/SECURITY_ARCHITECTURE.md`
7. `docs/ADMINISTRATOR_OPERATIONS_GUIDE.md`

## Phase 9 knowledge lifecycle controls

In Settings -> Knowledge Ingestion, select a file or folder through the desktop
picker, set file/job/parser safety budgets, and start the durable job. The page
shows per-file parser and defense outcomes, original/normalized artifact state,
vector/graph revisions, last retrieval, and overall store consistency. Available
actions include pause, resume, cancel, retry, delete, consistency scan, and repair.

The Graph page supports live search, axis/filter/camera controls, bounded neighbor
expansion, details/provenance, JSON export, and links back to the last answer
trace and source ingestion settings. Empty, loading, partial, rebuilding,
offline, and failed states are distinct. Settings -> Memory lets the owner review
working versus validated memory, include/exclude working recall, export, delete,
compact, and recover the integrity-protected memory file.

## Change notes for v3.2.0

1. Replaced the generic MCP workflow with exact-command registration, scope/
   fingerprint consent, DPAPI credential, lifecycle, and qualification guidance.

## Change notes for v3.1.0

1. Added scenario depth/mode, preflight admission, durable lifecycle controls,
   artifact review, fixed-seed qualification, and Not measured guidance.

## Change notes for v3.0.0

1. Added durable ingestion lifecycle, cross-store consistency/repair, live Graph
   controls, source/answer navigation, and UnifiedMemory owner workflows.

## Change notes for v2.6.0

1. Added document metadata with explicit version and update date.
2. Updated user workflow for local-first desktop, Windows VM, and web/cloud modes.
3. Added first-run evaluator workflow.
4. Added Truth Engine, trace review, graph/knowledge, MCP, privacy, and storage workflows.
5. Added local-first privacy explanation and expanded troubleshooting.
