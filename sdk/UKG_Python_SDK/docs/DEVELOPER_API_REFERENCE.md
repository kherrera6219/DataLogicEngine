# SDK developer contract — v0.9.0

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-021 |
| Title | Python SDK developer reference |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | API Engineering |
| Audience | SDK maintainers, backend engineers and reviewers |

## Overview

The Python package (`ukg-sdk` `0.9.0`, per [`pyproject.toml`](../pyproject.toml))
is a client boundary. The installed backend is the sole owner of the
`governed.v1` request lifecycle and its trace transaction. The current public
SDK also exposes `dle-gateway.v1` chat, governed streaming, durable jobs
(including cursor-paginated `runs_page()`), cancellation, capabilities, and
client-owned trace reads through `UKGClient.gateway` and
`UKGAsyncClient.gateway`.

## Supported architecture

1. The client sends a request to `/api/v1/gateway/chat`.
2. The backend performs admission, DMRF routing, retrieval, deterministic DSQP,
   TruthCore/KA preflight, provider execution, validation, and persistence.
3. The client returns the backend trace ID and measured fields without inventing
   governance scores, stages, durations, or local audit events.

SDK code must not call a model provider directly as part of a product request,
run a local KA safety pipeline, reconstruct DSQP, or synthesize a second trace.
Client-side provider adapter modules (`ukg_sdk/providers/`) were removed and are
not present in this package.

## Compatibility testing

The SDK suite uses an HTTP mock transport and asserts:

- the request targets `/api/v1/gateway/chat`;
- an object passed through the deprecated `provider=` parameter is never called;
- returned `contract_version`, `status`, trace ID, nullable `governance_score`
  (and `governance_score_measurement`), and deprecated `confidence` /
  `confidence_score` aliases are preserved without silent conflict;
- legacy `TruthEngine` names use the same service boundary;
- the overlay has no KA-061 or DSQP execution hooks.

Installed OpenAI/Anthropic/Google qualification remains an open exact-artifact
release gate and is not satisfied by SDK unit tests.
