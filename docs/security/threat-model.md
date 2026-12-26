# Threat model

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

STRIDE over Huf's main data flows. Mechanism detail for SSRF and provider keys lives in
[`docs/architecture/security.md`](../architecture/security.md); this file cites it rather than repeating it.

## System and trust boundaries

```mermaid
flowchart LR
  U[Browser user / Desk] -- "B1 session cookie + CSRF" --> API[Frappe whitelisted APIs]
  G[Guest / public chat widget] -- "B1 guest, rate limited" --> API
  GW[WhatsApp, SMS, Telegram, Slack, Teams, Discord] -- "B2 signed webhook" --> WH[Gateway webhooks]
  WH --> Q[(RQ workers)]
  API --> Q
  Q --> ORC[Agent orchestration]
  ORC -- "B3 provider API key" --> LLM[LLM providers]
  ORC -- "B4 tool call" --> T[Tools: DocType ops, HTTP, code exec]
  T -- "B5 SSRF guard" --> NET[Internet]
  ORC -- "B6 MCP transport" --> MCP[MCP servers]
  ORC --> KN[(Knowledge / vector store)]
  ING[Knowledge ingestion: files, URLs] -- "B7" --> KN
  T -- "B8 broker RPC" --> SB[Sandbox subprocess / docker runner]
  RUN[Remote runners] -- "B9 HMAC" --> API
  ADM[Admin config: AI Provider, MCP Server, Tools] --> DB[(Site DB, encrypted Password fields)]
```

Tenancy: Frappe isolates tenants as separate sites with separate databases. Workers can serve
several sites from one process, so process-global state (environment variables, module caches) is
the main cross-tenant surface. See F-2.

## STRIDE by data flow

### D1. Users to Frappe APIs (B1)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| S | Session theft / forged requests | Frappe sessions and CSRF; `huf/api/v1/router.py:99`; `huf/api/v1/tests/test_session_csrf.py` | Pass |
| T | Tampering with another user's run or conversation | Owner-scoped permission query conditions `huf/hooks_permissions.py:7-45`, `huf/ai/agent/integration_parts/permission_conditions.py:11-28`; `huf/ai/tests/test_permission_query_conditions.py` | Pass |
| R | User denies an action | Agent Run, Agent Tool Call, Frappe version history (only where `track_changes` is on) | Partial (F-4) |
| I | Reading other users' conversations, runs, results | Same as T plus `huf/ai/tests/test_get_agent_run_status_perms.py`, `huf/ai/tests/test_get_run_context_metrics_perms.py` | Pass |
| D | Flooding agent runs | `compat_rate_limit` 20/min `huf/ai/agent/integration.py:1513`, `huf/ai/chat_api.py:28`; run budget `huf/ai/run_budget.py:380` | Partial |
| E | Calling privileged whitelisted methods | Capability checks `huf/permissions.py:353`; `huf/ai/tests/test_huf_admin_permission_matrix.py`. 867 whitelisted methods and 536 `ignore_permissions=True` sites have no automated gate | Partial (F-5) |

### D2. Guests and public endpoints (B1)

About 55 `allow_guest=True` endpoints exist (`rg -n 'allow_guest=True' huf`). Every webhook-style
guest endpoint reviewed verifies a secret or signature before doing work (`huf/ai/api_support.py:24`).

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| S | Forged webhook | Constant-time secret/signature checks: flow webhooks `huf/ai/flow/api.py:927-958`, automation `huf/ai/automation/webhook.py:292`, runners `huf/ai/runtime/runners.py:207`, resume tokens `huf/ai/flow/runs/resume_api.py:16-35` | Pass |
| I | Probing which agents exist | Missing agent and guest-forbidden agent return the same error `huf/ai/agent/integration.py:1590`; `huf/ai/tests/test_guest_run.py` | Pass |
| E | Guest overriding model/provider | Blocked for Guest `huf/ai/agent/integration.py:1612-1620`; `huf/ai/tests/test_run_agent_sync_guest_safeguards.py` | Pass |
| E/D | Guest using the HTTP tool endpoints directly | `huf/ai/http_handler.py:62-72, 322-350`: only tools flagged `allowed_for_guest` | Partial (F-1) |
| I | Dev boot data exposed | `huf/www/huf.py:242-245` refuses unless `developer_mode` | Pass |

