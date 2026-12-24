# DataLogicEngine Session Handoff

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-006 |
| Title | Current checkpoint and next action |
| Document version | v1.25.0 |
| Product version | 4.5.0 |
| Status | active |
| Audience | Product owner, maintainers, release reviewers, and the next execution session |
| Owner | Production Program Owner |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `PRODUCTION_COMPLETION_PLAN_2026.md`, `TODO.md`, and validated evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-24 |
| Next-review trigger | Every checkpoint, handoff, blocker, or release-decision change |
| Requirements and evidence | Active plan, open-work ledger, and `reports/production-readiness/2026/` |
| Active plan | `PRODUCTION_COMPLETION_PLAN_2026.md` v1.84.0 (release program) |
| Supporting compliance program | `docs/compliance/REMEDIATION_PLAN.md` (CR-A0 … CR-G12). Phase A remains open; owner authorized Phase B to proceed before its disposition on 2026-11-16. Phase C source work and CR-D1/CR-D2 are merged. Agent entry point: `AGENTS.md`. |
| Supporting update plan | `docs/audits/DataLogicEngine_Consolidated_Update_Plan_2026-08-18.md` (CU-2 4.4.3 exact-source portable engineering rebuild is complete while fresh-installed/provider/signing proof remains open; CU-3 decision-gated; CU-4 copy-only scope owner-approved and deferred until after CU-2; CU-5 source/publication partial) |
| Supporting installed-chat repair plan | `docs/audits/INSTALLED_GOVERNED_CHAT_REPAIR_PLAN_2026-08-26.md` (source work through CHAT-QC-05 and the 4.4.6 clean-commit engineering rebuild are complete; installed CHAT-QC-06 acceptance remains open) |
| Completed phase | Phase 18 closed incomplete with unresolved integration transferred without waiver |
| Current phase | Phase 19 release program with compliance remediation Phases B and D in progress. Source review baseline `eeab648` with #142. Installed acceptance, signing, lifecycle, Phase A and CP19-M remain open. |
| Release verdict | Production/public release: **NO-GO** |
| Historical handoff | `docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md` and `docs/archive/session-history/HANDOFF_through_2026-07-12.md` |

## December 24 restart point

**Local engineering only. Stage 0 and Phase A are open.** The local project
files match the reviewed 4.5.0 tree at `cbeb9673` after line-ending
normalization and exclusion of one additional audit document. Keep the
existing checkout changes separate. The installed December 18 application
has no verified link to this source. Production and publication remain blocked.

