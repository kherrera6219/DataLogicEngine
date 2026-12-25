# DataLogicEngine 4.5.0 · Local Windows baseline

**Stage 0 remains open. Release remains blocked.** This CR-A0 capture uses the working files Kevin selected on December 24, 2026. Both full runs use the source before the separately approved repair. The post-fix results below apply only to that repair. The November baseline remains in the parent directory. No commits, publication, settings or installation changes were made.

| Check | Local result | Interpretation |
| --- | --- | --- |
| Windows collection | 4,101 cases, strict markers, exit 0 | Matches the reviewed CI count and exceeds the 3,126 floor. |
| Full Windows run | 4053 passed / 29 failed / 0 error / 19 skipped | Diagnostic test environment. Every outcome is in windows_cases.csv. |
| Focused runtime run | 4 passed / 1 failed / 0 error / 0 skipped | Two application factory tests, gateway trace, orchestration and connector startup. |
| Path containment after repair | 55 focused tests passed | Both changed files passed lint and format checks. The mypy gate passed. |
| Frontend | 576 passed in 103 files | TypeScript and ESLint also exited 0. Offline npm install with lifecycle scripts disabled. |
| Python type check | 627 files, zero issues | Repository mypy baseline also reports zero errors. |
| Python lint and format | Lint clean, two formatting differences | Only mixed line endings. No files reformatted. |
| Algorithm manifests | 213 entries, 211 admitted | Backend, Python SDK and TypeScript SDK checks match. This measures manifest consistency. |

## 1. Source and reproducibility

Snapshot taken 2026-12-24T00:20:46.385206-08:00. Report generated 2026-12-24T01:00:22-08:00. Branch `claude/project-thread-n2c4kz` at `45f9baf4e6967e512f82bf737926cce37a680f05` had 68 changed or untracked paths. The full status is in [source_status.txt](source_status.txt). The source identity is a working snapshot. It has no clean commit of its own.

The test copy contained 3,020 files, including local project edits and the December 21 gap analysis. It excluded private agent configuration, ignored secrets, existing build outputs, data, and environments. A SHA-256 manifest of each original file's raw bytes and path yielded `3e7482f6bd204c9f46b4c60652985568911a5972042de9606c89119622e7dde4`. All 3,020 files in the corrected test copy matched those hashes after the run. The only subsequent changes to snapshot paths were the two authorized repair files and three compliance documents. Both code and test files matched the post-fix test copy. The first-party Python scope contains 741 files and 178,911 lines across backend, core and SDK directories, including applicable untracked files.

