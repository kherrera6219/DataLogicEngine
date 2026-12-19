# DataLogicEngine TODO history, December 13 checkpoint

> **Archived 2026-12-19.** This is the December 13 checkpoint from root
> `TODO.md` (document version v1.21.0), moved here verbatim when the December
> 19 checkpoint replaced it. Open items were carried forward to root
> [`TODO.md`](../../../TODO.md). Relative links were rewritten to resolve from
> this folder; the text is otherwise unchanged.

## December 13 checkpoint

See the [December 13 restart point](HANDOFF_2026-12-11_through_2026-12-13.md#december-13-restart-point).
Main is at `780f35d`.

- [x] Merge CR-B6 (effective egress configuration endpoint and CLI), the CR-B3
      gate file and the full Ruff gate (PR #118).
- [x] Merge Phase C local API hardening, CR-C1 to CR-C4 (PR #119). The same
      PR fixed the recurring "confidence formula produced no measurement"
      failure by relaxing KA plan per-node timeouts.
- [x] Clear the Next.js advisories with 16.5.1 (PR #121). GitHub reported
      zero open Dependabot alerts on December 13.
- [x] Move to Next.js 16.5.2, the December 15 security release. The
      critical Vite dev-server advisory was cleared with Vite 6.4.6 (PR #132).
- [x] Bring mypy to zero errors under a CI ratchet gate and fix the 79 real
      bugs behind the last errors (PRs #121, #122).
- [x] Apply `ruff format` repo-wide and gate it in CI (PR #124).
- [x] Fix the installed desktop QC findings, Diagnostics service status, the
      backend server startup and the compliance standards registry
      (PRs #125, #126).
- [x] Rename the governed score to `governance_score` (CR-D1/CR-D2) and block
      high-stakes requests that are unmeasured or below 0.995 (PRs #127, #130).
- [x] Expose `governance_score` in the Python SDK 0.8.0 and TypeScript SDK
      0.2.0, keeping `confidence_score` as a deprecated alias.
- [x] Move to OpenAI `gpt-6.3-astra` and Google `gemini-4-carbon`, with Gemini
      as the default (PR #129).
- [ ] Investigate the Deploy failure on main:
      `tests/unit/test_application_factory_isolation.py::test_create_app_builds_two_isolated_instances`
      fails intermittently in the full Linux Deploy suite since December 12
      and passes alone. Preserve
      the assertion.
- [ ] Triage the 13 CodeQL alerts that PR #124 re-flagged by moving lines.
- [ ] Apply the Next.js 16.5.x security patch released on or after
      December 15.
- [ ] The main Linux failure
      `test_evidence_dsqp_and_ka_are_causal_and_trace_matches_execution` seen
      at `a1e27513` did not recur in the main CI and Deploy runs checked on
      December 13, after PR #119's timeout fix. Its
      cause is not confirmed; reopen it if it fails again.
- [x] Build a model selector covering OpenAI, Gemini and Anthropic Claude
      models. The owner approved Anthropic and its official SDK on
      December 16; its client runs under the CR-B egress guard (httpx2
      variant). Installed acceptance with a real Anthropic key is still open.
- [ ] Synchronize the local `.venv` with `requirements.lock` (PyJWT 2.15.1,
      test-only `chromadb`).
