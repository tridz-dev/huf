# Channel sessions

## Reset one contact

`POST /huf/api/v1/gateways/{gateway}/contacts/{contact}/reset` puts one customer back to "never wrote in" on one gateway. Scope `channels:reset`; the caller must also be able to write the gateway (Frappe permission or `system.integrations.manage`).

What it clears, for the flows that answer on the gateway (a chat trigger naming it, plus the gateway's default flow):

- the contact's unfinished runs (cancelled, unsent messages withdrawn) and the entry-policy member row, so a "once per member" flow can start again (`remove_member`);
- saved flow data (`Flow State`): every row whose key contains the contact id (`session:{sender}`), or exactly the keys in `state_keys`;
- the conversation: `conversation` is `reset` (default: clears the 24h window and returns to AI), `close`, or `keep`;
- optionally Data Table rows (`tables: [{table, field}]`) where the field equals the contact id (needs `data.tables.manage`).

A phone number may be written with `+`, spaces or dashes. The answer lists what was removed.

A sandbox gateway (its Graph API is on the site's `whatsapp_sandbox_graph_hosts` allowlist, asked of the adapter through `is_sandbox()`) resets freely. A live gateway needs `"allow_live": true` in the body because the customer is real.

## Fast-forward a sandbox clock

`POST /huf/api/v1/gateways/{gateway}/clock/advance` with `{"seconds": N, "wake": true}` (scope `gateways:sandbox`) moves what depends on "now" for one gateway forward by N seconds (at most 90 days): flow runs of its customers that wait on a timer become due earlier (the due ones are woken at once unless `wake` is false), the 24h window of its conversations, and the expiry of saved flow data of its flows. The site clock, other gateways and live gateways are untouched, and only a sandbox gateway can be advanced (a live number answers 403). A three day wait is tested with `seconds: 259200`.

## Sent copies on sandbox gateways

`get_conversation` shows both sides of a chat. A sandbox gateway keeps one `Channel Sent Message` row per message it sends (an agent's reply, a flow step's send, a tool's send): the message id, a link to the conversation (never the phone number), the text, and the flow run and step when a step sent it (`huf/ai/channels/sent_copy/log.py`). Rows are deleted after `huf_sent_log_retention_days` (default 14, `0` keeps them). A live gateway keeps no copy: an agent reply shows the run's answer, a live flow or tool send is not listed.
