# Huf Trust Center

This page collects the security, supply-chain and compliance evidence for Huf, the open-source AI agent platform for Frappe. Every claim links to a file, a workflow run or a public third-party result that you can check yourself.

> **Read this first.** Huf is open-source software that you deploy and operate. It is **not** SOC 2 or ISO 27001 certified. Those are audits of a running service and its organization, carried out by licensed independent auditors. What we publish is **self-assessed** readiness and test evidence, labelled with a date and a commit. Where a free, independent tool issues a grade or badge, we link to the live result instead of copying it.

Last reviewed: 2026-12-26.

## At a glance

| Area | Status | Kind | Evidence |
|---|---|---|---|
| License | AGPL-3.0-only, REUSE-compliant | Repository | [LICENSE](../../LICENSE), [REUSE.toml](../../REUSE.toml) |
| OpenSSF Scorecard | Published weekly | Independent, automated | [Scorecard viewer](https://scorecard.dev/viewer/?uri=github.com/tridz-dev/huf) |
| OpenSSF Best Practices badge | In progress (Passing target) | Self-certified, public | [Criteria evidence](openssf-best-practices.md) |
| Vulnerability reporting | Private reporting enabled | Policy | [SECURITY.md](../../SECURITY.md) |
| Static analysis | CodeQL on every PR | Automated | GitHub code scanning |
| Dependency scanning | Dependabot, OSV-Scanner, dependency review | Automated | [workflows](../../.github/workflows) |
| Secret scanning | Enabled with push protection | Automated | GitHub settings |
| Release SBOM + provenance | CycloneDX and SPDX SBOMs, SLSA build provenance attestations | Automated, verifiable | [Verify a release](../security/verify-releases.md) |
| OWASP ASVS 5.0 | Level 1 plus selected Level 2 items | Self-assessed | [owasp-asvs.md](../security/owasp-asvs.md) |
| OWASP Top 10 for LLM Applications 2025 | All 10 risks | Self-assessed | [owasp-llm-top-10.md](../security/owasp-llm-top-10.md) |
| OWASP Top 10 for Agentic Applications | All 10 risks | Self-assessed | [owasp-agentic-top-10.md](../security/owasp-agentic-top-10.md) |
| Threat model | STRIDE over the main data flows | Self-assessed | [threat-model.md](../security/threat-model.md) |
| SOC 2 (AICPA TSC) | Readiness mapping, **not an audit report** | Self-assessed | [soc2-readiness.md](../compliance/soc2-readiness.md) |
| ISO/IEC 27001:2022 | Annex A readiness, **not certified** | Self-assessed | [iso27001-readiness.md](../compliance/iso27001-readiness.md) |
| NIST SSDF and NIST AI RMF | Practice mappings | Self-assessed | [nist-ssdf.md](../compliance/nist-ssdf.md), [nist-ai-rmf.md](../compliance/nist-ai-rmf.md) |
| EU AI Act | Transparency notes for deployers | Guidance | [eu-ai-act-transparency.md](../compliance/eu-ai-act-transparency.md) |
| Privacy | Data inventory, flows, retention, external providers | Documentation | [docs/privacy](../privacy) |
| Self-hosted responsibilities | Who does what | Documentation | [shared-responsibility.md](../security/shared-responsibility.md) |
| Public web endpoints | TLS and HTTP header grades | Independent, automated | [external-checks.md](external-checks.md) |

## Evidence pack

The [evidence index](evidence-index.md) lists every artifact with its date, source and refresh cadence. A buyer's security review can usually start there.

## What we do not claim

- No SOC 2 Type 1 or Type 2 report exists. A report needs an independent CPA firm and a defined service in scope.
- No ISO 27001 certificate exists.
- No independent penetration test has been run. If you sponsor one, or know an [OSTIF](https://ostif.org/) sponsor, please contact us through [SECURITY.md](../../SECURITY.md).
- Government frameworks such as Dubai DESC or India GIGW name their own auditors. The evidence here supports those reviews but does not replace them. See [government-and-regional.md](../compliance/government-and-regional.md).

## Reporting a vulnerability

Please use GitHub private vulnerability reporting: <https://github.com/tridz-dev/huf/security/advisories/new>. Do not open a public issue. The details are in [SECURITY.md](../../SECURITY.md).
