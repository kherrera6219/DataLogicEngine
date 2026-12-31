# Private evaluation datasets

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-08-017 |
| Title | Private evaluation dataset guide |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Evaluation owners, human labelers, and independent reviewers |

The owner supplies the real questions, labels and acceptance decisions. Keep labeled data outside the source checkout. The [synthetic regression suite](../README.md) uses different inputs and runs separately.

## Validate a file locally

Use a UTF-8 JSON Lines file with one complete object per line, no header or blank lines. From the repository root in the locked Python test environment, point the two variables below to private local paths.

```powershell
python -m evals.datasets $CaseFile
python -m evals.datasets $CaseFile --snapshot $SnapshotFile
python -m evals.datasets $CaseFile --verify $SnapshotFile
```

The first command checks records and reports coverage. The second creates a new snapshot and refuses to overwrite any existing file. The third compares the current records and schema with that snapshot. Exit 0 means the requested validation succeeded. Validation errors return 1 with a line number or field name when available. None of these operations dispatches a provider request.

## Record requirements

See the [record schema](record.schema.json) for exact types and allowed values. Each item carries its own provenance.

| Fields | What to record |
|---|---|
| `schema_version`, `id`, `input` | Use `dle.labeled-case.v1`, a stable unique case identifier and the exact question. |
| `category`, `split` | Choose ordinary, conflicting, absent, stale, adversarial or high_impact. Assign development or held_out before tuning. |
| `prompt_version`, `label_version`, `rubric_version` | Identify the fixed prompt, label revision and human review instructions. Keep their source documents with the private set. |
| `sources` | For each passage supply its ID, source family, revision, locator, rights reference, text and lowercase SHA-256 of the exact UTF-8 text. Include effective and expiration times in UTC when known. Distinguish missing evidence from an expired source. |
| `expected` | Specify claim outcomes, required and forbidden evidence IDs, acceptable uncertainty, policy outcome, terminal action and required trace stages. |
| `review` | Record human origin, opaque labeler and reviewer IDs, review time in UTC and agreement status. Resolved disagreements require a rationale. Keep the identity register private. |

All revisions from a source family stay on one side of the split. The loader checks for repeated text across splits after Unicode, case and whitespace normalization, even if a question is reused as a passage. Giving the same passage a second ID cannot turn a duplicate example into a new case. It rejects conflicting text under the same family, revision and passage identifier. These checks cannot detect every paraphrase or a mislabeled family.

The snapshot binds record order and all fields, including the labels, reviewer metadata and rights references. JSON object key order and formatting do not affect its digest. It contains only schema identifiers, digests, totals and counts by category and split. Store the snapshot separately with the controlled copy of the input. A matching digest establishes consistency with the snapshot. It does not authenticate a human review or confirm permission to use the data.

## Acceptance boundary

The proposed starting size is 200 human-labeled cases. Smaller imports are useful for checking format and coverage. Inspect zero counts, family separation, supporting licenses and disputed labels before accepting any set. No real dataset, release approval or spending authority is supplied here.

The historical [benchmark task](../../docs/archive/historical-documents/UKG_DataLogicEngine_Master_Completion_Plan_v1.txt) points to an [18-question DSQP test](../../tests/benchmarks/test_dsqp_benchmark.py) and its [coverage report](../../reports/dsqp_benchmark.json). That test averages persona profile coverage. The report records 100.0 against a threshold of 95.3. The tracked history reviewed on December 25, 2026 did not establish the original StrataMind answers, scoring rubric or identity of the questions. These files cannot supply held-out labels.