### D3. Messaging gateways: WhatsApp, SMS, Telegram, Slack, Teams, Discord (B2)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| S | Spoofed inbound message | Signature/secret checks: `huf/ai/gateway_adapters/whatsapp.py:196`, `sms.py:158`, `telegram.py:135`, `huf/ai/gateways/slack_events.py:232`; `huf/ai/gateway_adapters/tests/test_whatsapp_webhook_security.py`, `huf/ai/tests/test_telegram_webhook_admission.py`, `huf/ai/tests/test_teams_webhook.py` | Pass |
| T | Cross-gateway message routing | `huf/ai/whatsapp/tests/test_whatsapp_multi_gateway_isolation.py`, `huf/ai/tests/test_teams_tenant.py` | Pass |
| I | Gateway config readable by wrong users | Gateway family permission conditions `huf/hooks_permissions.py:27-37`; `huf/ai/gateway_adapters/tests/test_gateway_integration_family_permissions.py` | Pass |
| D | Webhook floods | Frappe `rate_limit` on gateway webhook `huf/ai/gateway_webhook.py:17`; status-code tests `test_gateway_webhook_status_codes.py` | Partial |
| E | Prompt injection from an inbound end user | Untrusted wrapping `huf/ai/gateways/safety.py:36-44`; tools still run with the bound agent's permissions | Partial (see LLM01) |

### D4. Orchestration to LLM providers (B3)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| S | Calls to a spoofed provider endpoint | TLS to configured base URLs; operator picks provider | Partial |
| I | Key disclosure | Encrypted `Password` fields, never returned by API (see architecture doc); `huf/ai/tests/isolation/test_credential_isolation.py` | Pass |
| I | Key confusion between records/sites | `_setup_api_key` writes `os.environ` and restores it after the call `huf/ai/providers/litellm.py:1234-1280`; `huf/ai/tests/test_litellm_env_var_isolation.py` | Partial (F-2) |
| I | Prompt and data sent to a third party | Operator chooses provider; local providers (Ollama, LM Studio) supported | Operator |
| D | Runaway token spend | Max turns ceiling `huf/ai/run_budget.py:236,380`; eval cost budget `huf/ai/evals/api.py:135-160` | Partial |

### D5. Tools, HTTP and MCP (B4, B5, B6)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| E | Model calls a tool outside its grant | Tools bound per agent; DocType denylist `huf/ai/tools/doctype_guard.py`; confirmation grants `huf/ai/tool_confirmation/` | Partial |
| I/T | SSRF to internal services | `resolve_public_ips` + pinned connect `huf/ai/outbound/ssrf.py:140`; per-hop redirect checks `huf/ai/http_handler.py:190-215`; `huf/ai/tests/test_ssrf_remote_hosts.py`, `huf/ai/tests/regression/mcp_auth/test_ssrf_https.py` | Partial (knowledge URL path not pinned; proxy path not pinned, per architecture doc) |
| I | Tool credentials sent to another origin | Tool headers and auth headers dropped cross-origin `huf/ai/http_handler.py:157-175` | Pass |
| S | Malicious MCP server | Operator-registered only; MCP Server permission conditions `huf/hooks_permissions.py:38`; secrets in Password fields | Partial |

### D6. Code execution (B8)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| E | Sandbox escape | Fresh interpreter, `setrlimit`, RestrictedPython, no imports `huf/ai/tools/execution_sandbox.py:1-95, 603-620`; `huf/ai/tests/regression/exec/test_sandbox_escape.py`, `huf/ai/tests/isolation/test_sandbox_hardening_sec.py` | Partial (F-3) |
| E | Side effects beyond the acting user | Broker authorises against immutable profile snapshot and acting user `huf/ai/tools/execution/broker.py:22-30`; `huf/ai/tests/test_code_execution_broker_permissions.py` | Pass |
| D | Resource exhaustion | CPU/memory/file/process rlimits plus wall-clock kill; `huf/ai/tests/regression/exec/test_sandbox_limits.py` | Pass |
| T | Cross-tenant file access | `huf/ai/tests/isolation/test_fs_cross_tenant.py`, `huf/ai/runtime/isolation.py:201` | Pass |
| E | Eval runs causing real side effects | `huf/ai/evals/sandbox.py:1-15` gates write/external tools; `huf/ai/evals/tests/test_sandbox.py` | Pass |

