# Shared responsibility for self-hosted Huf

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

Huf is open-source software you run yourself. The Huf project ships the code; the operator runs it.
**Huf project** = the maintainers of this repository. **Operator** = whoever installs and runs a Huf site.

| Area | Huf project | Operator |
|---|---|---|
| Security fixes in Huf code | Owns: fixes, release notes, advisories | Applies updates promptly |
| Frappe / OS / database / Python patches | Tracks supported Frappe versions | Owns: patching the stack |
| TLS, firewall, egress rules, proxy headers | Documents recommendations ([production-hardening.md](production-hardening.md)) | Owns |
| Backups and restore tests | Provides `bench backup` compatibility | Owns: schedule, off-site copy, `encryption_key` custody, restore drills |
| User accounts, roles, access reviews | Ships role/capability model and permission checks | Owns: who gets access, periodic reviews, offboarding |
| MFA and password policy | Inherited from Frappe | Owns: enabling and enforcing |
| LLM provider choice and data terms | Supports cloud and local providers | Owns: choosing providers, contracts, data residency, spend caps |
| Provider and integration credentials | Stores them encrypted; never returns them via API | Owns: issuing, scoping, rotating, revoking |
| Agent design: tools, guest access, approvals | Provides controls (tool binding, confirmations, budgets) | Owns: configuring them for their risk |
| MCP servers and third-party integrations | Provides SSRF guard and secret storage | Owns: deciding which servers to trust |
| Knowledge content | Enforces access on retrieval | Owns: what is ingested, curation, removal |
| Monitoring and logging | Records runs and tool calls | Owns: log retention, alerting, review |
| Incident response | Handles vulnerability reports and publishes advisories | Owns: detection, containment (`huf_ai_disabled`), user notification, regulatory duties |
| Compliance (GDPR, sector rules) | Publishes self-assessments like this one | Owns: compliance of their deployment |

Report suspected vulnerabilities privately to the maintainers rather than in public issues.
