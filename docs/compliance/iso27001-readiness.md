# ISO/IEC 27001:2022 readiness self-assessment

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Label: ISO/IEC 27001:2022 readiness mapping, self-assessed, uncertified.

ISO/IEC 27001 certifies an organization's information security management system (ISMS), clauses 4 to 10, with Annex A controls selected through a Statement of Applicability. A repository cannot be certified. This table maps all 93 Annex A controls to who can satisfy them and what the Huf project provides. Control titles follow the 2022 edition; the normative text is licensed by ISO and is not reproduced.

Clauses 4 to 10 (context, leadership, planning, support, operation, evaluation, improvement) are entirely the operator's ISMS.

Columns: control, title, owner (Operator / Project / Both), evidence, status, gap.

## Organizational controls (5.1–5.37)

| Control | Title | Owner | Evidence | Status | Gap |
|---|---|---|---|---|---|
| 5.1 | Policies for information security | Operator | docs/compliance/ (templates referenced) | Operator | Operator writes and approves the ISMS policy set |
| 5.2 | Information security roles and responsibilities | Operator | — | Operator |  |
| 5.3 | Segregation of duties | Both | Huf roles: huf/huf/doctype/huf_role/; approvals: agent_execution_approval/ | Partial | Operator assigns duties |
| 5.4 | Management responsibilities | Operator | — | Operator |  |
| 5.5 | Contact with authorities | Operator | — | Operator |  |
| 5.6 | Contact with special interest groups | Operator | — | Operator |  |
| 5.7 | Threat intelligence | Both | — | Gap | No advisory monitoring for dependencies |
| 5.8 | Information security in project management | Both | docs/adr/; docs/rfcs/ | Partial |  |
| 5.9 | Inventory of information and other associated assets | Both | docs/privacy/data-inventory.md | Partial | Operator adds infrastructure assets |
| 5.10 | Acceptable use of information and assets | Operator | — | Operator |  |
| 5.11 | Return of assets | Operator | — | Operator |  |
| 5.12 | Classification of information | Both | docs/privacy/data-inventory.md (sensitivity column) | Partial |  |
| 5.13 | Labelling of information | Operator | — | Operator |  |
| 5.14 | Information transfer | Both | docs/privacy/data-flows.md | Partial |  |
| 5.15 | Access control | Both | Frappe permissions; huf/ai/record_access.py; docs/developer/auth-matrix.md | Implemented |  |
| 5.16 | Identity management | Both | Frappe User; huf/huf/doctype/huf_api_key/; huf_device_login/ | Partial |  |
| 5.17 | Authentication information | Both | Encrypted Password fields (docs/architecture/security.md) | Implemented | Operator enforces password/2FA policy in System Settings |
| 5.18 | Access rights | Operator | Quarterly access review (see soc2-readiness.md) | Operator |  |
| 5.19 | Information security in supplier relationships | Operator | docs/privacy/external-providers.md | Operator |  |
| 5.20 | Addressing security within supplier agreements | Operator | — | Operator |  |
| 5.21 | Managing security in the ICT supply chain | Both | pyproject.toml; release-sbom.yml; osv-scanner.yml | Partial | Release SBOM and dependency scanning added (#1282); no container image scan yet |
| 5.22 | Monitoring and review of supplier services | Operator | — | Operator |  |
| 5.23 | Information security for use of cloud services | Operator | — | Operator |  |
| 5.24 | Incident management planning and preparation | Operator | — | Operator | No written incident plan |
| 5.25 | Assessment and decision on information security events | Operator | — | Operator |  |
| 5.26 | Response to information security incidents | Both | huf/ai/run_control.py (stop runs) | Partial |  |
| 5.27 | Learning from information security incidents | Operator | — | Operator |  |
| 5.28 | Collection of evidence | Both | huf/huf/doctype/agent_trace_span/; desktop_remote_audit/; embedded_signup_audit/ | Partial |  |
| 5.29 | Information security during disruption | Operator | — | Operator |  |
| 5.30 | ICT readiness for business continuity | Operator | docs/compliance/backup-restore-test.md | Operator |  |
| 5.31 | Legal, statutory, regulatory and contractual requirements | Operator | docs/compliance/eu-ai-act-transparency.md; government-and-regional.md | Operator |  |
| 5.32 | Intellectual property rights | Project | LICENSE (AGPL-3.0); CITATION.cff | Implemented |  |
| 5.33 | Protection of records | Both | Frappe track_changes on 46 Huf DocTypes | Partial |  |
| 5.34 | Privacy and protection of PII | Both | docs/privacy/ | Partial | No DSAR tool |
| 5.35 | Independent review of information security | Operator | — | Operator | Requires external review |
| 5.36 | Compliance with policies, rules and standards | Both | scripts/run_standards.py (code standards) | Partial |  |
| 5.37 | Documented operating procedures | Both | docker/README.md; docs/ops/ | Partial |  |

## People controls (6.1–6.8)

| Control | Title | Owner | Evidence | Status | Gap |
|---|---|---|---|---|---|
| 6.1 | Screening | Operator | — | Operator |  |
| 6.2 | Terms and conditions of employment | Operator | — | Operator |  |
| 6.3 | Information security awareness, education and training | Operator | — | Operator |  |
| 6.4 | Disciplinary process | Operator | — | Operator |  |
| 6.5 | Responsibilities after termination or change of employment | Operator | — | Operator |  |
| 6.6 | Confidentiality or non-disclosure agreements | Operator | — | Operator |  |
| 6.7 | Remote working | Operator | — | Operator |  |
| 6.8 | Information security event reporting | Both | SECURITY.md | Met (with #1283) | Private vulnerability reporting route |

## Physical controls (7.1–7.14)

| Control | Title | Owner | Evidence | Status | Gap |
|---|---|---|---|---|---|
| 7.1 | Physical security perimeters | Operator | Inherited from hosting provider | Operator |  |
| 7.2 | Physical entry | Operator | Inherited from hosting provider | Operator |  |
| 7.3 | Securing offices, rooms and facilities | Operator | Inherited from hosting provider | Operator |  |
| 7.4 | Physical security monitoring | Operator | Inherited from hosting provider | Operator |  |
| 7.5 | Protecting against physical and environmental threats | Operator | Inherited from hosting provider | Operator |  |
| 7.6 | Working in secure areas | Operator | Inherited from hosting provider | Operator |  |
| 7.7 | Clear desk and clear screen | Operator | Inherited from hosting provider | Operator |  |
| 7.8 | Equipment siting and protection | Operator | Inherited from hosting provider | Operator |  |
| 7.9 | Security of assets off-premises | Operator | Inherited from hosting provider | Operator |  |
| 7.10 | Storage media | Operator | Inherited from hosting provider | Operator |  |
| 7.11 | Supporting utilities | Operator | Inherited from hosting provider | Operator |  |
| 7.12 | Cabling security | Operator | Inherited from hosting provider | Operator |  |
| 7.13 | Equipment maintenance | Operator | Inherited from hosting provider | Operator |  |
| 7.14 | Secure disposal or re-use of equipment | Operator | Inherited from hosting provider | Operator |  |

## Technological controls (8.1–8.34)

| Control | Title | Owner | Evidence | Status | Gap |
|---|---|---|---|---|---|
| 8.1 | User endpoint devices | Operator | — | Operator |  |
| 8.2 | Privileged access rights | Both | System Manager role; Huf role permissions | Partial | Operator limits admins |
| 8.3 | Information access restriction | Project | huf/ai/record_access.py; DocType permissions | Implemented |  |
| 8.4 | Access to source code | Project | GitHub repository; PR template | Partial | Export branch protection settings |
| 8.5 | Secure authentication | Both | Frappe login, 2FA option; API keys | Partial |  |
| 8.6 | Capacity management | Both | huf/ai/run_admission.py; docker/compose.queues.yml | Partial |  |
| 8.7 | Protection against malware | Both | docker/compose.clamav.yml | Partial | Opt-in |
| 8.8 | Management of technical vulnerabilities | Project | — | Gap | No scanning workflow |
| 8.9 | Configuration management | Both | docker/; huf/hooks.py; site config keys | Partial |  |
| 8.10 | Information deletion | Both | Purge jobs in huf/hooks.py; docs/privacy/retention-and-deletion.md | Partial |  |
| 8.11 | Data masking | Project | huf/ai/observability/redact.py | Implemented |  |
| 8.12 | Data leakage prevention | Both | Redaction; network_access_policy/; SSRF guard | Partial |  |
| 8.13 | Information backup | Operator | docs/compliance/backup-restore-test.md | Operator |  |
| 8.14 | Redundancy of information processing facilities | Operator | — | Operator |  |
| 8.15 | Logging | Both | agent_trace_span/; agent_run/; agent_tool_call/; Frappe Activity/Access Log | Partial |  |
| 8.16 | Monitoring activities | Both | huf/ai/observability/otel_export.py | Partial | Operator alerting |
| 8.17 | Clock synchronization | Operator | Host NTP | Operator |  |
| 8.18 | Use of privileged utility programs | Both | execution_profile/; execution_profile_permission/ | Partial |  |
| 8.19 | Installation of software on operational systems | Operator | Approved upgrade records | Operator |  |
| 8.20 | Networks security | Operator | — | Operator |  |
| 8.21 | Security of network services | Operator | — | Operator |  |
| 8.22 | Segregation of networks | Both | network_access_policy/; SSRF blocks private ranges | Partial |  |
| 8.23 | Web filtering | Both | huf/ai/outbound/ssrf.py | Partial |  |
| 8.24 | Use of cryptography | Both | Frappe Password field encryption; TLS by operator | Partial | Key management is operator-side |
| 8.25 | Secure development life cycle | Project | docs/compliance/nist-ssdf.md | Partial |  |
| 8.26 | Application security requirements | Project | docs/architecture/security.md | Partial |  |
| 8.27 | Secure system architecture and engineering principles | Project | docs/architecture/; docs/adr/ | Implemented |  |
| 8.28 | Secure coding | Project | scripts/run_standards.py; ruff in standards.yml | Partial | No SAST |
| 8.29 | Security testing in development and acceptance | Project | server-tests.yml; e2e-tests.yml; record-auth tests (e.g. test_agent_conversation_record_auth.py) | Partial |  |
| 8.30 | Outsourced development | Operator | — | Operator |  |
| 8.31 | Separation of development, test and production environments | Both | before_tests hook; operator environments | Partial |  |
| 8.32 | Change management | Both | .github/workflows/; docs/releases/ | Partial |  |
| 8.33 | Test information | Project | huf/testing/ fixtures (synthetic) | Implemented |  |
| 8.34 | Protection of information systems during audit testing | Operator | — | Operator |  |

## Next steps for an operator

1. Define ISMS scope (the deployed Huf service, its hosting and staff).
2. Run a risk assessment starting from [risk-register.md](risk-register.md).
3. Write the Statement of Applicability using this table.
4. Collect operating evidence (see the list in [soc2-readiness.md](soc2-readiness.md)).
5. Internal audit and management review, then engage an accredited certification body.
