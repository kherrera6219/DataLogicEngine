# DataLogicEngine 4.5.0 | Application gap analysis and code review

**21 December 2026 · Engineering review for Kevin Herrera · Release recommendation: NO-GO**

**A rejected restore remained in the active directory during a Windows rollback test.** The original test data survived in a previous-state folder. This is the first issue to address. A user could rely on an incomplete export before deleting a profile. A client could mistake unavailable token counts for zero usage. The installed executable is unsigned. Two active cloud providers remain quarantined in the evaluation matrix and the third has no evaluation row.

**First decision.** Require rollback recovery proof before an installed pilot. Review [draft #142](https://github.com/kherrera6219/DataLogicEngine/pull/142) against current main. Retain its explicit unavailable responses and encrypted legacy backup work. Add real UUID export fixtures and verify the separate Settings workflow before accepting it. Reconcile [draft #143](https://github.com/kherrera6219/DataLogicEngine/pull/143) afterward, preserving the new README and the version check. Neither draft is part of this review baseline.

## Baseline and limits

- [GitHub main at eeab648f](https://github.com/kherrera6219/DataLogicEngine/tree/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc) matched backup/main-2026-12-21 exactly. Both PRs [145](https://github.com/kherrera6219/DataLogicEngine/pull/145) and [146](https://github.com/kherrera6219/DataLogicEngine/pull/146) passed CI and security workflows before merge. The connector returned no workflow runs for the combined merge SHA at review time. Individual skipped jobs are not release evidence.
- The original checkout is on 45f9baf4, the draft #142 branch. The review used a separate Windows source snapshot built from ed2efa7e and the 19 GitHub changes to the merged commit. All 19 files matched GitHub blob IDs. This avoids attributing fixes on the local branch to main.
- Scope covers all 29 requirements in docs/PRODUCT_REQUIREMENTS.md, selected end-to-end code paths, repository-wide Python lint and formatting, backend structural analysis, focused Windows execution, installed executable identity and retained release evidence. This is a risk-based engineering review. It does not establish independent certification, a complete manual reading of every line, a live provider evaluation, or installed lifecycle acceptance.
- Priorities below express recommended order. P1 blocks release or risks a materially misleading outcome. P2 needs resolution or explicit disposition before release. P3 is maintainability work. “Evidence open” means the review could not establish acceptance. It does not mean the implementation failed.

## Findings and acceptance tests

### 0 · P1 · Rejected restore can remain active after rollback fails

**Reproduced in a disposable Windows fixture.** tests/storage/test_coordinated_backup_restore.py lines 153–171 deliberately returns false from the post-swap validator. The expected outcome is a typed validation failure with prior.txt back in the active root. On a short temporary path the move at backend/storage/coordinated_backup.py line 403 raised WinError 5. Inspection afterward found prior.txt only under the sibling .active-data.previous-* directory. The active-data directory contained the rejected Chroma, MinIO, Neo4j, PostgreSQL, Redis and retained fixture folders. No customer data was used. The environment may explain the rename denial. The code’s response to that denial is the defect.

**Code review.** At lines 385–410, the initial rename of the prior root precedes the replacement, and swapped becomes true only after both succeed. Recovery is attempted only for CoordinatedBackupError with swapped true. A failed second rename or an unexpected validator exception takes the generic error branch. An exception during rollback itself can also interrupt the return of the prior root. Only the latter case was observed here. The original data was recoverable on disk. This test did not demonstrate permanent loss or establish how an installed supervisor would react.

**Acceptance.** Record the restoration phase durably before each rename. Preserve both directories if compensation fails. Refuse ordinary startup with an unresolved restore until the last validated root is re-established. Exercise an interrupted first and second rename, validator false, validator exception, denied rollback rename and restart. Verify the old sentinel, complete store inventory, visible recovery instructions and idempotent retry after each failure. Test on a supported Windows VM with synthetic data before any live restoration.

### 1 · P1 · The desktop export promises more than it contains

**Source-confirmed.** frontend/app/settings/privacy/page.tsx lines 26–42 and 92–103 advertise all local information, configurations and migration. The GET handler in backend/routes/user_data_routes.py lines 32–80 constructs a profile, simulation results, count, date, version and notice. It does not assemble chat history, knowledge objects or a settings archive. The same screen offers permanent deletion.

**Consequence.** An operator can mistake a partial JSON download for a recovery copy before wiping data. The POST deletion workflow on this page actually calls run_user_deletion and returns store status. It is separate from finding 2.

**Acceptance.** Rename the UI action to describe its scope, list exclusions before download, and direct migration users to a verified backup. Seed a profile, simulation, chat, document and nonsecret preference. Assert UI text against the exported keys and demonstrate restoration separately. Do not add secrets to make an export appear complete.

### 2 · P1 · The parallel data-rights API can report work it did not record

**Source-confirmed on main.** backend/routes/gdpr_routes.py lines 117–155, 162–217 and 223–257 construct deletion dates and identifiers, return static consent state, log changes and acknowledge access requests without a durable request lifecycle. Lines 77–99 catch failures in export sections and continue. tests/compliance/test_gdpr_comprehensive.py lines 129–151 even expect partial success in one case.

**Existing fix.** #142 changes the unsupported operations to explicit 501 responses and stops returning partial exports as complete. This is a truthful interim boundary. It does not implement a queue or consent store. Verify the consumer impact and obtain the owner’s contract decision before merging.

**Acceptance.** Every acknowledgment must have a retrievable record after restart or a clear unavailable outcome. Force one export section to fail and verify that the caller cannot receive an apparently complete download. Exercise both API families independently.

### 3 · P1 · A real chat identifier can break the alternate export

**Code and isolated reproduction.** models.py lines 1851–1858 define ChatSession.id as a UUID object. backend/routes/gdpr_routes.py lines 56–60 and 98–112 put session.id directly into standard json.dumps. A synthetic UUID in that exact dictionary shape raised TypeError. The outer handler maps exceptions to 500. The same assignment persists on #142. This reproduction covered serialization, not a live customer request.

**Acceptance.** Encode the field explicitly as a canonical UUID string. Persist a real session and message in the test database, call the authenticated export and assert status, content type, parseability, ID and message equality. Also test an empty account. Avoid conditional assertions that only run when a request already succeeded.

### 4 · P1 · Legacy backup behavior differs from managed recovery

**Source-confirmed, conditional on storage mode.** backend/routes/storage_routes.py lines 222–288 dispatch managed backups to create_managed_backup. The alternate path copies SQLite, Chroma, objects and memory where present, writes a manifest, then makes a ZIP. It removes staging after archive creation. A successful ZIP does not prove protected recovery. This finding concerns the legacy path identified in #142, not the managed backup implementation.

**Acceptance.** Qualify #142 with disposable legacy and managed datasets. Check archive format, required recovery material, rejection of incorrect credentials and damaged archives, cleanup after interrupted writes, isolated restore, and object and row parity. Record mode and included stores. Never use the operator’s live data for destructive tests.

### 5 · P1 · Provider disclosures and provider qualification disagree

**Source and matrix inspection.** frontend/components/settings/AiModelSettings.tsx line 542 lists OpenAI, Gemini and Claude. The global banner mounted by frontend/app/layout.tsx line 70 names only OpenAI and Google at frontend/components/CloudDisclosureBanner.tsx line 39. frontend/app/legal/privacy/page.tsx line 87, frontend/app/about/page.tsx line 54 and frontend/app/dashboard/page.tsx line 311 share the two-provider wording. ChatInterface.tsx line 1006 gives useful preflight detail about selected context, tool results and search.

The evaluation loader returned one local control row and two quarantined cloud rows. docs/evaluation/provider_model_matrix_v1.json has no Anthropic row. tests/evaluation/test_provider_model_regression.py explicitly checks two cloud defaults. Cloud web search defaults on in backend/llm_gateway/web_grounding.py lines 28–38. A passing two-provider drift test cannot qualify the third provider.

**Acceptance.** Generate supported names from a shared authority. Verify every selectable provider has an evaluation row or a recorded exclusion, including Claude. On the exact candidate, record provider, model, search state, fallback, latency, citations, abstentions, costs and blinded human review. Test the disclosure before first send and after switching providers. Include disabled search and local review. Never infer correctness from the governance score alone.

### 6 · P1 · Missing token measurements look like zero usage

**Isolated reproduction.** backend/llm_gateway/api.py lines 1159–1170 produced identical zero totals for missing usage and a measured zero-token response. Both streaming and ordinary compatibility responses call this helper at lines 1432 and 1514. In backend/llm_gateway/governance.py lines 110–144, a missing model import or failed aggregate read returns 0. Lines 248–264 use that number to assess daily consumption. The governed orchestrator calls prepare_request at line 228 and simulation jobs at line 686.

**Consequence.** Usage reports can imply free work, and budget decisions may rely on an unknown daily total. The inspection does not establish actual overspend.

**Acceptance.** Preserve measured zero separately from an unavailable ledger. Require an explicit decision when required accounting is unavailable. Test zero, positive, missing, and unavailable aggregates, and compare synchronous, streaming and simulation paths. Any new public measurement field or response behavior needs owner review.

### 7 · P2 · Gateway documentation promises fields that some paths omit

docs/INTERFACE_INTEGRATION.md lines 97–102 describes score and measurement parity. backend/llm_gateway/api.py lines 653–684 includes a numeric field on native success and only a measurement on the shown failure branch. The compatibility response at lines 1515–1530 maps the measurement but omits the numeric field. Its stream translation at lines 1381–1443 handles chunks, completion and errors. A client should not need to guess which path supplies evidence.

**Acceptance.** Approve a field-by-field table covering native success, failure, validation events and compatibility responses. Use one measured and one unmeasured fixture per mode. Compare actual JSON and event content with prose and OpenAPI. Keep existing aliases until a versioned transition is approved.

### 8 · P2 · Algorithm qualification and runnable examples measure different things

The CP19-K qualification CSV marks 213 of 213 capabilities qualified. Independently calling describe_input_contract for all 213 entries found 198 schemas and 194 validating examples. KA-012, KA-013, KA-060 and KA-082 failed example validation. KA-Master and all seven L9 and seven L10 entries lack an input schema. These are interface gaps, not proof that 19 implementations fail. tests/knowledge_algorithms/test_ka_input_contract.py allows at least 190 schemas and 95% valid examples.

**Acceptance.** Correct the four examples. Classify the other 15 as intentionally internal or provide typed user inputs. Keep explicit reasons for internal-only entries. Track counts separately for algorithm qualification, available schemas, valid examples and installed execution.

### 9 · P2 · Durable audit evidence can be unavailable after successful work

core/mcp/mcp_server.py lines 400–429 logs an audit-write failure without changing the result. tests/mcp/test_mcp_tool_call_audit.py explicitly preserves that behavior. backend/routes/user_data_routes.py also catches audit failures around export and profile deletion. A successful tool result alone cannot prove a durable audit record exists.

**Acceptance.** Define which operations require committed evidence and what the operator sees if storage fails. Simulate an unavailable audit sink, verify a visible degraded state and reconcile by run ID without repeating a side effect. Preserve the existing test until the owner approves any semantic change.

### 10 · P2 · Documentation and runtime scope need a single decision

docs/PRODUCT_REQUIREMENTS.md lines 74–78 still describe a 4.4.6 browser exclusion. docs/INTERFACE_INTEGRATION.md lines 30–34 and 114 describe same-host browser use as an engineering checkpoint. The release record still leads with a December 13 checkpoint. The OpenAPI version now agrees with 4.5.0 and the generator rejects drift. That metadata fix does not reconcile scope.

**Acceptance.** Publish one supported-client table with build, profile, evidence and approval state. Retest the cookie-free same-host client and keep the private network profile unqualified until its separate gate passes. Reconcile #143 against the current README and generator.

### 11 · P3 · Large functions make failure handling difficult to review

An AST inventory of backend/, core/, app.py and models.py counted 686 Python files, 179,698 lines and 5,496 function definitions. Of these, 28 span at least 200 lines. The largest include orchestrator.py _execute (874), _execute_provider (635), trace_persistence.py persist_governed_trace (596), local_ingestion.py ingest_path (520) and simulation/jobs.py _execute (511).

There were 987 handlers for Exception by name, including 111 with a direct constant return in the handler body. These are review candidates. Returning a documented failure flag can be appropriate. Prioritize ambiguous business defaults such as finding 6. Ruff also warned about invalid WPS515 at backend/storage/database_manager.py line 96.

**Acceptance.** Inventory suppressions under CR-D4. Characterize stage ordering, cancellations, persistence and error status before extracting helpers. Keep behavior changes and refactors separate. Require unchanged traces on fixed fixtures.

## Requirements coverage

The IDs below follow docs/PRODUCT_REQUIREMENTS.md. “Partial” indicates implementation or tests exist and further acceptance is required. “Gap” means a concrete mismatch is described above or in the evidence column. “Open” denotes missing qualification. “Held” means the release decision correctly remains blocked. None of these labels confers production approval.

| ID | Area | Assessment | Evidence and next acceptance step |
|---|---|---|---|
| DLE-FR-001 | Governed entry | Partial | Gateway compatibility and single-path tests exist. Compare installed desktop, native, compatible, streaming and async requests against the same policy fixture. |
| DLE-FR-002 | Causal trace | Partial | Trace persistence and public trace tests cover structure. Correlate a real tool call, retry, storage effect and final response across restart. See 9. |
| DLE-FR-003 | Truthful outcomes | Gap | Findings 2, 6 and 7. Check unmeasured, blocked, cancelled, failed and unavailable outcomes separately. |
| DLE-FR-004 | Provider controls | Partial | Three-provider selector exists. Verify bounded connection tests, key replacement and safe display for each installed provider. |
| DLE-FR-005 | Desktop workflows | Gap | The Privacy workflow overstates export scope. Walk through each supported screen with real backend state, including unavailable services. |
| DLE-FR-006 | Ingestion and provenance | Partial | Ingestion and reconciliation fixtures exist. Verify one document through update, re-index, repair and deletion across all five services. Include long Windows paths. |
| DLE-FR-007 | Memory lifecycle | Partial | Unified memory and retention tests cover components. Demonstrate promotion, compaction, export, removal and recovery against the same source identity. |
| DLE-FR-008 | Simulation | Partial | Job execution and simulation fixtures exist. Verify cancellation, budget exhaustion, restart and checkpoint reuse without duplicate effects. |
| DLE-FR-009 | Local MCP | Open | Policy and fingerprint tests exist. Eight Windows stdio fixtures remain unresolved here. Repeat on the supported isolation host and preserve containment. |
| DLE-FR-010 | Client key lifecycle | Partial | Gateway scope and limit checks exist. Demonstrate rotation, expiry, revocation and per-client job ownership on the installed gateway. |
| DLE-FR-011 | Knowledge Algorithms | Partial | CP19-K reports 213 qualified. See 8 for UI input coverage. CP19-M installed evidence remains separate. |
| DLE-DR-001 | Store readiness | Open | Require service identity and startup receipts for all five app-owned stores, including the selected SeaweedFS build. Repeat with a missing service. |
| DLE-DR-002 | Migration | Partial | Migration coordinator, retained-data and supported-upgrade tests exist. Verify clean, old, interrupted and unsupported data on disposable Windows installations. |
| DLE-DR-003 | Recovery | Gap | Findings 0 and 4. Prove mode-specific protected archive, isolated restore and rollback against a hash-bound build. |
| DLE-DR-004 | Erasure | Gap | Separate the user-data coordinator from the legacy request API. Verify tombstone, partial-store retries and retained backup expiry. |
| DLE-DR-005 | Host protection | Open | Retain protected-volume and ACL evidence for the exact installation and service identities. No ACL changes were made to the installed product. |
| DLE-SR-001 | Credential boundary | Open | Check renderer, IPC, client responses and diagnostic exports with synthetic canary values in a controlled installed run. |
| DLE-SR-002 | Fail-closed gates | Open | Document required versus optional evidence. Include unavailable audit and accounting services in failure testing. |
| DLE-SR-003 | Redaction and egress | Open | CR-B proof remains outstanding. Capture allowed destinations and redaction evidence under cloud, disabled-provider, error and recovery flows. |
| DLE-PR-001 | Preflight disclosure | Gap | Finding 5. Reconcile the actual selected provider, search and subcalls with the notice before dispatch. |
| DLE-PR-002 | Owner data control | Gap | Findings 1–3. Publish a store-by-store scope and retention table and prove each supported action. |
| DLE-AI-001 | Human oversight | Open | Require signed human evaluation of high-impact scenarios, abstentions and escalation. A numeric score cannot authorize professional decisions. |
| DLE-AI-002 | Quality evidence | Gap | quality.py preserves missing measurements. Findings 5–7 identify incomplete transfer and evaluation. Validate citations against source passages. |
| DLE-QR-001 | Accessibility | Open | Run packaged keyboard, NVDA, focus, scale and contrast checks through setup, chat, errors, export and recovery. |
| DLE-QR-002 | Build provenance | Partial | PR packaging and scans passed. Bind locks, SBOM, component inventory, attestations and source SHA to the final distributable. |
| DLE-QR-003 | Reproducibility | Open | Product requirements record past binary differences. Compare two clean builds from this exact source and disposition normalized differences. |
| DLE-QR-004 | Signing and distribution | Gap | Windows Authenticode reported NotSigned on the installed desktop executable. Verify publisher, timestamp, malware scan and distribution authority on the rebuilt package. |
| DLE-QR-005 | Lifecycle and soak | Open | Phase 15 deferred gates cover recovery, reboot, upgrade, rollback, power states, load, 24-hour stress and 72-hour normal use. Require a complete evidence set. |
| DLE-QR-006 | Release decision | Held | README and release record retain NO-GO. Require owner disposition, independent review, pilot results and clearance of all mandatory gates. |

## What to retain

- backend/governed_execution/quality.py lines 32–99 explicitly preserves unavailable score components. ConfidenceDisplayCard.tsx displays unmeasured results distinctly. Reuse these semantics for usage and client output.
- frontend/components/Chat/AnswerSources.tsx distinguishes provider search results from independently validated evidence. Keep that distinction visible in exports and integrations.
- The managed deletion path records per-store results and a deletion identity. Use those receipts during recovery testing. Keep the legacy API separate until its behavior is reconciled.
- The new documentation check rejects product/OpenAPI drift. The published v1 API and SDK version numbers have separate lifecycles.

## Recommended sequence

| Order | Work and suggested reviewer | Exit evidence |
|---|---|---|
| 0 | Storage and Windows runtime maintainers handle finding 0 | Demonstrate interrupted rollback recovery before any pilot or live migration. |
| 1 | Product owner and storage engineer review #142 plus findings 1–4 | No unsupported acknowledgment, parseable populated export, truthful UI and successful isolated recovery on both supported storage paths. |
| 2 | Gateway and frontend maintainers address 5–7 and 10 | Consistent disclosures and supported-client matrix, explicit accounting state and signed-off wire contract fixtures. Reconcile #143 after #142. |
| 3 | Algorithm, connector and test maintainers resolve 8–9 and Windows reproducibility | Each exception has a named disposition, connector suite passes under approved containment and recorded evidence survives audit-sink failure. |
| 4 | Release engineering freezes a candidate and completes Phase B and installed qualification | Artifact hashes, protected-store and egress evidence, independent build comparison, provider corpus, human review and packaged accessibility evidence. |
| 5 | Kevin and independent reviewers disposition release gates | Signed artifacts, rollback and recovery results, pilot and soak records, independent findings and explicit go/no-go. |

This sequence does not override human approval gates in the remediation plan. Do not merge a response-contract change, grant release approval or change an outbound destination on the basis of this report.

## Verification record

**1,884 unique Windows test cases across two selected groups.** Initial results were 1,842 passed, 40 failed and 2 skipped. After targeted reruns, the latest outcome per unique test was **1,873 passed, 9 failed and 2 skipped**, with zero reported setup or collection errors. This is an aggregate across environments, not a single green run. Test identity was deduplicated by JUnit class and case name. No assertions were changed, tests removed or safeguards disabled.

| Execution | Passed | Failed | Skipped | Interpretation |
|---|---:|---:|---:|---|
| Contract, KA, storage, governed execution and selected gateway, privacy, version and factory tests | 1,329 | 10 | 1 | Nine storage failures plus factory initialization |
| Evaluation, MCP, memory, simulation, migrations, Truth Engine, Phase G and Phase 19 | 513 | 30 | 1 | 8 connector, 10 tracking, 8 ingestion and 4 retained-data failures |
| Second group with short fresh Windows temp path | 525 | 18 | 1 | All 12 ingestion and retained-data failures cleared |
| Phase 19 DMRF with isolated writable MLFLOW_TRACKING_URI | 14 | 0 | 0 | Ten previous failures cleared without changing application code |
| Four affected storage modules and factory with short temp path | 19 | 2 | 0 | Rollback and factory still failed |
| Factory alone with CI’s FLASK_ENV=testing | 2 | 0 | 0 | Both passed. The earlier failure occurred before the thread assertion |

### Interpretation and reproduction

- Windows runner used Python 3.13.15 from the existing virtual environment. The documented development baseline is 3.11. Repeat on that version with the locked environment. Reruns used fresh short workspace paths, without production data.
- The eight unresolved MCP cases in tests/mcp/test_phase11_malicious_stdio.py stopped at connector path permission checks. The affected lifecycle, timeout, output, cancellation and containment behaviors were not established in this environment. Do not weaken the isolation policy. Reproduce with a documented supported Windows fixture and retain the ACL preflight outcome.
- The rollback case is finding 0. Run the named test against an unused short temporary root. Inspect the active and previous roots immediately after failure. Preserve fixture evidence before cleanup.
- The factory test supplies TESTING in config overrides. app.py lines 1697–1721 selects production defaults before applying overrides at 1779–1781. With no testing profile the Podman production approval check rejected startup. Use the explicit CI profile in test launch instructions and assert effective fixture configuration. Preserve the production refusal. This result does not establish recurrence of the earlier Linux timer failure.
- backend/dmrf/mlflow_tracker.py lines 22–27 and 56–70 default to a roaming application path. Test writes there were denied. Redirect fixture tracking to a dedicated temporary directory and verify the installed profile is untouched. Exercise long-path staging in backend/ingestion/local_ingestion.py lines 477–489 with representative Windows paths.
- Existing skips were an unavailable optional Schemathesis installation and a graph memory case requiring local Neo4j. No new dependencies were installed. No live credentials, provider spend, installed deletion, customer restore or service changes were used.
- Independent checks included Ruff lint and format (1,404 formatted files, one invalid suppression warning), 62 active Markdown documents with zero reference errors or warnings, generated contract index parity and deliberate stale-version rejection. The prior 14 and 72 local-branch passes were excluded from the merged-snapshot totals.
- Installed file checked with Windows Authenticode: DataLogicEngine Desktop.exe, file version 4.5.0, product version 4.5.0.0, status NotSigned. SHA-256: 023996D446C1F8D0F554C440345DAC2BE191FEAF8570701C399618B616EC94B9. This identifies the executable only. No source-to-installer equivalence was assumed.

### Review sources

- [Requirements](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/docs/PRODUCT_REQUIREMENTS.md) and [release decision](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/docs/RELEASE_READINESS_RECORD.md)
- [Coordinated restore](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/backend/storage/coordinated_backup.py#L385-L410) and [rollback fixture](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/tests/storage/test_coordinated_backup_restore.py#L153-L171)
- [Provider evaluation matrix](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/docs/evaluation/provider_model_matrix_v1.json) and [retained release gates](https://github.com/kherrera6219/DataLogicEngine/blob/eeab648f784c7c5f1bc1fd43c88b1e6a6bff19bc/reports/production-readiness/2026/phase-15/deferred-gates.md)
- [README CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/50762623197) and [version fix CI](https://github.com/kherrera6219/DataLogicEngine/actions/runs/50763395383)

All relative source paths and line references refer to the reviewed commit unless a draft or installed artifact is explicitly named. Release review should use the exact candidate’s evidence and the owner’s signed decision.
