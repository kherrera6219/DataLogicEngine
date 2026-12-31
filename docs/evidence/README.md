# Evidence index

| Field | Value |
|---|---|
| Document ID | DLE-90-001 |
| Title | Evidence index |
| Document version | v1.1.1 |
| Last updated | 2026-12-27 |
| Status | Reference |
| Audience | Reviewers and maintainers |
| Owner | Quality Engineering |

Start with the [release decision](../RELEASE_READINESS_RECORD.md). Match the source revision, build and artifact hash to the evidence for the specific run.

| Question | Reference |
|---|---|
| What did the PR90 review find? | [Full report](../../reports/production-readiness/2026/pr90/README.md) · [Original PDF](../../reports/production-readiness/2026/pr90/Production-readiness-review.pdf) · [Current status by finding](../../reports/production-readiness/2026/pr90/Remediation-status-4.6.0.csv) |
| What did the 4.6.0 checks establish? | [Source verification](../../reports/production-readiness/2026/pr90/Verification-4.6.0.json) and [unsigned installer comparison](../../reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json). The [remaining tasks](../../TODO.md#pr90-follow-up) include installed qualification. |
| Which tests cover a requirement? | [Requirements traceability](../REQUIREMENTS_TRACEABILITY.md) |
| Which checks ran and what remains open? | [Verification and validation](../VERIFICATION_VALIDATION_REPORT.md) |
| What did the AI evaluation measure? | [System card](../evaluation/AI_SYSTEM_CARD.md) |
| Why did a saved run abstain? | [Compare decisions](../atlas/README.md#compare-three-decisions) against the [test inputs](../evaluation/golden_corpus_v1.json) and [observations](../../reports/evals/stage4-preflight.json). |
| What did the Stage 4 installation verify? | Compare the [file inventory result](../../HANDOFF.md#windows-installation-evidence) with the [build identity](../generated/PRODUCTION_CONTRACT_INDEX.md#product-and-installer) and [open gates](../RELEASE_READINESS_RECORD.md#current-decision). |
| Where are the original results? | [Production readiness](../../reports/production-readiness/2026/), [remediation](../../reports/remediation/) and [evaluation](../../reports/evals/) |

Generated reports stay under `reports/`. Use their recorded scope and date when assessing a claim.

[Handbook](../HANDBOOK.md) | [Master Index](../MASTER_INDEX.md)
