# Changelog

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-019 |
| Title | Python SDK changelog |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | Python integrators, maintainers and reviewers |

## Unreleased

- Parse current and prior discovery responses. A successful offline acceptance
  returns a typed `GatewayQueuedReceipt`. Use the local owner's Replay Queue to
  review the receipt before choosing whether to replay. A replay can incur a
  charge.
- Added synchronous and asynchronous cursor traversal with `gateway.runs_page`
  (returning `GatewayRunPage` with optional `limit`, `cursor`, and `status`).
  Existing `gateway.runs` callers continue receiving a list.

## 0.9.0 (2026-12-17)

- Added `sources` to `GatewayResult`: the sources the answer cites, in label
  order. Web pages found by the provider's own web search carry their `url`
  and are marked `provider_reported` with `independently_verified: false`.
  Older gateways leave it empty.

## 0.8.0 (2026-12-16)

- Added `governance_score` and `governance_score_measurement` to `GatewayResult`,
  plus `governance_score` on `TruthResult` and the overlay `run()` result.
- `confidence_score` / `confidence` stay as deprecated aliases holding the same
  value. Older gateways that send only `confidence_score` still fill
  `governance_score`.
- Raised the minimum pydantic to 2.7 (needed for deprecated fields).

## 0.7.0 (2026-07-13)

- Added thin synchronous and asynchronous `dle-gateway.v1` clients.
- Added chat, live governed SSE, durable runs, result polling, cancellation,
  capability discovery, and client-owned trace retrieval.
- Added typed gateway errors, safe idempotent retry, and exact contract-version
  validation without any client-side provider or reasoning stack.
- Documented that provider credentials remain inside the installed service.

## 0.6.0 (2026-07-13)

- Removed duplicate client-owned provider and TruthEngine orchestration.
- Converted compatibility entry points into service-client shims over the
  canonical governed backend.

## 0.5.0 (2026-05-27)

- Added offline-capable `DSQPClient` that no longer depends on backend package imports.
- Kept `CoordinateResolver17` wired to bundled taxonomy JSON files for local/offline resolution.
- Updated package metadata and package data for SDK v0.5.0.

## 0.3.1 (2026-01-30)

- **Readiness**: Added `py.typed` marker for PEP 561 compliance.
- **Observability**: Added structured logging to `api_client` (duration, status, masked headers).
- **Versioning**: Added `X-API-Version` header to all requests.
- **Samples**: Added `examples/quickstart.py`.

## 0.3.0 (2026-01-05)

- Consolidated v0.2.0 + v0.2.1 into a single SDK release.
- TruthEngine v7.3 wired in as `ukg_sdk.truth_engine` with spec loader support.
- Added/updated KA execution hooks (live registry → execution map) and KA hooks.
- Added 10-layer stack, 12-step refinement, and FROST context-simulation modules.
- Maintained provider adapters (OpenAI / Azure OpenAI / Anthropic) and memory adapters.
