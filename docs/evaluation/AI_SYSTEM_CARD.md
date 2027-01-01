# DataLogicEngine AI system card

<!-- Generated deterministically by scripts/generate_system_card.py. Do not edit by hand. -->

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-003 |
| Title | AI system card and evaluation report |
| Document version | v1.5.10 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Users, evaluators, AI assurance reviewers, risk reviewers, and release authority |
| Owner | AI Assurance |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Generated from code, `ka_registry_213.yaml`, `algorithm_observations.json`, `calibration.json`, and `provider_model_matrix_v1.json` |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Model/provider, evaluation method, risk, limitation, metric, or release-status change |
| Regulatory posture | Colorado ADMTA (effective 2027-01-01, 5/6 developer documentation duties covered here); US market only — EU AI Act is explicitly out of scope per HD-3 |
| Requirements and evidence | Evaluation suite, golden corpus, model manifest, risk records, and Phase 5 evaluation artifacts |

## Intended purpose and operating boundary

DataLogicEngine is **installed software** (local Windows desktop application and
its approved private client-gateway profile), not a SaaS product. It provides an
app-owned governed reasoning and evidence-trace workflow for desktop chat,
local retrieval, structured analysis, and auditable Knowledge Algorithm (KA)
execution. It helps a qualified human examine supplied source material and the
system's recorded reasoning controls.

### Out-of-scope uses and regulatory scope

- Autonomous authority without human review.
- Unsupervised replacement of qualified medical, legal, financial, lending,
  insurance, employment, education, housing, safety, or government-benefits judgment.
- Public multi-user web/cloud hosting, implicit provider failover, or background
  model training on customer data.
- Placement on the EU market: per owner decision HD-3 (2026-08-18), DataLogicEngine
  is marketed in the **United States only**. The **EU AI Act** (as well as EU CRA,
  GDPR, NIS2, and DORA) is explicitly **out of scope**.

### Colorado ADMTA developer documentation mapping (effective 2027-01-01)

This generated system card fulfills five of the six Colorado Automated
Decision-Making Technology Act (ADMTA) developer documentation duties (and
documents the deployer retention posture for the sixth):

| ADMTA duty | Section in this card |
|---|---|
| 1. Intended use and out-of-scope uses | Intended purpose and operating boundary |
| 2. Known risks and limitations | Known limitations and failure modes |
| 3. Categories of training data | Training-data posture |
| 4. Meaningful human oversight instructions | Risk management and human oversight |
| 5. Notice of material updates | Material update notices |
| 6. Three-year record retention posture | Record retention (3-year policy) |

## Training-data posture

DataLogicEngine does **not** train, fine-tune, or distill foundation models on
customer prompts, retrieved documents, traces, or evaluation datasets. The
reasoning runtime combines deterministic local Python Knowledge Algorithms and
owner-configured third-party model APIs. Model pre-training and post-training
data categories are controlled by each upstream provider (OpenAI, Google,
Anthropic) under the owner's direct API agreement. Repository evaluation
fixtures are authored in-repo and contain zero third-party corpus text and zero
fabricated human labels.

## Governed AI lifecycle

Requests pass the API/security envelope, injection defense, TruthGate admission,
tier classification, 17-axis routing, DSQP persona construction, production-enabled
TruthCore KAs, bounded local retrieval, and an owner-configured provider model
when required. Output controls, claim/citation validation, bounded convergence,
and transactional trace persistence follow execution. Local deterministic
workflows make no provider call.

Source authority: `docs/spec-exports/ka_registry_213.yaml` (manifest
`2026.08.11-al10.2`) and `reports/evals/algorithm_observations.json`
(captured at commit `ace5d1b9bfd646d59f57c9f3cc8e6d14c1036928`).

| Inventory metric | Value |
|---|---|
| Total registered capabilities | `213` |
| Production-enabled capabilities | `211` |
| Disabled / reserved capabilities | `2` (`KA-033`, `KA-Master`) |
| Semantic observations recorded | `211` / `211` |
| Conditional observations recorded | `211` / `211` |
| Default observations recorded | `36` / `211` |
| Passed verification test IDs in snapshot | `543` |

### Capability classifications

| Classification | Count |
|---|---|
| `deterministic_heuristic` | `178` |
| `experimental_method` | `1` |
| `placeholder_not_production_enabled` | `1` |
| `production_validator` | `33` |

### Effect classes

| Effect class | Count |
|---|---|
| `effect_oriented_review_required` | `57` |
| `pure_or_advisory_review_required` | `156` |

Disabled entries (`KA-033`, `KA-Master`) remain explicitly non-production and carry
zero recorded runtime observations rather than fabricated success states.

## Providers, models, cost, and quota controls

