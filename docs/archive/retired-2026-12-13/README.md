# Documents retired on 2026-12-13

These files were moved out of the active tree during the December 13, 2026
documentation cleanup. Each one was either already marked superseded, described
a product shape that no longer applies (public Linux hosting, Sentry, uptime
monitors), or was a dated one-off report whose findings are closed or tracked
elsewhere. Nothing in code, CI or the documentation verifiers referenced them.
They are kept for traceability only.

| Retired file | Former path | Why it was retired |
|---|---|---|
| `deploy/DEPLOYMENT_CHECKLIST.md` | `deploy/` | Already marked superseded; public Linux/Nginx deployment concept |
| `deploy/PHASE1_DEPLOYMENT_CHECKLIST.md` | `deploy/` | Already marked superseded; hosted deployment and external monitoring |
| `deploy/SENTRY_ALERTS.md` | `deploy/` | Already marked retired; no approved crash-reporting egress |
| `tests/COMPLETE_TEST_COVERAGE_SUMMARY.md` | `tests/` | January 2026 coverage narrative; current coverage gates are in `docs/CI_QUALITY_POLICY.md` |
| `tests/PHASE_2_SUMMARY.md` | `tests/` | January 2026 test-phase narrative |
| `tests/TEST_IMPROVEMENTS_SUMMARY.md` | `tests/` | January 2026 test-phase narrative |
| `reports/*.md` (8 files) | `reports/` | Dated February–August 2026 review, alert and CI-repair snapshots |
| `reports/release-readiness/*.md` (2 files) | `reports/release-readiness/` | May 2026 local-first Phase 1 evidence, superseded by the Phase 19 program |
| `reports/app-readiness/ui-placeholder-audit.md` | `reports/app-readiness/` | May 2026 placeholder audit; later UI QC is in PR #125 |

`sdk/UKG_Python_SDK/HOW_TO_USE.md` was a three-line pointer to the SDK README
and was removed rather than archived.

Current documentation starts at [`docs/README.md`](../../README.md).
