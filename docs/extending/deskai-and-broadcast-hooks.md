# DeskAI and WhatsApp broadcast hooks (1.0.0-beta.13)

An app registers these in its `hooks.py`. Huf older than beta.13 ignores them, so an app that depends on them should pin `huf >=1.0.0b13`.

| Hook | Value | Purpose |
| --- | --- | --- |
| `deskai_agent_resolvers` | dotted paths, `fn(context, user, default_agent)` | Pick the agent the DeskAI panel talks to for a page. Return an agent name, or `None` to keep the default. |
| `deskai_agent_display` | dotted paths, `fn(agent_name) -> dict or None` | Override the panel title and icon for an agent. |
| `deskai_pending_action_handlers` | dotted paths | The only functions a stored pending action may run. The Approve button on a chat card runs one stored action once, as the signed-in user (`huf/ai/deskai/pending_actions.py`). |
| `huf_pinned_tool_prefixes` | dotted prefixes, e.g. `myapp.ai_tools.` | Tools under these prefixes receive the conversation and run ids from the server, never from the model. |
| `whatsapp_broadcast_send_guard` | dotted paths, `handler(broadcast=, gateway=, phase=, rows=)` | An app's say over a broadcast at send time (phases `start`, `resume`, `batch`). Return `None`, `{"refuse": code}`, `{"skip": {row: reason}}` or `{"defer": {row: datetime}}`. Fails closed: an error refuses with `send_guard_error`. See `huf/ai/whatsapp/broadcast/send_hooks.py`. |
| `whatsapp_broadcast_failover_guard` | dotted paths | The same check for the fallback (SMS or email) of a recipient whose WhatsApp send failed. Fails closed. |

A broadcast marked with `send_guard_app` fails closed with `send_guard_missing` when that app is not installed or registers no handler.

## SMS and India DLT (`send_sms`)

For an SMS sent through Frappe SMS Settings with DLT ids, Huf sets `frappe.flags.sms_dlt` (template, entity and header ids) and calls Frappe's `send_sms`. Huf fails the send closed unless a `send_sms` hook ran and confirmed it by setting `frappe.flags.sms_dlt_applied`.

Frappe runs only the LAST registered `send_sms` hook (`get_hooks("send_sms")[-1]`), in place of its own sender. Two apps that both register one conflict: whichever sorts last in the app order wins and the other is never called. If a later provider app replaces the DLT-aware handler, every DLT SMS fails with `SMS_DLT_NOT_APPLIED` (safe, but nothing is delivered); if the DLT-aware app sorts last, it replaces the provider's handler for all site SMS. A handler that takes over from another must add the DLT ids to its gateway request and set `frappe.flags.sms_dlt_applied` only after a request that carried the template id.
