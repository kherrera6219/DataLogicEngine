# DataLogicEngine US-Only Product Security Package

## Document control

| Field | Value |
|---|---|
| Document ID | DLE-09-028 |
| Title | US-Only Product Security Package |
| Document version | v1.0.0 |
| Last updated | 2026-12-31 |
| Product version | 4.6.0 |
| Status | Reference |
| Assurance status | release_blocked |
| Audience | Enterprise security reviewers, federal ATO evaluators, healthcare/legal reviewers, and product owner |
| Owner | Security Engineering |
| Approver | Kevin Herrera, Product Owner |
| Source of authority | `docs/compliance/REMEDIATION_PLAN.md`, `docs/compliance/STANDARDS_BLUEPRINT.md`, implemented source controls, and executed CI/test artifacts |
| Confidentiality | Public |
| Last reviewed | pending |
| Next-review trigger | Change to egress boundary, signing keys, FIPS provider, HIPAA counsel review, GA end-of-support date, or release disposition |
| Requirements and evidence | `CR-G2`..`CR-G11` in `docs/compliance/REMEDIATION_PLAN.md`; cited repository files and workflows below |

> [!IMPORTANT]
> **Release status: `release_blocked` (unsigned engineering build 4.6.0).**
> This package describes **only** implemented controls and existing repository
> artifacts. It does not assert production authorization, FIPS 140-3 module
> validation, SOC 2 attestation, FedRAMP authorization, or counsel-approved
> HIPAA Business Associate posture. See
> [`docs/RELEASE_READINESS_RECORD.md`](../RELEASE_READINESS_RECORD.md).

---

## 1. Market Scope & Withdrawn Frameworks (`HD-3`, `NN-R2-27`)

DataLogicEngine is **installed, single-owner Windows software**, not a hosted
SaaS product or cloud service offering.

- **US-only market determination (`HD-3`, resolved `2026-08-18`):** The product
  is **not** placed on the European Union market. **EU Cyber Resilience Act
  (CRA), EU AI Act, GDPR, NIS2, and DORA are withdrawn and out of scope.**
  `CR-G2` replaces the withdrawn EU CRA reporting runbook with the US incident
  reporting runbook in Section 2 below.
- **Service-provider frameworks not applicable:** FedRAMP (authorizes cloud
  service offerings), SOC 2 Type I/II (audits a hosted service organization),
  HITRUST, multi-tenancy controls, and ConMon do not apply to installed
  software operated inside the customer's boundary.
- **Legacy SOC 2 script disclaimer:** `scripts/generate_soc2_report.py` is an
  internal, unqualified diagnostic helper only. It emits no effectiveness
  percentages, fabricated incidents, or management assertions.
- **Unapproved claims out of scope (`NN-R2-27`):** **Conformal-prediction**
  finite-sample coverage claims and **Common Criteria `EAL 1-5`** (or generic
  `EAL` depth labels) are unapproved and out of scope unless separately
  contracted, implemented with validated evidence, and independently evaluated.
- **Standardized signing reference:** Release/evaluation receipt verification in
  [`backend/evaluation/release.py`](../../backend/evaluation/release.py) uses
  **Ed25519** (`Ed25519PublicKey`), **not ECDSA P-256**. Desktop loopback
  challenge/request signing uses HMAC-SHA256. Audit log integrity uses
  **SHA-256** (optional HMAC-SHA-256 replica chain; no SHA-512).

---

## 2. US Incident Reporting Runbook (`CR-G2`)

Because DataLogicEngine operates inside the customer's environment with no
approved vendor telemetry or phone-home channel, the **customer** detects and
manages operational incidents on their infrastructure, while the **vendor**
handles product vulnerabilities and build/supply-chain security incidents.

### Named roles

