# DataLogicEngine accessibility conformance report

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-006 |
| Title | Accessibility conformance report |
| Document version | v1.2.6 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | not_evaluated |
| Audience | Users, accessibility specialists, product/quality engineering, procurement, and release authority |
| Owner | Accessibility Review |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | UI implementation, automated accessibility/keyboard evidence, manual checklist, and retained packaged validation plan |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | UI route/control/content/theme, framework, accessibility test, assistive technology, finding, or release change |
| Requirements and evidence | Product requirement DLE-QR-001, app-readiness reports, Phase 12/13 evidence, manual NVDA record, and independent review |

## Report status

This is not a VPAT, ACR certification, WCAG conformance claim, or procurement
attestation. Product 4.6.0 remains `not_evaluated` for final accessibility
conformance because the exact signed installed candidate has not completed
packaged visual/scaling/high-contrast checks, manual keyboard and NVDA testing,
unfamiliar-user documentation walkthrough, or independent accessibility review.
The Electron launch and automated source/browser accessibility results are
recorded checkpoints, not exact-current-source or installed conformance. A
targeted Analytics accessibility scan passed during PR #91 source verification;
the available 4.6.0 engineering installer has not completed installed visual,
scaling, high-contrast, keyboard, or NVDA
acceptance. None of these results replaces manual or independent review.

## Product and evaluation scope

The scope is the Windows 11 x64 Electron desktop application, including public/
disclosure routes, Dashboard, Chat, Session Library, Runs/Trace Explorer,
Analytics, Knowledge (Sources and Graph tabs), Simulations, the Tools group
(Diagnostics, Algorithms, and Run History), MCP, Settings/Privacy, Profile,
and single-owner Admin surfaces. It includes normal, empty, loading, unavailable,
blocked, failed, validation, confirmation, progress, success, and recovery states.

The backend/API and generated/exported documents are assessed where their output
is presented to a user or accessibility professional. Unsupported public web,
mobile, macOS, and Linux surfaces are outside the 4.6.0 product scope.

## Current automated evidence

| Evidence | Current result | Limit |
|---|---|---|
| CI a11y gate (`.github/workflows/ci.yml`) | **Hard gate** (`continue-on-error: true` removed under UP-5.8 / `OG-13`); runs `npm run test:a11y:ci` against 27 current routes in `frontend/scripts/run-a11y-ci.mjs` | Requires a green CI run on current source; automated axe checks do not prove WCAG conformance or assistive-technology usability |
| Local `npm run test:a11y:ci` attempt (2026-12-31) | **Not passed locally (exit 1)** — `browserType.launch: Executable doesn't exist` (`chromium_headless_shell-1248\chrome-headless-shell-win64\chrome-headless-shell.exe`); `next start` also warned about `output: standalone` | Must run in CI (where Playwright Chromium is installed) or after local Playwright browser setup; verify `output: standalone` server behavior |
| Historical axe route sweep | `reports/app-readiness/a11y-ci-report.json` (`2026-08-09T03:12:29.308Z`) records 28 production routes with `0` detected axe violations (predates navigation cleanup merging `/graph` into `/knowledge?tab=graph`) | Historical checkpoint only; not bound to current source or signed 4.6.0 installer |
| Browser readiness/keyboard workflows | 10/10 workflows passed at recorded checkpoint | Covers named paths, not every control/state or native Electron behavior |
| Production control inventory | Source inventory reports zero enabled controls without an obvious action | Does not prove accessible name, focus order, effect, or durable outcome |
| Targeted Analytics scan | Passed during PR #91 source verification | Does not replace a current full route sweep, installed review, or assistive-technology testing |
| Frontend unit/lint/typecheck/build (2026-12-31) | `vitest run` (`110` files, `749` passed), `eslint` (exit 0), `typecheck` (exit 0), `next build` (`31/31` routes, exit 0) | Does not replace browser a11y, visual/manual, or AT review |

The evidence is source/browser checkpoint evidence. It must be regenerated and
bound to the final signed installer, Windows build, display settings, browser/
Electron runtime, and test tooling before release.

