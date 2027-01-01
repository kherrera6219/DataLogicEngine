# Gateway compatibility and deprecation policy

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-03-013 |
| Title | Gateway compatibility and deprecation policy |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Assurance status | qualification_only |
| Audience | Integrators, SDK maintainers, security reviewers and release reviewers |
| Owner | Platform Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `docs/contracts/gateway-v1-compatibility.json`, `docs/openapi.yaml` and `ADR-0012` |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Change to `dle-gateway.v1`, provider allowlist, legacy API prefixes or v2 deprecation schedule |
| Requirements and evidence | Gateway compatibility contract, OpenAPI specification, SDK parity tests and runtime route table |

## Scope

This reference documents wire compatibility for `dle-gateway.v1`, supported
Cloud-BYOK providers, the `Sunset` policy for legacy unversioned `/api/*`
mirrors, and the planned v2 rename of `minio_ciphertext` to
`object_store_ciphertext`.

Authoritative machine-readable contracts:

- [gateway-v1-compatibility.json](contracts/gateway-v1-compatibility.json)
- [openapi.yaml](openapi.yaml)
- [ADR-0012 Cloud-BYOK-only generative boundary](adr/ADR-0012-cloud-byok-only-generative-boundary.md)

## Supported Cloud-BYOK providers (`dle-gateway.v1`)

Under [ADR-0012](adr/ADR-0012-cloud-byok-only-generative-boundary.md)
(`G-GEN=B0`), DataLogicEngine enforces a Cloud-BYOK-only generative posture:

- `generative_locality`: `"cloud_byok"`
- `local_model_acceleration`: `false`

| Provider identifier | Status in `dle-gateway.v1` | Notes |
|---|---|---|
| `openai` | Supported | Owner-supplied API key; optional provider-hosted web search |
| `google` (alias: `gemini`) | Supported | Owner-supplied API key; default provider; optional provider-hosted web search |
| `anthropic` | Supported | Owner-supplied API key; optional provider-hosted web search |

Local generative model runtimes (Ollama, vLLM, LM Studio) are deferred out of
scope for the 4.6.x release track and are not exposed by `dle-gateway.v1`.

## Legacy unversioned `/api/*` `Sunset` policy

New and native clients must call `/api/v1/*` (or the OpenAI-compatible
`/v1/models` and `/v1/chat/completions` endpoints).

Legacy unversioned `/api/*` mirror prefixes are governed by `G-API=hard-off`
via `DLE_LEGACY_API_PREFIXES` (implemented in
[backend/routes/__init__.py](../backend/routes/__init__.py) and
[backend/runtime/startup_contract.py](../backend/runtime/startup_contract.py)):

- **Default:** `false` — legacy `/api/*` mirror prefixes are not mounted.
- **When explicitly enabled (`DLE_LEGACY_API_PREFIXES=true`):** responses on
  legacy mirror routes emit deprecation signaling:
  - `Deprecation: true`
  - `Sunset: <HTTP-date>` (RFC 8594 sunset timestamp)
  - `Link: </api/v1/...>; rel="successor-version"`
- **Exception:** intentional `501 Not Implemented` data-rights routes remain
  preserved rather than silently returning success.

Do not build new integrations against legacy unversioned prefixes.

## v2 deprecation table: `minio_ciphertext` → `object_store_ciphertext`

In `dle-gateway.v1`, `GatewayJob.result_storage` retains the wire enum value
`"minio_ciphertext"` alongside `"postgresql_ciphertext"` for backward
compatibility. The reserved **v2** replacement name is
`"object_store_ciphertext"` (reflecting the app-owned S3-compatible object
store abstraction defined in ADR-0010).

| Layer | File and line | Current v1 usage | Planned v2 migration |
|---|---|---|---|
| Backend gateway API | [`backend/llm_gateway/api.py:2142`](../backend/llm_gateway/api.py#L2142) | `job.response_storage == "minio_ciphertext"` | Accept both during dual-read window; emit `"object_store_ciphertext"` in v2 |
| Backend gateway jobs | [`backend/llm_gateway/jobs.py:430`](../backend/llm_gateway/jobs.py#L430) | `job.response_storage = "minio_ciphertext"` | Write `"object_store_ciphertext"` in v2 |
| Backend deletion | [`backend/storage/gateway_result_deletion.py:57`](../backend/storage/gateway_result_deletion.py#L57) | `row.response_storage != "minio_ciphertext"` | Match `"object_store_ciphertext"` (and historical rows during migration) |
| Backend restore (write) | [`backend/storage/restore_relationships.py:232`](../backend/storage/restore_relationships.py#L232) | `response_storage="minio_ciphertext"` | Use `"object_store_ciphertext"` in v2 restore fixtures and logic |
| Backend restore (query) | [`backend/storage/restore_relationships.py:299`](../backend/storage/restore_relationships.py#L299) | `.filter_by(response_storage="minio_ciphertext")` | Filter for `"object_store_ciphertext"` (and legacy rows during transition) |
| Compatibility contract | [`docs/contracts/gateway-v1-compatibility.json:199`](contracts/gateway-v1-compatibility.json#L199) | `enum: ["postgresql_ciphertext", "minio_ciphertext"]` | Add `"object_store_ciphertext"` in v2 contract |
| Canonical OpenAPI | [`docs/openapi.yaml:873`](openapi.yaml#L873) | `enum: [postgresql_ciphertext, minio_ciphertext]` | Add `object_store_ciphertext` and deprecate `minio_ciphertext` in v2 |
| Python SDK OpenAPI copy | [`sdk/UKG_Python_SDK/ukg_sdk/data/openapi.yaml:873`](../sdk/UKG_Python_SDK/ukg_sdk/data/openapi.yaml#L873) | `enum: [postgresql_ciphertext, minio_ciphertext]` | Regenerate byte-identical copy from `docs/openapi.yaml` |
| Python SDK types | [`sdk/UKG_Python_SDK/ukg_sdk/gateway.py:111`](../sdk/UKG_Python_SDK/ukg_sdk/gateway.py#L111) | `Literal["postgresql_ciphertext", "minio_ciphertext"]` | Add `"object_store_ciphertext"` in v2 |
| TypeScript SDK types | [`sdk/DataLogicEngine_TypeScript_SDK/src/index.ts:124`](../sdk/DataLogicEngine_TypeScript_SDK/src/index.ts#L124) | `"postgresql_ciphertext" \| "minio_ciphertext"` | Add `"object_store_ciphertext"` in v2 |

Do **not** remove `"minio_ciphertext"` from `dle-gateway.v1` responses or
schemas until an owner-approved v2 contract cutover migrates retained records
and updates all five Python sites, both SDKs, and the OpenAPI/contract files
together.

## Related references

- [Vulnerability management](VULNERABILITY_MANAGEMENT.md)
- [Interface and integration](INTERFACE_INTEGRATION.md)
- [Security disclosure (`security.txt`)](../.well-known/security.txt)
