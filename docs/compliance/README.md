# Compliance & Remediation Corpus

Everything governing the DataLogicEngine compliance remediation program. Authored August 17–18, 2026.

**Agents:** the entry point is `/AGENTS.md` at repo root, not this file. This directory is read on demand.

---

## Reading order

| # | File | Read it when |
|---|---|---|
| 1 | `REMEDIATION_PLAN.md` | **Start here.** 44 work orders (`CR-A0` … `CR-G12`) in 7 phases, each with a deterministic shell-command exit gate, allowed paths, and stop conditions. |
| 2 | `remediation_tasks.json` | You need to pick the next unblocked task, or you want dependencies / `allowed_paths` / gates as data rather than prose. |
| 3 | `STANDARDS_BLUEPRINT.md` | You need to know *why* a task exists — which standard, regulation, or buyer requirement it serves. |
| 4 | `EXTERNAL_REVIEW_2026-08-16.md` | You need the original evidence for a finding, or want to verify a premise before acting on it. |

Generated evidence goes in `/reports/remediation/`, never here. This directory is authored; that one is produced.

---

## Phase E checks · December 30, 2026

Use [Vulnerability management](../VULNERABILITY_MANAGEMENT.md)
for failure thresholds, evidence and owner decisions. The
[workflow](../../.github/workflows/supply-chain.yml) covers introduced
commits and offline metadata checks. Branch protection, license clearance,
reproducible builds and release approval remain separate.

## Phase A source testing · December 30, 2026

