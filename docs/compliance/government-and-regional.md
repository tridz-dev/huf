# Government and regional requirements

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

This pack can support these schemes as input evidence. **In every case the named requirement still applies**: the audit, assessment or registration must be done by the party and body each scheme names. Nothing here means Huf is approved, empanelled or listed.

## Dubai: DESC CSP Security Standard

The Dubai Electronic Security Center (DESC) Cloud Service Provider Security Standard applies to cloud providers serving Dubai government entities; compliance is certified by DESC-approved auditors. It applies to a **hosted service** or the hosting provider, not to Huf source code.

| What the pack supports | Still required |
|---|---|
| Control mappings (iso27001-readiness.md, soc2-readiness.md), data inventory and flows, risk register | Operating organization in scope, data residency per DESC policy, assessment by a DESC-approved auditor, certificate |

Dubai government entities using Huf self-hosted on their own infrastructure fall under the Dubai Information Security Regulation (ISR) for their environment instead.

## India: GIGW (Guidelines for Indian Government Websites and Apps)

GIGW 3.0 covers accessibility, content, quality and security of government websites and apps. A government site must undergo a **security audit by a CERT-In empanelled auditor** (or by NIC / STQC as applicable to the department) before hosting, and again after significant changes.

| What the pack supports | Still required |
|---|---|
| nist-ssdf.md, security architecture docs, dependency inventory, retention docs | Security audit of the specific deployment by a CERT-In empanelled vendor, NIC or STQC; GIGW accessibility and content compliance of the deployed UI; hosting on approved infrastructure (e.g. NIC or MeitY-empanelled cloud) |

Also relevant in India: CERT-In directions of 28 April 2022 (incident reporting within 6 hours, log retention of 180 days) and the Digital Personal Data Protection Act 2023, which apply to the operator.

## CSA STAR Level 1

CSA STAR Level 1 Self-Assessment is free: the organization fills in the Consensus Assessments Initiative Questionnaire (CAIQ) for the Cloud Controls Matrix and publishes it in the STAR Registry. It applies only to a **cloud service offering**. A self-hosted open-source project cannot be listed. If a hosted Huf service exists, its operator can use this pack to answer CAIQ questions. Level 2 needs a third-party audit or certification (for example STAR Certification on top of ISO/IEC 27001, or STAR Attestation on top of SOC 2).
