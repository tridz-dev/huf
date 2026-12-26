# Risk register

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Project-level register. Operators should copy it, add environment risks, and assign named owners. Scale: likelihood and impact 1 (low) to 3 (high); score = L × I. Review date for all entries: 2027-06-26.

| ID | Risk | Affected feature | Dependency | L | I | Score | Existing mitigation | Evidence | Residual | Owner |
|---|---|---|---|---|---|---|---|---|---|---|
| R1 | Prompt injection makes an agent call a harmful tool | Agent tools, MCP, HTTP | Model provider | 3 | 3 | 9 | Tool confirmation, execution approvals, execution profiles, network policies | huf/ai/tool_confirmation/; execution_profile/ | Medium | Maintainers + operator |
| R2 | SSRF through tool or ingestion URLs | HTTP tool, knowledge URL ingestion | — | 2 | 3 | 6 | DNS-pinned SSRF guard | huf/ai/outbound/ssrf.py; docs/architecture/security.md | Medium (ingestion path not pinned) | Maintainers |
| R3 | Provider API keys leaked | AI Provider, MCP Server | Frappe encryption key | 2 | 3 | 6 | Encrypted Password fields; server-side reads only; spans drop secrets | docs/architecture/security.md; redact.py | Low–Medium | Operator protects site_config.json |
| R4 | Unauthorized access to another user's conversations | Chat, documents | Frappe permissions | 2 | 3 | 6 | Record access checks and tests | huf/ai/record_access.py; test_*record_auth*.py | Low | Maintainers |
| R5 | Vulnerable dependency shipped | Whole app | PyPI, npm | 2 | 3 | 6 | Pinned lockfiles | yarn.lock; pyproject.toml | High (no scanning) | Maintainers |
| R6 | Personal data retained longer than needed | Messages, runs, logs | — | 3 | 2 | 6 | Purge jobs for several DocTypes | docs/privacy/retention-and-deletion.md | Medium (gaps listed) | Operator |
| R7 | Personal data sent to providers without a contract | LLM, voice, channels | Providers | 2 | 3 | 6 | Provider inventory; local-model option | docs/privacy/external-providers.md | Operator-dependent | Operator |
| R8 | Confabulated answers acted on | Customer-facing agents | Models | 3 | 2 | 6 | Knowledge retrieval, evals, approvals, human handoff | huf/ai/evals/; huf/ai/channels/handoff.py | Medium | Deployer |
| R9 | Runaway cost or loops | Agent runs, flows | Providers | 2 | 2 | 4 | Run budgets, admission control, loop guards | huf/ai/run_budget.py; run_admission.py | Low | Operator |
| R10 | Data loss without working restore | Whole site | Hosting | 2 | 3 | 6 | Frappe backups | backup-restore-test.md | Unknown until tested | Operator |
| R11 | Undisclosed AI interaction (EU AI Act Art. 50) | Channels, web chat | — | 2 | 2 | 4 | Optional disclosure footer on Telegram Business; instructions | eu-ai-act-transparency.md | Medium | Deployer |
| R12 | Vulnerability reports have no private channel | Project | — | 2 | 2 | 4 | None | — | High | Maintainers |
| R13 | Code execution escapes sandbox | Execution profiles, runners | Runtime pools | 1 | 3 | 3 | Execution profiles and permissions; scratch purge | execution_profile/; docs/architecture/execution.md | Low–Medium | Maintainers |
| R14 | Unsolicited marketing messages | WhatsApp broadcasts | Meta | 2 | 2 | 4 | Consent records, frequency caps, template guard | channel_consent/; huf/ai/flow/policy/; whatsapp_template_guard.py | Low | Operator |