## Evaluation criteria

Final review shall cover at least:

- keyboard-only operation, logical focus order, visible focus, no traps, skip/
  landmark/navigation behavior, dialogs, menus, tabs, grids, trees, and complex
  graph/trace controls;
- accessible names, roles, states, descriptions, relationships, headings,
  labels/instructions, required/invalid/error/status announcements, and dynamic
  updates;
- color contrast, non-color meaning, icons, charts/graphs, evidence/confidence/
  status semantics, light/dark/high-contrast themes, and Windows forced colors;
- 100%, 125%, 150%, 200%, and supported high-DPI/multi-monitor behavior without
  lost content, overlap, clipping, or two-dimensional scrolling where avoidable;
- text resizing, zoom, responsive desktop window bounds, reflow, spacing, and
  long/error/localized-like content;
- NVDA reading order, forms, tables, live regions, dialogs, route changes,
  progress, validation, error recovery, trace/evidence review, and data controls;
- motion/animation, timing, cancellation, repeated entry, authentication,
  clipboard/download/export, and privacy/security interactions;
- installer, first-run/readiness blocker, provider configuration, backup/restore,
  update/rollback, support bundle, and uninstall data-choice accessibility;
- canonical user, installation, operations, troubleshooting, privacy, and AI
  documentation structure and readability.

## Manual NVDA protocol

Run on the exact signed candidate with a recorded Windows and NVDA version.
Start NVDA before launch, navigate every primary route without a mouse, operate
representative create/read/update/delete/recovery workflows, inspect dialogs and
async announcements, and compare spoken role/name/state/value/error/progress with
the visible and actual backend outcome. Repeat critical paths at high contrast
and 200% scaling.

Record tester, assistive technology, input devices, display/scaling, app/installer
hash, route/state, steps, expected/actual, severity, evidence, correction, retest,
and reviewer disposition. The existing NVDA checklist
(`reports/app-readiness/nvda-manual-checklist.md`) says it was not executed
in that environment; it is not a pass.

## Manual ACR/VPAT human-gate checklist (`OG-13` — `pending_manual_review`)

Owner: Kevin Herrera. All items below remain **`pending_manual_review`** until
executed on the exact signed Windows 11 x64 candidate installer and recorded with
tester name, date, Windows build, NVDA version, display scaling, and installer
SHA-256.

| ID | Check | Scope | Status | Evidence / Notes |
|---|---|---|---|---|
| `OG-13.1` | NVDA screen reader walkthrough | Launch NVDA before app; inspect Dashboard, Chat, Trace Explorer (`/runs`), Analytics, Knowledge (Sources & Graph), Simulations, Tools (Diagnostics, Algorithms, Run History), MCP, Settings/Privacy, Profile, Admin; verify spoken role/name/state/live-region announcements match visible and backend outcome | `pending_manual_review` | See `reports/app-readiness/nvda-manual-checklist.md` |
| `OG-13.2` | Keyboard-only navigation | Complete primary CRUD/chat/trace/export/settings flows using keyboard only (`Tab`, `Shift+Tab`, arrows, `Enter`, `Space`, `Esc`); confirm visible focus, logical order, skip link, and zero focus traps across dialogs, menus, tabs, grids, and graph/trace controls | `pending_manual_review` | Not executed on signed candidate |
| `OG-13.3` | Display scaling & high-DPI (125%–200%) | Verify layout, text reflow, truncation, dialogs, and controls at 100%, 125%, 150%, and 200% Windows scaling (plus multi-monitor DPI transitions where supported) with zero lost content or overlapping controls | `pending_manual_review` | Not executed on signed candidate |
| `OG-13.4` | Windows forced-colors & themes | Verify light, dark, and Windows forced-colors / high-contrast modes for contrast, focus indicators, non-color status meaning, icons, charts/graphs, and governance-score badges | `pending_manual_review` | Not executed on signed candidate |
| `OG-13.5` | Native Electron & OS dialogs | Verify native file/folder pickers, save/export dialogs, confirmation/alert prompts, installer/first-run blockers, update/rollback notices, support-bundle export, and uninstall data-choice dialogs via keyboard and NVDA | `pending_manual_review` | Not executed on signed candidate |
| `OG-13.6` | Current-source CI a11y sweep | Confirm green GitHub CI `frontend-build` `Run Frontend Accessibility Sweep` (hard gate, 27 routes in `frontend/scripts/run-a11y-ci.mjs`) on the release commit; attach report artifact | `pending_manual_review` | Local run 2026-12-31 blocked by missing Playwright Chromium binary |

