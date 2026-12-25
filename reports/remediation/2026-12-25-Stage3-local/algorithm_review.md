# Stage 3.4 algorithm verification

Windows source tests on 2026-12-25 against 600e9ef5f2c8164ea477b86640e4ad043540bdd5. The test-only observer and CR-D5 verifier were applied to an isolated Git archive. This is a source review. Installed acceptance, production receipts, performance qualification and comparative answer quality remain open.

## What ran

All 537 observation cases passed. The manifest generator, runtime authority and selector DAG checks passed. The four dedicated CR-D5 tests ran and passed with nine unrelated tests deselected. The combined manifest, integrity, selector and CP19-K gate passed all 33 tests. The two exit-gate pytest suites had zero failures, skips and errors.

| Sample | Distinct successful IDs | Proposals in selected examples | Controller effects | Over budget |
|---|---:|---:|---:|---:|
| Direct CP19-K semantic call | 211 | 0 | 0 | 0 |
| CP19-K owning workflow | 211 | 57 | 0 | 0 |
| Standard governed sample | 36 | 3 | 0 | 0 |

The rows overlap. The 36 standard executions are a subset of the 211 owner executions. The classification assigns precedence to the standard sample, yielding 36 live-default, 175 conditional and two disabled. No entries fell into selector-reachable alone, implemented-untested or unavailable. Explicit evaluation fixtures selected 212 IDs. KA-Master is evaluation-reachable but production disabled. KA-033 is reserved and denied. Neither received production execution credit.

The STANDARD request in tests/governed_execution/test_orchestrator.py::test_l10_redacts_pii_without_returning_sensitive_trace_data supplied no algorithm IDs. The orchestration selected 31 IDs explicitly and added 5 dependencies. The provider, retrieval and DMRF, DSQP and TruthCore collaborators were test doubles. This single observation establishes execution on that path only. Absence says nothing about other requests. Other synthetic governed cases were included as checks but never counted as the standard example.

For each selected example, the observer joined the valid plan to the executor and its terminal event, then matched the run, ID, workflow and trace of a successful controller call. A proposal or a selector result alone receives no execution credit. 31 owner observations came from shared setup or another case in the same owner module. The matrix preserves the actual originating case alongside the separately passed named case. Durations are single controller measurements in milliseconds. They exclude the rest of the plan and do not establish a latency percentile.

57 effect-oriented entries have named review tests. A proposal, a local receipt, an asserted non-mutation and a committed production operation have different meanings. The committed-effect field remains unverified throughout. In 32 paired contradiction cases, the registered owner drove KA-026 and KA-1042 in both input orders. The test checks zero corrections applied, the dependency consumed, and propagation to the affected path only. This proves a bounded source behavior. It does not quantify a general accuracy gain.

## Evidence files

- algorithm_observations.json contains the measurement revision, LF-normalized source hashes, successful node IDs and representative traces.
- algorithm_matrix.json contains the internal verification result, usage rows and catalog checksums. Catalog checksums reflect the archived bytes. Checkout line-ending settings can change these checksums.
- algorithm_effects.csv provides one row per canonical ID. The assertion column lists top-level checks in the named passing effect test, or the owner test when no separate effect check exists. A blank can mean assertions were delegated to a helper. These expressions describe test expectations, not observed production payloads.
- algorithm_review.csv reconciles all 220 historical sites plus one newly long function. Each row describes the review focus, source location, and disposition. A review flag alone neither demonstrates a defect nor closes the safety investigation.

## Inventory reconciliation

| Tree | Python files | Functions over 200 lines | Broad handlers with a direct constant return | Suppression comments |
|---|---:|---:|---:|---:|
| December 21 comparison | 688 | 28 | 109 | 83 |
| Tested revision | 688 | 29 | 108 | 82 |
| Isolated CR-D3 and CR-D4 candidate | 659 | 25 | 108 | 75 |

The comparison used cbeb96733a508707de3b95056a9812141090e0dc against docs/audits/DataLogicEngine_Review_Inventory_2026-12-21.md. The totals agree. One listed provider suppression at orchestrator.py line 2234 matched the provider boundary at comparison line 2251. That marker is absent in the tested revision. The estimate_cost_usd exception handlers now catch specific error classes. The new long function is generate_persona_answers. Extraction remains deferred under CU-3.

The scan covered Python files under backend and core plus app.py and models.py. Function size uses the inclusive AST span of synchronous or asynchronous definitions. Fallbacks are direct return statements with a constant inside a handler for Exception. Markers are Python comment tokens containing noqa, type: ignore or inversion:ok. The candidate excludes the archived tree. Four long functions moved out of scope, six marked imports were removed, and one marker remains in archived code. The D4 report evaluates that extra marker. The candidate counts describe a separate disposable copy and do not assert migration approval or completion.

Three handlers in backend/truth_engine/confidence_calculator.py still return 0.5 under a broad exception. The review flags those results because a caller could confuse an error with a measured score. No behavior was changed in this inventory.

## Reproduce the matrix

Use a disposable Windows checkout with the matching runtime and named test sources, synthetic credentials, temporary stores, no active data services and no provider traffic. Use the full revision of the measured source for a new capture. The capture validates test outcomes before writing. The normal verifier only reads the saved observations. The checked digests bind direct inputs and test files, without claiming transitive dependency or installed build identity.

~~~powershell
python scripts/verify_ka_runtime_authority.py --capture-usage 600e9ef5f2c8164ea477b86640e4ad043540bdd5 --evidence reports/remediation/2026-12-25-Stage3-local/algorithm_observations.json
python scripts/verify_ka_runtime_authority.py --evidence reports/remediation/2026-12-25-Stage3-local/algorithm_matrix.json
python scripts/build_ka_runtime_manifest.py --check
python scripts/verify_ka_runtime_authority.py --no-write
python scripts/verify_ka_selector_dag.py --no-write
python -m pytest tests/knowledge_algorithms/test_phase18_runtime_manifest.py -k cr_d5 --no-cov -q --tb=short -rE
python -m pytest tests/knowledge_algorithms/test_phase18_runtime_manifest.py tests/unit/test_ka_manifest_integrity.py tests/knowledge_algorithms/test_phase19_cp19c_selector_dag.py tests/knowledge_algorithms/test_phase19_cp19k_qualification.py --no-cov -q --tb=short -rE
~~~

Fresh captures use new run, plan and trace identifiers and timings. Compare coverage, ordered states, outcomes and budget checks instead of expecting identical bytes.
