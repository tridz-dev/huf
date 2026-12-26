# Retention and deletion

> **Readiness self-assessment, not a certification or audit report. Dated 2026-12-26.**

Daily scheduler jobs are registered in `huf/hooks.py` (`scheduler_events["daily"]`). Defaults below are from the code as of this date.

| Data | Mechanism | Default | Setting |
|---|---|---|---|
| Trashed conversations | huf.ai.agent.chat.purge_trashed_conversations | 30 days after trash | Agent `trash_retention_days` (0 immediate, -1 never); `conversation_retention_policy` limits user actions |
| Agent messages in active conversations | Field `message_retention_days` on Agent | -1 (keep forever) | **Gap:** no purge job reads this field yet |
| Auto-archive | Field `auto_archive_after_days` on Agent | — | **Gap:** no job found that reads it |
| Trace spans | huf.ai.observability.retention.prune_trace_spans | 30 days | site config `huf_trace_span_retention_days` (0 keeps all) |
| Memory records | huf.ai.memory.purge.purge_expired_memory; huf.ai.memory_tools.expire_stale_memory_records | Keep (unset) | site config `huf_ai_memory_retention_days` |
| Context artifacts | huf.ai.context_artifacts.purge_expired_context_artifacts | 30 days | `huf_context_artifact_retention_days` |
| Execution result payloads | huf.ai.results.policy.expire_stale_results | 30 days | huf/ai/results/policy.py |
| Workspace snapshots | huf.ai.runtime.snapshots.purge_expired_snapshots | 30 days | — |
| Rejected gateway events | huf.ai.gateway_service.purge_old_rejected_gateway_events | 30 days | — |
| Pending gateway access entries | cleanup_stale_access_entries | 7 days | huf/ai/gateway_core/constants.py |
| WhatsApp inbound details | huf.ai.whatsapp.inbound_detail.purge_expired | Keep unless expiry set | Gateway `inbound_detail_retention_days` |
| Flow member state | huf.ai.flow.runs.member.purge_inactive | 365 days | `huf_flow_member_retention_days` |
| Flow state | huf.ai.flow.state.purge_expired | TTL, max 365 days | — |
| Secret stashes | huf.ai.secrets.purge_expired | On consume or expiry | — |
| Device logins, send keys, frequency caps, code scratch | respective purge jobs | Short-lived | — |
| Orphaned knowledge files | huf.ai.knowledge.maintenance.cleanup_orphaned_files | Daily | — |
| Agent Run, Agent Tool Call, Knowledge Retrieval Log, audit DocTypes | None | Keep forever | **Gap:** operator must define and implement retention |
| Backups | Operator | — | Expired data persists in backups until they rotate |

## Data-subject requests (GDPR Art. 15–17)

There is no single export or erase tool covering all Huf DocTypes (gap). Until one exists, the operator should:

1. Find the person's identifiers: Frappe User, gateway_identity_link, gateway_access_entry, phone number, platform user ID.
2. Query the High-sensitivity DocTypes in [data-inventory.md](data-inventory.md) by those identifiers (user, conversation, sender fields).
3. Export with Frappe Data Export or Report View; delete conversations (deletion cascades per Agent policy), memory records and channel records.
4. Ask each provider in [external-providers.md](external-providers.md) to delete data they hold, where their terms allow.
5. Record the request and outcome.
