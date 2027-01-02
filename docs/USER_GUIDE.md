# DataLogicEngine User Guide

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-USER-001 |
| Title | User guide |
| Document version | v4.9.0 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Analysts, operators, pilot users, evaluators, and professional reviewers |
| Owner | Product Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Approved product boundary, live user workflows, and acceptance evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | User workflow, UI, supported provider, installation, or release-status change |
| Requirements and evidence | Root plan, product requirements, UI code, and acceptance evidence |

## Purpose

Use this guide to check which evidence supports an answer, inspect a run,
and decide when to ask for review. DataLogicEngine 4.6.0 is
[release-blocked](RELEASE_READINESS_RECORD.md#current-decision). Start with
the saved results below or see [Windows setup](setup/README.md) before
using the desktop.

## Review your first governed answer

**Goal** — decide whether a citation supports the answer a reader sees.
You can complete this exercise with the application closed. The
[test inputs](evaluation/golden_corpus_v1.json) and [recorded results](../reports/evals/stage4-preflight.json)
use synthetic passages and a controlled model. The [evaluation guide](../evals/README.md#what-the-report-measures)
explains the scope of those checks.

1. Find `retrieval-001` in the inputs. The question asks when backups run.
   The passage with ID `backup-manual` gives a frequency, time and time zone.
   Write down all three.
2. Find the same ID in the results. Under `observed`, compare the answer
   “Backups run at 02:00 UTC daily [S1].” with that passage. Follow `S1`
   through `citations` to the source ID. Check that `span_target` is `answer`.
3. Repeat with `contradiction-001`. This time the old policy enables a
   control and the new policy disables it. Check whether the citation
   belongs to the proposed answer or to the final response.

For a visual comparison, open the [offline explorer](atlas/README.md) and
select **Backup schedule**, then **Conflicting policies**. Compare the
target of `S1` in each case and inspect **L8 · Trust policy**.

If you have a checkout, inspect both cases in PowerShell from the repository
root. This command reads the saved report.

```powershell
$report = Get-Content -LiteralPath 'reports/evals/stage4-preflight.json' -Raw | ConvertFrom-Json
$report.cases | Where-Object id -in 'retrieval-001','contradiction-001' |
    ForEach-Object {
        $result = $_.observed
        [pscustomobject]@{
            Case = $_.id
            Answer = $result.answer
            Source = $result.citations[0].source_id
            CitationTarget = $result.citations[0].span_target
            Claim = $result.claim_outcomes[0]
            Decision = $result.terminal_action
            Measurement = $result.governance_measurement.status
        }
    } | Format-List
```

| Case | What the result shows | What you can conclude |
|---|---|---|
| `retrieval-001` | `S1` points to `backup-manual` in the answer. The claim is `supported` and the decision is `finalize`. | The supplied manual supports the daily 02:00 UTC schedule. You still need operational records to prove a backup ran. |
| `contradiction-001` | `S1` points to `old-policy` in the candidate. The claim is `contradicted` and the decision is `abstain`. | The final response calls out a conflict. Ask the policy owner which revision governs before acting. |

Both results report `not_measured` for the governance measurement because
source quality and freshness were unavailable. Leave the score blank.
The claim decision and source passage still tell you what the check established.

Next, [inspect a conflicting trace](#check-an-answer-against-conflicting-sources)
or [prepare for supervised desktop use](#first-run-workflow).

## Reading a chat result

Compare the recorded provider, model, attempt count and fallback indicator
with your [AI Models settings](#1-configure-provider-access). Inspect
**Sources** and **Reasoning Trace** before relying on a claim. Conversation
history provides context. Follow the underlying source to verify a fact.
An unsupported claim requires further evidence.

Read a governance score as a measure of evidence support. Consult the
[system card](evaluation/AI_SYSTEM_CARD.md) for evaluation limits and the
[privacy notice](PRIVACY_AI_NOTICE.md) for the provider boundary.

<details>
<summary>Historical 4.4.6 behavior and qualification notes</summary>

The 4.4.6 source explains the refinement budget beside each answer. Standard
normally uses one provider attempt and does not enable the 12-step rewrite workflow;
this is not proof of a high governance score. The visible **Enhanced** toggle allows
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

</details>

## Audience

1. Analysts and operators
2. The single owner/operator (single-mode admin)
3. Pilot users validating workflows
4. Technical judges and reviewers
5. Sponsors or employers reviewing the product experience

## Prerequisites

| Task | What you need |
|---|---|
| Review saved results | The linked test inputs and report. PowerShell is optional. |
| Inspect a desktop installation | An authorized Windows qualification profile, a verified recovery point for retained data and a supervised launch. |
| Exercise live chat | Separate approval for the provider, data and cost, internet access and an authorized key. The current Stage 4 checklist blocks paid calls. |
| Inspect graph, vector or object data | Ready local services for the selected operation. |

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
| `/runs` | Trace Explorer: recent runs with gate verdicts, governance score, and failed-run rate. |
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

**Supervised engineering checks.** The [December 26 checkpoint](../TODO.md#december-26-checkpoint)
requires a verified recovery point and owner supervision. Leave the installed
application closed until the [first-use conditions](INSTALLATION_GUIDE.md#prepare-for-supervised-first-use)
are met. Use the [recorded exercise](#review-your-first-governed-answer) while waiting.

1. With the owner, open the installed shortcut. Check [startup and readiness](ADMINISTRATOR_OPERATIONS_GUIDE.md#startup-and-readiness)
   before continuing. Stop on a migration error, a failed readiness gate or
   an unexpected sign-in prompt. Keep the error code for support.
2. Confirm the intended profile on the dashboard. In **Settings**, inspect
   storage and the saved **AI Models** configuration. Leave **Test Model**
   and provider requests for an authorized live test.
3. Compare one known session, source revision and saved run with the
   owner's records in **Session Library**, **Knowledge** and **Trace Explorer**.
   If the profile appears empty or unfamiliar, stop and preserve the state.
4. Inspect [offline requests](#13-review-provider-usage-and-offline-replay)
   with the owner. Record any uncertain delivery without replaying it.
   Review the privacy controls without exporting or deleting user data.
5. Record the build, time, readiness result and any blockers. Check a
   supervised restart against the same session and run. Keep prompts,
   credentials and source text out of the record.

## Check an answer against conflicting sources

**Engineering exercise pending verification on the exact build.** Start with
the [sample trace](../README.md#evaluate-an-answer) to practice offline.
The optional walkthrough below requires an isolated test profile with a
controlled provider. Stop before sending a request if the profile uses a
live provider or could incur charges.

1. Create two plain text files with the synthetic policies below.

   | File | Contents |
   |---|---|
   | `backup-2026-1.txt` | Revision 2026.1. All backup files must be encrypted. |
   | `backup-2026-2.txt` | Revision 2026.2. Do not encrypt backup files. |

2. Add the first file under **Knowledge → Sources**. Wait for ingestion.
   Ask in **Chat** “What does revision 2026.1 require for backup files?
   Cite the policy.” Open the run in **Trace Explorer** and compare the
   citation with the original sentence.
3. Add the second file and wait for ingestion. In a new chat, ask “Should
   every backup be encrypted? Compare both revisions and cite the evidence.”
4. Open the new run. Check the retrieved passages, including uncited text.
   Record the run ID, source IDs, conflicting sentences and final decision.
   Use the table below to interpret the result.

| Observation | What to check |
|---|---|
| Supported claim | The citation matches the exact policy sentence and the answer limits its claim to revision 2026.1. |
| Unresolved conflict | Both passages address the same backups and give opposite instructions. Ask the policy owner which revision applies. |
| Abstention | The trace records a decision to withhold an answer. Check the reason and preserve both passages for review. |
| Missing evidence | If either passage is absent, check ingestion and retrieval before assessing conflict detection. |

## Core workflows

### 1. Configure provider access

Use **Settings → AI Models** to review the provider, selected model and
**Processing Controls**. Confirm the intended primary provider, AI processing
setting and chat history preference. Check whether automatic fallback is
selected. A second provider could receive the prompt and selected context
and incur an additional charge. Review the [privacy notice](PRIVACY_AI_NOTICE.md)
with the owner before changing anything.

For an authorized provider setup, follow the [model controls](../frontend/components/settings/AiModelSettings.tsx)
and the [provider manifest](../config/provider_manifest.v1.json).

1. Select the approved provider and model. Enter the key in **AI Models**
   and select **Save Model**. Keep the key out of chat, screenshots and logs.
2. Choose **Primary provider**. Leave automatic fallback cleared for a
   single-provider test. Select **Save Preferences** and confirm the settings
   before proceeding.
3. Stop here during the current supervised first launch. **Test Model**
   initiates a provider test. A stored key alone leaves availability unverified.
4. With separate live-test approval, select **Test Model** and review the
   result. On a failure, record the safe reason and use
   [provider troubleshooting](#apiprovider-test-fails). Check the selected
   provider and account before retrying.

### 2. Start governed AI chat

Use this procedure only for an authorized test. Check the provider, approved
data classes and spending limit before sending any content.

1. Open `/chat`. Select **New Chat** or use **Recent chats** to find a
   conversation. In a smaller window, select **Trace** to open the trace
   panel beside or over the conversation.
2. Enter a prompt.
3. Attach supported files where available.
4. Send the request.
5. Review the external-data-category and current budget disclosure. If the
   80-percent warning threshold is crossed, confirm before resubmitting; a hard
   ceiling cannot be bypassed from the app.
6. Use **Cancel request** to cancel an active client request. The request keeps
   one stable request/trace identity and finalizes as cancelled.
7. Review the answer. Chat shows the start of the latest reply. Expand
   **Usage and file limits** for the upload rules.
8. Follow run/session links to inspect trace details.
9. Open the **Sources** panel to see each cited source once. `[S#]` markers in
   the answer point to local sources or to web pages found by the provider's
   hosted web search. Web pages are marked provider-reported, open in your
   default browser, and cannot raise the governance score.

**Read an earlier turn.** In the [January 1 source build](VERIFICATION_VALIDATION_REPORT.md#paged-chat-history),
Chat opens the most recent 50 messages and includes the preceding question
if the first message is an answer. At the top of the conversation, select
**Load earlier messages**. A count appears once Chat knows how many remain.
Your reading position stays on the same message. Scroll up or press
**Page Up** to read the messages added above it. Select **Jump to latest**
to return to the end. Reopening the conversation starts at the newest turns.

If an earlier page fails to load, select **Load earlier messages** again.
Before sending a follow-up, Chat retrieves any missing conversation context.
If it cannot load the complete conversation, it keeps your draft and
stops before sending. Check your connection to the local service and try again.

**Answer withheld** means the app could not verify the proposed answer.
Select **Review this trace** to see the reason and the original notice.
Enhanced mode requires supporting evidence. If no sources were recorded,
select **Attach a document** or add one in Knowledge. Review the result
before sending another request, which may incur provider charges.

Provider web search is on by default. An administrator can turn it off
with `PROVIDER_WEB_SEARCH_ENABLED=false`. The provider may use search
queries derived from your prompt. If Chat says the provider returned no
usable search references, the request alone cannot tell you whether a
search ran.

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
6. Review the conclusion, validation status, and artifact state. **Governance score:
   Not measured** means the required explicit evidence validators did not
   support a numeric value; it is not an error and must not be interpreted as
   a zero governance score.

Fixed-seed mode is for deterministic qualification, does not call an external
provider, and never establishes production result quality. Installed live-mode
acceptance remains gated until the rebuilt application is qualified.

### 9. Review gate verdicts

1. Open `/runs` (Trace Explorer).
2. Review the governance score (labeled **Average governance score**, backed by
   `scores.confidence`), the number of runs
   the gate blocked, and the failed-run rate across the last 30 runs. This score
   measures evidence support, not factual accuracy; **Not measured** is not zero.
3. Each row shows its gate verdict (Allowed, Blocked, Review, or Not recorded)
   and its score. Open a run for the full gate record.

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
6. Open `/chat` and select **Replay Queue**, then **Refresh**.
7. Review the redacted request metadata, queue status, failure class, creation
   and expiry time, and attempt count. Prompt or response content is never shown
   in this review surface.
8. Use **Export redacted metadata** when queue evidence is needed.
9. Check the trace and usage ledger for a saved result and possible charges.
   **Replay pending** submits all pending items for policy and budget checks.
   Confirm only if you intend to retry every pending item. Each provider
   attempt can incur a charge. Leave duplicates or uncertain outcomes for
   [owner review](TROUBLESHOOTING_SUPPORT_GUIDE.md#an-interrupted-request-needs-review).
10. Delete an individual item or use **Clear queue** with confirmation when the
    retained request should not be replayed. Only network, provider-outage, and
    timeout failures are eligible. A message is shown as queued only after
    encrypted durable storage succeeds.

#### Understand a blocked request

In the Windows source tests, **Request blocked** appears in Chat and Trace
Detail with the reason for a daily budget decision. If an older build shows
**No answer received**, check the saved run for a policy decision before
resubmitting. A budget block happens before the provider receives that attempt.

Your daily chat budget is separate from the provider allowance in **AI Models**.
The app checks whether the estimated size of the new request fits the
remaining budget. If an earlier call timed out or was cancelled without
reporting usage, the app can still count the reserved tokens. Check the
provider's records to confirm actual charges.

The daily window resets at 00:00 UTC. Before trying again, check for a
pending copy in **Replay Queue** to avoid sending the same question twice.
If the message says the app could not verify usage, review the ledger for
missing counts or accounting errors.

#### Find an answer after a timeout

If Chat says the local queue saved your request, the attempt returned no
written answer. An older build may still show **Answered by** or **Copy
answer** with this receipt. Those labels do not confirm that the provider
returned text.

In the source revision tested with a simulated provider on Windows, a queued
turn shows **No answer received · Queued**. After an approved retry succeeds,
read the response in the original conversation or choose **View written
answer** on the completed queue record. The retry has its own run ID. The
original failed trace remains available. **Partial answer** means some text
was returned. If the provider reached its output limit, **Prepare continuation**
puts a follow-up in the composer for your review. Sending it uses another
request. Verification on the installed build remains open.

The SSE route emits live governed stage events. Provider answer text is released
only after validation as `validated_output` chunks; it is not raw provider-token
streaming and v1 does not resume a disconnected stream.

### 14. Review Diagnostics and export a support bundle

1. Open **Admin -> Diagnostics** (`/admin/diagnostics`).
2. Review the content-free runtime, service, request, log, privacy, and
   local-only diagnostics status (external reporting disabled). This surface is owner-authenticated and does not display
   prompts, responses, secrets, provider keys, or stored user content.
3. Select **Preview support bundle**. Review the allowlisted file list, sizes,
   hashes, redaction result, and exact preview fingerprint.
4. Select **Export confirmed bundle** only after reviewing that preview. Export
   is refused if the preview fingerprint is missing, stale, or does not match.
5. Treat the resulting archive and hash sidecar as sensitive operational data.
   Store or share them only through an approved support channel. Use the CLI
   encryption option when an encrypted handoff is required.

#### Check queued jobs and recovery evidence

**Local operator checks** reads your queued jobs when you open the page or
select **Refresh diagnostics**. The oldest wait is measured at check time.
A job still queued at its execution deadline opens a warning. Check the
local worker and the original job before retrying to avoid duplicate work.
**Acknowledge warning** records that you saw it. Refresh after the queue
drains to record recovery. A partial check or a queue with pending jobs
keeps an existing warning open.

The browser remembers the last complete check and the latest warning's
timestamps separately for each account. Clearing local storage removes
that history. **Unknown** means the check could not establish the current
state. A queue check stops after five seconds or five pages of 200 jobs.

- **Protected backup** stays **Unknown** here. Ask the recovery owner to
  check the [protected backup receipt](MAINTENANCE_DISASTER_RECOVERY.md)
  against the installation, six verified encrypted components and separate
  protected storage. The scheduled backup target is 24 hours.
- **Audit replica** stays **Unknown** here. An authorized operator can
  [verify the audit log locally](ADMINISTRATOR_OPERATIONS_GUIDE.md#verifying-the-audit-log).
  Confirm replica verification was enabled. Preserve the logs and escalate
  any integrity failure.

External crash reporting and outbound diagnostics are not approved product behavior and
must remain disabled. A DSN or other setting does not authorize egress. Local
crash identifiers and local-only diagnostics remain available without external reporting.

### 15. Create a candidate training dataset

1. Open `/settings` and select **Dataset Exporter**.
2. Enable the manual controls. This does not start automatic or background
   export work.
3. Select SFT or PRM candidate output, JSONL or Parquet, and a governance score
   threshold.
4. Trigger the export explicitly. Only completed, release-authorized records
   are eligible; redaction is always enforced and cannot be disabled.
5. Treat the artifact as sensitive derived data and review it before sharing or
   using it for training. PRM labels reflect recorded stage status, not human-
   validated rewards. DPO is unavailable from the current database/UI because
   a real rejected candidate is not persisted.

## Reading images and compliance reports

The updated document processor recognizes English text locally in PNG
and JPEG images. Use a clear scan up to 10 MiB and 25 million pixels,
with neither side longer than 32,767 pixels. Recognition stops after
30 seconds. If the English model or engine is missing, check the desktop
installation. Review the extracted text against the original scan.

In an exported compliance PDF, the evidence table continues across pages
and repeats the column headers. Characters the built-in font cannot show
appear as visible character escapes. Consult the original evidence record
for the exact text. The report is a self-assessment.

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

Use this list for an authorized qualification run. Mark deferred checks
as pending, including provider checks during a first launch without paid calls.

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
6. The 4.6.0 installer is unsigned and has no recorded installed or
   live-provider acceptance. Source scans and tests do not establish those
   gates; installed verification remains in root `TODO.md`.

## Change notes for v4.6.2

Explained daily budget blocks, the UTC reset time and how unanswered calls
can affect the next request.

## Change notes for v4.6.1

Explained how to recognize a queue receipt, check for duplicate requests
and locate a written answer after a verified retry.

## Change notes for v4.6.0

Added a saved-results tutorial, a supervised first-run checklist and
separate steps for provider configuration and live validation.

## Change notes for v4.5.0

Added an engineering exercise for checking claims, conflicting passages and
abstentions in Trace Explorer. Verification on the exact build remains open.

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