### D7. Knowledge ingestion and retrieval (B7)

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| I | Retrieval returns documents the user may not read | `huf/ai/knowledge/tests/test_retriever_security.py`, `huf/ai/tests/test_knowledge_permissions.py` | Pass |
| T | Poisoned documents steer the agent | Retrieved text wrapped as untrusted `huf/ai/knowledge/context_builder.py:178-192`, `huf/ai/knowledge/tool.py:319-327` | Partial |
| T | Unauthorised ingestion/deletion | `huf/ai/knowledge/tests/test_mutation_gaps_l10_security.py`, `test_delete_safety.py`, `test_security_hardening.py` | Pass |
| I | SSRF via URL ingestion | `validate_url` only, no pinning (architecture doc) | Partial |

### D8. Admin configuration and secrets

| | Threat | Control (evidence) | Status |
|---|---|---|---|
| I | Secret read by non-admins | Password fields + doctype permissions; `huf/ai/app_seeding/tests/test_seed_security_tighten.py` | Pass |
| R | Unattributed config change | `track_changes` only on MCP Server (`huf/huf/doctype/mcp_server/mcp_server.json:453`) | Gap (F-4) |
| T | Key rotation absent | No rotation/expiry for provider keys (architecture doc) | Gap |

## Findings

Severity uses a simple High / Medium / Low / Info scale. No High-severity issue was found in this pass.

| ID | Severity | Summary | Evidence | Suggested fix (not done in this change) |
|---|---|---|---|---|
| F-1 | Medium | The guest-callable HTTP handler endpoints accept a caller-chosen absolute URL, method and body for any tool flagged `allowed_for_guest`. For such a tool without a `base_url`, anonymous callers can use the server as an outbound relay to any public host. `base_url` limits where the tool's headers are sent, not where the request goes. The rate limit is keyed by `tool_name`, so it is shared by all callers rather than per caller. SSRF protection still applies. | `huf/ai/http_handler.py:62-72, 115-143, 322-350` | Drop `allow_guest` from these endpoints (agent runs call `_run_http_request` server-side), or pin guest calls to the tool's `base_url` origin, and add per-IP rate limiting. |
| F-2 | Low | LiteLLM provider keys are written to process-global `os.environ` for some providers and restored afterwards. Concurrent threads in one worker (possibly serving different sites) can briefly observe each other's key. The kwarg path is used first, which reduces impact. | `huf/ai/providers/litellm.py:1234-1280`; architecture doc | Lock around the env write and call, or avoid env-only providers in threaded workers. |
| F-3 | Low | The Python sandbox has no OS network namespace; isolation relies on RestrictedPython plus rlimits. Documented as a known limitation. | `huf/ai/tools/execution_sandbox.py:78-90` | Use the docker runtime provider or nsjail for untrusted code (production-hardening.md). |
| F-4 | Low | No field-level change history on AI Provider, Agent and Agent Tool Function, so configuration changes to keys, prompts and tool grants are not attributable. | `rg '"track_changes": 1'` matches only `mcp_server.json` among these | Enable `track_changes` on these DocTypes. |
| F-5 | Info | 867 whitelisted methods and 536 `ignore_permissions=True` call sites have no automated check that each path authorizes first. Reviewed samples were correct. | `rg -c 'frappe.whitelist'`, `rg -c 'ignore_permissions\s*=\s*True'` | Add a CI lint that lists new `ignore_permissions` and whitelisted methods for review. |
| F-6 | Info | Dependency alerts come only from GitHub Dependabot at the repository level; no scanning step in CI workflows and no SBOM with releases. | `.github/workflows/` (no audit step) | Add `pip-audit` and `yarn npm audit` to CI, and publish a CycloneDX SBOM with releases. |
