# SDK and application license notice

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-05-016 |
| Title | SDK licensing notice |
| Document version | v1.0.1 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Owner | Platform Engineering |
| Audience | Legal reviewers, integrators, maintainers and release owners |

## License summary

| Package | Intended license | Role |
|---|---|---|
| DataLogicEngine project-owned application source | MIT (`../LICENSE`) | Desktop product, governed runtime |
| `ukg-sdk` (Python, `sdk/UKG_Python_SDK`) | MIT (`LICENSE`, `pyproject.toml`) | Thin client for the installed DLE gateway |
| `@datalogicengine/sdk` (TypeScript, `sdk/DataLogicEngine_TypeScript_SDK`) | MIT (`LICENSE`) | Thin client for the installed DLE gateway |

> **Reconciliation note:** Repository-side licensing intent is MIT across the
> application and both SDKs. The root [`LICENSE`](../LICENSE),
> [`sdk/DataLogicEngine_TypeScript_SDK/LICENSE`](DataLogicEngine_TypeScript_SDK/LICENSE),
> [`sdk/UKG_Python_SDK/LICENSE`](UKG_Python_SDK/LICENSE), and
> [`sdk/UKG_Python_SDK/pyproject.toml`](UKG_Python_SDK/pyproject.toml)
> all declare MIT. `sdk/UKG_Python_SDK/LICENSE` has been aligned to MIT,
> matching root `LICENSE` and `sdk/DataLogicEngine_TypeScript_SDK/LICENSE`
> (replacing the legacy `Proprietary - UKG/USKD Core (c) 2026` notice).

## Boundary and distribution notice

SDKs intentionally do **not** embed provider credentials or a second reasoning stack.
They call the installed service (`dle-gateway.v1`) only.

Third-party packages, model weights, media, provider services, and bundled
infrastructure retain their respective licensing/terms. The project's MIT license
does not authorize distribution of a release-blocked Windows installer or waive
its qualification requirements.
