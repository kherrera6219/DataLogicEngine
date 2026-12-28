# Security Policy

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-ROOT-003 |
| Title | Vulnerability reporting and disclosure policy |
| Document version | v2.9.3 |
| Last updated | 2026-12-27 |
| Product version | 4.6.0 |
| Status | In Review |
| Assurance status | active |
| Audience | Security researchers, users, maintainers, and release reviewers |
| Owner | Security Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | Security policy, supported-version authority, and release-risk records |
| Confidentiality | Public |
| Last reviewed | 2026-12-19 |
| Next-review trigger | Supported-version, reporting, threat, or disclosure-process change |
| Requirements and evidence | `docs/SECURITY_ARCHITECTURE.md`, `docs/RELEASE_READINESS_RECORD.md`, and security workflow evidence |

## Purpose

Define public vulnerability reporting guidance and summarize DataLogicEngine security posture at a high level.

For detailed internal security architecture, see `docs/SECURITY_ARCHITECTURE.md`.

---

## Supported versions

Security maintenance applies to actively maintained source lines only. A
maintained line is not necessarily an approved production release.

| Version | Supported | Notes |
|---|---|---|
| 4.6.0 | Engineering review | The [unsigned installer](reports/production-readiness/2026/pr90/Engineering-build-4.6.0.json) has only static verification. Production release remains blocked. |
| 4.5.x | Source maintenance | Version 4.5.0 is an engineering candidate; production/public release is **NO-GO**. Fixes land on `main`. |
| 4.4.x and earlier | No | Upgrade to the current line. No backports are made. |

---

## Reporting a vulnerability

Do not report security vulnerabilities through public GitHub issues or pull
requests. Use a private channel only:

1. **GitHub private vulnerability reporting (preferred).** It is enabled for
   this repository: open
   [Report a vulnerability](https://github.com/kherrera6219/DataLogicEngine/security/advisories/new)
   on the Security tab.
2. **Email:** `security@datalogicengine.com`.

Include as much of the following as possible:

| Field | Description |
|---|---|
| Vulnerability type | SQL injection, XSS, SSRF, broken auth, data exposure, etc. |
| Affected component | File path, endpoint, module, installer, workflow, or feature. |
| Affected version/commit | Version, tag, branch, or commit SHA. |
| Reproduction steps | Minimal steps to reproduce safely. |
| Proof of concept | Only safe, non-destructive examples. |
| Impact | What could be accessed, changed, or disrupted. |
| Suggested remediation | Optional. |

---

## Safe testing rules

Security researchers should:

1. test only accounts, systems, and data they own or have permission to test;
2. avoid destructive testing;
3. avoid denial-of-service testing against production systems;
4. avoid persistence, lateral movement, or data exfiltration;
5. stop testing and report immediately if sensitive data is encountered;
6. keep vulnerability details private until coordinated disclosure is complete.

---

## Vulnerability response process

After receiving a report, Security Engineering will:

1. acknowledge receipt;
2. triage severity and affected scope;
3. reproduce safely where possible;
4. develop and test a fix;
5. coordinate disclosure with the reporter;
6. release a patch or mitigation;
7. credit the reporter if requested and appropriate.

Severity and response targets are handled according to current release and incident-response procedures.

---

## Security architecture summary

DataLogicEngine uses a layered security model:

1. local-first Windows/Electron desktop trust boundary;
2. Flask API security envelope;
3. session, API, and desktop-local authentication controls;
4. CSRF, CORS, trusted-host, and rate/resource controls;
5. DMRF injection-defense checks;
6. TruthGate policy controls;
7. MCP connector scope and contract validation;
8. trace/export integrity controls;
9. privacy export controls (the data-rights delete, consent, and access-request
   endpoints answer `501` until a real request workflow exists, rather than
   reporting work they did not do);
10. release and supply-chain governance checks.

Detailed controls are documented in:

1. `docs/SECURITY_ARCHITECTURE.md`
2. `docs/PRIVACY_AI_NOTICE.md`
3. `docs/THIRD_PARTY_SOFTWARE_INDEX.md`
4. `docs/RELEASE_READINESS_RECORD.md`
5. `docs/VERIFICATION_VALIDATION_REPORT.md`

---

## Security claim policy

This public security policy intentionally avoids unsupported certification or benchmark claims.

Do not infer that this repository is certified for SOC 2, ISO 27001, ISO/IEC 42001, FedRAMP, SLSA Level 3, CIS Benchmark conformance, or any other formal standard unless a separate signed/validated attestation is provided.

Current documentation may include mappings, roadmaps, and evidence-guided controls, but those are not equivalent to certification.

---

## Known release caveats

The 4.6.0 engineering installer is unsigned. The
[Security Scan workflow](.github/workflows/security.yml) runs dependency audits
(`pip-audit` on the locked requirements and `npm audit`), a Bandit delta gate,
TruffleHog secret scanning, CodeQL, and SBOM generation with Cosign-signed
SBOMs on every push and pull request to `main` and daily. Exact-artifact scans and signed-installed qualification are still
required, and production/public release remains **NO-GO**. The historical
4.4.5 NLTK finding and its 4.4.6 repair are recorded in
`docs/audits/CI_CHAT_REPAIR_2026-10-26.md`.

Other release caveats include:

1. trusted public Windows code-signing certificate provisioning;
2. signed installer artifact validation;
3. provider-backed staging validation;
4. production connector validation against real external systems;
5. manual accessibility evidence;
6. final release checklist approval.

See `docs/VERIFICATION_VALIDATION_REPORT.md` and `docs/RELEASE_READINESS_RECORD.md` for current release posture.

---

## Additional resources

1. `docs/SECURITY_ARCHITECTURE.md`
2. `docs/ADMINISTRATOR_OPERATIONS_GUIDE.md`
3. `docs/PRIVACY_AI_NOTICE.md`
4. `docs/RELEASE_READINESS_RECORD.md`
5. `docs/SOFTWARE_LIFECYCLE_PLAN.md`

## Change notes for v2.6.0

1. Added document metadata with explicit version and update date.
2. Replaced older claim-heavy public security summary with evidence-based public security policy.
3. Removed stale Active Defense Supervisor-LLM and blanket production-ready control claims from the public policy.
4. Added safe testing, security claim policy, and release caveats.