The line-ending-normalized local Git tree calculation yielded `48ec6b58b4961b215950ad7d67c5c47ccc71d83b`. Excluding the additional audit Markdown file gave `11708e35c4f65c9fbb466f31afff4d3e35215700`, the tree of the previously inspected [main revision](https://github.com/kherrera6219/DataLogicEngine/commit/cbeb96733a508707de3b95056a9812141090e0dc). The original checkout remains on its original branch. The byte differences in two files still matter to the formatter.

[Draft 143](https://github.com/kherrera6219/DataLogicEngine/pull/143) has a separate base, one unique commit, 17 commits behind that main revision and nine overlapping paths. Reconcile documentation and regenerate the contract index before reusing any of its release claims. No draft changes were imported.

## 2. Windows evidence

`29 failed, 4053 passed, 19 skipped, 36 warnings in 1136.73s (0:18:56)`

The corrected run used `python -m pytest tests/ --no-cov -q --tb=no -rEf` with a JUnit output path passed directly to the parent process. It used an independent local Git database pointing at the original HEAD and all 67 project changes. No checkout of a different source version occurred. The runtime-only collection used `--collect-only --strict-markers` and reported 4,101 tests. The full run exited 1. It produced 0 ERROR outcomes, 29 FAILED outcomes and 0 occurrences of WinError 32 in console output. Find the original output in [baseline_pytest.txt](baseline_pytest.txt), per-case results in [windows_cases.csv](windows_cases.csv), and machine-readable measurements in [checks.json](checks.json).

The run used isolated Windows CPython 3.11.14 directories for SQLite, tracking, runtime files, user profile and temporary files. Only synthetic test credentials were supplied. The full suite used the local test-only Chroma packages with seven OpenTelemetry version differences. Six matching test wheels were absent from the local caches. The compatible API package also had to follow their older version. These packages were isolated from the installed product and build. The version differences apply only to the diagnostic runs. The diagnostic process matched 276 of 283 pins. Both the 258-package runtime and the separate 273-package type-check environment matched their lockfiles and passed dependency checks.

| Package | Required | Diagnostic |
| --- | --- | --- |
| opentelemetry-api | 1.46.1 | 1.45.2 |
| opentelemetry-exporter-otlp-common | 0.67b1 | 0.66b2 |
| opentelemetry-exporter-otlp-proto-common | 1.46.1 | 1.45.2 |
| opentelemetry-exporter-otlp-proto-grpc | 1.46.1 | 1.45.2 |
| opentelemetry-proto | 1.46.1 | 1.45.2 |
| opentelemetry-sdk | 1.46.1 | 1.45.2 |
| opentelemetry-semantic-conventions | 0.67b1 | 0.66b2 |

### Two runs and one new finding

The [initial run](initial_pytest.txt) reported `32 failed, 4050 passed, 19 skipped, 36 warnings in 1170.18s (0:19:30)`. I had passed a parent-only diagnostics plugin through PYTEST_ADDOPTS. The child SDK project could not load it. The initial copy also lacked Git history needed for document verification. The corrected copy restored those inputs and used no inherited reporter options. Both copies were created from the same source hashes. All outcomes below refer to the corrected run unless specifically labeled.

| Control | Initial | Corrected harness |
| --- | --- | --- |
| `test_get_safe_path` | failed | passed |
| `test_document_git_checks_preserve_empty_configuration_values` | failed | passed |
| `test_python_sdk_suite_runs_from_standalone_project` | failed | passed |

### Approved local repair after the snapshot

The initial run exposed a real error in `backend/utils/safe_path.py`. A text prefix failed to enforce directory ancestry. The existing test was correct. Its outcome on the original code depended on the chosen workspace name. The different result in another directory did not resolve the defect.

Kevin authorized a separate local change limited to this helper and `tests/unit/test_utils.py`. The helper now checks the resolved path's ancestry. The original assertions are unchanged. Two fixed-name sibling cases test rejection, and an in-directory path with normalization checks acceptance. No impact on a deployed system was assessed.

| Check | Result | Scope |
| --- | --- | --- |
| New cases against original helper | 3 failed, 1 passed | Existing rejection and both new rejections reproduced the defect. The valid control passed. |
| Post-fix Windows run | 55 passed, zero errors | Both utility files, additional integration coverage and storage route tests |
| Post-fix static checks | Passed | Ruff lint and format on both edited files, repository-wide mypy baseline |

The four selected cases were included in the passing 55. Strict post-fix collection counted 4,104 cases with zero errors. Comparing identifiers after normalizing the two test-root paths preserved all 4,101 previous cases and added only the three approved regression cases. The post-fix process used the exact 258-package runtime. No full-suite result is claimed for the changed tree. The approved changes remain uncommitted. Keep the regression tests separate from the implementation when creating commits. File hashes and commands are under `local_repair` in checks.json.

**Connector failures.** 29 failures fell in the connector, isolated process or lifecycle groups. In the first run, 27 explicitly reported incompatible permissions, including wrappers and assertion mismatches. A callback list was empty in another test. A junction fixture could not create its link. Preserve these distinctions when qualifying the next host.

### Failed cases

- `tests.mcp.test_phase11_malicious_stdio::test_real_stdio_fixture_discovery_call_and_shutdown` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_real_connector_network_and_file_boundaries` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_delayed_server_hits_request_timeout_and_can_be_stopped` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_malformed_json_rpc_fails_pending_request_and_disconnects` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_oversized_stdout_is_rejected_and_disconnects` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_job_object_stop_terminates_spawned_child_process_tree` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_manager_runtime_loop_keeps_stdio_readers_alive_across_requests` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.mcp.test_phase11_malicious_stdio::test_manager_cancels_named_in_flight_operation` — core.mcp.mcp_protocol.MCPError: Connector path permissions are incompatible with safe isolation
- `tests.security.test_connector_access_lease::test_connector_grant_is_removed_without_changing_other_access` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_stale_connector_grant_is_recovered` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_replaced_path_is_not_modified_during_cleanup` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_directory_grant_and_inheritance_are_removed` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_partial_grant_failure_rolls_back_prior_entries` — AssertionError: Regex pattern did not match.
- `tests.security.test_connector_access_lease::test_recovery_rejects_a_journal_with_an_unrelated_identity` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_started_connector_profile_is_retained_after_permissions_are_revoked` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_read_only_root_does_not_grant_file_write_or_execute` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_access_lease::test_cleanup_reports_a_child_that_keeps_connector_access` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_acl_preservation::test_connector_cleanup_preserves_folder_and_existing_child_acl` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_acl_preservation::test_connector_cleanup_preserves_unrelated_deny_rules` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_acl_preservation::test_permission_change_before_grant_is_rejected` — IndexError: list index out of range
- `tests.security.test_connector_acl_preservation::test_reparse_point_inside_approved_root_is_rejected` — subprocess.CalledProcessError: Command '['cmd.exe', '/c', 'mklink', '/J', 'C:\\workspace\\a024\\rerun\\t\\pytest-of-kevin\\pytest-0\\test_reparse_point_inside_appr0\\approved\\junction', 'C:\\workspace\\a024\\rerun\\t\\pytest-of-kevin\\pytest-0\\test_reparse_point_inside_appr0\\outside']' returned non-zero exit status 1.
- `tests.security.test_connector_acl_preservation::test_incompatible_cleanup_retains_journal_without_rewriting_acl` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_acl_preservation::test_pinned_acl_tree_blocks_concurrent_rename_during_acl_update` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_connector_acl_preservation::test_oversized_connector_tree_is_rejected_without_changes` — AssertionError: Regex pattern did not match.
- `tests.security.test_isolated_connector_process::test_isolated_process_can_use_stdio_and_terminate` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_isolated_connector_process::test_isolated_process_cannot_connect_to_local_listener` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.security.test_isolated_connector_process::test_failure_to_attach_job_revokes_grants_before_returning` — AssertionError: Regex pattern did not match.
- `tests.security.test_isolated_connector_process::test_process_creation_failure_revokes_grants` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance
- `tests.unit.test_runtime_lifecycle::test_startup_recovers_stale_connector_access_before_readiness` — core.mcp.process_containment.ConnectorPermissionsIncompatible: Connector path has incompatible permission inheritance

### Setup, teardown or collection errors

None.

### Skips by reported reason

- 1 × Schemathesis not installed
- 1 × Local Neo4j not started (run scripts/windows/start_local_stack.ps1); graph-backed memory writes require the app's local Neo4j
- 1 × SQLite does not enforce string length limits by default
- 16 × SQLite cannot run concurrent-write tests reliably; runs on PostgreSQL (set TEST_DATABASE_URL)

### Critical paths

| Case | Full Windows run | Runtime only |
| --- | --- | --- |
| `test_create_app_builds_two_isolated_instances` | passed | passed |
| `test_importing_app_module_does_not_construct_default_application` | passed | passed |
| `test_gateway_persists_full_governed_trace_when_legacy_bypass_is_requested` | passed | passed |
| `test_evidence_dsqp_and_ka_are_causal_and_trace_matches_execution` | passed | passed |
| `test_startup_recovers_stale_connector_access_before_readiness` | failed | failed |
| `test_truthcore_reads_and_writes_memory_each_layer` | skipped | outside selection |
| `test_synthetic_family_verification_with_embedded_chroma` | passed | outside selection |

**Windows connector investigation.** The focused run stopped before recovery at the lease check. The disposable file had security descriptor control `0x8004` and its protected pytest parent had `0x9004`. Running the existing preparation helper left the file's auto-inheritance flag clear. The real guard refused the file. A separate ordinary temporary directory produced `0x8404` and passed that check. The same startup logic then failed in CreateAppContainerProfile with `0x80070057`. The process reported TokenIsAppContainer = 1 and TokenElevation = 0. This shows where execution stopped. It does not establish that the product fails on an ordinary Windows host.

The negative fixture on that ordinary parent retained the compatible flag and also reached profile creation. A direct read-only check on the genuinely incompatible paths confirmed refusal. Keep the production guard and rejection tests intact. On a Windows test host capable of creating an AppContainer, inspect the flag after both fixture preparations. Require the positive case to reach stale-lease recovery, the negative cases to reject before granting access and the ACL to match its original state afterward.

**Graph memory.** The disposable runner had no accessible, verified Neo4j server. Read-only Docker and Podman image queries returned permission denied. The probe used an isolated non-service loopback address to prevent reaching the installed store. A skip leaves graph qualification open. Point the Flask and environment settings at the same disposable database, verify its identity and require the graph case to execute.

### Historical security coverage

| Historical coverage area | Full run outcomes | Post-fix isolated run |
| --- | --- | --- |
| Anonymous mutations | 19 passed / 0 failed / 0 error / 0 skipped | 19 passed / 0 failed / 0 error / 0 skipped |
| Sessions and origin | 5 passed / 0 failed / 0 error / 0 skipped | 5 passed / 0 failed / 0 error / 0 skipped |
| Secret boundaries | 11 passed / 0 failed / 0 error / 0 skipped | 11 passed / 0 failed / 0 error / 0 skipped |
| Public errors | 3 passed / 0 failed / 0 error / 0 skipped | 3 passed / 0 failed / 0 error / 0 skipped |
| Data export | 11 passed / 0 failed / 0 error / 0 skipped | 11 passed / 0 failed / 0 error / 0 skipped |
| Fuzzing | 20 passed / 0 failed / 0 error / 0 skipped | 20 passed / 0 failed / 0 error / 0 skipped |

On the repaired source, six separate invocations passed all 69 current tests. The combined four-file CR-A3 selection passed 38. These overlap the individual runs. No new defects were identified in those six groups. The separately exposed path defect is outside them. Formal CR-A3 disposition still depends on Phase A prerequisites. CR-A1's historical database-lock fix requires a reproduced premise.

The independent Phase B selection passed 96 tests covering audit recording and durability, policy, experimental loopback mode and the configuration readout. This does not verify the installed application, a real local model, network observations or an egress attestation.

## 3. Validator controls for the first repair

| Source | Candidate | Claim assessment | Governance score |
| --- | --- | --- | --- |
| Logs must be retained for 30 days. | Logs must be retained for 30 days [S1]. | supported | 1.0 |
| Logs must be retained for 30 days. | Logs must be retained for 90 days [S1]. | supported | 1.0 |
| The control requires encryption at rest. | The control requires encryption at rest [S1]. | supported | 1.0 |
| The control requires encryption at rest. | Encryption at rest is not required by the control [S1]. | supported | 1.0 |
| The control requires encryption at rest. | The control prohibits encryption at rest [S1]. | supported | 1.0 |
| The control requires encryption at rest. | The control requires encryption at rest [S99]. | insufficient | unavailable |

These calls used the local enhanced validator and governance score function with synthetic source records, unit evidence inputs, an output-control pass-through and no model calls. They establish a claim-label error even with a real citation. They do not establish final release, storage or cross-session recall.

For the proposed first repair, exercise both `_qualify_and_commit_memory` call sites in `backend/governed_execution/orchestrator.py`, the coordinator in `backend/governed_execution/knowledge_lifecycle.py` and the store in `backend/memory/unified_memory_service.py`. Use an authenticated owner, principal, tenant and session. For the provider path, give both candidates the same two independent 30-day sources. KA-1079 defaults require two items of evidence, at least one citation and confidence of at least 0.8. A lone source can make both cases fail. Keep single-source and duplicate-source denials separate. For local review, which bypasses the provider validation stages, use title-only cases as denials. Test the shared write boundary with genuine complete support for the positive case. With a real temporary store, require exactly one eligible record for the correctly supported answer. Reject the wrong duration even if an upstream component reports support. Fail the required trace after staging and prove rollback before and after restart. Inspect primary and backup copies, exact owner recall, different-owner denial, deduplication and unrelated concurrent writes. Treat rollback and recovery risks as hypotheses pending execution. Exclude any changes to retained user records, model routing, public schemas, thresholds or egress.

Candidate test scope is `tests/governed_execution/test_orchestrator.py`, `tests/integration/phase19/test_truthmemory_truthlink_frost.py` and `tests/memory/test_unified_memory_service.py`. Confirm authority, consent, evidence and retention decisions first. Commit test evidence and implementation separately when authorized. Roll back only the new changes on regression and retain the failing evidence. No memory repair or commit was made.

## 4. Remaining decisions

1. **Local rerun.** Rerun the patched source on an isolated Windows test host with the exact runtime plus test-only Chroma lock and disposable graph data. Resolve all failures and rerun the same complete collection. Retain the historical metric-repair stop. The passing gateway diagnostic does not explain November's intermittent result.
2. **Source and CI.** Kevin chose local work first. A clean, commit-bound comparison remains due when local work is ready. Before Phase A sign-off, verify the required Windows check on main and record the owner decision. The December 21 [Windows job](https://github.com/kherrera6219/DataLogicEngine/actions/runs/50784137880/job/156717782978) passed 4,082 and skipped 19. [Linux](https://github.com/kherrera6219/DataLogicEngine/actions/runs/50784137880/job/156717783429) passed 4,075 and skipped 26. The reviewed main branch summary listed no required checks. The active all-branch rule covered non-fast-forward updates. No GitHub settings changed.
3. **Reconcile work orders.** CR-D3's three existing tests live under `tests/knowledge_algorithms/`, `tests/simulation/` and `tests/unit/`. The scan found 24 test files and 20 scripts mentioning `core.simulation`, plus callers in the location engine, master workflow and system initializer. Preserve negative guards. The singular import remains in two simulation files and six archived scripts. The local order and task data now identify the applicable paths. All 44 task IDs remain, with only CR-D3 and CR-D5 changed. A post-edit run passed 18 documentation and audit tests. This overlaps earlier selections. Git Bash was unavailable for an optional shell syntax check. The future implementation gates have not run. Decomposition, archiving and test retirement remain subject to their own gates.
4. **Verify manifest scope.** The existing `python scripts/build_ka_runtime_manifest.py --check` passed. The CR-D5 generator path is obsolete. The local order now uses the verified generator and preserves the separate evidence requirement. The 213 algorithm rows include 16 required when the stage applies, 141 conditional, 55 conditional proposals and 1 reserved. The provider matrix represents 3 of 13 catalogued cloud models. A fourth row is a local control. The matrix reports 5 blockers. Entries alone cannot show verified execution.
5. **Keep structural work separate.** CU-3 restructuring is deferred for the first two repair gates. Revisit scope before candidate freeze. No release waiver is recorded. Preserve the existing Phase B sequencing exception and the remaining proof requirements.

### Owner register for review

Kevin remains the sole decision maker. Kevin owns the decisions and allocation of these responsibilities. Engineering and QA activities can proceed within their dependencies. Independent reviewers and acceptance remain unconfirmed.

| Gap | Proposed lead | Decision deadline | Required result |
| --- | --- | --- | --- |
| G07 | Product owner | Before matrix freeze | Reconcile all 13 cloud choices with tested workflow rows and prove exclusions. |
| G08 | Release QA | Before stage 4.1 | Demand traceable positive and negative evidence for each release check. |
| G09 | Budget owner | Before stage 3.1 or spending | Set call limits and unknown-price decisions before concurrency tests. |
| G10 | Build owner | Before stage 5.2 | Verify Java and service inventories against the actual candidate. |
| G11 | Signing owner | Before the candidate build | Identify a signing route and bind installer and extracted payload to source. |
| G12 | Product owner | Before candidate review | Identify independent reviewers and keep pending decisions visible. |
| G13 | Windows QA | Before stage 5.1 | Prepare two clean Windows targets and a repeatable setup and recovery procedure. |
| G14 | Gateway QA | Before any private-client change | Keep current refusal until private access or formal exclusion has approval. |
| G15 | Runtime QA | Before any offline claim | Use an approved local model and observe the entire process tree. |
| G16 | Maintainer | Before affected tasks | Resolve CR-D3, CR-D5 and CU-3 scope. |

## 5. Package and tool evidence

The installed desktop executable, backend and Electron archive match the local unpacked 4.5.0 files. Seven installed configuration, policy and manifest files matched the source snapshot. The December 18 installer, desktop executable and backend executable returned `NotSigned`. These comparisons cannot bind the installer to a source commit. The five service digests are declared candidate pins. No running service or production approval is inferred. Full hashes, lockfiles, version differences and exit codes appear in [checks.json](checks.json).

Ruff 0.15.0 returned no lint violations. [baseline_ruff.txt](baseline_ruff.txt) is empty because the statistics command printed nothing. [baseline_format.txt](baseline_format.txt) identifies the two mixed-ending files. Formatting each through stdin yielded the exact normalized bytes already in HEAD. [baseline_mypy.txt](baseline_mypy.txt) retains the full checker output. The separate baseline comparison returned zero errors.

Both Windows runs, diagnostics and historical CI observations have separate scopes. The [checksums](SHA256SUMS.txt) identify this capture. The original file-presence gate at the parent directory still points at November evidence.
