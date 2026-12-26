# ADR-0011 · Document control and task navigation

| Field | Value |
|---|---|
| Document ID | DLE-24-001 |
| Status | Reference |
| Decision date | 2026-12-26 |
| Owner | Platform Engineering |
| Decision authority | Kevin Herrera, product owner |

## Decision

Kevin authorized the documentation migration on the current branch on
2026-12-26. This work order extends the [production plan](../../PRODUCTION_COMPLETION_PLAN_2026.md)
sections 24 and 25. The [register](../document-register.json) owns identity,
review state, revision history, source dispositions and collection releases.
The existing configuration becomes a generated compatibility view. The
[portal](../README.md) links to task navigation and the numbered catalog.

Raise the hand-maintained cap from 30 to exactly 32. The two additions
have separate responsibilities.

| Document | Owner | Audience | Review trigger | Requirement |
|---|---|---|---|---|
| Standards | Platform Engineering | Authors and reviewers | Policy or validation change | Define how to control a document from creation through retirement. |
| Handbook | Product Engineering | Evaluators, operators and developers | Workflow or evidence change | Route readers to a task and a way to check its outcome. |

The lifecycle plan retains release policy and delegates editorial controls
to the standards. The new standards follow the archived
[July edition](../archive/phase-16/DOCUMENTATION_STANDARDS.md) through the
Phase 16 consolidation. Preserve all 72 archive routes and their hashes.
The previous approval applies to those routes alone.

## Scope and acceptance

Scope covers the root README, agent instructions, the 30 controlled
headers, the User Guide exercise, lifecycle policy, documentation controls
and navigation under docs, the compatibility configuration, documentation
generators and validators, their unit tests and the CI documentation check.
The existing remediation program retains its own gates.

Verify unique permanent IDs, all 32 controlled headers, complete dispositions,
local links, deterministic generated views, revision history and the Phase 16
replacement checks. The exercise requires separate execution evidence before
it can be presented as an installed walkthrough. Production release remains
blocked. The first collection captures the working tree and requires owner
review before publication.