Sign-off record (to complete at release gate):

- Tester / reviewer: `pending_manual_review`
- Date: `pending_manual_review`
- Windows 11 build: `pending_manual_review`
- NVDA version: `pending_manual_review`
- Installer SHA-256: `pending_manual_review`
- Final disposition: `not_evaluated` / `pending_manual_review`

## Streaming UX and local diagnostics controls (UP-7.16)

Source-level updates in `ChatInterface.tsx` and `LiveTracePanel.tsx` add the
following keyboard, focus, timing, and disclosure controls (verified by Vitest
unit tests only; manual `OG-13` NVDA, high-DPI, and forced-colors acceptance
remains `pending_manual_review`):

- **Discoverable composer shortcut hint:** visible `<kbd>Ctrl+Enter</kbd> to send`
  hint linked to the message composer via `aria-describedby="chat-composer-shortcuts"`
  alongside `aria-keyshortcuts="Control+Enter Meta+Enter"`.
- **Inline active governed stage indicator:** `role="status"` / `aria-live="polite"`
  pill in the composer row displaying `"Preparing governed request…"`, the active
  stage name reported by `LiveTracePanel`, or `"Running governed pipeline…"` when
  the trace drawer is collapsed.
- **Cancel/Abort focus restoration:** activating `Cancel` restores keyboard focus
  directly to the message composer for both pre-dispatch and dispatched gateway
  requests.
- **Live Trace elapsed timer:** `tabular-nums` elapsed clock (`MM:SS` / `H:MM:SS`)
  shown during active runs (and static total duration when both `created_at` and
  `completed_at` are recorded), marked `aria-live="off"` to prevent per-second
  screen-reader announcements.
- **Expandable local `TraceSpan` inspector:** each Trace Log stage disclosure
  (`<details>` / `<summary>` with `focus-visible:ring-2`) exposes a labeled
  `role="group"` metadata panel (`stage_id`, `sequence`, `layer`, `step`,
  `type`, `duration`, `recorded`, and `error_code`) stored locally in TraceStore.
- **Honest local-diagnostics labeling:** `LiveTracePanel` displays
  `Local-only diagnostics · Zero telemetry` to clarify that trace inspection is
  strictly local with zero outbound telemetry export.

## Current design/control observations

The UI uses semantic routes/components, labeled controls, explicit unavailable
and error states, confirmation for destructive actions, truthful `not measured`
data, keyboard-tested navigation, and corrected contrast findings. Unsupported
or actionless controls were removed/disabled rather than presented as functional.

Remaining risk is material: automated tools can miss focus loss, inaccessible
canvas/graph semantics, noisy or absent announcements, incorrect control
relationships, scaling/forced-color defects, Electron/native-dialog behavior,
and workflow outcomes that are visually clear but not perceivable through NVDA.

## Findings and conformance disposition

Accessibility findings use severity, affected requirement/route/control/state,
reproduction environment, user impact, evidence, remediation, regression test,
and exact-artifact retest. P0/P1 and unaccepted P2 findings block release.
Exceptions require an owner, alternative access, scope, rationale, expiration,
and independent review; they do not become general conformance.

No WCAG level, Section 508, EN 301 549, Microsoft accessibility, or other formal
conformance is asserted. Final status remains `not_evaluated`, and production/
public release is **NO-GO**, until the manual packaged and independent evidence is
complete and the release authority records a truthful criterion-by-criterion
disposition.
