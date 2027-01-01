"""Generate docs/evaluation/AI_SYSTEM_CARD.md deterministically from code and evidence.

Satisfies CR-F5 and Colorado ADMTA (effective 2027-01-01) developer documentation
duties alongside ISO/IEC 42001 A.8.2 and NIST AI RMF MAP 3.4 posture.

Usage:
    python scripts/generate_system_card.py --write
    python scripts/generate_system_card.py --check
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]


def _import_code_constants() -> tuple[Any, str, dict[str, float], Any, str, str, str]:
    """Import repository metadata constants after ensuring repo root is on sys.path."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from backend.evaluation.release import THRESHOLDS
    from backend.governed_execution.quality import (
        GOVERNANCE_SCORE_FORMULA_VERSION,
        GOVERNANCE_SCORE_WEIGHTS,
    )
    from backend.llm_gateway.provider_manifest import PROVIDERS
    from backend.product_version import PRODUCT_VERSION
    from backend.truth_engine.truth_memory.metrics import (
        HALLUCINATION_METHODOLOGY,
        HALLUCINATION_METHODOLOGY_VERSION,
    )

    return (
        THRESHOLDS,
        GOVERNANCE_SCORE_FORMULA_VERSION,
        GOVERNANCE_SCORE_WEIGHTS,
        PROVIDERS,
        PRODUCT_VERSION,
        HALLUCINATION_METHODOLOGY,
        HALLUCINATION_METHODOLOGY_VERSION,
    )


SYSTEM_CARD_PATH = ROOT / "docs" / "evaluation" / "AI_SYSTEM_CARD.md"
KA_REGISTRY_PATH = ROOT / "docs" / "spec-exports" / "ka_registry_213.yaml"
OBSERVATIONS_PATH = ROOT / "reports" / "evals" / "algorithm_observations.json"
CALIBRATION_PATH = ROOT / "reports" / "evals" / "calibration.json"
MATRIX_PATH = ROOT / "docs" / "evaluation" / "provider_model_matrix_v1.json"
CORPUS_PATH = ROOT / "docs" / "evaluation" / "golden_corpus_v1.json"
STAGE4_PREFLIGHT_PATH = ROOT / "reports" / "evals" / "stage4-preflight.json"
SCORED_FIXTURE_PATH = (
    ROOT / "reports" / "evals" / "stage4-preflight-scored-fixture.json"
)
REGISTER_DOC_VERSION = "v1.5.10"
REGISTER_LAST_UPDATED = "2026-12-31"
REGISTER_LAST_REVIEWED = "2026-12-19"


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected JSON object")
    return data