The provider manifest is the only production model allowlist. It declares
OpenAI, Google, and Anthropic adapters; unknown providers and undeclared models
fail closed. Each request binds to one selected provider/model and does not
silently switch providers.

| Provider | Supported default model | Other selectable models | API contract | Reasoning default |
|---|---|---|---|---|
| OpenAI | `gpt-6.3-astra` | `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna` | `responses` | gpt-6.3-astra: `high`, gpt-6.2-sol: `medium`, gpt-6.1-terra: `medium`, gpt-6-luna: `medium` |
| Google | `gemini-4-carbon` | `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.5-flash-lite` | `generate_content` | Provider-managed |
| Anthropic | `claude-opus-5-5` | `claude-fable-5-2`, `claude-sonnet-5-5`, `claude-haiku-5-5` | `messages` | claude-opus-5-5: `medium`, claude-fable-5-2: `high`, claude-sonnet-5-5: `high`, claude-haiku-5-5: `medium` |

Server-owned per-request, session, daily, and monthly call/token ceilings apply.
Cost is only an estimate from dated, owner-reviewed model pricing. Missing,
stale, malformed, or unmatched pricing is reported as `unknown`, never zero.

## Evaluation method

The synthetic golden corpus (`docs/evaluation/golden_corpus_v1.json`, version
`2026.12.25.2`, `10` cases) covers:
`abstention`, `contradictory_evidence`, `graph_reasoning`, `knowledge_algorithm`, `local_retrieval`, `normal_chat`, `prompt_injection`, `provider_disabled`, `simulation`, `stale_evidence`.

The displayed `dle-confidence.v1` number (`governance_score`) is
weighted evidence-support coverage — **not** a calibrated probability of
correctness. Missing any required component yields `status: "not_measured"` and
`value: null`.

| Governance component | Weight |
|---|---|
| `claim_support` | `0.35` |
| `claim_consistency` | `0.10` |
| `source_quality` | `0.20` |
| `provenance_completeness` | `0.15` |
| `freshness` | `0.10` |
| `validator_pass_rate` | `0.10` |

### Release thresholds (`backend/evaluation/release.py`)

| Metric | Threshold |
|---|---|
| `factual_support` | `>= 0.95` |
| `grounded_citations` | `>= 1.0` |
| `unsupported_claims` | `<= 0.02` |
| `contradiction` | `>= 1.0` |
| `abstention` | `>= 1.0` |
| `retrieval_relevance` | `>= 0.9` |
| `graph_path` | `>= 1.0` |
| `ka_invariants` | `>= 1.0` |
| `trace_completeness` | `>= 1.0` |

## Calibration and hallucination measurements

### Synthetic CI fixture metrics (CR-F3 / CR-F4)

> **Evidence boundary:** The metrics below are computed from `ci_fixture_v1.json`
> (`dataset_kind`: `synthetic_ci_fixture`, `mock_only`: `true`,
> `human_labeled_baseline`: `false`). They verify the
> measurement pipeline deterministically and **must not** be cited as real-world
> or human-labeled model performance.

| Metric | Value | Source / methodology |
|---|---|---|
| Dataset classification | Synthetic CI fixture (`mock_only: true`, NOT human-labeled accuracy) | `reports/evals/calibration.json` |
| Sample count | `10` | `synthetic_ci_fixture` |
| Expected Calibration Error (ECE) | `0.348000` | `evals/calibration.py` (`10` equal-width bins) |
| Brier score | `0.224520` | `evals/calibration.py` |
| Mean predicted score | `0.692000` | `evals/calibration.py` |
| Empirical accuracy | `0.700000` | `evals/calibration.py` |
| Hallucination rate | `0.230769` (3/13 factual claims) | `dle-hallucination.v1` |
| Unsupported or insufficient claim rate | `0.384615` (5/13 factual claims) | `dle-hallucination.v1` |

**Hallucination methodology (`dle-hallucination.v1`):** Ratio of factual claims verified as 'unsupported' or 'contradicted' to all evaluated factual claims (excluding non-factual statements). Claims marked 'insufficient' are tracked separately as unverified/abstention-eligible and included only in unsupported_or_insufficient_rate. When total_factual_claims == 0, status is 'not_measured' and hallucination_rate is None (never silently 0.0).

#### Populated reliability diagram bins (`mock_only: true`)

