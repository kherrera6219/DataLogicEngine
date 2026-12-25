# DataLogicEngine 4.5.0 remediation review

**December 21, 2026 · Production release remains blocked.** This review covers the twelve findings in the December 21 gap analysis. The source changes do not update the installed application.

## Source and decisions

The review combines main `eeab648` and the #142 source at `45f9baf4`. The review used a separate Windows checkout. The regression tests, behavioral fixes and pricing refactor are separate changes.

Kevin approved explicit 501 responses for unsupported requests, unavailable usage, aligned governance scores and preserving completed operations when audit storage fails. No provider destination, dependency, credential, installed data or release gate was changed. The newer README and 4.5.0 version check are retained. The separate #143 documentation draft still requires reconciliation before merge, particularly its README, generated index and installer history.

## Findings and evidence

| ID | Correction or disposition | Verification and limit |
|---|---|---|
| 0 | Record restore intent and directory identity before activation. Block startup while recovery is unresolved and verify the prior root before clearing the marker. | Synthetic Windows moves, denial during rollback, false and raised validation failures, startup refusal, offline recovery and repeat calls. Power interruption and installed VM drills remain open. |
| 1 | Name the desktop download as profile and simulation results. Display exclusions and migration advice before download. | Seeded profile, simulation, chat, document content and preference. Checked JSON keys, included results, excluded markers and degraded audit header. |
| 2 | Keep #142's 501 responses for unsupported consent, access and deletion-request operations. Reject partial exports with a server error. | Authenticated and anonymous data-rights tests, including forced chat query failure. The separate desktop deletion operation remains available. |
| 3 | Serialize persisted chat identifiers as UUID strings. | Parsed the alternate download and compared an actual session identifier, message role and content. |
| 4 | Retain encrypted legacy archives, resolve Windows SQLite paths using SQLAlchemy, close both handles and surface staging cleanup failures. | A seeded row was missing before the path fix. The same fixture recovered row 42 and a memory file afterward. Wrong passphrase, damage and interrupted archive creation were exercised. Managed adapter and offline restore tests use synthetic stores. Full installed store parity remains open. |
| 5 | Use manifest labels across cloud notices. Check all three default provider entries against evaluation coverage. | OpenAI, Google and Anthropic remain quarantined pending candidate-specific corpus and blinded review. No live provider calls or human qualification are inferred. |
| 6 | Preserve unavailable counts through adapters, pricing, ledger and client output. Reject metered requests when their daily total is unreadable or incomplete. | Checked measured zero, positive counts, incomplete rows, absent store, failed queries and JSON and stream output. Existing historical zeroes cannot be reclassified without evidence. |
| 7 | Align governance measurement fields and compatible finish events. Document the native and compatible field locations and nullable usage in OpenAPI. | JSON, stream, failure and contract tests. Admission errors can precede governance. Optional schema fuzzing remains unverified. |
| 8 | Correct four inputs and assert that all 198 published examples validate. | The remaining 15 are workflow entries. KA-Master coordinates execution. L9-KA-001 through 007 and L10-KA-001 through 007 depend on validation and release context. These lack standalone typed examples. Schema validation does not establish installed execution. |
| 9 | Preserve completed results, identify audit degradation and record a reconciliation reference. | Simulated MCP and export outages. Verified one tool invocation, retained content, visible status and a content-free pending record under primary failure. A total loss of storage cannot guarantee a durable receipt. |
| 10 | Update release checkpoint, browser boundary and [client matrix](../INTERFACE_INTEGRATION.md#client-gateway-profiles). | Cookie-free loopback preflight, CSRF and remote origin rejection tests. Private Windows networking remains disabled and unqualified. |
| 11 | Remove the invalid WPS515 directive, separate pricing logic and inventory review candidates. | All six extracted pricing statements matched the prior syntax tree. Stage order, cancellation, persistence, error and trace tests passed again. [Inventory](DataLogicEngine_Review_Inventory_2026-12-21.md) lists 28 long functions, 109 constant-return handlers and 83 suppression comments. Individual disposition and CR-D4 after CR-D3 remain open. |

## Recovery and reconciliation

**Restore.** Stop the application and managed services. Preserve the target, its sibling marker and all previous and failed directories. For a pending restore on a verified offline target, run `python scripts/restore_managed_backup.py --recover-pending "C:\path\to\runtime"` from the project root with the project interpreter. A false result means no pending marker was found. On identity mismatch, incomplete marker or access denial, retain all evidence and resolve the storage problem before retrying. Never delete a marker to bypass startup. Verify installation identity, store inventory, row counts and file contents before returning to service.

**Audit.** Tool calls, data export and profile deletion require evidence. Save the MCP `_meta.audit_reference`, download `X-DLE-Audit-Reference` or deletion `audit_references`. Match the reference against `pending-reconciliation.jsonl` in the configured audit directory, the primary event and the replica. Compare the event hash where available. Record the associated request or run identifier and any deletion tombstone in the incident record. If evidence cannot be recovered, retain an explicit gap. A receipt alone does not verify the original event. Do not rerun a completed tool or deletion to repair logging.

## Verification scope

Windows Python 3.13.15, synthetic inputs and isolated SQLite databases. Two overlapping selections passed 564 and 498 tests respectively, covering 574 distinct passing test IDs. The post-refactor selection passed 184 tests. All three JUnit records show zero errors and failures and one common optional skip for missing Schemathesis. The full frontend suite passed 576 tests in 103 files. TypeScript, ESLint, Ruff lint and format, documentation references and generated contract index checks passed.

### Windows CI follow-up

The first #147 Windows run reported a sharing violation at database teardown
after desktop metrics. A regression test retained the SQLite reader and
confirmed it still accepted queries after the function returned. The metrics
reader now closes the handle explicitly. All 16 local backup and storage route
checks passed with the original teardown controls intact.

These are targeted backend runs. The complete backend suite, locked mypy environment, broader Windows connector ACL checks, signed installation, egress proof, installed recovery, accessibility, pilot, soak and independent acceptance remain outstanding. The earlier connector ACL issue has no passing replacement evidence here. No production or air-gap claim follows from this review.
