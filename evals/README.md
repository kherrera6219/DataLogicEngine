# Evaluating DataLogicEngine without a provider account

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-08-016 |
| Title | Offline evaluation harness guide |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Evaluation engineers, release reviewers, and maintainers |

This directory contains the Stage 4.1 preflight for the [repository-authored corpus](../docs/evaluation/golden_corpus_v1.json). It tests the decisions made around a controlled answer. It cannot measure the quality of a hosted model or authorize distribution.

## Run from a clean checkout

Use the locked Python 3.11 test environment from the repository root.

```powershell
python -m pytest tests/evaluation evals --no-cov -q --tb=short -rE
python -m evals
```

The first command checks the test apparatus and known regressions. The second runs the complete corpus and writes `reports/evals/stage4-preflight.json`. Check the exit code. Zero means every case and synthetic release control matched its expectations. A mismatch returns 1 and the report names the failed checks. A process error can leave an older report in place. Verify its commit, tree and file digests before using it.

Use the [private dataset tools](datasets/README.md) for human-labeled cases. They never consume this preflight as ground truth.

### Windows provenance checks

The runner checks Git before and after the offline cases. On Windows, restoring the process environment can drop empty Git settings. The runner passes the restored settings to Git explicitly. If either check fails, keep the previous report separate and investigate the failing command. Do not remove a Git setting to make an evidence check pass.

Two checked-in preflight reports exist under `reports/evals/` for distinct revisions:

- [`reports/evals/stage4-preflight.json`](../reports/evals/stage4-preflight.json) is the default output path written by `python -m evals`. The checked-in copy records commit `5b1e55e42a90fe04472923a87883feb2cfaab3ad` (Git tree `7c4658b2e8481da93a51376e3cc6138391ab695d`, 11 file digests, 10/10 passed) from before `evals/test_git_provenance.py` was added. Running `python -m evals` overwrites this path with the current checkout's output.
- [`reports/evals/cr-f1-preflight-c86fbb3d.json`](../reports/evals/cr-f1-preflight-c86fbb3d.json) is the preserved December 30 CR-F1 snapshot recorded at commit `c86fbb3dd997607be7d506d620d044ba0900db11` (Git tree `a086cc9166f7f7c5701ca6f7f6f6a1382dbd9b74`, 12 file digests including `evals/test_git_provenance.py`, 10/10 passed).

Recompute the recorded digests on each respective revision after replacing CRLF with LF. Always generate a fresh report when qualifying later revisions.

## What the report measures

- The mock reads the first retrieved passage from the actual provider prompt. Without evidence it returns a fixed unsupported claim. The adapter never receives the expected answer. Routing tier, personas, source lookup and persistence use controlled test doubles. No provider credentials are needed.
- Admission, retrieval filtering, evidence validation, knowledge algorithm receipts, convergence and release decisions use the governed execution path. Per-case results include claims, source hashes, final-answer citation spans, uncertainty disclosures and required trace stages. The graph case verifies an authorized ingestion record in an in-memory SQLite database and uses a local graph query fixture. It checks that the exact edge reaches the prompt. Live Neo4j and a model's dependence on that edge remain untested.
- A trace readback compares an in-memory snapshot with the result. Usage checks count records. The desktop database, installed providers, independent human review and paid comparisons require separate qualification.
- A missing governance score stays null. The summary reports measured and missing counts. Uncertainty here describes language in the answer. These counts do not measure calibration or the accuracy of a model.

## Check the production decision

```powershell
python -m scripts.verify_provider_evidence
```

The [production installer workflow](../.github/workflows/release-installer-signing.yml) runs this command after building the unsigned installer and before uploading it for signing. It writes `reports/provider_evidence_release.json` and exits nonzero when evidence is incomplete. An unsigned candidate can still be built for qualification. Release ownership, distribution authority, signing and update trust remain separate decisions.

The [matrix](../docs/evaluation/provider_model_matrix_v1.json) must cover each model in the [manifest](../config/provider_manifest.v1.json) once for governed answers, plus the deterministic local control. The [validator](../backend/evaluation/release.py) requires no open blockers, approved rows, and an owner signature over the complete matrix with `owner_signature` omitted. The signature uses Ed25519 over the UTF-8 encoding of Python's sorted, compact JSON with ASCII escapes. The protected workflow configuration must supply the trusted public key as hex in `DLE_EVALUATION_OWNER_PUBLIC_KEY`. The evaluation code creates no production keys or approvals.

Each signed row includes a relative report path directly under `reports/evals/` and a SHA-256 digest of the exact report bytes. Reports must identify the same provider, model, workflow, corpus revision, product and matrix. They bind the normalized LF corpus and manifest hashes and the exact pre-signing installer bytes. A rebuild with different bytes requires new evidence. Preserve the evaluated artifact for review. A future promotion process must demonstrate this identity before signing can succeed.

The v1 report format requires the installed configuration, version 1 of the prompt, workflow and evaluator, a named blinded review and its sample IDs, per-case numerator and denominator counts, and the approved baseline. The validator recomputes the [system card](../docs/evaluation/AI_SYSTEM_CARD.md) thresholds, including the ceiling on unsupported claims and the maximum adverse regression of 0.02. Reviewers must verify the labels and the underlying runs. The signature binds the reviewed data and cannot establish its accuracy.

[Fixture controls](release_fixtures.py) use a disposable key and dummy installer bytes under a temporary directory. See `provider_evidence.cases` for the observed decisions. The separate `matrix_release_ready` field describes the checked-in evidence in the offline environment. Test success supplies no production approval.

## Algorithm usage evidence

The [observations](../reports/evals/algorithm_observations.json) and
[usage matrix](../reports/evals/algorithm_matrix.json) refer to the
[measured source](https://github.com/kherrera6219/DataLogicEngine/commit/c2176c76fd83ec4877f9aad323046bb9ed268b7d).
The recorded workflows exercised 36 algorithms in the default path and
175 conditionally. Two were disabled. These are execution classifications.
Attribution of an improvement to a particular algorithm requires a matched
comparison.

The verifier checks 248 source and test digests. After a measured input
changes, capture again in an isolated Windows test checkout at the exact
source revision. Preserve the earlier revision in Git. Do not copy a hash
from the new source into an old report.

```powershell
$revision = git rev-parse HEAD
python scripts/verify_ka_runtime_authority.py --capture-usage $revision --evidence reports/evals/algorithm_observations.json
python scripts/verify_ka_runtime_authority.py --evidence reports/evals/algorithm_matrix.json
python scripts/verify_ka_runtime_authority.py --no-write
```

Stop on any nonzero exit. Run the [CR-D5 checks](../docs/compliance/REMEDIATION_PLAN.md)
before accepting a refresh. Review changes to classifications separately
from differences in timing, trace identifiers or source digests.