Start with the [Windows baseline](reports/remediation/2026-12-24-CR-A0-local/BASELINE.md)
and [remaining work](TODO.md#december-24-checkpoint). The corrected full
run on the original snapshot had 4,053 passes, 29 connector failures,
19 skips and zero setup or collection errors. Seven test dependency
versions differed from the lock. The original run also exposed a directory
containment defect. The separate local repair passed all 55 selected tests.
The patched source collected 4,104 cases, including all 4,101 previous cases.
A full run on the repaired source is still due.

**Next Windows action.** On an isolated standard-user host outside the
nested AppContainer, verify the exact test locks, compatible and
incompatible file permissions, junctions and connector profile creation.
Use a disposable Neo4j database and confirm the test and application
resolve the same service. Rerun the complete suite. Keep the first
failed evidence, the Windows required check and the Phase A decision open
until the [qualification criteria](docs/compliance/README.md) are met.

**Next memory check.** Use an isolated store and the same two independent
30-day sources for both candidates. Compare a valid 30-day answer with
the 90-day substitution through the actual release and memory path.
Inspect the stored record and exact recall after restart, including the
different-owner denial. Do not infer storage behavior from the validator
score alone. Keep the metric-repair stop, signed-candidate requirements
and existing Phase B exception in place.

## December 21 restart point

Start with the [4.5.0 remediation record](docs/audits/DataLogicEngine_Remediation_2026-12-21.md)
and [open release checks](TODO.md#december-21-checkpoint). The integrated
source includes #142, the client gateway changes and the December 21 fixes.
A source merge does not update installed workstations. Record the candidate
commit and installer hash before starting installed qualification.

For interrupted recovery, preserve both directories and the marker. For
degraded audit writes, reconcile the reference without replaying the action.
See the [operator procedure](docs/audits/DataLogicEngine_Remediation_2026-12-21.md#recovery-and-reconciliation).

## December 13 restart point

On December 13, main was at `780f35d`. Everything from PR #118 through PR #130 is merged. On
that commit the CI/CD Pipeline and Security Scan workflows pass. The Deploy
workflow fails one Linux test,
`tests/unit/test_application_factory_isolation.py::test_create_app_builds_two_isolated_instances`
(3,992 passed, 26 skipped). It has failed intermittently in the full Linux
Deploy suite since December 12 and passes on its own. Investigate it without weakening the assertion.

### What changed since December 10

- **Egress readout and audit gate (PR #118).** CR-B6 added the owner-only
  `GET /api/v1/admin/gateway/egress-configuration` endpoint and the
  `--print-egress-configuration` backend option. CR-B3 added the gate file
  `tests/security/test_egress_audit.py`. CI runs the full `ruff check .`.
- **Local API hardening, Phase C (PR #119).** The packaged listener accepts
  loopback only (CR-C1). Anonymous GET access is limited to seven recorded
  probe and sign-in routes (CR-C2). Audit-log reads verify the hash chain
  and raise `AuditChainError` on a broken log, and `--verify-audit-log`
  checks it from the command line (CR-C3). The backend warns when it runs
  elevated (CR-C4). The same PR fixed the recurring "confidence formula
  produced no measurement" CI failure, which came from KA plan timeouts, and
  moved LangChain to 1.6 to clear the orjson advisories.
- **Types and frontend (PRs #121, #122).** Next.js moved to 16.5.1. mypy is
  at zero errors under a CI ratchet gate (`scripts/dev/check_mypy_baseline.py`,
  `config/mypy-baseline.json`). The 79 real bugs behind the last errors are
  fixed. Axis 13 gained an `attributes` column (Alembic `d4e5f6a7b8c9`).
- **Formatting (PR #124).** The Python tree is `ruff format`-clean, and CI
  runs `ruff format --check .`.
- **Desktop QC (PRs #125, #126).** Sidebar navigation works in the installed
  app. The CSP allows the loopback WebSocket. Packaged builds refuse remote
  debugging and Node inspection. Both themes meet WCAG AA contrast. The
  health check is no longer rate-limited. Diagnostics now reports
  `api_gateway` and `workers` correctly. The backend starts through
  `backend/desktop_server.py`, which never enables the Werkzeug debugger in a
  frozen build. The Compliance page has a working standards registry seeded
  with NIST CSF 2.0 and SP 800-53 Rev. 5.
- **Governance score, Phase D (PRs #123, #127, #130).** The governed
  confidence score is now `governance_score` (CR-D1/CR-D2). The old
  `confidence_*` API fields remain as deprecated aliases, and the database is
  unchanged. A high-stakes request is blocked when its score cannot be
  measured, and since PR #130 also when a measured score is below 0.995.
- **Models (PR #129).** OpenAI `gpt-6.3-astra` (High reasoning) and Google
  `gemini-4-carbon`. Gemini is the everyday default. Alembic `e5f6a7b8c9d0`
  moves saved selections forward and is the `data_plane_schema` head.

GitHub reported zero open Dependabot alerts on December 13. Thirteen
CodeQL alerts that the formatting PR re-flagged by moving lines are waiting
for triage in the repository's Security tab.

### Owner decisions on record

- Use Gemini for routine testing. Use OpenAI (Astra) only when a test needs
  it, because it costs about four times as much.
- The score name is `governance_score`. The API keeps the old fields as
  deprecated aliases, with no database migration.
- High-stakes requests fail closed at the 0.995 gate, whether the score is
  missing or measured low.
- Schema mismatches are fixed by matching code to the schema. Extra fields go
  in the `attributes` JSON. Axis 13 was the one exception and got a migration.

### Resume in this order

1. Investigate the Deploy failure in `test_application_factory_isolation.py`
   without weakening it.
2. Triage the 13 CodeQL alerts.
3. Apply the Next.js 16.5.x security patch released on or after December 15.
4. Phase B: CR-B4/CR-B5 whole-product air-gap proof and a dated egress
   attestation from real network observation; decide whether model egress
   auditing is on by default (CR-B3); verify CR-B6 in an installed build.
5. Phase D: CR-D3 to CR-D6.
6. Model selector: OpenAI, Gemini and Anthropic Claude lineups ship in the
   provider manifest (owner approved Anthropic and its SDK on December 16).
   Open: installed acceptance with a real Anthropic key, and the same
   CR-B4/CR-B5 egress proof for `api.anthropic.com`.
7. Release gates: EV code signing (CR-E4), the FIPS-capable crypto layer
   (CR-E6), the labeled evaluation set (CR-F2), installed acceptance, and
   CP19-M.
8. The owner still has to require the **Windows Backend Tests** check on
   `main` and record the Phase A disposition. The `main` ruleset currently
   only blocks force-pushes.

Production/public release remains **NO-GO**.

## Approved product boundary

- Local-first, single-owner Windows 11 x64 application.
- The versioned API gateway is the primary integration surface.
- Electron is the complete control, configuration, administration, audit,
  observability, support, and validation application.
- Built-in chat is the reference client for the same canonical governed
  request path used by approved clients.
- PostgreSQL, Redis, Neo4j, ChromaDB, and app-owned S3-compatible object store
  are required app-owned production services.
- OpenAI and Google are the supported optional model providers. Any other
  provider needs an owner decision and the CR-B egress controls.
- Cloud SaaS, multi-tenancy, Kubernetes, mobile, macOS/Linux packaging, public
  registration, and public-internet gateway exposure are out of scope.

## Phase rules

- Work one numbered phase at a time.
- Add tests that expose the defect before implementing behavior.
- Run focused and cross-system validation at each checkpoint.
- Validate the packaged application whenever runtime behavior changes.
- Store redacted evidence under the current phase directory.
- Update `TODO.md`, this handoff, and affected source-of-truth documents at
  each validated checkpoint.
- Commit only after a validated engineering checkpoint or full phase exit gate;
  installed-only deferrals must remain explicit release blockers.

## History

Earlier checkpoints, from the July 12 plan reset through the December 10
restart point, are in
[`docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md`](docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md).
Older history is in
[`docs/archive/session-history/HANDOFF_through_2026-07-12.md`](docs/archive/session-history/HANDOFF_through_2026-07-12.md).
