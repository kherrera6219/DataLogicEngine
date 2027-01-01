# Third-party licenses, interim notices, and counsel-review dispositions

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-06-015 |
| Title | Third-party licenses, interim notices, and counsel-review dispositions |
| Document version | v1.0.1 |
| Last updated | 2027-01-01 |
| Product version | 4.6.0 |
| Status | Reference |
| Assurance status | release_blocked |
| Audience | Maintainer, legal counsel, release engineering, security reviewers, and operators |
| Owner | Release Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | CR-E2, OG-05, dependency locks, deploy/ocr/THIRD-PARTY-NOTICES.txt, and root THIRD-PARTY-NOTICES.txt |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Dependency, service image, OCR runtime, notice text, or counsel disposition change |
| Requirements and evidence | docs/THIRD_PARTY_SOFTWARE_INDEX.md, deploy/ocr/THIRD-PARTY-NOTICES.txt, THIRD-PARTY-NOTICES.txt, .github/workflows/license_inventory.py, and reports/production-readiness/ |

## Current disposition

This reference documents the resolved interim OCR license declarations, the
root written source offer, the `OG-05` copyleft/native-OCR migration roadmap,
and the explicit legal-review queue for DataLogicEngine `4.6.0`. It is an
engineering reference, **not legal advice**, and does not grant commercial
redistribution rights. Product `4.6.0` remains `release_blocked` (**NO-GO**)
until all `pending_counsel_signoff` items below and the release gates in
[THIRD_PARTY_SOFTWARE_INDEX.md](THIRD_PARTY_SOFTWARE_INDEX.md) close.

Register metadata note: `DLE-06-015` is the next unused `DLE-06-*` serial
checked read-only against [document-register.json](document-register.json) on
2026-12-31; registration and collection bump belong to the follow-up
document-control update step.

## Resolution of OCR `NOASSERTION` entries (`OG-05` cutover complete)

As of 2027-01-01, **`OG-05` cutover is complete**: Windows builds use the
built-in Windows OS **`Windows.Media.Ocr`** WinRT engine and bundle **zero**
third-party OCR executables, DLLs, or language model files
(`config/windows-ocr.json` schema `dle.windows-ocr.v2`, `bundled_binaries: false`,
`files: {}`, `network_capable_dlls: []`, `copyleft_dlls: []`).

The previously staged Tesseract 5.5.6 MSYS2 clang64 runtime (26 packages, 31
unsigned PE binaries, 7 network-capable DLLs, 7 copyleft/dual-licensed DLLs,
and 5 resolved `NOASSERTION` entries: `bzip2`, `libb2`, `libiconv`,
`libjpeg-turbo`, and `libpng`) has been removed from the Windows payload and
retired from [`deploy/ocr/THIRD-PARTY-NOTICES.txt`](../deploy/ocr/THIRD-PARTY-NOTICES.txt).
Release payload verification (`scripts/verify_release_payload.py`) fails closed
if any `.dll`, `.exe`, or `.traineddata` file appears under `ocr/`, and
[`.github/workflows/license_inventory.py`](../.github/workflows/license_inventory.py)
verifies the `native-os-winrt` notice marker (`package_count: 0`, zero OCR
`NOASSERTION` or copyleft findings).

## Interim notices and remaining service attribution

Root [`THIRD-PARTY-NOTICES.txt`](../THIRD-PARTY-NOTICES.txt) records the
completed `OG-05` removal of all 7 copyleft/dual-licensed OCR DLLs (retiring
the interim three-year OCR DLL written source offer) and retains interim
attribution and modification notices for:

- SeaweedFS `4.40-dle.1` (`google.golang.org/grpc` `v1.81.1` → `v1.82.1`),
  Podman, PostgreSQL, Redis, Neo4j Community, ChromaDB, and the two npm lock
  file-evidence packages (`browser-assert@1.2.1` and
  `xmlhttprequest-ssl@2.1.2`).

## `OG-05` migration roadmap

| Current component | Version / digest authority | License exposure | Target replacement | Status | Exit condition |
|---|---|---|---|---|---|
| Windows OCR | Built-in `Windows.Media.Ocr` (`config/windows-ocr.json` `dle.windows-ocr.v2`) | None (OS component; zero bundled third-party OCR binaries/DLLs) | Completed (`OG-05`) | **Complete (2027-01-01)** | `verify_release_payload.py` blocks any `.dll`/`.exe`/`.traineddata` under `ocr/`; live Windows 11 `document_smoke.verify_documents()` verified |
| Redis | `8.8.0` (`deploy/internal-data-plane.candidate-lock.json`) | `AGPL-3.0-selected-from-tri-license` (network-copyleft / redistribution review burden) | Valkey `8.x` (`BSD-3-Clause`) | Post-`OG-05` data-plane swap | Pin immutable Valkey `8.x` image digest, verify Redis-protocol compatibility/restart/backup qualification, update candidate lock and SBOMs |

See [SECURITY_ARCHITECTURE.md](SECURITY_ARCHITECTURE.md) for the native
`Windows.Media.Ocr` containment posture.

## Counsel-review dispositions

No automated script or engineering inventory closes legal review. Every item
marked `pending_counsel_signoff` requires documented human legal counsel
approval before commercial or public distribution.