| Role | Owner | Primary responsibility |
|---|---|---|
| Vendor Incident Commander | Kevin Herrera, Product Owner | Go/no-go advisories, customer notifications, regulatory determination |
| Security Engineering Lead | Security Engineering | Vulnerability triage, reproduction, fix verification, advisory drafting |
| Customer Administrator / ISSO | Customer organization | Host/network containment, log preservation, CUI/PHI reporting determinations |
| Legal Counsel | Customer / Vendor counsel | Statutory applicability (DFARS, CIRCIA, HIPAA, contractual notice) |

### Per-obligation reporting clocks & destinations

| Regime / Obligation | Trigger & Applicability | Clock | Destination | Primary Owner |
|---|---|---|---|---|
| **DFARS 252.204-7012** | Cyber incident affecting Covered Defense Information (CUI) on a covered DoD contractor system | **72 hours** from discovery | DoD DIBNet portal (per contract) | Customer / covered contractor |
| **CIRCIA** | Covered cyber incident or ransom payment, **contingent on CISA final rule** taking effect and covered-entity status | **72 hours** (incident) / **24 hours** (ransom payment) | CISA designated reporting portal (upon final rule) | Covered entity (typically customer) |
| **Contractual notice (MSA / BAA / ATO)** | Security incident affecting customer data, credentials, or product integrity | Per contract (often **24–72 hours**, tighter than statute) | Customer security contact specified in agreement | Vendor / Customer per contract |
| **Coordinated Vulnerability Disclosure (CVD)** | Product vulnerability reported externally | Triage per [`SECURITY.md`](../../SECURITY.md) | Private GitHub Security Advisories or `security@datalogicengine.com` (RFC 9116 [`security.txt`](../../security.txt) / [`.well-known/security.txt`](../../.well-known/security.txt), valid through `2027-12-31T23:59:59.000Z`) | Security Engineering |

**Closing note on withdrawn EU CRA scope:** Per `HD-3` (`2026-08-18`), EU CRA
ENISA 24h/72h/14d reporting duties do not apply because DataLogicEngine is US-only
and is not placed on the EU market.

---

## 3. Data Flow, Egress Inventory & Hardening (`CR-G3`, `CR-G4`)

### `CR-G3` — Data flow & egress posture

- **Inventory artifact:** [`reports/remediation/EGRESS_INVENTORY.md`](../../reports/remediation/EGRESS_INVENTORY.md)
  (142 static source references across 81 files recorded at commit
  `c18ae6a9c7765c59ab0284166295163b1b764f5`).
- **Egress guard & CSP:** Outbound HTTP policy is implemented in
  [`core/security/egress_guard.py`](../../core/security/egress_guard.py);
  packaged renderer CSP restricts `connect-src` to loopback and `img-src` to
  `'self' data: app:` per [`docs/DESKTOP_CSP.md`](../DESKTOP_CSP.md).
- **Approved boundary:** Owner-configured cloud model endpoints (OpenAI, Google,
  Anthropic) and explicitly enabled MCP child-process connectors. Local
  Ollama/vLLM/LM Studio inference is deferred per
  [`ADR-0012`](../adr/ADR-0012-cloud-byok-only-generative-boundary.md)
  (`G-GEN=B0`).
- **Open proof gate (`CR-B5`):** A dated whole-product runtime network-observer
  attestation on the exact installed Windows candidate remains **open**; the
  workflow scaffold exists at
  [`.github/workflows/phase-b-network-observer-probe.yml`](../../.github/workflows/phase-b-network-observer-probe.yml).

### `CR-G4` — Deployment hardening

- **Primary guide:** [`docs/DEPLOYMENT_HARDENING.md`](../DEPLOYMENT_HARDENING.md).
- **Least-privilege runtime check:** `backend/security/privilege_check.py` logs
  a `SECURITY WARNING` when running elevated (`IsUserAnAdmin` on Windows; EUID 0
  on Unix). Test: [`tests/security/test_privilege_check.py`](../../tests/security/test_privilege_check.py).
- **Loopback-only listener policy:** `backend/security/listener_policy.py`
  refuses non-loopback bind hosts by default. Test:
  [`tests/security/test_bind_address.py`](../../tests/security/test_bind_address.py).
