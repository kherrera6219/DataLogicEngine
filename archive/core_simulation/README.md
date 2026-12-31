# Legacy simulation archive

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-99-209 |
| Title | Archived legacy simulation package |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Archived |
| Assurance status | historical |
| Owner | Platform Engineering |
| Audience | Maintainers and auditors reviewing archived legacy simulation code |

CR-D3 moved these engines on 2026-12-25. The last live tree was
`91e379e2e78eb91ef8f6e61508d1a6f0a83ca62c`. These implementations
depended on missing algorithm infrastructure and could be mistaken for
the active job runner. They remain available to historical tests and
demos. The former refinement workflow explicitly rejects construction.
The tools directory preserves the twelve unavailable script bodies for review.

The production job runner lives under `backend/simulation`. The governed
answer workflow lives under `backend/governed_execution`. Both must stay
independent of this archive. The master workflow and location wrapper use
the location, refinement and three layer helpers under `core/orchestration`.
The sixth moved module, `memory_manager.py`, retains its tested memory types.
It never exported the requested structured manager. The separate manager
under `core/memory` also lacks the legacy add and update entry methods.
Master workflow refinement therefore retains its prior unavailable memory
binding. Its placeholder output cannot qualify a governed answer.

Six archived checks referenced a nonexistent backend package. Six database
and demonstration scripts required missing layer databases or the old
three-layer orchestrator. Their entry points now terminate with an explicit
error and point to their original source. Historical verification tools
including verify_updates, verify_deep_logic, verify_phase4_workflow and
verify_final_integration are excluded as acceptance evidence. A printed
success or a zero exit from those historical scripts cannot qualify a run.
The retained verify_layer5_new test expects LangGraph persona fields missing
from the surviving memory synthesis engine. No test is retired.