| Component / scope | Current license / finding | Technical mitigation in place | Required legal / owner decision | Disposition |
|---|---|---|---|---|
| **Redis 8.8.0** | `AGPL-3.0-selected-from-tri-license` (`deploy/internal-data-plane.candidate-lock.json`, `production_redistribution_review: pending`) | Local-only container boundary; migration roadmap to Valkey `8.x` (`BSD-3-Clause`) recorded under `OG-05` | Confirm whether unmodified container redistribution under AGPL-3.0 is acceptable during interim qualification or mandate Valkey `8.x` swap prior to GA | `pending_counsel_signoff` |
| **Neo4j Community 5.26.28** | `GPL-3.0` (`production_redistribution_review: pending`) | Unmodified official image pinned by digest; separate container boundary | Approve GPL-3.0 container redistribution notice, source-offer mechanics, and confirmation of no derivative-work coupling | `pending_counsel_signoff` |
| **Podman 6.0.1** | `Apache-2.0` (`production_redistribution_review: pending`) | Official signed Windows x64 MSI and portable remote zip pinned by SHA-256 | Confirm installer redistribution terms, bundled WSL/machine runtime notices, and trademark/non-endorsement wording | `pending_counsel_signoff` |
| **SeaweedFS 4.40-dle.1** | `Apache-2.0` (modified build: `google.golang.org/grpc` `v1.81.1` → `v1.82.1` for `GHSA-hrxh-6v49-42gf`); unscored **`GO-2026-5932`** unmaintained `openpgp` notice retained without suppression | Engineering inventory complete in [seaweedfs-4.40-license-redistribution-review.md](../reports/production-readiness/2026/phase-03/seaweedfs-4.40-license-redistribution-review.md); zero High/Critical Trivy findings; modification and non-endorsement notices in root `THIRD-PARTY-NOTICES.txt` | Accept Apache-2.0 modified-build notice wording, approve retained unscored `GO-2026-5932` maintenance risk disposition (and reachability confirmation), and confirm vendored Go/Rust image SBOM notices | `pending_counsel_signoff` |
| **Tesseract 5.5.6 copyleft/LGPL DLLs (7 packages)** | Previously `libiconv-2.dll`, `libintl-8.dll`, `libidn2-0.dll`, `libunistring-5.dll`, `liblz4.dll`, `liblzma-5.dll`, `libzstd.dll` | **Eliminated by `OG-05` cutover (2027-01-01)**: replaced with built-in OS `Windows.Media.Ocr`; zero bundled OCR binaries/DLLs; enforced by `verify_release_payload.py` | Confirm retired status in final clean-VM installer SBOM | `retired_by_og05` |
| **Python packages missing license files (10 reported)** | [VULNERABILITY_MANAGEMENT.md](VULNERABILITY_MANAGEMENT.md) (2026-12-30 CPython 3.11.14 observation: 257 selected rows, 247 with RECORD-verified license files, **10 lacking such evidence**; `qrcode 8.2` BSD + proprietary classifier conflict noted). Local 2026-12-31 `.venv` (Python 3.13.15) check matched 222 of 250 unique lock names and found 8 installed packages with zero license files in `.dist-info`: `flask-cors==6.0.2` (MIT), `Flask-GraphQL==2.0.0` (MIT), `flatbuffers==25.12.19` (Apache-2.0), `graphene-sqlalchemy==2.1.0` (MIT), `graphql-server-core==1.1.1` (MIT), `ordered-set==4.1.0` (MIT classifier), `packageurl-python==0.17.6` (MIT), `tokenizers==0.22.2` (Apache-2.0 classifier; lock now pins `0.23.3`). Note: `qrcode==8.2` is no longer pinned in `requirements.lock` and `tqdm` is updated to `4.70.1` in `requirements.lock`. | `requirements.lock` pins exact SHA-256 hashes; offline inventory tracks pin count and flags missing lock license metadata as `unavailable_in_lock` | Obtain and attach authoritative upstream license texts for all packages lacking wheel license files on the final CPython 3.11 release target; confirm `qrcode` is excluded from the shipped payload or reconcile its classifier conflict; approve final Python notice appendix | `pending_counsel_signoff` |
| **Frontend npm missing `license` fields (2 packages)** | `node_modules/browser-assert` `1.2.1` (`MIT`), `node_modules/xmlhttprequest-ssl` `2.1.2` (`MIT`) | Exact tarball integrity and `package/LICENSE` SHA-256 evidence pinned in [`.github/workflows/license_inventory.py`](../.github/workflows/license_inventory.py) | Confirm legacy declaration evidence is sufficient for the shipped Electron/frontend notice bundle | `pending_counsel_signoff` |
| **PostgreSQL 18.4 & ChromaDB 1.5.9** | `PostgreSQL` License; `Apache-2.0` (Rust single-node binary; Python SDK removed) | Unmodified official images pinned by digest; `production_approved: false` | Confirm standard attribution inclusion in final release notice bundle | `pending_counsel_signoff` |

## Offline verification commands

Run from the repository root in Windows PowerShell 5.1:

```powershell
.\.venv\Scripts\python.exe .github/workflows/test_license_inventory.py -v
.\.venv\Scripts\python.exe .github/workflows/license_inventory.py --json-report "$env:TEMP\license-inventory.json"
.\.venv\Scripts\python.exe -m ruff check .github/workflows/license_inventory.py .github/workflows/test_license_inventory.py
.\.venv\Scripts\python.exe -m ruff format --check .github/workflows/license_inventory.py .github/workflows/test_license_inventory.py
```

These checks read local files only, make no outbound network calls, and fail
closed on missing, malformed, or `NOASSERTION` license entries in service
locks, npm lock entries, or `deploy/ocr/THIRD-PARTY-NOTICES.txt`. Passing
these commands confirms structural inventory completeness only and never
replaces `pending_counsel_signoff` or `verify_release_ownership.py --require-release-ready`.
