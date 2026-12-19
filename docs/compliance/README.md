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

The active `main` ruleset lacks a required Windows check. The maintainer must
enable **Require status checks to pass**, select **Windows Backend Tests**
from GitHub Actions for `main`, and save the rule. Phase A remains open pending
confirmation of enforcement and owner disposition. [Repository rulesets](https://github.com/kherrera6219/DataLogicEngine/settings/rules)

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
