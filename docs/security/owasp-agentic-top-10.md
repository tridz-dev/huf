# OWASP Top 10 for Agentic Applications 2026 — self-assessed

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

Source: [OWASP GenAI Agentic Applications Top 10](https://genai.owasp.org/agentic-applications-2026/asi01-agent-goal-hijack/).
Status scale as in [`owasp-asvs.md`](owasp-asvs.md).

| Risk | Status | Control and evidence | Known gaps |
|---|---|---|---|
| ASI01 Agent Goal Hijack | Partial | Untrusted-content wrapping (`huf/ai/gateways/safety.py:36-44`); system prompt comes from the Agent record, not the user; guests cannot override model or provider (`huf/ai/agent/integration.py:1612-1620`). | No detection of goal drift; relies on model compliance plus tool authorization. |
| ASI02 Tool Misuse and Exploitation | Partial | Typed tool schemas; server-side validation; HTTP method allowlist and SSRF guard (`huf/ai/http_handler.py:23,145-152`); DocType denylist; confirmation grants. Tests: `huf/ai/tests/test_ssrf_remote_hosts.py`, `huf/ai/tools/tests/test_guest_read_alias_existence.py`. | F-1 guest relay; confirmation opt-in. |
| ASI03 Identity and Privilege Abuse | Pass | Runs act as the conversation owner; broker impersonates the acting user captured at dispatch (`huf/ai/tools/execution/broker.py:22-30`); memory reads act for the run's user with no manager bypass (`huf/ai/memory/access.py:1-6`). Tests: `huf/ai/tests/test_code_execution_broker_permissions.py`, `huf/ai/decision/tests/test_decision_call_permissions.py`. | 536 `ignore_permissions` sites rely on review (F-5). |
| ASI04 Agentic Supply Chain | Gap | MCP servers, tools and app seeds are admin-registered; seeds tightened (`huf/ai/app_seeding/tests/test_seed_security_tighten.py`); plugin boundary tests (`huf/ai/plugins/tests/test_boundary.py`). | No signing or review workflow for imported agent definitions, MCP servers or skills; no SBOM (F-6). |
| ASI05 Unexpected Code Execution | Partial | Subprocess sandbox with rlimits + RestrictedPython (`huf/ai/tools/execution_sandbox.py:1-95`); Execution Profiles; docker runtime with fixed flags (`huf/ai/runtime/providers/docker_local.py:3`); docker approval (`huf/ai/tools/execution/docker_approval.py`). Tests: `huf/ai/tests/regression/exec/test_sandbox_escape.py`, `test_sandbox_limits.py`, `huf/ai/tests/test_execution_sandbox_isolation.py`. | No OS network namespace in the default sandbox (F-3). |
| ASI06 Memory and Context Poisoning | Partial | Memory rows private to the writing agent by default and read as the run's user (`huf/ai/memory/access.py`); retention purge (`huf/ai/memory/purge.py:1-5`); injection envelope (`huf/ai/memory/injection.py`, `huf/ai/memory/test_memory_envelope_det.py`). | No provenance review UI for memory; retention off by default. |
| ASI07 Insecure Inter-Agent Communication | Partial | Sub-agent runs stay in-process with the parent's user and budget (`huf/ai/run_budget.py:134` `from_agent(parent_run_id)`); remote runners authenticate with HMAC (`huf/ai/runtime/runners.py:207`, `huf/api/runner.py:15`). | No per-delegation allowlist beyond tool binding. |
| ASI08 Cascading Failures | Partial | Depth limit (`huf/ai/run_budget.py:117-123`, subflows `huf/ai/flow/nodes/subflow.py:29`); deadlines; idempotency keys on admission; cancellation (`huf/ai/tests/test_cancel_and_decide_branches.py`, `test_cancel_parked_approvals.py`). | Retry/backoff policy not uniform across providers. |
| ASI09 Human-Agent Trust Exploitation | Partial | Approval cards with hashed arguments so the approved action is the executed one (`huf/ai/tool_confirmation/hashing.py`, `summary.py`); `huf/ai/tests/test_agent_execution_approval_self_check.py`. | AI-generated labelling to gateway end users is operator-configured. |
| ASI10 Rogue Agents | Partial | Agent `disabled` flag (`huf/huf/doctype/agent/agent.json:23`); site-wide AI switch (`huf/ai/run_budget.py:27-80`); runs and tool calls recorded as Agent Run / Agent Tool Call; provider keys revocable by editing the record. | No change history on Agent / AI Provider (F-4); no anomaly alerting. |

Summary: Pass 1, Partial 8, Gap 1, N/A 0.
