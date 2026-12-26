# OWASP ASVS 5.0.0 — self-assessed, published coverage

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

Scope: ASVS 5.0.0 Level 1 requirements that apply to a Frappe app, plus the Level 2 items for the
areas this project cares most about (authorization and tenant isolation, secrets, outbound requests,
logging). Machine-readable copy: [`owasp-asvs.csv`](owasp-asvs.csv). The architecture reference is
[`docs/architecture/security.md`](../architecture/security.md); this file does not repeat it.

**How to read this.** Requirement text is paraphrased. Requirement IDs and levels were checked against the official
[ASVS 5.0.0 CSV](https://github.com/OWASP/ASVS/releases/tag/v5.0.0_release) on 2026-12-26. Rows
whose level is above the stated scope stay in as extra coverage. `HUF-1` is a Huf-specific control
(API key hashing at rest) with no direct ASVS 5.0.0 equivalent. "Owner" separates what Huf implements
from what it inherits from Frappe and what the operator must configure.

Status scale: **Pass** (control present with evidence), **Partial** (present but incomplete or
operator-dependent), **Gap** (missing, or no evidence yet), **N/A** (does not apply, with reason).

## Summary

| Status | Count |
|---|---|
| Pass | 34 |
| Partial | 27 |
| Gap | 7 |
| N/A | 1 |
| **Total rows** | **69** |

Gaps: HSTS and TLS termination (operator), XML parser hardening, OAuth redirect/state review,
client-side storage review, and dependency vulnerability scanning in CI.

## Requirements

| ID | L | Requirement | Owner | Status | Implementation | Verification | Residual risk |
|---|---|---|---|---|---|---|---|
| V1.2.1 | 1 | Output encoding for HTML/JS contexts | Huf+Frappe | Partial | frontend React auto-escaping; 4 raw-HTML sinks: frontend/src/components/ui/mermaid.tsx:109 (securityLevel strict, mermaid.tsx:23), code-block.tsx:89, chart.tsx:79, WidgetsPanel.tsx:70 | frontend/src/components/chat/artifacts/deskai/DeskAiArtifactView.test.tsx:114 (no innerHTML in artifact view) | Sinks are reviewed by hand; no lint gate for new sinks |
| V1.2.2 | 1 | URL encoding when building URLs from data | Huf | Partial | huf/ai/http_handler.py:139-143 (base_url join), requests params encoding | review | Relative path is concatenated, not normalised |
| V1.2.4 | 1 | Parameterised queries / SQL escaping | Huf+Frappe | Pass | Frappe ORM; permission conditions escape with frappe.db.escape: huf/ai/agent/integration_parts/permission_conditions.py:28 | huf/ai/tests/test_permission_query_conditions.py | Raw SQL elsewhere relies on review |
| V1.2.5 | 1 | OS command injection prevention | Huf | Pass | Fixed-flag docker argv: huf/ai/runtime/providers/docker_local.py:3; huf/ai/runtime/isolation.py:201 | huf/ai/tests/regression/exec/test_sandbox_escape.py | SSH primitive (huf/ai/tools/execution/ssh_primitive.py) runs operator-approved commands by design |
| V1.3.1 | 1 | Sanitise untrusted HTML from WYSIWYG/LLM | Huf | Pass | bleach-based render: huf/ai/artifacts/render/safety.py:89; frappe.utils.sanitize_html in huf/ai/skills/mcp_skills/diff.py:137 | huf/ai/artifacts tests | Chat markdown rendering relies on React escaping |
| V1.3.2 | 1 | No eval()/dynamic code on untrusted data | Huf | Partial | Code execution confined to sandbox: huf/ai/tools/execution_sandbox.py:1-95 (RestrictedPython + rlimits) | huf/ai/tests/regression/exec/test_sandbox_escape.py, huf/ai/tests/isolation/test_sandbox_hardening_sec.py | No OS network namespace (execution_sandbox.py:79) |
| V1.5.1 | 1 | Safe XML parser config (no XXE) | Huf | Gap | No evidence yet; Knowledge extractors parse docx/xlsx via libraries | Not reviewed | Needs review of extractor libraries |
| V2.1.1 | 1 | Documented input validation rules | Huf | Partial | Tool JSON schemas; DocType field types | review | Not centrally documented |
| V2.2.1 | 1 | Positive input validation on business fields | Huf+Frappe | Pass | DocType validate(); HTTP method allowlist huf/ai/http_handler.py:23 | huf/ai/tests/test_ssrf_remote_hosts.py | — |
| V2.2.2 | 1 | Validation enforced server-side | Huf+Frappe | Pass | Whitelisted methods validate on server; frontend is not trusted | huf/ai/tests/test_permissions_api.py | — |
| V2.3.1 | 1 | Business logic flows in expected order | Huf | Pass | Single-use resume tokens huf/ai/flow/runs/resume_api.py:16-35; tool confirmation hashing huf/ai/tool_confirmation/hashing.py | huf/ai/flow/tests/test_flow_wp11_security.py | — |
| V2.4.1 | 2 | Anti-automation / rate limits on costly functions | Huf | Partial | compat_rate_limit 20/min huf/ai/agent/integration.py:1513, huf/ai/chat_api.py:28; webhooks huf/ai/flow/api.py:928 | huf/ai/tests/test_run_agent_sync_guest_safeguards.py | HTTP tool limit keyed by tool_name only (huf/ai/http_handler.py:62); see Findings F-1 |
| V3.2.1 | 1 | Correct Content-Type on responses | Frappe | Pass | Frappe response layer | inherited | — |
| V3.3.1 | 1 | Cookies Secure attribute | Operator | Partial | Frappe sets Secure when served over HTTPS | inherited | Operator must terminate TLS (production-hardening.md) |
| V3.4.1 | 1 | HSTS header | Operator | Gap | Not set by Huf; reverse proxy responsibility | production-hardening.md | Operator |
| V3.4.2 | 1 | CORS allowlist, no wildcard with credentials | Huf+Frappe | Partial | Frappe allow_cors site config | inherited | Operator config |
| V3.5.1 | 1 | CSRF protection for cookie sessions | Frappe | Pass | Frappe CSRF; v1 router honours it huf/api/v1/router.py:99 | huf/api/v1/tests/test_session_csrf.py | ignore_csrf disables it (test_session_csrf.py:60) |
| V3.5.2 | 1 | CORS preflight not bypassable for sensitive APIs | Frappe | Pass | Frappe | inherited | — |
| V3.5.3 | 1 | State changes not via GET | Huf | Partial | Most guest endpoints POST-only (e.g. huf/api/runner.py:46); some allow GET (huf/ai/gateway_webhook.py:828 for provider verification) | review | Many authenticated whitelisted methods accept GET (Frappe default) |
| V4.1.1 | 1 | Content-Type header matches body | Frappe | Pass | Frappe | inherited | — |
| V4.4.1 | 1 | WebSocket over TLS | Operator | Partial | Frappe socketio behind proxy | production-hardening.md | Operator |
| V5.2.1 | 1 | Max upload size enforced | Huf+Frappe | Partial | Frappe max_file_size; chat file prepare checks | huf/ai/agent/tests/test_chat_file_prepare_permissions.py | Size limits per extractor not uniform |
| V5.2.2 | 1 | File type validated by content/extension | Huf+Frappe | Partial | Frappe allowed file extensions | huf/ai/tests/test_transcribe_file_permission.py | — |
| V5.3.1 | 1 | Uploaded files not executed server-side | Frappe | Pass | Frappe file store | inherited | — |
| V5.3.2 | 1 | Path traversal prevented on file paths | Huf | Pass | Restricted open, realpath containment: huf/ai/tools/execution_sandbox.py (_make_workdir_open) | huf/ai/tests/isolation/test_fs_cross_tenant.py | — |
| V6.1.1 | 1 | Rate limiting / lockout on login | Frappe | Pass | Frappe login attempts / lockout settings | inherited | Operator config |
| V6.2.1 | 1 | Password min length 8+ | Frappe | Partial | Frappe password policy (System Settings) | inherited | Operator must enable strength policy |
| V6.2.2 | 1 | Users can change password | Frappe | Pass | Frappe | inherited | — |
| V6.2.4 | 1 | Check against breached/common passwords | Frappe | Partial | Frappe zxcvbn strength check | inherited | No breached-password list |
| V6.3.1 | 1 | Credential stuffing controls | Frappe | Partial | Frappe rate limit | inherited | — |
| V6.4.1 | 1 | Initial/reset secrets random and expiring | Frappe | Pass | Frappe reset links | inherited | — |
| V6.3.3 | 2 | MFA available | Frappe | Partial | Frappe 2FA (System Settings) | inherited | Off by default; production-hardening.md |
| HUF-1 | 2 | Machine/API credentials hashed at rest | Huf | Pass | Huf API Key stores SHA-256 only: huf/huf/doctype/huf_api_key/huf_api_key.py:52 | huf/api/v1 tests | Unsalted SHA-256 is fine for high-entropy keys only |
| V7.2.1 | 1 | Session tokens verified server-side | Frappe | Pass | Frappe sessions | inherited | — |
| V7.2.2 | 1 | Dynamic, random session tokens | Frappe | Pass | Frappe | inherited | — |
| V7.3.1 | 2 | Inactivity timeout | Frappe | Partial | Frappe session_expiry | inherited | Default is long; operator sets |
| V7.4.1 | 1 | Logout invalidates session | Frappe | Pass | Frappe | inherited | — |
| V8.1.1 | 1 | Authorization rules documented | Huf | Partial | Capability model huf/permissions.py:353; docs/architecture/security.md | review | No single authz matrix doc |
| V8.2.1 | 1 | Function-level access restricted to authorised users | Huf+Frappe | Partial | 867 @frappe.whitelist methods; capability checks e.g. huf/ai/http_handler.py:76 | huf/ai/tests/test_huf_admin_permission_matrix.py, huf/ai/tests/test_permissions_api.py | No automated gate that every whitelisted method checks permission |
| V8.2.2 | 1 | Data-level access (IDOR) restricted | Huf | Pass | permission_query_conditions for 35+ doctypes huf/hooks_permissions.py:7-45; owner filter permission_conditions.py:28 | huf/ai/tests/test_get_agent_run_status_perms.py, huf/ai/tests/test_get_run_context_metrics_perms.py, huf/ai/graph/tests/test_graph_permissions.py | 536 ignore_permissions=True call sites rely on preceding checks |
| V8.2.3 | 2 | Field-level access restricted | Frappe | Partial | Password fields masked: docs/architecture/security.md | inherited | Perm levels not used broadly |
| V8.3.1 | 1 | Authorization enforced at trusted service layer | Huf | Pass | Sandbox broker authorises against acting user: huf/ai/tools/execution/broker.py:22-30 | huf/ai/tests/test_code_execution_broker_permissions.py | — |
| V8.4.1 | 2 | Multi-tenant isolation enforced | Huf+Frappe | Partial | Frappe site-per-tenant DB isolation; runtime isolation huf/ai/runtime/isolation.py | huf/ai/runtime/tests/test_isolation.py, huf/ai/tests/isolation/test_fs_cross_tenant.py, huf/ai/tests/isolation/test_credential_isolation.py, huf/ai/tests/test_remote_tenant_hook.py | Process-global env vars shared across sites in a worker (Findings F-2) |
| V9.1.1 | 1 | Self-contained tokens signature-verified | Huf | Pass | Runner request HMAC huf/ai/runtime/runners.py:207; Telegram initData huf/ai/gateway_adapters/telegram_miniapp.py | huf/ai/tests/test_telegram_webhook_admission.py | — |
| V10.4.1 | 1 | OAuth redirect URI exact match | Huf | Gap | No evidence yet; MCP OAuth client huf/ai/external/oauth.py:62 | huf/ai/tests/regression/mcp_auth/ | Not fully reviewed |
| V10.4.2 | 1 | State/PKCE used | Huf | Gap | No evidence yet; huf/ai/external/oauth.py | Not fully reviewed | — |
| V11.3.1 | 1 | No insecure block modes / weak algorithms | Frappe | Pass | Frappe Fernet for Password fields | inherited | — |
| V11.4.1 | 1 | Approved hash functions | Huf | Pass | SHA-256/HMAC-SHA256 throughout (e.g. huf/ai/gateways/slack_events.py:232) | webhook tests | — |
| V11.5.1 | 2 | CSPRNG for secrets | Huf | Pass | secrets module for tokens (flow park tokens, API keys) | review | — |
| V11.2.4 | 3 | Constant-time comparison of secrets | Huf | Pass | hmac.compare_digest in 25+ modules e.g. huf/ai/automation/webhook.py:292, huf/ai/gateway_adapters/telegram.py:135, huf/api/v1/router.py:103 | huf/ai/automation/tests/test_webhook_nonascii_auth.py | — |
| V12.1.1 | 1 | TLS for all client connections | Operator | Gap | Huf does not terminate TLS | production-hardening.md | Operator |
| V12.3.1 | 2 | TLS verification for outbound | Huf | Pass | Pinned adapter preserves hostname for TLS verification: huf/ai/outbound/ssrf.py:140; pinned_httpx.py | huf/ai/tests/regression/mcp_auth/test_ssrf_https.py | Proxy path loses pinning (docs/architecture/security.md) |
| V13.2.1 | 2 | Backend credentials not hard-coded | Huf | Pass | Password fields; docs/architecture/security.md | huf/ai/tests/isolation/test_credential_isolation.py | — |
| V13.2.4 | 2 | Outbound allowlist / SSRF protection | Huf | Partial | resolve_public_ips huf/ai/outbound/ssrf.py:140; redirect re-validation huf/ai/http_handler.py:190-215 | huf/ai/tests/test_ssrf_remote_hosts.py, huf/ai/tests/regression/mcp_auth/test_ssrf_https.py | Knowledge URL ingestion not pinned; guest relay (F-1) |
| V13.3.1 | 2 | Secrets in secret store, not config | Huf+Frappe | Pass | Frappe encrypted Password fields + site encryption_key | inherited | Encryption key lives in site_config.json |
| V13.4.1 | 1 | No debug/dev endpoints in production | Huf | Pass | get_context_for_dev gated on developer_mode huf/www/huf.py:242-245 | review | Operator must keep developer_mode off |
| V13.4.6 | 3 | No server version disclosure | Operator | Partial | Proxy | production-hardening.md | — |
| V14.2.1 | 1 | Sensitive data not in URL | Huf | Pass | Flow webhook secret header-only huf/ai/flow/api.py:933-935 | huf/ai/flow/tests/test_flow_ux1_security.py | — |
| V16.2.5 | 2 | Sensitive data redacted in logs/telemetry | Huf | Pass | huf/ai/secrets/__init__.py:134 redact; huf/ai/observability/redact.py:46 | huf/ai/observability/tests/test_redact.py, huf/ai/flow/tests/test_flow_ux25_redact.py | Prompts/outputs stored in DB by design |
| V14.3.1 | 1 | Client storage holds no sensitive data | Huf | Gap | No evidence yet; frontend localStorage use not reviewed | — | — |
| V15.1.1 | 1 | Components with known vulns remediated | Huf+Frappe | Gap | Dependabot alerts at repo level only; no audit step in .github/workflows | — | Add pip-audit / npm audit (production-hardening.md) |
| V15.2.1 | 1 | Dependencies from trusted sources | Huf | Partial | pyproject.toml, yarn.lock | review | No SBOM |
| V15.3.3 | 2 | Mass-assignment protection | Huf+Frappe | Partial | Frappe set_only_once/read_only; explicit field allowlist e.g. huf/ai/agent/config_api.py:135 | review | — |
| V16.2.1 | 2 | Security events logged with who/what/when | Huf+Frappe | Partial | Agent Run / Agent Tool Call records; huf/ai/external/audit.py; MCP Server track_changes (mcp_server.json:453) | review | No track_changes on AI Provider, Agent, Agent Tool Function (F-4) |
| V16.3.1 | 2 | Auth events logged | Frappe | Pass | Frappe Activity Log | inherited | — |
| V16.3.2 | 2 | Failed authz logged | Huf+Frappe | Partial | Frappe Error Log for PermissionError | inherited | Webhook auth failures return 403 without consolidated log |
| V16.4.1 | 2 | Logs protected from injection/tamper | Frappe | Partial | DB-backed logs, admin-deletable | inherited | No append-only store |
| V16.5.1 | 2 | Generic error to users, no stack traces | Huf+Frappe | Pass | Identical refusal for unknown/forbidden: huf/ai/agent/integration.py (agent not found or access denied); huf/ai/flow/runs/resume_api.py:29 | huf/ai/tests/test_guest_run.py | developer_mode shows tracebacks |
| V17.1.1 | 2 | TURN/WebRTC hardening | Operator | N/A | Voice uses provider-hosted sessions (huf/ai/voice/api.py) | — | — |

## Findings referenced above

See the Findings section in [`threat-model.md`](threat-model.md#findings) (F-1 to F-6).
