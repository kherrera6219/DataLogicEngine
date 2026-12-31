# DMRF vs Truth Engine boundary

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-04-011 |
| Title | DMRF TRUTH BOUNDARY |
| Document version | v1.0.1 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Engineers, operators, and technical reviewers |

Status note: source display corrected; installed verification remains open.

## Live path

1. **Gateway** admits the request and selects virtual model.
2. **GovernedExecutionOrchestrator** runs L1–L10.
3. **DMRF** contributes tier/axis routing and injection defense on that path.
4. **Truth integration** on the live path is adapter-level (gate/scores), not a second private generative workflow.
5. **TraceRun** stores evidence; Trace Explorer shows **trace data from traces** (the separate Truth Engine page
   was merged into it; `/truth-engine` redirects there).

## Naming

| Label in UI | Honest meaning |
|---|---|
| Trace Explorer truth summary (formerly the Truth Engine page) | Gate/decision trace data and scores from stored runs |
| Governance score (legacy UI label: `Average run confidence`, reading `confidence`) | Average numeric evidence-support score among available traces — not a separate AGI core or a calibrated probability of truth |

The source display distinguishes unavailable scores from a measured zero.
The owner approved the boundary above. Installed verification remains open in root
`TODO.md`; the earlier 4.4.6 installer predates the source change.

Public TruthCore entry points that process user queries must route through the **gateway / governed path** (enforced by `tests/governed_execution/test_single_path.py`).

## Not live product claims

- Standalone multi-agent TruthCore replacing the gateway
- Blockchain/web3 truth-link as required desktop dependency