- **Packaging hardening:** `frontend/electron-builder.yml` sets
  `perMachine: true` and Electron fuses disabling `ELECTRON_RUN_AS_NODE`,
  `NODE_OPTIONS`, and `--inspect`.

---

## 4. NIST SSDF (`CR-G5`) & GenAI Profile (`CR-G6`) Mapping

> **Regulatory note:** OMB Memorandum M-26-05 (`2026-01-23`) rescinded the
> government-wide CISA Common Form self-attestation mandate. Federal agencies
> evaluate software supply-chain assurance on risk-based terms and may request
> SSDF mappings and SBOMs directly.

| Practice | Area | Existing repository artifact / evidence | Status |
|---|---|---|---|
| **PO.1 / PO.3** | Security requirements & automated toolchains | [`docs/SECURITY_ARCHITECTURE.md`](../SECURITY_ARCHITECTURE.md), [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml), [`scripts/verify_workflow_pins.py`](../../scripts/verify_workflow_pins.py) | Implemented in repo |
| **PS.1 / PS.2** | Protect code & release integrity | [`backend/evaluation/release.py`](../../backend/evaluation/release.py) (Ed25519), [`.github/workflows/release-installer-signing.yml`](../../.github/workflows/release-installer-signing.yml) | Signing enrollment **open** (unsigned candidate 4.6.0) |
| **PW.4 / PW.7** | Component reuse, license & SCA | [`.github/workflows/supply-chain.yml`](../../.github/workflows/supply-chain.yml), [`docs/VULNERABILITY_MANAGEMENT.md`](../VULNERABILITY_MANAGEMENT.md) | CI workflow active; distribution rights review **open** |
| **PW.8** | Executable code testing / SAST | [`.github/workflows/security.yml`](../../.github/workflows/security.yml) (CodeQL, Bandit, pip-audit, npm audit, Gitleaks, TruffleHog) | CI workflow active |
| **RV.1 / RV.2** | Vulnerability disclosure & triage | [`SECURITY.md`](../../SECURITY.md), [`security.txt`](../../security.txt), [`docs/VULNERABILITY_MANAGEMENT.md`](../VULNERABILITY_MANAGEMENT.md) | Published in repo |
| **800-218A (GenAI)** | System transparency & limitations | [`docs/evaluation/AI_SYSTEM_CARD.md`](../evaluation/AI_SYSTEM_CARD.md), [`reports/evals/algorithm_observations.json`](../../reports/evals/algorithm_observations.json) | Human-labeled held-out eval (`HD-6`) **open** |

---

## 5. NIST SP 800-53 Rev 5 Customer Responsibility Matrix (`CR-G7`)

FedRAMP does not apply to installed software. Agencies authorize their own
deployment boundary and inherit product controls as mapped below.

