# ADR-0012: Cloud-BYOK-Only Generative Boundary (`G-GEN=B0`)

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-24-012 |
| Title | Cloud-BYOK-Only Generative Boundary (`G-GEN=B0`) |
| Document version | v1.0.0 |
| Status | Accepted (2026-12-31) |
| Date | 2026-12-31 |
| Last updated | 2026-12-31 |
| Owner | Platform Engineering |
| Approver | Kevin Herrera, Product Owner |
| Decision authority | Kevin Herrera (`G-GEN=B0`) |
| Supersedes | None |
| Superseded by | None |
| Capability | Generative model locality boundary (Cloud-BYOK-only) |
| Selected posture | `G-GEN=B0` — Cloud-BYOK-only (OpenAI, Google Gemini, Anthropic Claude + provider-hosted web search) |

## Context

Earlier compliance remediation planning (`CR-B4` in
`docs/compliance/REMEDIATION_PLAN.md` and `docs/compliance/remediation_tasks.json`)
described an air-gap mode supporting locally hosted generative model servers
(Ollama, vLLM, LM Studio, or customer-hosted OpenAI-compatible endpoints) as a
Phase B deliverable.

In practice, the shipping gateway compatibility contract
(`docs/contracts/gateway-v1-compatibility.json`) already publishes:

- `generative_locality`: `["cloud_byok"]`
- `local_model_acceleration`: `[false]`

Supporting unverified local generative runtimes (Ollama, vLLM, LM Studio) in
this release track would expand the runtime, security, packaging, provider
matrix, and evaluation scope without a committed customer deployment contract
or local-model qualification evidence.

## Decision

1. **`G-GEN=B0` (Cloud-BYOK-only) is locked as the authoritative generative
   boundary** for DataLogicEngine 4.6.x.
2. Supported generative egress consists solely of owner-configured
   Bring-Your-Own-Key (BYOK) cloud model endpoints — **OpenAI**, **Google
   Gemini**, and **Anthropic Claude** — plus **provider-hosted web search**
   (approved 2026-12-17; executed by the configured provider with no new
   outbound destination). All outbound requests remain subject to the `CR-B`
   egress guard (`core/security/egress_guard.py`) and default-deny allowlist.
3. **`CR-B4` local generative model air-gap support (Ollama, vLLM, LM Studio,
   and customer-hosted OpenAI-compatible servers) is explicitly deferred out
   of scope for this release track.**
4. The `CR-B4` egress-disabled proof (`tests/security/test_airgap_mode.py`) is
   **rescoped to loopback mock tests**: proving that when egress is disabled,
   non-loopback outbound connections fail closed with an explicit error and a
   governed request completes only against a loopback mock test endpoint with
   an empty non-loopback allowlist.
5. No air-gap product marketing claim, HIPAA Business Associate elimination
   claim, or local-generative-model support claim may be made on this release
   track.

## Alternatives considered

1. **Implement and qualify local Ollama / vLLM / LM Studio runtimes (`CR-B4`
   as originally drafted):** Deferred. Requires local model lifecycle
   management, hardware compatibility testing, prompt/quality calibration per
   open-weight model, and installed air-gap network-isolation evidence.
2. **Leave `CR-B4` ambiguous between Cloud-BYOK and air-gap:** Rejected.
   Contradicts `docs/contracts/gateway-v1-compatibility.json` and causes
   planning and documentation drift.
3. **Lock `G-GEN=B0` (Cloud-BYOK-only) and defer local generative runtimes:**
   Selected. Aligns documentation, remediation tasks, and the live gateway
   contract without weakening any fail-closed egress control.

## Consequences

- `docs/contracts/gateway-v1-compatibility.json` remains consistent with
  `generative_locality: ["cloud_byok"]` and `local_model_acceleration: [false]`.
- `docs/compliance/REMEDIATION_PLAN.md`,
  `docs/compliance/remediation_tasks.json`, and `HANDOFF.md` reference this
  ADR and treat `CR-B4` local generative runtimes as deferred out of scope.
- `core/security/egress_guard.py` continues to enforce default-deny egress
  control for Cloud-BYOK providers and loopback mock isolation tests.
- Re-introducing local generative model runtimes in a future release requires
  a new or superseding ADR and dedicated qualification evidence.

## Implementation references

- `docs/contracts/gateway-v1-compatibility.json`
- `core/security/egress_guard.py`
- `tests/security/test_airgap_mode.py`
- `docs/compliance/REMEDIATION_PLAN.md`
- `docs/compliance/remediation_tasks.json`
- `HANDOFF.md`
