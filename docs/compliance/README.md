# Compliance readiness pack

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Huf is a self-hostable, open-source (AGPL-3.0) Frappe app. Formal attestations and certifications (SOC 2, ISO/IEC 27001, CSA STAR Level 2+, government empanelment) apply to a **defined service run by an organization**, not to a source repository. An official SOC 2 report can only be issued by a licensed independent CPA firm: Type 1 covers control design at a point in time, Type 2 covers operating effectiveness over a period. This folder holds readiness mappings that an operator can reuse as a starting point.

## Responsibility model

| Party | Scope |
|---|---|
| Huf open-source project | Source code, CI, release process, security features (RBAC, encrypted secrets, redaction, retention jobs) |
| Operator (customer-managed deployment) | Hosting, access, backups, monitoring, incident response, provider contracts, legal role as data controller |
| Hosted service (if any, e.g. a "Huf Cloud") | Out of scope here; the repo documents no hosted service. A hosted operator must produce its own evidence |
| Frappe Framework and infrastructure | Auth, sessions, DocType permissions, password encryption, scheduler, MariaDB/Redis |
| External AI and channel providers | Model inference, messaging delivery; governed by the operator's contracts |

## Files

| File | Framework |
|---|---|
| [soc2-readiness.md](soc2-readiness.md), [soc2-readiness.csv](soc2-readiness.csv) | AICPA TSC 2017 (points of focus revised 2022) |
| [iso27001-readiness.md](iso27001-readiness.md) | ISO/IEC 27001:2022 Annex A |
| [nist-ssdf.md](nist-ssdf.md) | NIST SP 800-218 |
| [nist-ai-rmf.md](nist-ai-rmf.md) | NIST AI 100-1 and AI 600-1 |
| [eu-ai-act-transparency.md](eu-ai-act-transparency.md) | Regulation (EU) 2024/1689 |
| [risk-register.md](risk-register.md) | Security, privacy and AI risks |
| [government-and-regional.md](government-and-regional.md) | Dubai DESC CSP, India GIGW, CSA STAR |
| [backup-restore-test.md](backup-restore-test.md) | Restore test template |
| [../privacy/](../privacy/) | Data inventory, flows, retention, external providers |

Status values used throughout: **Implemented** (evidence in repo), **Partial**, **Operator** (only the operator can satisfy it), **Gap** (missing in the project), **N/A**.
