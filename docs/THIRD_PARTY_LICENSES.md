# Third-party licenses, interim notices, and counsel-review dispositions

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-06-015 |
| Title | Third-party licenses, interim notices, and counsel-review dispositions |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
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

## Resolution of OCR `NOASSERTION` entries

All five `NOASSERTION` package license entries in
[`deploy/ocr/THIRD-PARTY-NOTICES.txt`](../deploy/ocr/THIRD-PARTY-NOTICES.txt)
(from the upstream Tesseract 5.5.6 MSYS2 clang64 SPDX document) have been
resolved directly from the embedded upstream license files retained in that
notice bundle. The raw upstream SPDX declaration (`NOASSERTION`) is preserved
in each block's `Upstream SPDX` line and in the pinned upstream
`tesseract.spdx.json` inventory for auditability.

| Package | Version | Included DLL | Upstream SPDX | Resolved SPDX | Embedded evidence in `deploy/ocr/THIRD-PARTY-NOTICES.txt` | Notes |
|---|---|---|---|---|---|---|
| `bzip2` | `1.0.8-4` | `libbz2-1.dll` | `NOASSERTION` | `bzip2-1.0.6` | `--- LICENSE ---` | Julian R. Seward bzip2/libbzip2 1.0.8 BSD-style license (no advertising clause). |
| `libb2` | `0.98.1-3` | `libb2-1.dll` | `NOASSERTION` | `CC0-1.0` | `--- LICENSE ---` | Full CC0 1.0 Universal dedication text. |
| `libiconv` | `1.19.1-1` | `libiconv-2.dll` | `NOASSERTION` | `GPL-3.0-or-later AND LGPL-2.1-or-later` | `--- README ---`, `--- COPYING.LIB ---`, `--- COPYING ---` | `libiconv-2.dll` library is LGPL-2.1-or-later (`COPYING.LIB`); `iconv` program and docs are GPL-3.0-or-later (`COPYING`, GPLv3 full text retained). Covered by root written source offer; `pending_counsel_signoff`. |
| `libjpeg-turbo` | `3.2.2-1` | `libjpeg-8.dll` | `NOASSERTION` | `IJG AND BSD-3-Clause AND Zlib` | `--- LICENSE.md ---`, `--- README.ijg ---`, `--- jsimdext.inc ---` | `LICENSE.md` also notes `BSD-2-Clause` and `libpng-2.0` for `libspng` components, subsumed by IJG/BSD-3-Clause. IJG attribution retained. |
| `libpng` | `1.6.59-2` | `libpng16-16.dll` | `NOASSERTION` | `libpng-2.0` | `--- LICENSE ---` | PNG Reference Library License version 2 (historical v1 terms for 0.5–1.6.35 also retained). |

After resolution, all 26 packages (31 PE binaries, all Authenticode
`NotSigned` as of 2026-12-31) in `deploy/ocr/THIRD-PARTY-NOTICES.txt` carry
explicit license expressions, enforced offline by
[`.github/workflows/license_inventory.py`](../.github/workflows/license_inventory.py).

## Interim notices and written source offer

Root [`THIRD-PARTY-NOTICES.txt`](../THIRD-PARTY-NOTICES.txt) provides:

- a **three-year written source offer** for all seven retained copyleft or
  dual-licensed DLLs in the interim Tesseract 5.5.6 runtime (`libintl-8.dll`,
  `libiconv-2.dll`, `libidn2-0.dll`, `libunistring-5.dll`, `liblz4.dll`,
  `liblzma-5.dll`, and `libzstd.dll`) pending Phase 7 WinRT OCR cutover
  (`OG-05`);
- dynamic-linking and user-replacement notices for LGPL libraries;
- interim attribution and modification notices for Tesseract OCR 5.5.6, the
  Independent JPEG Group, SeaweedFS `4.40-dle.1` (`google.golang.org/grpc`
  `v1.81.1` → `v1.82.1`), Podman, PostgreSQL, Redis, Neo4j Community, ChromaDB,
  and the two npm lock file-evidence packages (`browser-assert@1.2.1` and
  `xmlhttprequest-ssl@2.1.2`).

## `OG-05` migration roadmap

| Current component | Version / digest authority | License exposure | Target replacement | Target phase | Exit condition |
|---|---|---|---|---|---|
| Bundled Tesseract OCR (MSYS2 clang64) | `5.5.6` (`config/windows-ocr.json`, 31 unsigned PE binaries, 7 network-capable DLLs) | Mixed GPL/LGPL/dual-licensed DLLs requiring source offer and notice maintenance; unsigned binaries | Native Windows WinRT OCR (`Windows.Media.Ocr`) | Phase 7 cutover | Remove `deploy/ocr/` staging, MSYS2 DLLs, and `tesseract.exe` from installer payload; verify offline OCR acceptance tests and update `THIRD-PARTY-NOTICES.txt` |
| Redis | `8.8.0` (`deploy/internal-data-plane.candidate-lock.json`) | `AGPL-3.0-selected-from-tri-license` (network-copyleft / redistribution review burden) | Valkey `8.x` (`BSD-3-Clause`) | Post-`OG-05` data-plane swap | Pin immutable Valkey `8.x` image digest, verify Redis-protocol compatibility/restart/backup qualification, update candidate lock and SBOMs |

See [SECURITY_ARCHITECTURE.md](SECURITY_ARCHITECTURE.md) for the current
runtime containment posture of the staged Tesseract binaries.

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
| **Tesseract 5.5.6 copyleft/LGPL DLLs (7 packages)** | `libiconv-2.dll` (includes GPLv3 `COPYING`), `libintl-8.dll`, `libidn2-0.dll`, `libunistring-5.dll`, `liblz4.dll`, `liblzma-5.dll`, `libzstd.dll` | All 5 `NOASSERTION` entries resolved; 3-year written source offer published in root `THIRD-PARTY-NOTICES.txt`; separate-process `stdin`/`stdout` invocation; Phase 7 WinRT OCR cutover (`OG-05`) | Approve written source-offer wording, legal entity name and postal address, GPLv3 `COPYING` / LGPL-2.1/3.0 notices for interim builds prior to `OG-05` cutover | `pending_counsel_signoff` |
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
