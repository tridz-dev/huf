# NIST SSDF (SP 800-218) mapping

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Label: NIST SSDF v1.1 alignment, self-assessed. Status: **Implemented**, **Partial**, **Gap**.

## PO: Prepare the organization

| Practice | Huf evidence | Status | Gap |
|---|---|---|---|
| PO.1 Define security requirements | docs/architecture/security.md; docs/developer/auth-matrix.md | Partial | No consolidated security requirements list for new features |
| PO.2 Roles and responsibilities | CONTRIBUTING.md; AGENTS.md | Partial | No CODEOWNERS / security owner named |
| PO.3 Supporting toolchains | .github/workflows/ (server, frontend, e2e, standards); ruff pinned in standards.yml | Implemented | |
| PO.4 Security check criteria | scripts/run_standards.py; docs/testing/CI_TIERS.md | Partial | No security-specific gate (SAST, dependency audit) |
| PO.5 Secure environments | CI uses `permissions: contents: read` (standards.yml) | Partial | Review permissions of every workflow, pin actions by SHA |

## PS: Protect the software

| Practice | Huf evidence | Status | Gap |
|---|---|---|---|
| PS.1 Protect code from unauthorized change | GitHub PR workflow; .github/pull_request_template.md | Partial | Branch protection not documented in repo |
| PS.2 Release integrity verification | docs/releases/ notes; tagged versions | Gap | No signed tags, checksums or provenance attestation |
| PS.3 Archive and protect releases | GitHub releases; container publish (.github/workflows/fasterdocker-publish.yml) | Met (with #1282) | CycloneDX/SPDX SBOMs and build provenance attestations per release |

## PW: Produce well-secured software

| Practice | Huf evidence | Status | Gap |
|---|---|---|---|
| PW.1 Secure design | docs/adr/; docs/architecture/ (security, execution, runtime-pools) | Implemented | |
| PW.2 Design review | ADR and RFC process (docs/rfcs/) | Partial | No threat model document |
| PW.4 Reuse secured components | Frappe permission model; encrypted Password fields | Implemented | |
| PW.5 Secure coding practices | SSRF helpers huf/ai/outbound/ssrf.py; redaction huf/ai/observability/redact.py; standards guards | Partial | |
| PW.6 Build configuration | docker/ Dockerfiles and compose files | Partial | |
| PW.7 Code review | Pull requests | Partial | Required-review rule not evidenced in repo |
| PW.8 Testing | server-tests.yml, frontend-tests.yml, e2e-tests.yml, nightly-e2e.yml, live-llm-e2e.yml; record-auth tests under huf/huf/doctype/*/test_*record_auth*.py | Implemented | Add fuzz/DAST |
| PW.9 Secure defaults | Telemetry content not stored by default (redact.py); OTLP export off unless enabled; ClamAV and billing reconciliation opt-in | Partial | Document defaults in one place |

## RV: Respond to vulnerabilities

| Practice | Huf evidence | Status | Gap |
|---|---|---|---|
| RV.1 Identify vulnerabilities | SECURITY.md; .github/dependabot.yml; osv-scanner.yml | Met (with #1282, #1283) | Private reporting, Dependabot, OSV-Scanner |
| RV.2 Assess and remediate | docs/KNOWN_TEST_FAILURES.md (test triage only) | Gap | Advisory and CVE process |
| RV.3 Root-cause analysis | docs/audit/agent-runtime-audit-2026-08.md | Partial | |
