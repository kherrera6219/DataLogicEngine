# Python SDK API reference — v0.9.0

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-020 |
| Title | Python SDK API reference |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | Python integrators, maintainers and reviewers |

## Overview

This describes thin clients for the installed governed service, not a second
client-side reasoning engine. The package version (`0.9.0`) is defined in
[`pyproject.toml`](../pyproject.toml); production/public release of the current
application remains blocked.

## `UKGClient.gateway` / `UKGAsyncClient.gateway`

The supported `dle-gateway.v1` client contract offers `chat()`, governed
`stream()`, durable `create_run()`/`runs()`/`runs_page()`/`run()`/
`run_result()`/`cancel_run()`, active-request `cancel()`, `capabilities()`, and
client-owned `trace()` reads. `runs_page(*, limit=50, cursor=None, status=None)`
returns a `GatewayRunPage` for cursor pagination; `runs()` continues returning
`list[GatewayJob]`.

`GatewayResult` exposes:

- `governance_score`: measured governance score (`float | None`);
- `governance_score_measurement`: measurement metadata dict, when provided;
- `confidence_score`: deprecated alias mirroring `governance_score` (older
  gateways sending only `confidence_score` still populate `governance_score`);
- `sources`: cited sources in label order (`list[dict[str, Any]]`, empty from
  older gateways).

Requests use the installed service's scoped client key; provider credentials
never belong in the SDK process. See the package
[`README.md`](../README.md) for the reviewed KA plan/execute pattern.

## `UKGOverlay`

Asynchronous compatibility client for `POST /api/v1/gateway/chat`.

```python
UKGOverlay(
    *,
    base_url: str | None = None,
    api_key: str | None = None,
    timeout_s: float = 120.0,
    verify_tls: bool = True,
)

await overlay.run(
    *,
    query: str,
    user_id: str = "anonymous",
    session_id: str | None = None,
    correlation_id: str | None = None,
    meta: dict | None = None,
    temperature: float = 0.2,
    max_tokens: int = 1024,
    tier_override: str | None = None,
    mode: str = "standard",
    provider: str | None = None,
    model: str | None = None,
) -> dict
```

The completed result includes `answer`, `trace_id`, `contract_version`,
`status`, measured usage, evidence/claim summary fields, warnings, nullable
`governance_score`, and deprecated alias `confidence` (mirroring
`governance_score`). When the gateway returns HTTP 202 (queued offline),
`run()` returns a `GatewayQueuedReceipt`-shaped dict with `ok=False`.

## `UKGClient` / `UKGAsyncClient`

General synchronous and asynchronous HTTP clients. Both accept `base_url`,
`api_key`, `timeout`, retry count, and retry delay. Subclients expose sessions,
runs, exports, and compliance resources.

## `TruthEngine` / `TruthEngineAPI`

Deprecated names retained as thin synchronous clients to the governed gateway.
`TruthResult` carries nullable `governance_score` and deprecated alias
`confidence`. Supplying legacy TruthGate, memory, KA executor, or registry
components raises a clear migration error; these classes cannot create a second
execution pipeline.

## `WorkflowRunner`

Loads the bundled workflow metadata, selects a tier deterministically, and can
return a planning preview. It does not execute an answer.

## Data helpers

`CoordinateResolver17`, `Coordinate17`, and the optional `DSQPClient` are local
data/client helpers. Their output is not an authoritative governed result unless
it is submitted to and recorded by the installed backend.
