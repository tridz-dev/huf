# Data inventory

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Derived from the DocTypes under `huf/huf/doctype/` (about 230). GDPR roles: the **operator** (whoever runs a Huf site) is the **controller**; Huf the project processes no data. AI and channel providers act as the operator's **processors** (or independent controllers under their own terms). Frappe core DocTypes (User, File, Communication, Error Log, Activity Log, Access Log) also hold personal data and are covered by Frappe documentation.

Sensitivity: **High** (credentials, message content, recordings, personal identifiers), **Medium** (operational metadata linked to people), **Low** (configuration).

| Category | DocTypes | Personal data | Sensitivity |
|---|---|---|---|
| Conversations and messages | agent_conversation, agent_message, agent_chat, channel_conversation, conversation_assignment, conversation_pin, teams_conversation_reference | User IDs, free-text content, attachments, generated images/audio/video, tool arguments, raw provider payloads | High |
| Agent execution | agent_run, agent_tool_call, agent_trace_span, agent_execution_result, agent_run_prompt_snapshot, agent_run_feedback, agent_context_artifact, agent_flow_run, agent_procedure_run | Prompts and outputs (spans redacted by default), user who triggered the run, feedback text | High |
| Memory and knowledge | memory_record, knowledge_source, knowledge_input, knowledge_ingestion, knowledge_parent_chunk, knowledge_retrieval_log, huf_document, huf_document_comment | Facts remembered about users, uploaded documents, queries | High |
| Channels and gateways | gateway, gateway_identity_link, gateway_access_entry, gateway_event, gateway_consent, channel_consent, channel_outbox, whatsapp_inbound_detail, whatsapp_order(_item), whatsapp_broadcast_recipient, whatsapp_audience_member, whatsapp_flow_response, telegram_admin_binding, teams_outbound_message, flow_member_state | Phone numbers, platform user IDs, names, consent state, orders and addresses, inbound media | High |
| Voice and meetings | huf_voice_session, meeting, meeting_chat_message, meeting_recording_chunk | Voice recordings, transcripts, participant names | High |
| Credentials and secrets | ai_provider, mcp_server, huf_api_key, runner_token, integration_credential, http_auth_profile, remote_credential, ssh_connection, agent_ssh_connection, huf_secret_stash(_field), openai_settings, groq_settings, elevenlabs_settings, teams_gateway_settings, channel_embedded_signup_settings | Secrets (Password fields, encrypted at rest) | High |
| Identity and access | huf_role, huf_role_permission, huf_user_role, huf_device_login, agent_user, mcp_capability_client, subscription_auth_challenge | User IDs, device login codes | Medium |
| Audit | desktop_remote_audit, embedded_signup_audit, telegram_admin_audit, external_agent_event, decision_call | Actor, action, timestamps | Medium |
| Billing and usage | ai_billed_cost, ai_billing_account, agent_run_analytics_rollup(_archive), template_usage, channel_rate_card | Usage attributed to users or accounts | Medium |
| Evaluation | evaluation_dataset, evaluation_case, evaluation_result, decision_eval_case | May contain copied production conversations | Medium–High |
| Configuration | agent, agent_tool, skill, flow_definition, automation, ai_model, execution_profile, network_access_policy and others | Usually none; instructions may name people | Low |

## Operator actions

- Record a lawful basis per purpose (for example customer support chat: contract or legitimate interest; WhatsApp marketing broadcasts: consent, tracked in channel_consent / gateway_consent).
- Avoid special-category data in agent instructions and knowledge unless assessed.
- Keep this inventory in your Record of Processing Activities (GDPR Art. 30), adding infrastructure, backups and logs.