| Control | Title | Responsibility | Implementation / Artifact | Current Caveat |
|---|---|---|---|---|
| **AC-4** | Information Flow Enforcement | **Shared** | `core/security/egress_guard.py`, `docs/DESKTOP_CSP.md`, customer firewall/proxy | `CR-B5` runtime egress proof open |
| **AC-6** | Least Privilege | **Shared** | `backend/security/privilege_check.py`, `docs/DEPLOYMENT_HARDENING.md`; customer provisions standard-user Windows account | Elevated run logs warning (does not refuse) |
| **AU-9** | Protection of Audit Information | **Shared** | `backend/security/audit_logger.py` (**SHA-256** hash chain; optional HMAC-SHA-256 replica), `backend/security/audit_verify_cli.py`, `backend/truth_engine/truth_memory/audit.py`, `tests/security/test_audit_chain_verification.py`; customer backs up & restricts volume ACLs | `AUDIT_IMMUTABLE_REPLICA_ENABLED` defaults `false` |
| **CM-6** | Configuration Settings | **Shared** | `docs/DEPLOYMENT_HARDENING.md`, `backend/security/listener_policy.py` | Customer enforces host OS CIS/STIG baseline |
| **IA-2 / IA-5** | Identification & Authentication | **Shared** | Windows identity + install-secret HMAC challenge (`docs/AUTH_SURFACE_MATRIX.md`), copy-once scoped client keys (`ukg_...`) | Customer owns Windows logon/MFA/BitLocker |
| **RA-5** | Vulnerability Monitoring | **Shared** | `.github/workflows/security.yml`, `docs/VULNERABILITY_MANAGEMENT.md`; customer scans deployed host OS/containers | Release candidate not yet signed/GA |
| **SA-11** | Developer Testing & Evaluation | **Product-Provided** | `.github/workflows/ci.yml`, `.github/workflows/security.yml`, `.github/workflows/supply-chain.yml` | See `docs/RELEASE_READINESS_RECORD.md` for open gates |
| **SC-7** | Boundary Protection | **Shared** | Loopback-only default (`backend/security/listener_policy.py`), `core/security/egress_guard.py`; customer manages host firewall & network segmentation | Shared host allows local processes to reach loopback port |
| **SC-12 / SC-13** | Cryptographic Key Mgmt & Protection | **Shared** | `backend/security/encryption_manager.py` (AES-256-GCM + AAD, PBKDF2-HMAC-SHA256 600k, NTFS DACL), `docs/CRYPTOGRAPHY.md` | **NOT FIPS 140-3 validated** — default OpenSSL wheel is non-CMVP |
| **SC-28** | Protection of Information at Rest | **Shared** | Field-level AES-256-GCM, DPAPI/safeStorage (`docs/CRYPTOGRAPHY.md`); customer enables BitLocker/volume encryption | Key protection relies on host OS user profile security |
| **SI-10 / SI-12** | Input/Information Handling | **Shared** | `backend/observability/redaction.py`, `backend/dataset_exporter/privacy_redactor.py`, `backend/security/pii_redaction.py`, `backend/observability/support_bundle.py` | Deterministic regex-based redaction; no Presidio |

---

## 6. HIPAA Customer Responsibility Guide (`CR-G8`)

> [!WARNING]
> **Status: `pending_counsel_signoff` (`human_gate: true`).**
> **Do NOT distribute this section as a legal or compliance determination to
> any customer until qualified healthcare counsel reviews and approves the
> Business Associate analysis.**

### Business Associate analysis (draft — pending counsel review)

DataLogicEngine is installed on customer-controlled hardware. By design, the
vendor does **not** operate hosted inference servers, store customer databases,
receive telemetry, or collect user prompts during normal operation. Unless the
vendor subsequently receives, creates, maintains, or transmits Protected Health
Information (PHI) — for example, through an unredacted support bundle or a
vendor-hosted service added later — the vendor anticipates **not** acting as a
Business Associate solely by licensing installed software. **Counsel must
confirm this position before customer reliance.**

### Model-endpoint decision tree

1. **Cloud LLM endpoint (current supported path per `ADR-0012`):**
   - Customer configures their own provider API key (`OPENAI_API_KEY`,
     `GOOGLE_API_KEY`/`GEMINI_API_KEY`, or `ANTHROPIC_API_KEY`).
   - Customer **must** execute a direct Business Associate Agreement (BAA) and
     zero-data-retention/privacy configuration with the chosen cloud provider
     before submitting PHI.
2. **Air-gapped / self-hosted local model endpoint:**
   - Not yet verified/supported as a shipped product mode (`G-GEN=B0`, deferred
     per `ADR-0012`). Do **not** rely on local model air-gapping until qualified.

### PHI-safe diagnostics policy

Customers must **never** transmit raw logs, prompts, or database exports to
vendor support. Generate bundles exclusively through
`scripts/generate_support_bundle.py` (`--preview` first to inspect the exact
inventory, and `--encrypt` when transferring archives). See Section 7 (`CR-G9`).

### HIPAA Security Rule §164.312 technical safeguard mapping