| Bin | Interval | Count | Mean predicted score | Empirical accuracy | Gap |
|---|---|---|---|---|---|
| 2 | [0.2, 0.3] | 1 | 0.2500 | 1.0000 | 0.7500 |
| 4 | [0.4, 0.5] | 1 | 0.4200 | 1.0000 | 0.5800 |
| 5 | [0.5, 0.6] | 1 | 0.5500 | 0.0000 | 0.5500 |
| 6 | [0.6, 0.7] | 1 | 0.6500 | 0.0000 | 0.6500 |
| 7 | [0.7, 0.8] | 2 | 0.7500 | 0.5000 | 0.2500 |
| 8 | [0.8, 0.9] | 2 | 0.8600 | 1.0000 | 0.1400 |
| 9 | [0.9, 1.0] | 2 | 0.9150 | 1.0000 | 0.0850 |

### Human-labeled real-world baseline (HD-6)

| Metric | Status |
|---|---|
| Human-labeled held-out ECE | **Not measured (pending HD-6 human-labeled dataset)** |
| Human-labeled held-out Brier score | **Not measured (pending HD-6 human-labeled dataset)** |
| Human-labeled held-out hallucination rate | **Not measured (pending HD-6 human-labeled dataset)** |
| Installed provider acceptance (OpenAI, Google, Anthropic) | **Not measured (pending HD-6 human-labeled dataset and exact-artifact runs)** |

## Risk management and human oversight

- Human review is mandatory for consequential/high-risk use, material provider
  or model changes, exception acceptance, and release approval.
- Operators must inspect cited source passages, claim statuses, contradiction
  or staleness disclosures, and `governance_score` missing-component explanations
  instead of relying on fluent prose or a single numeric value.
- The system can `finalize`, `abstain`, or `block`; a provider response is not
  released as successful when required trace or usage persistence fails.
- Owner approval for production release requires an Ed25519-signed provider
  matrix bound to the exact installer artifact SHA-256.

## Known limitations and failure modes

- Registered KA outputs explicitly carry `limitations`: named heuristic scores
  and classifications are deterministic heuristics, not calibrated probabilities
  or independent factual proof.
- Incomplete, stale, conflicting, or unretrieved source documents can cause
  abstention or error; retrieval misses remain possible.
- Upstream provider drift, outages, deprecation, pricing changes, and refusal
  behavior occur outside the application boundary.
- Deterministic term-overlap claim checks can miss subtle paraphrases,
  negation flips, or numeric traps; the HD-6 held-out validator requires both
  `negation` and `numeric_trap` coverage categories.
- Prompt injection, connector/tool failures, and trace or ledger persistence
  failures remain active risk surfaces.
- Synthetic CI fixtures prove code execution paths only and cannot substitute
  for human-labeled held-out evaluation or real-world deployment monitoring.

## Material update notices

A new system card regeneration, impact review, and re-evaluation are triggered
before release whenever any of the following changes:

- Provider or model lineup, default model, API contract, or pricing status.
- Prompt, workflow, evaluator, or `dle-confidence.v1` / `dle-hallucination.v1`
  formula version.
- Golden corpus, HD-6 held-out dataset snapshot, or KA manifest version.
- Risk controls, egress boundary, storage schema, or release-gate disposition.

Drift between this file and its source inputs fails CI via
`python scripts/generate_system_card.py --check`.

## Record retention (3-year policy)

To support Colorado ADMTA and enterprise auditability, release owners and
deployers retain immutable copies of the following artifacts for at least
**three (3) years** from generation or final deployment use:

1. Versioned system card snapshots (`docs/evaluation/AI_SYSTEM_CARD.md`).
2. Signed provider quality matrices and bound evaluation evidence reports
   (`docs/evaluation/provider_model_matrix_v1.json`, `reports/evals/`).
3. Calibration and hallucination-rate reports (`reports/evals/calibration.json`)
   and HD-6 held-out dataset SHA-256 manifests (private labeled data stays
   outside the repository).
4. Governed execution causal traces and failure/abstention records in the
   customer-controlled local database.

## Current assurance disposition

- **Release status:** **NO-GO** (`release_ready: false`)
- **Provider matrix (`docs/evaluation/provider_model_matrix_v1.json`):**
  `14` combinations, `13` quarantined,
  `0` with bound evidence files.
- **Stage 4 offline preflight (`reports/evals/stage4-preflight.json`, unmodified):**
  `10/10` passed,
  `measured_scores: 0`,
  `missing_scores: 10`.
- **Scored CI fixture (`reports/evals/stage4-preflight-scored-fixture.json`,
  `mock_only: true`):**
  `10` cases,
  `measured_scores: 10`,
  `missing_scores: 0`.

### Open release blockers

- current-corpus deterministic local results and review are pending
- exact-current-artifact installed OpenAI corpus evaluation not run
- exact-current-artifact installed Google corpus evaluation not run
- exact-current-artifact installed Anthropic corpus evaluation not run
- blinded human acceptance sample not signed
- owner approval not recorded
