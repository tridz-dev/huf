# Security evidence index

A versioned list of every artifact in the Huf evidence pack. Each row says where the evidence lives, what produced it and how often it is refreshed. Self-assessments name the commit they were made against.

Pack version: 2026-12-26.

| # | Evidence | Kind | Source | Refresh |
|---|---|---|---|---|
| 1 | Vulnerability reporting and patching policy | Policy | [SECURITY.md](../../SECURITY.md) | On change |
| 2 | OpenSSF Scorecard result | Independent, automated | [scorecard.yml](../../.github/workflows/scorecard.yml), [viewer](https://scorecard.dev/viewer/?uri=github.com/tridz-dev/huf) | Weekly and on push |
| 3 | OpenSSF Best Practices criteria and answers | Self-certified | [openssf-best-practices.md](openssf-best-practices.md) | Each release |
| 4 | CodeQL code scanning | Automated | GitHub code scanning (default setup) | Every PR |
| 5 | Dependency vulnerability scan | Automated | [osv-scanner.yml](../../.github/workflows/osv-scanner.yml), [dependency-review.yml](../../.github/workflows/dependency-review.yml), Dependabot | Every PR and weekly |
| 6 | Release SBOM (CycloneDX, SPDX) | Automated | [release-sbom.yml](../../.github/workflows/release-sbom.yml), attached to each GitHub release | Each release |
| 7 | Build provenance and SBOM attestations | Automated, verifiable | [verify-releases.md](../security/verify-releases.md) | Each release |
| 8 | License compliance (REUSE) | Automated | [reuse.yml](../../.github/workflows/reuse.yml) | Every PR |
| 9 | Threat model | Self-assessed | [threat-model.md](../security/threat-model.md) | Yearly or on major architecture change |
| 10 | OWASP ASVS 5.0 results | Self-assessed | [owasp-asvs.md](../security/owasp-asvs.md), [owasp-asvs.csv](../security/owasp-asvs.csv) | Yearly |
| 11 | OWASP LLM and Agentic Top 10 | Self-assessed | [owasp-llm-top-10.md](../security/owasp-llm-top-10.md), [owasp-agentic-top-10.md](../security/owasp-agentic-top-10.md) | Yearly |
| 12 | Security test coverage map | Repository | [security-testing.md](../security/security-testing.md) | Each release |
| 13 | Production hardening guide | Guidance | [production-hardening.md](../security/production-hardening.md) | On change |
| 14 | Shared responsibility matrix (self-hosted) | Guidance | [shared-responsibility.md](../security/shared-responsibility.md) | On change |
| 15 | SOC 2 readiness (AICPA TSC) | Self-assessed, not an audit | [soc2-readiness.md](../compliance/soc2-readiness.md), [CSV](../compliance/soc2-readiness.csv) | Quarterly |
| 16 | ISO/IEC 27001:2022 readiness | Self-assessed, not certified | [iso27001-readiness.md](../compliance/iso27001-readiness.md) | Yearly |
| 17 | NIST SSDF and AI RMF mappings | Self-assessed | [nist-ssdf.md](../compliance/nist-ssdf.md), [nist-ai-rmf.md](../compliance/nist-ai-rmf.md) | Yearly |
| 18 | EU AI Act transparency notes | Guidance | [eu-ai-act-transparency.md](../compliance/eu-ai-act-transparency.md) | On regulatory change |
| 19 | Privacy: data inventory, flows, retention, providers | Documentation | [docs/privacy](../privacy) | On change |
| 20 | Risk register | Self-assessed | [risk-register.md](../compliance/risk-register.md) | Quarterly |
| 21 | Backup and restore test record | Operational record | [backup-restore-test.md](../compliance/backup-restore-test.md) | Quarterly (dated results) |
| 22 | TLS and HTTP header grades for public endpoints | Independent, automated | [external-checks.md](external-checks.md) | Quarterly |
| 23 | Past dependency incident disclosure | Repository | LiteLLM compromised-release exclusion in [pyproject.toml](../../pyproject.toml) | As needed |

## Known gaps

- The Python dependencies are resolved by Frappe Bench at install time and have no lockfile in this repository. The release SBOM covers the source archive. A full runtime SBOM needs a scan of the built container image, which is tracked as follow-up work.
- No independent penetration test or code audit has been run.
- Operational records (access reviews, approved production changes, restore tests) only apply to a hosted service. They start accruing when one is operated.