| §164.312 Provision | Product-supported | Customer-supplied |
|---|---|---|
| **(a)(1) Access Control** | Loopback default, scoped client keys, desktop HMAC auth (`docs/AUTH_SURFACE_MATRIX.md`) | Windows user accounts, NTFS/BitLocker, screen lock, shared-host isolation |
| **(b) Audit Controls** | SHA-256 hash-chained `audit_logger.py` + `audit_verify_cli.py`; `TruthAuditRecorder` | Log retention (6+ years per HIPAA where required), backup protection, review cadence |
| **(c)(1) Integrity** | SHA-256 chain verification on read (`CR-C3`), AES-256-GCM AAD binding | Disk integrity, backup immutability, OS patching |
| **(d) Person/Entity Auth** | Windows identity + install-secret HMAC challenge | Enterprise IdP/Windows MFA, workstation physical security |
| **(e)(1) Transmission Security** | HTTPS provider transport via SDKs; loopback-only local default | TLS inspection/proxy policy, direct provider BAA, network firewalling |

---

## 7. PHI-Safe Support Diagnostics (`CR-G9`)

`backend/observability/support_bundle.py` and
`scripts/generate_support_bundle.py` enforce a three-layer deterministic
redaction pipeline (**no Presidio dependency**):

1. [`backend/observability/redaction.py`](../../backend/observability/redaction.py) — tag truncation, path/traceback suppression, key allowlisting, email/SSN/phone/card/IP and token scrubbing.
2. [`backend/dataset_exporter/privacy_redactor.py`](../../backend/dataset_exporter/privacy_redactor.py) (`PrivacyRedactor`) — PEM private keys, `sk-proj-`, `sk-ant-`, AWS `AKIA`/`ASIA`, GitHub tokens, JWTs, street addresses, DOB, MRN, and prompt-injection markers.
3. [`backend/security/pii_redaction.py`](../../backend/security/pii_redaction.py) (`PIIRedactor`) — fail-closed PII pass raising `PIIRedactionError` on failure instead of returning raw text.

Log export projects only allowlisted metadata fields from complete JSON lines
and drops non-JSON lines entirely. Bundles support `--preview`, SHA-256 sidecar
verification, and optional AES-256-GCM passphrase encryption. Verification
tests: [`tests/unit/test_support_bundle.py`](../../tests/unit/test_support_bundle.py)
and [`tests/unit/test_pr90_support.py`](../../tests/unit/test_pr90_support.py).

---

## 8. Security Update Support Period Declaration (`CR-G10`)

- **Current artifact:** `DataLogicEngine 4.6.0` is an **unsigned engineering
  build** (`release_blocked`). No GA end-of-support (EOS) date is active yet.
- **Required before GA:** The Product Owner must declare the exact GA security
  update support window and EOS date, publish it here, and surface it inside the
  Windows installer packaging ([`frontend/electron-builder.yml`](../../frontend/electron-builder.yml) /
  [`.github/workflows/release-installer-signing.yml`](../../.github/workflows/release-installer-signing.yml)).
- **Disclosure channel during pre-GA/supported lifecycle:** See
  [`SECURITY.md`](../../SECURITY.md) and [`docs/VULNERABILITY_MANAGEMENT.md`](../VULNERABILITY_MANAGEMENT.md).

---

## 9. Incident Response Plan & AI-Specific Playbooks (`CR-G11`)

### Triggers & severity

- **SEV-1 (Critical):** Suspected credential/key exposure, context/data leak
  across boundaries, broken audit hash chain in production, or harm linked to
  confabulated high-stakes output.
- **SEV-2 (High):** Active prompt-injection compromise of an enabled MCP tool,
  repeated provider outage preventing fail-closed readiness, or high/critical
  dependency advisory in a reachable path.
- **SEV-3 (Moderate):** Non-reachable scanner finding, elevated-privilege launch
  warning, or redaction edge-case requiring regression test.

### Playbook 1 — Prompt injection incident

1. **Trigger:** Untrusted document or tool output alters workflow instructions
   or attempts unauthorized connector action.
