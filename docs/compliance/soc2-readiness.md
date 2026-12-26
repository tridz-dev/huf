# SOC 2 readiness self-assessment

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Label: SOC 2 readiness mapping, self-assessed. **There is no SOC 2 report for Huf.**

A SOC 2 report is issued by a licensed independent CPA firm about a defined service operated by an organization. Type 1 covers the design of controls at a date; Type 2 covers their operating effectiveness over a period (usually 3 to 12 months). An open-source codebase cannot be examined on its own. This mapping shows which AICPA Trust Services Criteria (2017, points of focus revised 2022) the Huf project supports with repository evidence and which an operator must meet itself.

Scope: Security (CC1 to CC9, required), Availability, Confidentiality and Privacy. Processing Integrity is noted briefly. The machine-readable copy is [soc2-readiness.csv](soc2-readiness.csv).

"Applies to": **project** (Huf source and CI), **operator** (whoever runs a deployment), **hosted** (a hosted Huf service, out of scope unless documented).

| Criterion | Applies to | Control | Owner role | Evidence | Status | Gap |
|---|---|---|---|---|---|---|
| CC1.1 Integrity and ethical values | project; operator | Contribution rules and code of conduct for contributors | Maintainers | CONTRIBUTING.md; AGENTS.md | Partial | No CODE_OF_CONDUCT.md; operator needs its own staff conduct policy |
| CC1.2 Board oversight | operator; hosted | Management oversight of the control environment | Operator management | None in repo | Operator | Organizational; cannot come from source code |
| CC1.3 Structure, authority, responsibility | project; operator | Named maintainers and review responsibilities | Maintainers | CONTRIBUTING.md; .github/pull_request_template.md | Partial | No CODEOWNERS or GOVERNANCE.md |
| CC1.4 Competence | operator | Hiring, training and security awareness | Operator HR | None in repo | Operator | Training records |
| CC1.5 Accountability | operator | Performance and accountability for control owners | Operator management | None in repo | Operator |  |
| CC2.1 Quality information | project | Architecture and security documentation kept with code | Maintainers | docs/architecture/security.md; docs/architecture/; docs/adr/ | Implemented |  |
| CC2.2 Internal communication | operator | Security policy and responsibilities communicated to staff | Operator security lead | None in repo | Operator |  |
| CC2.3 External communication | project; hosted | Vulnerability reporting channel and release notes | Maintainers | SECURITY.md | Met (with #1283) | SECURITY.md and GitHub private vulnerability reporting (enabled); advisories via GitHub Security Advisories |
| CC3.1 Objectives | operator | Security and availability objectives for the service | Operator management | None in repo | Operator |  |
| CC3.2 Risk identification | project; operator | Risk register covering security, privacy and AI risks | Maintainers; operator | docs/compliance/risk-register.md | Partial | Project-level register only; operator must assess its environment |
| CC3.3 Fraud risk | operator | Fraud and misuse considered in risk assessment (e.g. billing, prompt-driven actions) | Operator | docs/compliance/risk-register.md; huf/ai/billing/ | Partial |  |
| CC3.4 Change impact on risk | project; operator | Significant changes reviewed for risk (ADRs, RFCs) | Maintainers | docs/adr/; docs/rfcs/ | Partial | No explicit security review step in PR template |
| CC4.1 Ongoing evaluation | project; operator | Automated CI on every PR and nightly suites | Maintainers | .github/workflows/server-tests.yml; frontend-tests.yml; nightly-e2e.yml; standards.yml | Implemented | Operator still needs periodic control reviews |
| CC4.2 Deficiency communication | project | Failure triage workflow and known-failure tracking | Maintainers | .github/workflows/failure-analysis.yml; docs/KNOWN_TEST_FAILURES.md | Implemented |  |
| CC5.1 Control activities selected | project | Standards guards enforced in CI | Maintainers | scripts/run_standards.py; .github/workflows/standards.yml | Implemented |  |
| CC5.2 Technology general controls | project; operator | Least-privilege CI tokens (permissions: contents: read) | Maintainers | .github/workflows/standards.yml | Met (with #1282) | CodeQL default setup, Dependabot, OSV-Scanner, dependency review, secret scanning with push protection; read-only default token |
| CC5.3 Policies and procedures | operator | Written information security policies | Operator | None in repo | Operator | Policy set must be written and approved by the operator |
| CC6.1 Logical access controls | project | Frappe role/DocType permissions plus Huf roles and record-level access | Maintainers | huf/huf/doctype/huf_role/; huf_role_permission/; huf_user_role/; huf/ai/record_access.py; docs/developer/auth-matrix.md | Implemented |  |
| CC6.1 Secret protection | project | Provider keys and tokens stored in encrypted Password fields; read server-side only | Maintainers | docs/architecture/security.md; huf/huf/doctype/ai_provider/ai_provider.json; huf/huf/doctype/mcp_server/mcp_server.json; huf/huf/doctype/huf_secret_stash/ | Implemented | Encryption key lives in site_config.json; operator must protect it |
| CC6.2 User registration and removal | operator | Joiner/leaver process for Desk users and API keys | Operator admin | huf/huf/doctype/huf_api_key/ | Operator | Access records |
| CC6.3 Role-based access and reviews | project; operator | Roles assignable per user; periodic access review | Operator admin | huf/huf/doctype/huf_user_role/ | Partial | Quarterly access review evidence |
| CC6.4 Physical access | operator; hosted | Data-centre physical security | Operator / cloud provider | None in repo | Operator | Inherit from cloud provider SOC report |
| CC6.5 Asset disposal | operator | Secure disposal of disks and backups | Operator | None in repo | Operator |  |
| CC6.6 External threats | project | SSRF protection with DNS pinning; network access policies for tools | Maintainers | huf/ai/outbound/ssrf.py; huf/ai/http_handler.py; huf/huf/doctype/network_access_policy/ | Partial | Knowledge URL ingestion does not pin resolved IPs (documented in docs/architecture/security.md) |
| CC6.7 Data transmission | operator | TLS for site, providers and webhooks | Operator | docker/README.md | Operator | TLS termination is deployment config |
| CC6.8 Malicious software | project; operator | Optional ClamAV scanning of uploads; sandboxed code execution profiles | Maintainers; operator | docker/compose.clamav.yml; huf/huf/doctype/execution_profile/ | Partial | ClamAV is opt-in |
| CC7.1 Vulnerability detection | project | Dependency and image vulnerability scanning | Maintainers | None | Gap | Add Dependabot/OSV and container scanning |
| CC7.2 Anomaly monitoring | project; operator | Trace spans, run analytics, optional OTLP export | Operator | huf/ai/observability/; huf/huf/doctype/agent_trace_span/; docs/langfuse-otlp/ | Partial | Operator must route logs to monitoring and alerting |
| CC7.3 Security event evaluation | operator | Triage of security events | Operator security lead | None in repo | Operator |  |
| CC7.4 Incident response | project; operator | Incident response plan and kill switches (disable agent, revoke key) | Operator | huf/ai/run_control.py | Partial | No written incident response plan |
| CC7.5 Recovery from incidents | operator | Restore from backup and post-incident review | Operator | docs/compliance/backup-restore-test.md | Operator | Restore test results |
| CC8.1 Change management | project | PR-based changes, CI gates, tagged releases with notes | Maintainers | .github/pull_request_template.md; .github/workflows/; docs/releases/ | Partial | Branch protection settings not in repo; no signed releases or SBOM |
| CC8.1 Operator change management | operator | Approved upgrades of the deployed app (bench migrate) with rollback | Operator | docker/README.md | Operator | Change tickets |
| CC9.1 Business disruption | operator | Business continuity and DR plan | Operator | docs/compliance/backup-restore-test.md | Operator |  |
| CC9.2 Vendor management | project; operator | Inventory of external providers and data sent to each | Operator | docs/privacy/external-providers.md | Partial | Operator must hold DPAs and review vendors |
| A1.1 Capacity | project; operator | Queues, runtime pools, run admission and budgets | Operator | docker/compose.queues.yml; huf/ai/run_admission.py; huf/ai/run_budget.py; docs/testing/W1_LOAD_GATE.md | Partial | Capacity monitoring is operator-side |
| A1.2 Environmental protections and backups | operator | Frappe bench backups, off-site copies | Operator | docs/compliance/backup-restore-test.md | Operator | Backup logs |
| A1.3 Recovery testing | operator | Periodic restore test | Operator | docs/compliance/backup-restore-test.md | Operator | Template only; no results yet |
| C1.1 Confidential information identified | project | Data inventory with sensitivity per DocType | Maintainers | docs/privacy/data-inventory.md | Implemented |  |
| C1.1 Content minimisation in telemetry | project | Span redaction drops secrets and hashes content by default | Maintainers | huf/ai/observability/redact.py | Implemented |  |
| C1.2 Disposal | project; operator | Scheduled purge jobs and configurable retention | Maintainers; operator | huf/hooks.py (scheduler_events daily); docs/privacy/retention-and-deletion.md | Partial | Not all DocTypes have retention (e.g. Agent Run, Agent Message by default) |
| PI1.x Processing integrity | project | Tool confirmation, approvals, eval gates | Maintainers | huf/ai/tool_confirmation/; huf/huf/doctype/agent_execution_approval/; huf/ai/evals/ | Partial | Not in requested scope; listed for completeness |
| P1–P2 Notice and consent | operator | Privacy notice and consent capture for channel users | Operator | huf/huf/doctype/channel_consent/; gateway_consent/ | Partial | Notice text is the operator's |
| P3 Collection | operator | Collect only needed data | Operator | docs/privacy/data-inventory.md | Operator |  |
| P4 Use, retention, disposal | project; operator | Retention settings and purge jobs | Operator | docs/privacy/retention-and-deletion.md | Partial |  |
| P5 Access by data subjects | project; operator | Export/delete a person's data | Operator | docs/privacy/retention-and-deletion.md | Gap | No single DSAR export/erase tool across Huf DocTypes |
| P6 Disclosure to third parties | operator | Disclosure to AI and channel providers documented | Operator | docs/privacy/external-providers.md; docs/privacy/data-flows.md | Partial | DPAs and transfer mechanisms |
| P7 Quality | operator | Data correction | Operator | Frappe Desk edit | Operator |  |
| P8 Monitoring and enforcement | operator | Privacy complaints handling | Operator | None in repo | Operator |  |

## Summary of project gaps

1. ~~No `SECURITY.md` with a private vulnerability reporting route (CC2.3).~~ Closed by #1283.
2. Dependency and secret scanning added in #1282; container image scanning is still open (CC5.2, CC7.1).
3. No signed releases, SBOM or provenance (CC8.1).
4. Branch protection and required reviews live in GitHub settings, not in the repo; export them as evidence (CC8.1).
5. No single data-subject export/erase tool (P5).
6. Knowledge URL ingestion SSRF check does not pin addresses (CC6.6).

## Evidence to collect while operating

An auditor of a Type 2 period will sample these records. Collect them from day one, dated and kept for at least the examination period plus one year.

| Evidence | Frequency | Source |
|---|---|---|
| User access review (Desk users, Huf roles, API keys, runner tokens) signed by a manager | Quarterly | User, Huf User Role, Huf API Key, Runner Token lists |
| Joiner and leaver tickets showing access granted and removed | Per event | HR / ticketing |
| Approved change records for each upgrade (version, approver, migrate log, rollback plan) | Per change | Ticketing; `bench migrate` output |
| Pull request approvals and CI results for project releases | Per release | GitHub PRs and Actions |
| Backup job logs and off-site copy confirmation | Daily | Bench backup logs |
| Restore test results | At least twice a year | [backup-restore-test.md](backup-restore-test.md) |
| Vulnerability scan results and remediation tickets | Monthly | Scanner output |
| Incident log and post-incident reviews | Per incident | Ticketing |
| Vendor review and signed DPAs for each AI and channel provider | Yearly | [external-providers.md](../privacy/external-providers.md) |
| Risk register review | Yearly and on major change | [risk-register.md](risk-register.md) |
| Security awareness training completion | Yearly | HR |
| Uptime and capacity reports | Monthly | Monitoring |
| Retention job runs (scheduler logs for purge jobs) | Monthly sample | Scheduled Job Log |
