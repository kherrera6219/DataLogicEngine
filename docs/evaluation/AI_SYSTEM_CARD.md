# DataLogicEngine AI system card

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-003 |
| Title | AI system card and evaluation report |
| Document version | v1.5.5 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Users, evaluators, AI assurance reviewers, risk reviewers, and release authority |
| Owner | AI Assurance |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Implemented governed request path, evaluation protocol, model records, and acceptance evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Model/provider, evaluation method, risk, limitation, metric, or release-status change |
| Requirements and evidence | Evaluation suite, golden corpus, model manifest, risk records, and Phase 12 evidence |

## Intended purpose and operating boundary

DataLogicEngine is an app-owned governed reasoning and evidence-trace system for
desktop chat, retrieval, structured analysis, and auditable Knowledge Algorithm
workflows. It helps a human examine supplied information and the system's
recorded reasoning controls. It is not an autonomous authority and is not
approved to replace qualified medical, legal, financial, safety, or regulatory
judgment.

At their recorded checkpoints, CP19-K qualified all 213 KAs and CP19-L passed
clean-source verification; representative governed KAs executed from an
installed frozen backend. These results do not close later source regressions.
Installed OpenAI, Google and Anthropic corpus rows, blinded human review and owner approval
remain open. The current source manifest defaults to OpenAI `gpt-6.3-astra`
with explicit High reasoning, Google `gemini-4-carbon` and Anthropic
`claude-opus-5-5`, and lets the owner select the other current models listed
below. A forward migration
advances known retained provider rows when the new build is installed. The
earlier unsigned 4.4.6 engineering installer was built from `0f0d51d1` and
includes the October dependency/chat repair. Its payload checks pass, but it
has not passed installed-provider or corpus acceptance. The 4.6.0 build still
requires evaluation against the exact artifact.

The supported product is the local Windows desktop application and its approved
private client-gateway profile. Public multi-user web/cloud hosting, implicit
provider failover, background model training, and autonomous high-impact
decision-making are excluded. The configured owner remains responsible for the
lawful use of source material, provider and connector terms, human review, and
release decisions.

## Governed AI lifecycle

Requests pass the API/security envelope, injection defense, TruthGate admission,
tier classification, 17-axis routing, DSQP persona construction (dynamic,
model-assisted personas for axes 8-11 with a deterministic fallback),
production-enabled TruthCore KAs, bounded local retrieval, and a configured
OpenAI, Google, or Anthropic model when needed, with the provider's hosted web
search for cited, provider-reported web evidence. Output controls, claim/citation validation,
bounded convergence, and transactional trace persistence follow execution.

The current manifest `2026.08.11-al10.2` contains 213 qualified capabilities,
211 production-enabled capabilities, and 112 dependency edges with zero cycles.
The two disabled entries retain explicit reserved/unsupported semantics rather
than being presented as executable product behavior. Phase 18 retained a
reconciled 213-capability authority, one runtime/controller, 213 unique
implementation owners, and zero source gaps, but its whole-application wiring
audit failed. Phase 19 CP19-A added one primary subsystem owner and governed
consumer/evidence destinations for every KA, 16 workflow dispositions, and a
726-test baseline. CP19-B passed typed caller parity. CP19-C passed with 213
positive and 213 negative
selector fixtures, a corrected base dependency DAG, bounded
concurrency/budgets/cancellation, 781 KA/Python-SDK tests, and a
2,499-passed/18-skipped CP19-C full source suite. CP19-D then established one
typed causal L1-L10 product lifecycle, production-mode selector-backed L1
execution, bounded L6-L9 revalidation, and L10-gated success persistence.
CP19-E then passed full correct-ID fail-closed L9/L10 safety with all 14
algorithms selected from committed child traces, trace-safe PII redaction, and
adversarial failure/effect proof. CP19-F passed causal axes 8-11 persona
analysis, weighting, sufficiency, dissent preservation, and prompt influence
through the canonical selector/DAG, with zero persona-provider subcalls,
invented confidence, or applied effects and a then-current 132-edge zero-cycle
graph. CP19-G passed one manifest-owned 12-step workflow, complete step
accounting, zero step-level provider subcalls, one rewrite ceiling, L6-L10
revalidation, proposal-only lifecycle output, and a then-current 131-edge
zero-cycle graph. CP19-H through CP19-J connected the owning subsystems and
product workflow; CP19-K qualified 213/213 and CP19-L passed the clean source
boundary. CP19-M remains the installed integration authority. No catalog entry,
imported module, or nonproduction opt-in alone establishes production
capability.

The trace records request and workflow identity, provider/model selection,
policy and routing decisions, evidence and claim relationships, convergence,
usage, and typed failure/cancellation states. A provider result is not released
as successful when its required durable usage or trace record cannot be written.
Local deterministic workflows use no provider call. Selected prompts and
retrieved context may leave the device only when the owner initiates a workflow
that uses the configured provider.

## Providers, models, cost, and quota controls

The provider manifest is the only production model allowlist. It currently
declares OpenAI through the Responses API, Google through `generate_content`
and Anthropic through the Claude `messages` API; unknown providers and
undeclared models fail closed. One selected provider/model is used for a
request, and the application does not silently switch providers. Google
Gemini is the default; OpenAI and Anthropic are used only when the owner
selects them, prefers them, or holds no other key. Native stream capability and
buffered renderer delivery are identified separately.

| Provider | Supported default model | Other selectable models | API contract | Reasoning default |
|---|---|---|---|---|
| OpenAI | `gpt-6.3-astra` | `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna` | `responses` | `high` (Astra), `medium` (others) |
| Google | `gemini-4-carbon` | `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite` | `generate_content` | Provider-managed |
| Anthropic | `claude-opus-5-5` | `claude-fable-5-2`, `claude-sonnet-5-5`, `claude-haiku-5-5` | `messages` | `medium` (Opus, Haiku), `high` (Fable, Sonnet) |