2. **Roles:** Customer Administrator (containment), Security Engineering Lead (analysis).
3. **Actions:** Disable affected MCP connector scope immediately; preserve
   trace and audit logs; verify `backend/security/audit_verify_cli.py`
   (`DataLogic_Backend.exe --verify-audit-log`); review injection pattern
   markers and connector command fingerprints; re-run affected tests before
   re-enabling.

### Playbook 2 — Model provider outage

1. **Trigger:** Sustained HTTP 429/5xx, timeout, or TLS failure from the
   configured OpenAI, Google, or Anthropic endpoint.
2. **Roles:** Customer Administrator (operations), Product Owner (advisory if product defect).
3. **Actions:** Confirm fail-closed error behavior (no fabricated fallback
   answer); inspect loopback `/health` and `/ready` endpoints; verify API key
   validity and outbound firewall/proxy status; generate a `--preview` support
   bundle if product-side retries or timeouts misbehave; resume only when
   provider status recovers.

### Playbook 3 — Confabulated-output-caused harm

1. **Trigger:** User reports material error or consequential harm from a
   generated answer.
2. **Roles:** Product Owner (triage), Customer Legal/Risk Owner, Security Engineering Lead.
3. **Actions:** Preserve exact run trace, cited evidence records, and verify the
   audit chain (`DataLogic_Backend.exe --verify-audit-log`); confirm whether
   human oversight gates operated as documented in
   [`docs/evaluation/AI_SYSTEM_CARD.md`](../evaluation/AI_SYSTEM_CARD.md); check
   if any external/contractual reporting clock (Section 2) applies; pause
   affected high-stakes workflow until root cause is corrected and reviewed.

### Playbook 4 — Context / data leak

1. **Trigger:** Secret, PII/PHI, or unrelated session data appears in a log,
   export, support bundle, or unauthorized outbound destination.
2. **Roles:** Security Engineering Lead (containment), Product Owner, Legal Counsel.
3. **Actions:** Immediately revoke exposed client (`ukg_...`) and provider API
   keys; rotate `ENCRYPTION_KEK_SECRET` if key material is implicated; quarantine
   affected bundle/log artifact; audit outbound destinations against
   [`reports/remediation/EGRESS_INVENTORY.md`](../../reports/remediation/EGRESS_INVENTORY.md)
   and customer proxy/firewall logs; execute Section 2 (`CR-G2`) statutory or
   contractual clocks if CUI, PHI, or regulated personal data is involved; add a
   zero-leak regression test in `tests/unit/test_support_bundle.py`.

---

## 10. Open Gates Preventing GA / Customer Reliance

| Gate | Status | Reference |
|---|---|---|
| Code signing & Azure Trusted Signing enrollment | **Open** (`unsigned`) | `.github/workflows/release-installer-signing.yml`, `docs/RELEASE_READINESS_RECORD.md` |
| Whole-product runtime egress observer proof (`CR-B5`) | **Open** | `.github/workflows/phase-b-network-observer-probe.yml`, `reports/remediation/EGRESS_INVENTORY.md` |
| FIPS 140-3 CMVP-validated crypto provider (`HD-4`) | **Open** (`effective_fips_compliant: false`) | `docs/CRYPTOGRAPHY.md`, `backend/security/encryption_manager.py` |
| Human-labeled held-out evaluation dataset (`HD-6`) | **Open** | `docs/evaluation/AI_SYSTEM_CARD.md` |
| HIPAA Business Associate counsel signoff (`CR-G8`) | **`pending_counsel_signoff`** | Section 6 above (`human_gate: true`) |
| GA security update support period / EOS date (`CR-G10`) | **Open** | Section 8 above |
| Section 508 / WCAG 2.2 AA ACR/VPAT (`CR-G12`) | **Conditional / open for federal** | `docs/ACCESSIBILITY_CONFORMANCE_REPORT.md` |
| Document register entry (`DLE-09-028`) | **Pending coordinator registration** | `docs/document-register.json` (not modified by this task) |
