# CR-D4 optional import review

Windows source candidate, 2026-12-25. Based on the CR-D3 migration at 93102ccd and the annotation corrections. No installed acceptance or release authorization.

The historical order estimated 19 annotations across eight files. A Python source search at d24273ff18031e4214f4248fe06b9b083985be5b returns 17 literal hits. Fifteen occur on imports in eight core files. Two are examples in the old scanner. No source locations were found for four additional annotations. The same 15 import annotations were present immediately before migration.

CR-D3 removed six annotated inversions. The remaining nine comments in six files now link to seven executed behavioral tests. The ASTs of those six files match the migrated inputs. No runtime changes were made for this review.

## Per-site decisions

| August source location | Candidate comment | Decision and evidence |
|---|---|---|
| core/coordinate_system.py:827 | core/coordinate_system.py:888 | Retain. Live rows and static fallback with a missing graph provider. `tests/unit/test_cr_d4_optional_imports.py::test_octopus_uses_live_rows_or_static_links` |
| core/mcp/mcp_client.py:703 | core/mcp/mcp_client.py:804 | Retain. Local sampling response and typed internal error on missing backend. `tests/unit/test_cr_d4_optional_imports.py::test_mcp_sampling_missing_backend_is_a_typed_error` |
| core/simulation/agentic/simulation_graph.py:14 | archive/core_simulation/agentic/simulation_graph.py:17 | Retain. Archived placeholder has the same result with or without the graph. No claim of graph retrieval. `tests/unit/test_cr_d4_optional_imports.py::test_archived_initializer_never_depends_on_graph_result` |
| core/simulation/layer2_knowledge.py:266 | core/orchestration/layer2_knowledge.py:335 | Retain. A live neighbor is returned when available. Missing storage yields no invented neighbors. `tests/unit/test_cr_d4_optional_imports.py::test_graph_links_do_not_invent_missing_neighbors` |
| core/simulation/refinement_workflow.py:33 | archive/core_simulation/refinement_workflow.py | Removed under CR-D3. The archived constructor explicitly rejects use and identifies the governed workflow. |
| core/simulation/refinement_workflow.py:34 | archive/core_simulation/refinement_workflow.py | Removed under CR-D3. The archived constructor explicitly rejects use and identifies the governed workflow. |
| core/simulation/refinement_workflow.py:37 | archive/core_simulation/refinement_workflow.py | Removed under CR-D3. The archived constructor explicitly rejects use and identifies the governed workflow. |
| core/simulation/simulation_engine.py:46 | archive/core_simulation/simulation_engine.py | Removed under CR-D3. Archived fixtures inject the axis mapper. |
| core/simulation/simulation_engine.py:49 | archive/core_simulation/simulation_engine.py | Removed under CR-D3. Archived fixtures inject the truth engine. |
| core/simulation/simulation_engine.py:52 | archive/core_simulation/simulation_engine.py | Removed under CR-D3. Archived fixtures inject the workflow loader. |
| core/system/frost_service.py:273 | core/system/frost_service.py:292 | Retain. Successful restore and false on a missing backend. `tests/unit/test_cr_d4_optional_imports.py::test_frost_checkpoint_and_rollback_do_not_claim_missing_restore` |
| core/system/frost_service.py:285 | core/system/frost_service.py:306 | Retain. Checkpoint is delegated only while available. A skipped checkpoint emits a diagnostic. `tests/unit/test_cr_d4_optional_imports.py::test_frost_checkpoint_and_rollback_do_not_claim_missing_restore` |
| core/system/persona_construction_service.py:137 | core/system/persona_construction_service.py:156 | Retain. Round trip succeeds and an unavailable cache yields a logged miss. `tests/unit/test_cr_d4_optional_imports.py::test_persona_cache_round_trip_and_unavailable_cache` |
| core/system/persona_construction_service.py:164 | core/system/persona_construction_service.py:185 | Retain. Unavailable storage logs a skip without reusing a stale writer. `tests/unit/test_cr_d4_optional_imports.py::test_persona_cache_round_trip_and_unavailable_cache` |
| core/system/persona_construction_service.py:196 | core/system/persona_construction_service.py:225 | Retain. Invalid or absent dynamic construction leaves the dynamic flag unset. `tests/unit/test_cr_d4_optional_imports.py::test_persona_seed_rejects_invalid_or_missing_dsqp` |

## Reproduction

Run these checks in the isolated Windows test environment with synthetic credentials and offline providers.

~~~bash
python scripts/find_core_backend_inversions.py
python -m pytest tests/unit/test_cr_d4_optional_imports.py tests/unit/test_coordinate_system_contracts.py tests/unit/test_knowledge_expert_schema_contracts.py tests/unit/test_optional_imports_fail_loudly.py --no-cov -q --tb=short -rE
grep -rn "inversion:ok" --include="*.py" . | grep -vE "inversion:ok \(see tests?/" | wc -l
test -f reports/remediation/D4_SUPPRESSIONS.md
~~~

The AST and token scanner counted 20 imports across core and the simulation archive. Nine annotations had named references, zero were invalid, and 11 imports carried no suppression. Those unmarked imports remain visible in the scanner output. Reference resolution alone cannot prove behavior. The bundled MSYS grep failed to initialize on this host. The Windows equivalent used git grep --no-index over *.py followed by the same exclusion expression in Python. It found nine hits and zero unlinked hits. The report existence check passed.

All 33 tests passed, including seven adapter cases and two scanner cases, with zero skips, failures or errors. Tests use local stand-ins and missing-module cases. They do not certify the integrity or availability of an external service.

## Candidate file digests

Normalized UTF-8 with LF endings.

| Source | SHA-256 |
|---|---|
| core/coordinate_system.py | 44957845b95e9df341609cb4dd14d5f4f6fd85754f75893636e611425f4ed2af |
| core/mcp/mcp_client.py | 8eb700bbbb9abc813c75df9cdb9c18764c33482f6c462d1fa65198ffb3d0947a |
| core/orchestration/layer2_knowledge.py | 23be0dc47262771be54ea887b57a5262dc018160ec1ad5e2a0056744b70a14e4 |
| archive/core_simulation/agentic/simulation_graph.py | ca69be6a4c5ad567a67cda03a43cf2b1cf8e3e96e4ffc173202fd6ae2e65311d |
| core/system/frost_service.py | 2f6b6774ecd1280ce7e5a9e04af319c7e202d7d0c436c04cc81238d172660790 |
| core/system/persona_construction_service.py | 17d4498400873175cdeb43b19322e99ccae2c2c64a4d83657c201efabb7a2aa8 |
| scripts/find_core_backend_inversions.py | 5727236c2c19ea68bdeecbc1595cde6d663dffdb3cd51816017f79e7a205bc9a |
| tests/unit/test_cr_d4_optional_imports.py | 1e74be911d69a1f2e53d123dbdd7a0397cbc29f8a4b97df0d58f90f664f2287f |
