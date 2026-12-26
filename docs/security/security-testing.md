# Security testing

> Self-assessed by the maintainers, dated 2026-12-26, against commit `5cebb825a6`. This is not a certification, audit or attestation by OWASP or any third party.

Which existing automated tests exercise which security controls. Generated with:

```sh
rg --files | rg -i '(^|/)test_[^/]*(secur|perm|ssrf|guest|tenant|isolat|redact|webhook|sandbox|safe|escape|credential|auth|injection|untrusted|rate|budget|limit|admission)[^/]*\.py$'
```

and `rg -c '^\s*def test_'` per file. At this commit the pattern matches **118 files with 1,254 test
functions**. Other security-relevant tests (for example approvals and cancellation) do not match the
name pattern and are listed by control below. Server tests run in CI through
`.github/workflows/server-tests.yml`; providers are mocked, so no LLM spend is needed.

## Control to test map

| Control | Tests |
|---|---|
| Record-level permissions (IDOR) | `huf/ai/tests/test_permission_query_conditions.py`, `test_permissions_api.py`, `test_get_agent_run_status_perms.py`, `test_get_run_context_metrics_perms.py`, `test_doc_permissions_report.py`, `test_hooks_permission_conditions.py`, `huf/ai/graph/tests/test_graph_permissions.py`, `huf/huf/doctype/agent_run_feedback/test_agent_run_feedback_perms.py` |
| Capability / role matrix | `huf/ai/tests/test_huf_admin_permission_matrix.py`, `huf/huf/doctype/huf_role_permission/test_huf_role_permission.py`, `huf/ai/solutions/tests/test_crud_permissions.py`, `test_read_models_permissions.py` |
| Guest endpoints | `huf/ai/tests/test_guest_run.py`, `test_run_agent_sync_guest_safeguards.py`, `test_guest_pinned_doctype.py`, `test_guest_report_pinning.py`, `test_telegram_guest.py`, `huf/ai/tools/tests/test_guest_read_alias_existence.py` |
| Tenant and credential isolation | `huf/ai/runtime/tests/test_isolation.py`, `huf/ai/tests/isolation/test_fs_cross_tenant.py`, `test_credential_isolation.py`, `huf/ai/tests/test_remote_tenant_hook.py`, `test_litellm_env_var_isolation.py`, `huf/ai/whatsapp/tests/test_whatsapp_multi_gateway_isolation.py`, `huf/ai/tests/test_teams_tenant.py` |
| Webhook authentication | `huf/ai/gateway_adapters/tests/test_whatsapp_webhook_security.py`, `test_gateway_webhook.py`, `test_gateway_webhook_auth_exemption.py`, `test_gateway_webhook_status_codes.py`, `huf/ai/automation/tests/test_webhook_nonascii_auth.py`, `test_webhook_settings.py`, `huf/ai/tests/test_telegram_webhook_admission.py`, `test_teams_webhook.py`, `huf/ai/flow/tests/test_flow_ux1_security.py`, `test_flow_wp11_security.py` |
| SSRF / outbound | `huf/ai/tests/test_ssrf_remote_hosts.py`, `huf/ai/tests/regression/mcp_auth/test_ssrf_https.py` |
| Code execution sandbox | `huf/ai/tests/regression/exec/test_sandbox_escape.py`, `test_sandbox_limits.py`, `huf/ai/tests/isolation/test_sandbox_hardening_sec.py`, `huf/ai/tests/test_execution_sandbox_isolation.py`, `test_code_execution_broker_permissions.py`, `huf/ai/evals/tests/test_sandbox.py` |
| Knowledge access | `huf/ai/knowledge/tests/test_retriever_security.py`, `test_security_hardening.py`, `test_direct_and_preview_security.py`, `test_mutation_gaps_l10_security.py`, `test_delete_safety.py`, `huf/ai/tests/test_knowledge_permissions.py` |
| Redaction | `huf/ai/observability/tests/test_redact.py`, `huf/ai/flow/tests/test_flow_ux25_redact.py` |
| CSRF / session | `huf/api/v1/tests/test_session_csrf.py` |
| Approvals and cancellation | `huf/ai/tests/test_execution_approval_write.py`, `test_gateway_approvals.py`, `test_draft_approvals.py`, `test_agent_execution_approval_self_check.py`, `test_cancel_and_decide_branches.py`, `test_cancel_parked_approvals.py` |
| Budgets and depth | `huf/ai/tests/test_agent_runner_depth.py`, `huf/ai/evals/api.py` budget validation (covered by evals tests) |
| File handling | `huf/ai/agent/tests/test_chat_file_prepare_permissions.py`, `huf/ai/tests/test_transcribe_file_permission.py` |
| Provider / decision security | `huf/ai/decision/tests/test_provider_security.py`, `test_decision_call_permissions.py`, `huf/api/v1/tests/test_decisions_json_safety.py` |
| Frontend output | `frontend/src/components/chat/artifacts/deskai/DeskAiArtifactView.test.tsx` (no raw HTML sinks in artifact view) |