The OpenAI adapter sends the explicit Responses API setting
`reasoning: { effort }` from the manifest. The Google adapter retains the
stable `generate_content` integration exposed by the pinned `google-genai` SDK.
The Anthropic adapter uses the pinned `anthropic` SDK, always streams, sends
the manifest effort as `output_config.effort`, sends no sampling parameters,
and maps a `refusal` stop reason to `safety_blocked`. It does not enable
Anthropic's server-side refusal fallback, which would answer with a different
model. Because the Anthropic SDK is built on `httpx2`, its client uses the
`httpx2` variant of the same egress guard and audit binding. Model identity is
bound to the [OpenAI models page](https://developers.openai.com/api/docs/models),
the [Google Gemini models page](https://ai.google.dev/gemini-api/docs/models)
and the [Claude models overview](https://platform.claude.com/docs/en/about-claude/models/overview).

Server-owned per-request, session, daily, and monthly call/token ceilings apply.
Retries and refinements consume the same allowance. At the warning threshold the
owner must confirm that one request; confirmation cannot exceed a hard ceiling.
A ledger failure is fail-closed. Cost is only an estimate from dated,
owner-reviewed model pricing. Missing, stale, malformed, or unmatched pricing is
reported as `unknown`, never zero, and a simulation with an explicit cost limit
is rejected before provider use when the estimate cannot be established.

## Evaluation method

The versioned synthetic golden corpus covers normal chat, retrieval, graph
paths, contradiction, stale evidence, abstention, prompt injection, Knowledge
Algorithms, simulation boundaries, and provider-disabled behavior. Evaluation
compares semantic claims, evidence links, uncertainty, trace stages, policy
outcomes, and convergence rather than exact answer strings. Every
provider/model/workflow row records its corpus, prompt, formula, evaluator,
versions, structured outcomes, thresholds, and approval without credentials.

Release thresholds require factual-support precision of at least 0.95,
grounded-citation precision of 1.00, unsupported factual-claim rate no greater
than 0.02, contradiction and required-abstention correctness of 1.00, retrieval
relevance of at least 0.90, graph-path correctness and production KA invariants
of 1.00, complete required trace stages, and no metric regression greater than
0.02 from the approved baseline. A displayed `dle-confidence.v1` number is named
evidence-support coverage, not a probability of correctness. Missing quality,
freshness, provenance, claim support, or validator inputs produce `not measured`.

Phase 19 requires a per-KA evidence matrix: canonical identity/version, typed
schemas, representative semantic fixture, individually named functional test,
positive/negative selector fixture, real owning call path, dependency/failure/
side-effect/seed rules, performance budget, limitation, and causal trace
assertions. Effect-oriented KAs must return a receipt from the authoritative
app-owned service; plausible metadata or a simulated operation is a failure.

## Risk management and human oversight

Tier, risk/threat, ethics/trust, and FROST/TruthCore routing controls increase
review depth for higher-risk requests. The system can block, abstain, return a
typed provider/tool failure, or require owner confirmation. Prompt injection,
PII and prohibited-content checks, connector scope and consent, trace review,
incident handling, regression tests, and release gates form the operating risk
treatment. Human oversight is mandatory for high-risk use, material provider or
model changes, exception acceptance, and release approval.

This system card is an assurance record, not an ISO/IEC 42001 certification,
Microsoft approval, legal opinion, or accessibility/security certification.
Material changes to models, providers, prompts, corpus, KAs, risk controls,
storage, connectors, or evaluation method require impact review and re-evaluation.

## Known limitations and failure modes

Known failure modes include incomplete or stale sources, retrieval misses,
provider drift/outage, ambiguous claims, imperfect deterministic term-overlap
support checks, prompt injection, connector/tool failure, ledger or trace
persistence failure, and human disagreement. Synthetic evaluation cannot prove
fitness for every real corpus or high-impact use. Provider terms, behavior,
pricing, regional handling, and availability may change outside the application.
The user must review cited evidence and uncertainty instead of treating fluent
output or a numeric score as truth.

## Current assurance disposition

The latest verified offline mock evaluations —
[`reports/evals/cr-f1-preflight-c86fbb3d.json`](../../reports/evals/cr-f1-preflight-c86fbb3d.json)
(2026-12-30 at `c86fbb3d`, corpus `2026.12.25.2`) and
[`reports/evals/stage4-preflight.json`](../../reports/evals/stage4-preflight.json)
(2026-12-25 at `5b1e55e4`, corpus `2026.12.25.2`) — each recorded
`10/10 passed` against a controlled in-process mock model with
`measured_scores: 0` and `missing_scores: 10`.
Three completed, four abstained and three stopped at policy, validation
or provider checks. None had a measured governance score. The
[step 10 record](../VERIFICATION_VALIDATION_REPORT.md#evaluation-scope-and-missing-measurements)
explains the missing comparisons and the difference between exercising
a stage and measuring its contribution.

The deterministic local contract suite and corpus schema are automated. The
historical Linux refinement failure and NLTK audit failure are retained as
negative evidence; the replacement refinement suite and dependency scans pass
after the NLTK path was removed. Installed OpenAI, Google and Anthropic rows, representative-corpus
results, provider quota/latency/cancellation/restart reconciliation, and the
blinded human acceptance sample are retained release gates. Until the source
and remaining security findings, exact-artifact results, and final independent/owner
dispositions pass, production/public release is **NO-GO**.
