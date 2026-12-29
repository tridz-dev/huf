# Event outbox, feed and stream

Huf writes a thin event whenever something an outside system cares about changes, and serves them over one API. A client
polls `GET /huf/api/v1/events` or holds one `GET /huf/api/v1/events/stream` connection instead of polling each object.

## What is an event

A row in `Huf Event` (append-only): an increasing integer `id`, a `type`, `occurred_at`, the `subject` (kind and name),
optional `gateway`, `flow`, `bundle`, correlation ids (`run_id`, `operation_id`) and a small `data` object. Events are thin:
ids and states, never message bodies. `data` is redacted (secret-shaped values masked) and capped at 2 KB. The consumer fetches
the subject for the rest, with its own permissions.

`huf.ai.events.emit` never raises, and writes in the caller's transaction, so an event exists only if the change it reports
was kept. A `transition_key` makes an event once per transition: a provider that redelivers a webhook adds nothing.

| Type | Emitted when | Producer |
|---|---|---|
| `message.status_changed` | a sent message is sent, delivered, read or failed (once per status); for a message sent by a flow step the event also carries `flow`, `correlation.run_id` and `data.node_id` (remembered for 14 days in the cache, `events/send_trace.py`) | the `huf_gateway_delivery_status` hook |
| `whatsapp_template.status_changed` | Meta reviews a template, or its quality or category changes | the `huf_template_status_changed` hook |
| `flow_run.step_entered`, `.waiting`, `.completed`, `.failed` | a flow run reaches a step, pauses, finishes or fails; `.completed` also carries `data.output`, the End step's object value reduced to the top-level keys listed in the site config `huf_events_run_output_keys` (absent: no output) | the flow engine's realtime publisher |
| `flow_run.not_understood` | a `router.llm` step could not choose a path and took its default (`data`: `flow`, `node_id`, `reason` = `no_answer`, `no_match` or `error`, `default`; never the message) | the `router.llm` step |
| `conversation.handoff_started`, `.handoff_returned` | a conversation goes to a person, or back to the AI | `handoff_conversation`, `return_to_ai` |
| `config.applied` | a config apply wrote a new bundle revision | the config engine |
| `operation.submitted`, `.completed`, `.failed` | an external config item (a template sent to Meta) is submitted, then approved or refused | the config engine, then the template status hook |

Every `flow_run.*` event carries `bundle`: the config bundle whose apply wrote the Flow Definition (the `Huf Config Resource`
ledger), whatever started the run: a chat message, a record change, a timed wait or a schedule. `gateway` is set when the run
came from a gateway message, or descends from one (a record written by a chat-started run, `_trigger.origin`). A schedule run
has no gateway. So an app can follow its own rule runs with `bundle=` or `flow=` (Q-68).

A `flow_run.*` event started by a chat message also carries `correlation.gateway_event` and `correlation.conversation` (ids of the Gateway Event and the Channel Conversation; no sender, no text), so a consumer can count people without reading the run, its event and the conversation.

`operation.completed` / `.failed` carry the `operation_id` the apply returned for the item (`status: submitted`), found from the
`operation.submitted` event of the same subject, so a client waits on one id.

`GET /events/types` lists the catalogue. A site turns a type off with `huf_events_disabled_types` in site config (for example
`["flow_run.step_entered"]` where step-level write volume matters).

## Times

Frappe stores and returns datetimes without an offset, in the site's time zone (System Settings), which a service user cannot read. `GET /huf/api/v1/site/time` (any authenticated caller, no scope) answers `{time_zone, utc_offset_minutes, now}`; a client that reads a naive `occurred_at` applies that offset. Each event also carries `occurred_at_utc`, the same instant as ISO 8601 UTC (`...Z`).

## Feed and stream

Scope `events:read` (in the Channel Builder Service preset).

- `GET /events?after=<id>&types=a,b&bundle=&gateway=&flow=&limit=` returns `{items, last_event_id, has_more}` oldest first. `types` takes
  exact names and `prefix.*` wildcards. `last_event_id` is the highest id scanned, including events the caller may not see, so it
  is always safe to send back as `after`. `bundle` and `gateway` each take one name or a comma-separated list (at most 50),
  so one consumer follows every gateway and bundle it cares about with one request or one stream instead of one per source.
  `flow` takes flow names, or a prefix ending in `*` (at least 3 characters before it), for example `flow=wf.shop.*`.
- `GET /events/{id}` returns one event; `GET /events/stream` is Server-Sent Events over the same filters. It replays from
  `Last-Event-ID` (or `?after=`), then tails for up to 55 seconds with keepalive comments; the client reconnects with the last id.
- A tailing stream holds a web worker, so tailing needs a slot (`huf/api/v1/sse_slots.py`, also used by
  `GET /runs/{id}/events` streams): at most `huf_sse_max_streams` per site (default a quarter of `gunicorn_workers`, at least
  1; 2 when unknown) and `huf_sse_max_streams_per_user` per user (default 2). Without a free slot the stream still replays
  what is there, then ends at once with `retry: 5000`, so the client reconnects later instead of holding a worker. A slot is
  a Redis lease that expires 30 seconds after the longest tail, so a dead worker cannot keep one.

Rate limits: every request (a page, or opening a stream) counts against the API key's per-minute budget
(`Huf API Key.rate_limit_per_minute`, default 120); the minutes a stream stays open do not. A service consumer that needs more
gets its own budget on its key (`create_service_user(..., rate_limit_per_minute=)`, up to 6000, or edit the key).

Ids are assigned at insert. A transaction that commits late can appear after a higher id, so the feed guarantees the order of ids,
not gapless delivery. `huf_events_settle_seconds` (default 0) hides the newest rows for that long when a consumer needs to be safe
against it.

## Who sees what

Integration managers and admins see every event. Anyone else sees `message.*`, `conversation.*` events only for gateways they may
read, `flow_run.*` events only for flows they may read (or with `flows.use`), and never template or config events. The cursor moves
past events the caller may not see, and past events whose flow or gateway has since been deleted.

## Retention

A daily job deletes events older than `huf_events_retention_days` (default 30; `0` keeps everything).

## Not yet

Signed webhook destinations (HUF_API_REVIEW PR-14) build on this table: a destination is a filter plus a delivery loop over the same rows.
