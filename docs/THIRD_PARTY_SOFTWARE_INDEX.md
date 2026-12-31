# DataLogicEngine third-party software, SBOM, licensing, redistribution, and notices index

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ASR-007 |
| Title | SBOM, licensing, redistribution, and notices index |
| Document version | v1.2.6 |
| Last updated | 2026-12-30 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | release_blocked |
| Audience | Release/legal/security engineering, procurement, operators, independent reviewers, and release authority |
| Owner | Release Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Exact dependency locks, service candidate lock, SBOMs, release manifest, ownership/legal registers, and review evidence |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Dependency/service/artifact, license, notice, vulnerability, provider/model, asset, redistribution, region, or release change |
| Requirements and evidence | Product requirement DLE-QR-002/004/006, exact locks, SBOMs, manifests, scans, legal actions, and approved notice bundle |

## Current disposition

This index is an engineering inventory, not legal advice, redistribution
approval, a complete notice bundle, or a SLSA conformance claim. Product 4.6.0
remains release-blocked. Open items include legal and distribution reviews,
reconciling the SBOM and notices with the final artifact, publisher signing,
vulnerability and malware scans, service redistribution, installed object-store
acceptance, export and region review, and owner and independent approvals.

At the historical CP19-L checkpoint, the governed Python and Node locks passed
local vulnerability audits and the candidate passed payload/integrity checks.
That finding does not apply to the later PR #91 dependency refresh: local npm
audit reported zero advisories, while the September Python audit and GitHub dependency
security scan report transitive `nltk==3.10.3` advisory `PYSEC-2026-3740` /
`CVE-2026-81726`, with no published patched version in the reviewed advisory.
No suppression or waiver is in place. Exact signed-artifact SBOM,
malware scan, redistribution/notices, publisher, and legal approval remain open.
The local 4.4.5 engineering artifact predates PR #91 source and has a different
hash from the installed qualification artifact. A later exact-source candidate
requires its own final SBOM/notices and scan binding. The October 26 4.4.6 repair
removes LlamaIndex/NLTK and updates the Python/NPM locks; fresh local audits
report zero findings without exceptions, as do PR #94's GitHub dependency
scans. A 4.4.6 engineering installer is built and payload-verified; final
exact-artifact qualification, notices, and installed acceptance remain required.
Prior scheduled secret-scan evidence does not replace final exact-candidate
scans.

## Dependency authorities