## Not covered by tests

- Guest direct use of the HTTP tool endpoints with absolute URLs (F-1).
- Concurrency of LiteLLM env-var key writes across threads (F-2; the existing test is single-threaded).
- Change history on configuration DocTypes (F-4).
- Prompt-injection behaviour against a live model.
- XML/archive parsing in knowledge extractors.
- Dependency vulnerability scanning in CI (F-6; Dependabot alerts exist at repo level).

## Running

```sh
bench --site <test-site> run-tests --app huf --module huf.ai.tests.test_ssrf_remote_hosts
```

Known unrelated failures are tracked in [`docs/KNOWN_TEST_FAILURES.md`](../KNOWN_TEST_FAILURES.md).

## Full file list (name-pattern match)

| Tests | File |
|---|---|
| 3 | `huf/ai/agent/tests/test_agent_run_analytics_api_derived_rates.py` |
| 7 | `huf/ai/agent/tests/test_chat_file_prepare_permissions.py` |
| 14 | `huf/ai/agent/tests/test_regenerate.py` |
| 9 | `huf/ai/agent/tests/test_run_admission.py` |
| 8 | `huf/ai/app_seeding/tests/test_seed_security_tighten.py` |
| 3 | `huf/ai/automation/tests/test_webhook_failed_run.py` |
| 4 | `huf/ai/automation/tests/test_webhook_nonascii_auth.py` |
| 14 | `huf/ai/automation/tests/test_webhook_settings.py` |
| 11 | `huf/ai/automation/tests/test_webhook_sync_wait.py` |
| 9 | `huf/ai/decision/tests/test_decision_call_permissions.py` |
| 8 | `huf/ai/decision/tests/test_provider_security.py` |
| 6 | `huf/ai/deskai/tests/test_studio_authoring.py` |
| 20 | `huf/ai/evals/tests/test_sandbox.py` |
| 3 | `huf/ai/external/tests/test_oauth_metadata.py` |
| 2 | `huf/ai/flow/app_scope/tests/test_docperms_install.py` |
| 19 | `huf/ai/flow/tests/test_flow_eval_security.py` |
| 17 | `huf/ai/flow/tests/test_flow_ux1_security.py` |
| 6 | `huf/ai/flow/tests/test_flow_ux25_limits.py` |
| 6 | `huf/ai/flow/tests/test_flow_ux25_redact.py` |
| 34 | `huf/ai/flow/tests/test_flow_wp11_security.py` |
| 20 | `huf/ai/gateway_adapters/tests/test_gateway_access_entry_safety.py` |
| 3 | `huf/ai/gateway_adapters/tests/test_gateway_integration_family_permissions.py` |
| 9 | `huf/ai/gateway_adapters/tests/test_gateway_webhook.py` |
| 6 | `huf/ai/gateway_adapters/tests/test_gateway_webhook_auth_exemption.py` |
| 6 | `huf/ai/gateway_adapters/tests/test_gateway_webhook_signal.py` |
| 9 | `huf/ai/gateway_adapters/tests/test_gateway_webhook_status_codes.py` |
| 6 | `huf/ai/gateway_adapters/tests/test_whatsapp_webhook_security.py` |
| 14 | `huf/ai/graph/tests/test_graph_permissions.py` |
| 4 | `huf/ai/knowledge/tests/test_citation_hit_rate.py` |
| 11 | `huf/ai/knowledge/tests/test_delete_safety.py` |
| 7 | `huf/ai/knowledge/tests/test_direct_and_preview_security.py` |
| 33 | `huf/ai/knowledge/tests/test_mutation_gaps_l10_security.py` |
| 4 | `huf/ai/knowledge/tests/test_retriever_security.py` |
| 22 | `huf/ai/knowledge/tests/test_security_hardening.py` |
| 1 | `huf/ai/knowledge/tests/test_url_auth_error.py` |
| 6 | `huf/ai/observability/tests/test_redact.py` |
| 3 | `huf/ai/runtime/tests/test_credential_lease_optin.py` |
| 13 | `huf/ai/runtime/tests/test_isolation.py` |
| 2 | `huf/ai/solutions/tests/test_crud_permissions.py` |
| 4 | `huf/ai/solutions/tests/test_read_models_permissions.py` |
| 9 | `huf/ai/tests/isolation/test_credential_isolation.py` |
| 8 | `huf/ai/tests/isolation/test_fs_cross_tenant.py` |
| 14 | `huf/ai/tests/isolation/test_sandbox_hardening_sec.py` |
| 13 | `huf/ai/tests/regression/exec/test_sandbox_escape.py` |
| 15 | `huf/ai/tests/regression/exec/test_sandbox_limits.py` |
| 23 | `huf/ai/tests/regression/mcp_auth/test_authorize.py` |
| 15 | `huf/ai/tests/regression/mcp_auth/test_reauth_stepup.py` |
| 17 | `huf/ai/tests/regression/mcp_auth/test_ssrf_https.py` |
| 1 | `huf/ai/tests/subscription/test_adapter_codex_credential_read_leak.py` |
| 18 | `huf/ai/tests/subscription/test_auth_service.py` |
| 5 | `huf/ai/tests/subscription/test_auth_sweeper.py` |
| 5 | `huf/ai/tests/subscription/test_challenge_permission_query.py` |
| 17 | `huf/ai/tests/subscription/test_security.py` |
| 6 | `huf/ai/tests/test_agent_run_stats_and_budget.py` |
| 4 | `huf/ai/tests/test_code_execution_broker_permissions.py` |
| 5 | `huf/ai/tests/test_crud_get_list_limit_clamp.py` |
| 16 | `huf/ai/tests/test_det_run_budget_estimate_and_helpers.py` |
| 47 | `huf/ai/tests/test_det_run_budget_primitives.py` |
| 1 | `huf/ai/tests/test_doc_permissions_report.py` |
| 46 | `huf/ai/tests/test_execution_sandbox_isolation.py` |
| 1 | `huf/ai/tests/test_fetch_tool_parameters_authorization.py` |
| 18 | `huf/ai/tests/test_gateway_safety.py` |
| 13 | `huf/ai/tests/test_gateway_trigger_authority.py` |
| 2 | `huf/ai/tests/test_get_agent_run_status_perms.py` |
| 2 | `huf/ai/tests/test_get_run_context_metrics_perms.py` |
| 5 | `huf/ai/tests/test_guest_pinned_doctype.py` |
| 9 | `huf/ai/tests/test_guest_report_pinning.py` |
| 9 | `huf/ai/tests/test_guest_run.py` |
| 5 | `huf/ai/tests/test_gw10_credential_org_wide.py` |
| 4 | `huf/ai/tests/test_hooks_permission_conditions.py` |
| 9 | `huf/ai/tests/test_http_auth_profile_integration.py` |
| 15 | `huf/ai/tests/test_hub_delegate_limits_matrix.py` |
| 1 | `huf/ai/tests/test_huf_admin_permission_matrix.py` |
| 10 | `huf/ai/tests/test_knowledge_permissions.py` |
| 4 | `huf/ai/tests/test_litellm_budget.py` |
| 5 | `huf/ai/tests/test_litellm_env_var_isolation.py` |
| 8 | `huf/ai/tests/test_litellm_rate_limit_backoff.py` |
| 4 | `huf/ai/tests/test_local_runtime_provider_connection_permission.py` |
| 9 | `huf/ai/tests/test_mcp_oauth.py` |
| 7 | `huf/ai/tests/test_mcp_oauth_preregistered.py` |
| 3 | `huf/ai/tests/test_mcp_sse_event_limits.py` |
| 7 | `huf/ai/tests/test_permission_query_conditions.py` |
| 8 | `huf/ai/tests/test_permissions_api.py` |
| 21 | `huf/ai/tests/test_phase1_security.py` |
| 36 | `huf/ai/tests/test_provider_credential_errors.py` |
| 4 | `huf/ai/tests/test_rate_limit_compat.py` |
| 6 | `huf/ai/tests/test_remote_credential_key_change.py` |
| 8 | `huf/ai/tests/test_remote_tenant_hook.py` |
| 4 | `huf/ai/tests/test_review_fixes_flow_oauth.py` |
| 5 | `huf/ai/tests/test_run_agent_sync_guest_safeguards.py` |
| 12 | `huf/ai/tests/test_run_budget.py` |
| 18 | `huf/ai/tests/test_run_budget_enforcement.py` |
| 15 | `huf/ai/tests/test_run_identity_authorization.py` |
| 20 | `huf/ai/tests/test_ssrf_remote_hosts.py` |
| 41 | `huf/ai/tests/test_teams_auth.py` |
| 30 | `huf/ai/tests/test_teams_tenant.py` |
| 4 | `huf/ai/tests/test_teams_webhook.py` |
| 10 | `huf/ai/tests/test_telegram_guest.py` |
| 40 | `huf/ai/tests/test_telegram_limits.py` |
| 3 | `huf/ai/tests/test_telegram_webhook_admission.py` |
| 3 | `huf/ai/tests/test_transcribe_file_permission.py` |
| 4 | `huf/ai/tools/tests/test_guest_read_alias_existence.py` |
| 8 | `huf/ai/voice/test_sidecar_auth.py` |
| 23 | `huf/ai/whatsapp/tests/test_whatsapp_broadcast_limits.py` |
| 13 | `huf/ai/whatsapp/tests/test_whatsapp_credential_sync.py` |
| 6 | `huf/ai/whatsapp/tests/test_whatsapp_multi_gateway_isolation.py` |
| 10 | `huf/api/v1/tests/test_auth_device_unit.py` |
| 4 | `huf/api/v1/tests/test_auth_disabled_owner.py` |
| 12 | `huf/api/v1/tests/test_decisions_json_safety.py` |
| 13 | `huf/api/v1/tests/test_responses_and_ratelimit.py` |
| 4 | `huf/huf/doctype/agent_context_artifact/test_agent_context_artifact_record_auth.py` |
| 4 | `huf/huf/doctype/agent_conversation/test_agent_conversation_record_auth.py` |
| 4 | `huf/huf/doctype/agent_message/test_agent_message_record_auth.py` |
| 4 | `huf/huf/doctype/agent_run/test_agent_run_record_auth.py` |
| 2 | `huf/huf/doctype/agent_run_feedback/test_agent_run_feedback_perms.py` |
| 4 | `huf/huf/doctype/agent_tool_call/test_agent_tool_call_record_auth.py` |
| 28 | `huf/huf/doctype/http_auth_profile/test_http_auth_profile.py` |
| 2 | `huf/huf/doctype/huf_role_permission/test_huf_role_permission.py` |