def _load_yaml(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: expected YAML mapping")
    return data


def _format_provider_table(providers: Any) -> str:
    rows = [
        "| Provider | Supported default model | Other selectable models | API contract | Reasoning default |",
        "|---|---|---|---|---|",
    ]
    for provider in providers:
        others = [m.id for m in provider.models if m.id != provider.default_model]
        others_text = ", ".join(f"`{mid}`" for mid in others) if others else "none"
        efforts = [
            f"{m.id}: `{m.reasoning_effort}`"
            for m in provider.models
            if m.reasoning_effort is not None
        ]
        reasoning_text = ", ".join(efforts) if efforts else "Provider-managed"
        rows.append(
            f"| {provider.label} | `{provider.default_model}` | {others_text} | "
            f"`{provider.request_api}` | {reasoning_text} |"
        )
    return "\n".join(rows)


def _format_calibration_section(
    calibration: dict[str, Any],
    *,
    methodology_version: str,
    methodology: str,
) -> str:
    mock_only = bool(calibration.get("mock_only", True))
    human_baseline = bool(calibration.get("human_labeled_baseline", False))
    dataset_kind = str(calibration.get("dataset_kind", "unknown"))
    label_tag = (
        "Synthetic CI fixture (`mock_only: true`, NOT human-labeled accuracy)"
        if mock_only or not human_baseline
        else "Human-labeled held-out dataset"
    )
    hallucination = calibration.get("hallucination") or {}
    h_status = hallucination.get("status", "not_measured")
    h_rate = hallucination.get("hallucination_rate")
    h_rate_text = (
        f"`{h_rate:.6f}` ({hallucination.get('hallucinated_claim_count', 0)}/"
        f"{hallucination.get('total_factual_claims', 0)} factual claims)"
        if h_status == "measured" and isinstance(h_rate, (int, float))
        else "`Not measured`"
    )
    h_unverified = hallucination.get("unsupported_or_insufficient_rate")
    h_unverified_text = (
        f"`{h_unverified:.6f}` ({hallucination.get('non_supported_claim_count', 0)}/"
        f"{hallucination.get('total_factual_claims', 0)} factual claims)"
        if h_status == "measured" and isinstance(h_unverified, (int, float))
        else "`Not measured`"
    )
    non_empty_bins = [
        b for b in calibration.get("bins", []) if int(b.get("count", 0)) > 0
    ]
    bin_rows = [
        "| Bin | Interval | Count | Mean predicted score | Empirical accuracy | Gap |",
        "|---|---|---|---|---|---|",
    ]
    for b in non_empty_bins:
        bin_rows.append(
            f"| {b['bin_index']} | [{b['lower']:.1f}, {b['upper']:.1f}] | "
            f"{b['count']} | {b['mean_confidence']:.4f} | {b['accuracy']:.4f} | "
            f"{b['calibration_gap']:.4f} |"
        )
    bin_table = "\n".join(bin_rows) if non_empty_bins else "No populated bins."

    return f"""## Calibration and hallucination measurements

### Synthetic CI fixture metrics (CR-F3 / CR-F4)

> **Evidence boundary:** The metrics below are computed from `{calibration.get("source_dataset", "ci_fixture_v1.json")}`
> (`dataset_kind`: `{dataset_kind}`, `mock_only`: `{str(mock_only).lower()}`,
> `human_labeled_baseline`: `{str(human_baseline).lower()}`). They verify the
> measurement pipeline deterministically and **must not** be cited as real-world
> or human-labeled model performance.

| Metric | Value | Source / methodology |
|---|---|---|
| Dataset classification | {label_tag} | `reports/evals/calibration.json` |
| Sample count | `{calibration.get("sample_count", 0)}` | `{dataset_kind}` |
| Expected Calibration Error (ECE) | `{calibration.get("ece", 0.0):.6f}` | `evals/calibration.py` (`{calibration.get("num_bins", 10)}` equal-width bins) |
| Brier score | `{calibration.get("brier", 0.0):.6f}` | `evals/calibration.py` |
| Mean predicted score | `{calibration.get("mean_predicted_score", 0.0):.6f}` | `evals/calibration.py` |
| Empirical accuracy | `{calibration.get("empirical_accuracy", 0.0):.6f}` | `evals/calibration.py` |
| Hallucination rate | {h_rate_text} | `{methodology_version}` |
| Unsupported or insufficient claim rate | {h_unverified_text} | `{methodology_version}` |

**Hallucination methodology (`{methodology_version}`):** {methodology}

#### Populated reliability diagram bins (`mock_only: {str(mock_only).lower()}`)

{bin_table}

### Human-labeled real-world baseline (HD-6)

| Metric | Status |
|---|---|
| Human-labeled held-out ECE | **Not measured (pending HD-6 human-labeled dataset)** |
| Human-labeled held-out Brier score | **Not measured (pending HD-6 human-labeled dataset)** |
| Human-labeled held-out hallucination rate | **Not measured (pending HD-6 human-labeled dataset)** |
| Installed provider acceptance (OpenAI, Google, Anthropic) | **Not measured (pending HD-6 human-labeled dataset and exact-artifact runs)** |"""


def render_system_card(root: Path = ROOT) -> str:
    """Render the complete AI system card markdown deterministically."""
    (
        thresholds,
        formula_version,
        score_weights,
        providers,
        product_version,
        hallucination_methodology,
        hallucination_methodology_version,
    ) = _import_code_constants()
    registry = _load_yaml(root / KA_REGISTRY_PATH.relative_to(ROOT))
    observations = _load_json(root / OBSERVATIONS_PATH.relative_to(ROOT))
    calibration = _load_json(root / CALIBRATION_PATH.relative_to(ROOT))
    matrix = _load_json(root / MATRIX_PATH.relative_to(ROOT))
    corpus = _load_json(root / CORPUS_PATH.relative_to(ROOT))
    stage4 = _load_json(root / STAGE4_PREFLIGHT_PATH.relative_to(ROOT))
    scored_fixture = _load_json(root / SCORED_FIXTURE_PATH.relative_to(ROOT))

    algorithms = registry["algorithms"]
    cap_count = len(algorithms)
    enabled_count = sum(1 for a in algorithms if a.get("production_enabled"))
    disabled = [a for a in algorithms if not a.get("production_enabled")]
    disabled_ids = ", ".join(f"`{a['id']}`" for a in disabled) or "none"
    class_counts = Counter(str(a.get("classification", "unknown")) for a in algorithms)
    effect_counts = Counter(
        str(a.get("contract", {}).get("effect_class", "unknown")) for a in algorithms
    )

    obs_rows = observations.get("rows", [])
    obs_semantic = sum(1 for r in obs_rows if r.get("semantic"))
    obs_conditional = sum(1 for r in obs_rows if r.get("conditional"))
    obs_default = sum(1 for r in obs_rows if r.get("default"))
    obs_passed = len(observations.get("passed", []))
    obs_revision = str(observations.get("revision", "unknown"))

    combos = matrix.get("combinations", [])
    quarantined_count = sum(1 for r in combos if r.get("quarantined"))
    evidence_present = sum(1 for r in combos if r.get("evidence") is not None)
    release_ready = bool(matrix.get("release_ready", False))
    blockers = matrix.get("blockers", [])
    blocker_lines = "\n".join(f"- {item}" for item in blockers) or "- None"

    corpus_cases = corpus.get("cases", [])
    corpus_cats = sorted({str(c["category"]) for c in corpus_cases})

    stage4_summary = stage4.get("summary", {})
    scored_summary = scored_fixture.get("summary", {})

    weights_lines = "\n".join(
        f"| `{name}` | `{weight:.2f}` |" for name, weight in score_weights.items()
    )
    thresholds_lines = "\n".join(
        f"| `{name}` | `{'<= ' if name == 'unsupported_claims' else '>= '}{val}` |"
        for name, val in thresholds.items()
    )
    class_lines = "\n".join(
        f"| `{cls}` | `{count}` |" for cls, count in sorted(class_counts.items())
    )
    effect_lines = "\n".join(
        f"| `{eff}` | `{count}` |" for eff, count in sorted(effect_counts.items())
    )
    provider_table = _format_provider_table(providers)
    calibration_section = _format_calibration_section(
        calibration,
        methodology_version=hallucination_methodology_version,
        methodology=hallucination_methodology,
    )
    disposition_label = "GO" if release_ready else "NO-GO"
    assurance_status = "approved" if release_ready else "release_blocked"

    return (
        f"""# DataLogicEngine AI system card

<!-- Generated deterministically by scripts/generate_system_card.py. Do not edit by hand. -->

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-003 |
| Title | AI system card and evaluation report |
| Document version | {REGISTER_DOC_VERSION} |
| Last updated | {REGISTER_LAST_UPDATED} |
| Product version | {product_version} |
| Status | In Review |
| Assurance status | {assurance_status} |
| Audience | Users, evaluators, AI assurance reviewers, risk reviewers, and release authority |
| Owner | AI Assurance |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Generated from code, `ka_registry_213.yaml`, `algorithm_observations.json`, `calibration.json`, and `provider_model_matrix_v1.json` |
| Confidentiality | Public |
| Last reviewed | {REGISTER_LAST_REVIEWED} |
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
`{registry["manifest_version"]}`) and `reports/evals/algorithm_observations.json`
(captured at commit `{obs_revision}`).

| Inventory metric | Value |
|---|---|
| Total registered capabilities | `{cap_count}` |
| Production-enabled capabilities | `{enabled_count}` |
| Disabled / reserved capabilities | `{len(disabled)}` ({disabled_ids}) |
| Semantic observations recorded | `{obs_semantic}` / `{enabled_count}` |
| Conditional observations recorded | `{obs_conditional}` / `{enabled_count}` |
| Default observations recorded | `{obs_default}` / `{enabled_count}` |
| Passed verification test IDs in snapshot | `{obs_passed}` |

### Capability classifications

| Classification | Count |
|---|---|
{class_lines}

### Effect classes

| Effect class | Count |
|---|---|
{effect_lines}

Disabled entries ({disabled_ids}) remain explicitly non-production and carry
zero recorded runtime observations rather than fabricated success states.

## Providers, models, cost, and quota controls

The provider manifest is the only production model allowlist. It declares
OpenAI, Google, and Anthropic adapters; unknown providers and undeclared models
fail closed. Each request binds to one selected provider/model and does not
silently switch providers.

{provider_table}

Server-owned per-request, session, daily, and monthly call/token ceilings apply.
Cost is only an estimate from dated, owner-reviewed model pricing. Missing,
stale, malformed, or unmatched pricing is reported as `unknown`, never zero.

## Evaluation method

The synthetic golden corpus (`docs/evaluation/golden_corpus_v1.json`, version
`{corpus["corpus_version"]}`, `{len(corpus_cases)}` cases) covers:
{", ".join(f"`{cat}`" for cat in corpus_cats)}.

The displayed `{formula_version}` number (`governance_score`) is
weighted evidence-support coverage — **not** a calibrated probability of
correctness. Missing any required component yields `status: "not_measured"` and
`value: null`.

| Governance component | Weight |
|---|---|
{weights_lines}

### Release thresholds (`backend/evaluation/release.py`)

| Metric | Threshold |
|---|---|
{thresholds_lines}

{calibration_section}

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

- **Release status:** **{disposition_label}** (`release_ready: {str(release_ready).lower()}`)
- **Provider matrix (`docs/evaluation/provider_model_matrix_v1.json`):**
  `{len(combos)}` combinations, `{quarantined_count}` quarantined,
  `{evidence_present}` with bound evidence files.
- **Stage 4 offline preflight (`reports/evals/stage4-preflight.json`, unmodified):**
  `{stage4_summary.get("passed", 0)}/{stage4_summary.get("total", 0)}` passed,
  `measured_scores: {stage4_summary.get("measured_scores", 0)}`,
  `missing_scores: {stage4_summary.get("missing_scores", 0)}`.
- **Scored CI fixture (`reports/evals/stage4-preflight-scored-fixture.json`,
  `mock_only: {str(bool(scored_fixture.get("mock_only", True))).lower()}`):**
  `{scored_summary.get("total", 0)}` cases,
  `measured_scores: {scored_summary.get("measured_scores", 0)}`,
  `missing_scores: {scored_summary.get("missing_scores", 0)}`.

### Open release blockers

{blocker_lines}
"""
    ).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="Write the system card")
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify AI_SYSTEM_CARD.md matches generated output (exit 1 on drift)",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=SYSTEM_CARD_PATH,
        help="Override target markdown path (defaults to docs/evaluation/AI_SYSTEM_CARD.md)",
    )
    args = parser.parse_args(argv)

    expected = render_system_card(ROOT)
    target: Path = args.out

    if args.check:
        if not target.is_file():
            print(f"System card missing: {target}", file=sys.stderr)
            return 1
        actual = target.read_text(encoding="utf-8").replace("\r\n", "\n")
        if actual != expected:
            print(
                f"System card drift detected at {target}. "
                "Run: python scripts/generate_system_card.py --write",
                file=sys.stderr,
            )
            return 1
        print(f"System card is current: {target}")
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(expected, encoding="utf-8", newline="\n")
    print(f"System card written: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