The December 30 [audit correction](VERIFICATION_VALIDATION_REPORT.md#frontend-dependency-audit)
updates nine transitive versions in the [frontend lock](../frontend/package-lock.json)
and the existing development glob override. The corrected local audit
reported zero findings across runtime and development dependencies.
Reconcile the exact packaged dependencies, licenses and notices with
the next candidate. Earlier SBOMs retain their original scope.

The October 26 repair (`1b1665d7`) recorded 82 direct pins and
274 universal hash-locked packages. The December 27 document processing
update (`14a319c7`) has 81 direct pins and 279 distinct packages in the
universal Python lock. Each target environment selects the packages that
match its Python version and operating system.

| Ecosystem | Reviewed input | Exact release authority | Build/runtime boundary |
|---|---|---|---|
| Python | `requirements.txt` | `requirements.lock` | CPython 3.11 with verified hashes |
| Windows OCR | [Native lock](../config/windows-ocr.json) | Tesseract 5.5.6 x64, English model and per-file hashes | Build-time staging with the [third-party notices](../deploy/ocr/THIRD-PARTY-NOTICES.txt) |
| Node/Electron | `frontend/package.json` | `frontend/package-lock.json` v3 via `npm ci` | Node major 24; locked Electron 43.8.3 and Next.js 16.5.2 |
| Internal services | `deploy/internal-data-plane.candidate-lock.json` | Exact image/runtime digests and platform selection | Engineering candidates only until redistribution/security/license approval |
| Product/contracts | `config/product-versions.json` | Product 4.6.0, Windows 4.6.0.0, versioned public/gateway/governed/data contracts | Must match installer, binaries, UI/API/support, SDKs, manifests, and evidence |

Package-manager license metadata is a discovery input, not authoritative legal
permission. Exact source/license texts, notices, exceptions, linking/distribution
terms, modifications, trademarks, patents, export restrictions, and asset/data/
model terms require review.

## SBOM and inventory set

The exact release candidate shall include machine-readable SBOMs and content
inventories for:

- frozen Python/backend components;
- frontend production dependencies and Electron/Chromium/embedded Node;
- installer/portable payload, native binaries, DLLs, executables, and helper tools;
- app-owned PostgreSQL, Redis, Neo4j, ChromaDB, and S3-compatible object-store
  implementations,
  Podman/WSL2/runtime layers, and any JRE/native transitive components;
- Python/TypeScript SDK packages, examples/templates, fonts, icons, images,
  schemas, test/evaluation data shipped to users, and other redistributable assets;
- build/signing/SBOM/provenance tools where required by the release evidence.

Current Phase 14 evidence includes service and software SBOM inputs, exact locks,
content inventories, a release manifest, dependency/version/workflow verifiers,
and an attestation-verification path. Regenerate all of them from the clean final
signed candidate; prior/different-hash candidate data is not final evidence.

## Material runtime components

Use `python scripts/inspect_native_ocr.py --runtime .build-tools/ocr`
on the verified staged subset. Preserve its JSON with the candidate hash.
The pinned 5.5.6 subset includes 31 binaries across 26 direct SPDX packages.
Five binaries lack a declared package license. File-level license conclusions
remain unresolved. An owner must review the static links, notices, model
license, provenance, patch responsibility and distribution rights.

The [retired embedding inventory](../reports/offline-embedding-candidate-observations.json)
preserves the earlier test-only package observations, including Transformers
5.13.0. Do not install from that historical record. The current Python
lock and the desktop inclusion rules govern new builds. Recheck advisories
for each exact candidate.


The December 27 document stack uses OpenCV for image decoding, a local
Tesseract process for English OCR and pypdf for compliance reports.
Pillow, pytesseract and ReportLab have been removed from the Python lock.
The [upstream Windows release](https://github.com/tesseract-ocr/tesseract/releases/tag/5.5.6)
is unsigned. The bundled SPDX file describes the upstream distribution.
The native lock identifies the selected files and English model.
Review native-library licensing, source availability, redistribution and
vulnerability evidence separately before production approval. The Python
audit does not cover those native components.

The historical Phase 14 engineering manifest identified CPython 3.11,
PyInstaller 6.18.0, Electron 43.1.1, electron-builder 26.8.1,
Next.js 16.2.7, PostgreSQL 18.4, Redis 8.8.0, Neo4j, the Chroma Rust service
1.5.9, Podman 6.0.1, and the selected SeaweedFS 4.40-dle.1 object-store
build. The current Node lock instead records Next.js 16.5.2 and
electron-builder 26.18.0. The current source also locks `pypdf==7.2.0` and
`soupsieve==4.0`, and no longer includes `nltk`. Exact service image
versions/digests and license fields are recorded in the service candidate lock
and release manifest. The historical manifest does not attest the later source.
The October 26 owner-approved repair removes LlamaIndex/NLTK, refreshes the
Python/NPM locks, and records zero findings in local audits without exceptions.
See `docs/audits/CI_CHAT_REPAIR_2026-10-26.md` for the current verification boundary.

Redis is recorded as an AGPL-3.0 selection from a tri-license and explicitly
requires redistribution review. Podman redistribution review is pending. Every
service currently has `production_approved=false` in the engineering manifest.
These fields intentionally prevent inventory from becoming approval.

The required capability is **app-owned S3-compatible object store**. ADR-0010
selects the locked SeaweedFS 4.40-dle.1 build for rebuilt installed
qualification. Its Apache-2.0 engineering redistribution inventory is complete;
independent legal acceptance and installed release approval remain open.

## Providers, models, connectors, and content

OpenAI, Google, and Anthropic are external service providers controlled by the owner's
accounts; their APIs/models are not shipped software. Their terms, model names,
regions, retention, acceptable use, branding, output/data rights, and changes are
recorded separately and must not be represented as endorsement.

MCP connectors and client applications are owner-installed/integrated software,
not automatically part of the DataLogicEngine distribution. Each connector's
executable, dependencies, license, scopes, credentials, and external-service
terms remain the owner's responsibility unless explicitly included in a signed
distribution record.

Repository sample data, evaluation corpora, documentation excerpts, generated
assets, fonts, icons, diagrams, and screenshots require provenance and license/
permission review before shipping. Synthetic does not automatically mean
unrestricted.

## Vulnerability and maintenance state

SBOM components are scanned with the approved dependency, code, container, and
malware tools. Findings bind package/version/digest, affected path/reachability,
severity, advisory, mitigation, owner, expiration, correction, and exact-artifact
retest. An unavailable upstream fix does not close a finding.

Dependabot alert 389 (`GHSA-f4j7-r4q5-qw2c` / `CVE-2026-45829`) affected the
ChromaDB Python SDK. The SDK has been removed from direct and locked transitive
dependencies and replaced by a restricted loopback-only, caller-vector-only HTTP
client. The digest-pinned Rust service remains. Focused adversarial tests, live
five-service compatibility/restart qualification, and an isolated dependency
audit with zero vulnerabilities pass; GitHub alert 389 is confirmed fixed.

The official SeaweedFS 4.40 image was not selected unchanged because it embeds
gRPC-Go 1.81.1 affected by `GHSA-hrxh-6v49-42gf`. The locked DataLogicEngine
build uses the upstream-fixed 1.82.1 dependency. Its exact-image Trivy report
contains zero High or Critical findings and retains one unscored
`GO-2026-5932` OpenPGP maintenance notice without suppression.

The 2026-07-15 lock refresh included Flask async support plus Pillow 12.3.0,
Starlette 1.3.1, and Transformers 5.13.0. Its post-replacement lock contained
290 packages and no Chroma Python SDK. An isolated audit then examined 266
applicable dependencies and found zero vulnerabilities. That historical result
does not supersede the historical PR #91 Python audit failure on NLTK or qualify
the older installer for later source. The 4.4.6 repair subsequently removed the
NLTK path and passed replacement audits. Installed exact-artifact review,
legal approval, and release authorization remain separate gates.

## Notice and redistribution approval gate

Before release, the owner shall:

1. regenerate all SBOMs/content inventories from the exact clean signed artifact;
2. reconcile every package, native/service component, asset, corpus, SDK, and
   installer file with authoritative license text and required notices;
3. resolve missing/ambiguous/custom/copyleft/font/icon/model/provider/sample-data
   terms and record modifications/source-offer obligations where applicable;
4. complete all ten release-blocking legal/distribution actions and intended-
   region export review;
5. complete malware, vulnerability, signature, provenance, and service
   redistribution/security reviews;
6. approve one versioned notice bundle bound to commit, installer hash/signature,
   SBOM hashes, manifests, attestations, scan results, and release decision;
7. publish required notices/source offers with the artifact and retain the
   reviewed evidence for the maintenance period.

`verify_release_ownership.py --require-release-ready` and the final legal/
distribution review must pass. Until then, this document remains
`release_blocked`, and production/public distribution is **NO-GO**.
