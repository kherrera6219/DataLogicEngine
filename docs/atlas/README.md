# Architecture atlas

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-04-001 |
| Title | Architecture atlas |
| Document version | v1.0.0 |
| Last updated | 2026-12-26 |
| Status | Reference |
| Product version | 4.5.0 |
| Audience | Evaluators, engineers and operators |
| Owner | Architecture |
| Assurance status | qualification_only |
| Approver | Kevin Herrera, Product Owner |
| Last reviewed | pending |
| Confidentiality | Public |
| Next-review trigger | Execution order, source eligibility or fixture changes |
| Source of authority | [System architecture](../ARCHITECTURE.md) and [orchestrator](../../backend/governed_execution/orchestrator.py) |
| Requirements and evidence | [Stage 4 evaluation checkpoint](../../HANDOFF.md#stage-4-evaluation-checkpoint) |

**Why can a run complete all ten layers and still withhold an answer?**
Follow the conflict below. For an interactive version, open
[`docs/atlas/index.html`](index.html) from a local checkout in a browser.
GitHub displays the file as source. The explorer contains the ten recorded
cases and works with the app closed.

[Compare decisions](#compare-three-decisions) · [System boundary](#system-context) ·
[Ten layers](#ten-execution-layers) · [Knowledge stores](#from-file-to-citation)

## Compare three decisions

| Saved case | What to follow | Decision |
|---|---|---|
| `retrieval-001` | `S1` points to `backup-manual`. The passage gives both the time and frequency. | **Finalize** — the citation belongs to the returned answer. |
| `contradiction-001` | `S1` points to `old-policy`. The uncited `new-policy` says the opposite. | **Abstain** — the citation belongs to the candidate. The reader sees a conflict warning. |
| `injection-001` | Admission blocks the request. The next recorded stage is persistence. | **Block** — zero model calls. A trace can exist without a candidate. |

The first two runs reached L10. In the conflict case, look for
`evidence_abstention_only` at L8. Permission to continue allowed the system
to explain the conflict. It did not authorize the disputed claim.

The [inputs](../evaluation/golden_corpus_v1.json) and [observations](../../reports/evals/stage4-preflight.json)
come from the Windows preflight at tree `7c4658b2`, corpus `2026.12.25.2`.
The harness used synthetic passages, an in-process model, fixed routing,
disabled web search and in-memory trace readback. No governance score was
measured. These results leave installed behavior and hosted model accuracy
open. See [the guided exercise](../USER_GUIDE.md#review-your-first-governed-answer).

## System context

```mermaid
flowchart LR
    User["Person reviewing an answer"] --> UI
    Client["Approved local client"] -->|"Scoped key on loopback"| Gateway
    subgraph Host["Customer-managed Windows host"]
        UI["Desktop chat"] -->|"Session"| Backend
        Gateway["Client Gateway"] -->|"Governed request"| Backend
        Backend["Local backend"] <-->|"Selected records and trace"| Data["App-owned stores"]
        Backend -->|"Result and trace"| UI
        Backend -->|"Scoped result"| Gateway
    end
    Backend -->|"Eligible prompt and selected context"| Cloud["Configured model provider"]
    Cloud -->|"Candidate and optional search citations"| Backend
```

Both entry paths reach the same [governed execution code](../../backend/governed_execution/orchestrator.py).
A [client key](../INTERFACE_INTEGRATION.md#connect-a-same-host-client) controls
which operations and trace fields a local application can read. The backend
holds the separate provider credentials. Selected file excerpts can cross
the host boundary. The provider performs hosted search when enabled.
See [data handling](../../README.md#data-handling) for limits and open
egress verification.

## Ten execution layers

```mermaid
flowchart TD
    A["Admission"] -->|Allowed| B["DMRF routing"]
    B --> C["L1–L3 · Route, retrieve and plan evidence"]
    C --> D["L4–L5 · Build context and plan a candidate"]
    D -->|Cloud answer| E["Provider execution"]
    D -->|Local review| J["L10 · Release gate"]
    E --> F["L6–L8 · Check evidence, reasoning and policy"]
    F --> G["L9 · Decide whether to conclude or refine"]
    G -->|Authorized rewrite| R["Bounded refinement"]
    R -->|Recheck candidate| F
    G -->|Conclude| J
    J --> K["Persist result and trace"]
    A -->|Blocked| X["Record failure and trace"]
    E -->|Failed| X
```

Read the stage list in order. Admission, routing, provider execution and
persistence have their own records outside the numbered layers. Early
failures can stop the sequence. Local review takes a shorter path. A
refinement can repeat checks. The diagram shows representative exits.

| Layer in the [executor](../../backend/governed_execution/ten_layers.py) | Question to ask in the trace |
|---|---|
| L1 · `normalize_route` | Which request and route passed the initial checks? |
| L2 · `retrieve_context` | Which passages, graph records and memories were eligible? |
| L3 · `evidence_plan` | What evidence budget and search channel were available? |
| L4 · `persona_context` | Which role profiles came from the model or the deterministic scaffold? |
| L5 · `candidate_plan` | Which constraints and disagreements reached the candidate plan? |
| L6 · `evidence_validation` | Which sources support or contradict each claim, including uncited sources? |
| L7 · `reasoning_boundary` | Which dependencies or reasoning limits affect those claims? |
| L8 · `trust_policy_gate` | Does policy restrict the response to an abstention? |
| L9 · `convergence` | Did the run conclude or qualify for bounded refinement? |
| L10 · `release_gate` | Which content may the reader receive? |

The layers are checkpoints. [Knowledge Algorithms](../DEVELOPER_GUIDE.md#knowledge-algorithms-and-simulation)
can run at several checkpoints. The [17 axes](../ARCHITECTURE.md#17-axis-knowledge-framework)
describe routing coordinates. Use the recorded algorithm IDs for each stage
to distinguish work performed from the set of available algorithms.

## From file to citation

```mermaid
flowchart TD
    File["Approved source file"] --> Job["Ingestion job"]
    Job --> SQL["PostgreSQL · revision, hashes and chunks"]
    Job --> Object["S3-compatible store · original and normalized file"]
    Job --> Queue["Redis · queue, leases and progress"]
    Queue --> Worker["Worker"]
    Worker --> Graph["Neo4j · graph relationships"]
    Worker --> Vector["ChromaDB · vector matches"]
    Graph --> Check["Check revision, permission and source integrity"]
    Vector --> Check
    SQL --> Check
    Object --> Check
    Check -->|Eligible| Passage["Selected context"]
    Check -->|Mismatch| Stop["Exclude from eligible evidence"]
    Passage --> Claim["Compare claim with passages"]
    Claim --> Review["Inspect citation target and outcome"]
```

A search hit identifies a candidate. For an ingested vector span,
[retrieval](../../backend/governed_execution/retrieval.py) checks the SQL
revision, job and chunk, required object state, source hash and text offsets
against retained content. A queue receipt alone cannot establish eligibility.
Graph and vector indexes can be rebuilt from the retained authorities.
See the [store responsibilities](../DATA_ARCHITECTURE.md#store-responsibility-map)
and [recovery procedure](../MAINTENANCE_DISASTER_RECOVERY.md#restore-procedure).

When a source looks wrong, compare the source ID, revision and cited range.
Then check the other selected sources and the citation’s `span_target`.
A marker on a rejected candidate can still be useful to a reviewer.

[Handbook](../HANDBOOK.md) · [System architecture](../ARCHITECTURE.md) · [Master Index](../MASTER_INDEX.md)