Kevin directed work to proceed with the [source testing disposition](../VERIFICATION_VALIDATION_REPORT.md#phase-a-source-testing).
The three required checks passed on `7d0b13b3`. This supersedes older
open Phase A status notes for source testing. Keep the installed
qualification requirements, November sequencing decision, Phase B
proof and metric stop. After [source integration](../../HANDOFF.md#december-30-restart-point),
verify [CR-F1](../../evals/README.md) with the mock corpus. The labeled
evaluation set requires owner review. Production release remains blocked.

## Required checks · December 27, 2026

Kevin authorized [three required checks](../VERIFICATION_VALIDATION_REPORT.md#branch-checks-and-hosted-suites)
on `main` only. GitHub confirmed Windows Backend Tests, backend-test
and Python Coverage Gate from GitHub Actions. Force pushes remain
blocked. Phase A still requires separate disposition. Retain the
Phase B sequencing decision, evidence requirements and metric stop.

## Local engineering checkpoint · December 24, 2026

Stage 0 remains open for 4.5.0. Kevin selected the current local files and authorized local engineering through the plan. Leave commits, pushes and repository settings until the local work is ready. Preserve both the [December diagnostic evidence](../../reports/remediation/2026-12-24-CR-A0-local/BASELINE.md) and the [November baseline](../../reports/remediation/BASELINE.md). The diagnostic run has no release authority.

### Next Windows qualification

1. Start from a clean revision containing the approved path repair and all retained changes. Use a disposable Windows standard-user session capable of creating a connector isolation profile. Do not run the qualification inside a second AppContainer. Keep the installed product's stores and profile separate.
2. Use the CI Python 3.11 runtime and install the exact hashed runtime and test-only Chroma locks in an isolated test environment. Verify dependencies. Keep Chroma out of the release environment. Use a separate environment for the runtime and type-check locks.
3. On test-owned files verify the positive and negative permission fixtures, junction creation and isolation profile lifecycle. Preserve all connector checks. Configure a disposable Neo4j service and verify that the probe and active Flask configuration use the same endpoint and identity. Observe actual graph writes.
4. Run the full Windows suite, capture all case outcomes and check setup, collection, failure and skip counts separately. Retain the original 4,101 cases and the three path regressions. Investigate any reduction. A passing subset cannot close Phase A.
5. Before disposition, verify the effective required **Windows Backend Tests** rule on main, record CR-A3 results and obtain Kevin's decision. The Phase B sequencing exception remains in effect. The metric-repair stop remains in force.

### Scope decisions

- **CU-3** stays deferred during the baseline and evidence repairs. Revisit the four proposed splits in a separate structural work order after the first two repair gates, before candidate freeze. Preserve gateway, orchestrator, MCP and Electron behavior and retain all tests. This scheduling decision grants no release waiver.
- **CR-D3 and CR-D5** require current paths, callers and a checked generator before any implementation or archive move. The [orders](REMEDIATION_PLAN.md) and [task data](remediation_tasks.json) must agree. Manifest consistency alone cannot demonstrate runtime use.
- **Memory verification** starts after the Stage 0 decision. Give the provider path a real session and scoped owner. Pair a supported 30-day answer with the 90-day substitution against the same two independent confirming sources. Keep the one-source and duplicate-source cases separate. Treat local review without eligible claims as a denial control. Require proof of exactly one eligible record, rollback after a failed trace and isolation across reload, recovery and owners.
- **External evidence** remains open. Confirm the intake contact and publication location before claiming disclosure coverage. Verify accessibility on the signed installed product with keyboard, visual and assistive-technology checks before making conformance claims. The external January standards assessment has no verified in-repository copy.

---

## The program in one paragraph

An independent code review on August 16, 2026 reported three things that matter: 40 security tests erroring at setup on its Windows baseline; a confidence score gated at 0.995 that is a weighted average of pass-rate fractions with a `0.5` fallback on exception and no calibration behind it; and 1,444 lines of "live pipeline engine" whose core imports failed. The setup-error count is historical: the 2026-08-27 4.4.3 qualification completed 3,317 Windows tests with 19 skipped and zero failures or setup errors, so CR-A0 must capture a fresh commit-bound baseline before CR-A1 is treated as open work. Deploy, Security, and CI/CD workflows passed at the older documentation/evidence commit `43fd86df...`; that result is historical, not the current source checkpoint, and it did not disposition the human gate. A compliance blueprint written the next day established that DataLogicEngine is installed software rather than SaaS — which removes FedRAMP, SOC 2, HITRUST, and multi-tenancy obligations entirely, and makes product-manufacturer duties (supply chain, signing, egress proof, honest documentation) the whole game. A market decision on August 18 excluded the EU, removing the Cyber Resilience Act, EU AI Act, GDPR, NIS2, and DORA. What remains is a verification-first 44-task program whose common purpose is making the system's claims about itself as strong as the claims it makes about everything else.

**2026-12-19 status:** Phase B proof (now also covering `api.anthropic.com`
and provider-hosted web search), Phase A disposition and CR-D3 to CR-D6 remain
open. The [handoff](../../HANDOFF.md#december-19-restart-point) has the
current order of work.

**2026-12-13 status:** Phase C (CR-C1 to CR-C4, PR #119) and CR-D1/CR-D2
(PRs #123, #127, #130) are merged. Phase B source work is merged, but its
whole-product proof and dated attestation are open. Phase A still needs the
required Windows check and the owner's disposition.

**2026-11-16 owner decision:** Phase B may proceed while Phase A remains open.
This changes sequencing only; no exit gate or other human decision is waived.

**2026-11-25 restart:** Main `ce5255e0` passed CI and security after the
connector and loopback-model repairs. Draft PR #116 remains open after a
Linux governed-execution failure. Phase B also needs audit coverage,
whole-product air-gap proof, a dated outbound observation artifact, and the
configuration readout. The [November 25 handoff](../../docs/archive/session-history/HANDOFF_2026-07-13_through_2026-12-10.md#november-25-restart-point)
records the exact evidence and the local observer prototype.

**2026-11-14 checkpoint:** PR #108 merged at `b69577c6` with the CR-A0/CR-A3
evidence and the CR-A2 Windows job. Its post-merge CI/CD, Deploy, and Security
runs passed. The [PR #112 Windows result](https://github.com/kherrera6219/DataLogicEngine/actions/runs/43544900982/job/132293823638)
records 3,549 passing tests, 19 skipped, and zero setup or collection errors
on `b9fe82e1`. [PR #108 CI/CD](https://github.com/kherrera6219/DataLogicEngine/actions/runs/41944785265) · [Deploy](https://github.com/kherrera6219/DataLogicEngine/actions/runs/41944785131) · [Security](https://github.com/kherrera6219/DataLogicEngine/actions/runs/41944785169)

At that checkpoint `main` lacked the required Windows check. See the
[December 27 verification](../VERIFICATION_VALIDATION_REPORT.md#branch-checks-and-hosted-suites) and
[repository rulesets](https://github.com/kherrera6219/DataLogicEngine/settings/rules).

The metric-repair gate stopped after three full-run failures, with source
restored to `330b849c`. See [the handoff](../../HANDOFF.md) for retained
evidence and remaining work.

**2026-10-26 checkpoint:** The owner-approved 4.4.6 repair removed the NLTK
dependency path; replacement Python/NPM audits and the affected Linux
refinement module pass. The test timing correction is merged in PR #96. This
does not disposition Phase A, close CR-A0, qualify an installed build, or
authorize production/public release. See the
[repair evidence](../audits/CI_CHAT_REPAIR_2026-10-26.md).

**Historical 2026-09-27 checkpoint:** [PR #91](https://github.com/kherrera6219/DataLogicEngine/pull/91)
merged with failed Python dependency/backend checks on NLTK, and its later
[Deploy run](https://github.com/kherrera6219/DataLogicEngine/actions/runs/36378632388)
failed one Linux refinement test. These negative results remain retained; the
later replacement results do not retroactively change those runs.

---

## Standing facts that constrain every task

- **Deployment:** installed software on a workstation, server, or VM. The approved boundary permits provider egress only to customer-configured model endpoints and exposes a local API to client software. CR-B must prove that enforcement and air-gap operation; neither is represented here as completed evidence. No approved telemetry, license check-in, or phone-home.
- **Market:** United States only. EU frameworks out of scope as of 2026-08-18.
- **Not applicable:** FedRAMP (authorizes cloud services), SOC 2 (audits a service organization), HITRUST, multi-tenancy controls, ConMon.
- **Applicable:** NIST SSDF 800-218 + 800-218A, NIST 800-53 Rev 5 (for customer ATOs), NIST 800-171 r3 / CMMC if CUI, FIPS 140-3, Section 508, ISO 27001 (narrow scope), ISO 42001, OWASP GenAI LLM Top 10 2026, OWASP Agentic Top 10 2026, HIPAA (as a deployable product, likely not as a Business Associate), SR 11-7, Colorado ADMTA from 2027-01-01.
- **No external deadline remains.** Every task is justified commercially — a buyer asks, and the answer must be true.

---

## Program exit criteria

Twelve conditions, listed in full at the end of `REMEDIATION_PLAN.md`. When they hold, `release_blocked` comes off.

---

## Maintenance

- These documents are **authored**, not generated. Update them deliberately.
- `remediation_tasks.json` and `REMEDIATION_PLAN.md` describe the same 44 tasks. **Changing one without the other is a defect.**
- Superseded documents get a header marking them as such — they are not silently deleted or quietly edited to look correct in hindsight. That practice is what the program exists to correct.
