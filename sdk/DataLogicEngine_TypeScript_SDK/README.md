# DataLogicEngine TypeScript SDK

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-017 |
| Title | TypeScript SDK guide |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | TypeScript/JavaScript integrators, maintainers and reviewers |

## Overview

Thin TypeScript/JavaScript client (`@datalogicengine/sdk` `0.3.0`, per
[`package.json`](package.json)) for the installed `dle-gateway.v1` contract.
It never accepts provider credentials and never runs a second reasoning stack.

## Quick start

```ts
import { DataLogicEngineClient } from "@datalogicengine/sdk";

const client = new DataLogicEngineClient({
  apiKey: process.env.DATALOGICENGINE_API_KEY!,
});

const result = await client.chat([
  { role: "user", content: "Summarize the approved evidence." },
]);

console.log(result.response, result.run_id, result.governance_score);
```

`governance_score` is the gateway's measured governance score, or `null` when
it was not measured. `confidence_score` is a deprecated alias holding the same
value; responses from older gateways that send only `confidence_score` still
fill `governance_score`.

Synchronous chat retries are protected by an automatically generated
idempotency key. `client.stream()` exposes live governed stage events and
validation-gated answer chunks without claiming raw provider-token delivery.
The client also supports `capabilities()`, durable `createRun()`/`runs()`/`run()`/
`runResult()`/`cancelRun()`, active-request `cancel()`, and client-owned
`trace()` reads. Private-network use remains an installed qualification gate.

## Knowledge Algorithms

Knowledge Algorithms use a separate manifest-selected lifecycle. Review the
server plan before execution, pass the returned exact-plan token when
confirmation is required, then poll the principal-owned run:

```ts
const planned = await client.planKnowledgeAlgorithm("KA-004", {
  input: { query: "Validate this request." },
  idempotency_key: crypto.randomUUID(),
});

const queued = await client.executeKnowledgeAlgorithmPlan(
  planned.run.run_id,
  planned.confirmation_token ?? undefined,
);
const status = await client.knowledgeAlgorithmRun(queued.run.run_id);
const result = await client.knowledgeAlgorithmRunResult(status.run.run_id);
const trace = await client.knowledgeAlgorithmRunTrace(status.run.run_id);
```

The client also exposes `knowledgeAlgorithmRuns()`,
`cancelKnowledgeAlgorithmRun()`, `knowledgeAlgorithmRunArtifacts()`, and
`knowledgeAlgorithmRunEffects()`. The retained one-shot
`executeKnowledgeAlgorithm()` route is compatibility-only and rejects
high-risk or effect-oriented work that requires an exact reviewed plan.

## References

- [`docs/INTERFACE_INTEGRATION.md`](../../docs/INTERFACE_INTEGRATION.md) — gateway
  v1 contract, auth scopes, compatibility matrix, and release gates
- [`docs/contracts/gateway-v1-compatibility.json`](../../docs/contracts/gateway-v1-compatibility.json)
  — machine-readable `dle-gateway.v1` compatibility contract
- [`examples/gateway/README.md`](../../examples/gateway/README.md) — runnable
  integration patterns
