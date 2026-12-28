# WhatsApp Gateway Operator Runbook

Behaviour is taken from code; file references name the source of truth. Setup guide:
`docs/WHATSAPP_INTEGRATION_SETUP.md`. Never put credentials in this document, chat or logs.

## 1. Access token expiry and rotation

- Meta error 190 means the token is invalid or expired (`huf/ai/gateway_adapters/whatsapp_errors.py`).
- Rotate the token in BOTH places: the gateway's integration credential `access_token` (used for agent replies) and the linked WhatsApp Account `token` (used by the bridge: confirmations, templates, management). If only one is refreshed, some sends work and others fail with 131005/190.
- Token check: `check_token(gateway_name, force)` in `huf/ai/whatsapp/management.py` (POST, whitelisted).
  It calls Meta `debug_token` and `subscribed_apps` (`huf/ai/whatsapp/setup/token_check.py`). The result
  is cached for 600 s and live checks are limited to one per 10 s. `force` bypasses the cache.
- Health reads only the cached result. A rejected token raises `access_token_invalid` (error),
  blocks the `credentials` step and sets next step "Replace access token".
- Rotation:
  1. Generate a new system user token in Meta Business settings.
  2. Replace the token in the gateway Settings (`#credentials`).
  3. Run the token check with `force` and confirm `access_token_invalid` is gone.
  4. Confirm the next inbound message produces a Gateway Event with a successful reply.

## 2. Webhook and subscription check

- GET verification (`hub.mode`, verify token) is handled in `huf/ai/gateway_adapters/whatsapp.py`.
  A pass sets `Gateway.last_verify_ok_at`.
- A failed POST signature or GET verify token sets `last_signature_failure_at`, which raises
  `signature_failed` (error) for 24 hours or until the next valid event. Check the App Secret.
- Gateway Events are created only for inbound messages, so the `messages` field must be subscribed.
  `no_events_yet` (warning) means Meta has not sent anything: check the callback URL and subscription.
- `webhook` and `subscribed` checklist steps are inferred from Huf data (no Meta read API).
- `subscribed_apps` and `debug_token` response shapes are marked UNVERIFIED in `whatsapp/setup/token_check.py`.
  If the app entry is missing, the check reports only that some app is subscribed.

## 3. Health states

**Connection state** (`Gateway.connection_state`, set from Meta `account_update` webhooks in
`huf/ai/whatsapp/account_events.py`; no Gateway Event is created, a Gateway comment is the audit):

| State | Set by | Effect |
|---|---|---|
| Connected | `ACCOUNT_RECONNECTED`; `DISABLED_UPDATE` with ban `REINSTATE` | Normal sends |
| Degraded | `ACCOUNT_RESTRICTION`, `ACCOUNT_VIOLATION`; ban `SCHEDULE_FOR_DISABLE` | Sends allowed; warning `gateway_degraded` |
| Disconnected | `PARTNER_REMOVED`, `ACCOUNT_OFFBOARDED`, `ACCOUNT_DELETED`; ban `DISABLE` | Sends refused (`gateway_disconnected`) |

Any enabled gateway on a Disconnected number refuses sends (`send_refusal`). Only a later Meta event changes the state.

**Health** (`evaluate` in `huf/ai/whatsapp/health.py`, a pure function over DB facts, no network):

| Health | Meaning |
|---|---|
| disabled | Gateway disabled |
| not_set_up | Nothing configured, or no events yet and no blocking error |
| blocked | Any error reason: missing token, verify token or App Secret; invalid token; account mismatch; signature failure; Run-as user not authorized; Disconnected |
| degraded | Warnings only: delivery failures, agent failures, recent error, fallback template rejected/paused/disabled, Degraded connection |
| healthy | No reasons |

Counts cover 24 hours. Agent failures are `Failed` events whose error starts with `provider_<kind>:`
or `agent_run_failed:`. Other `Failed` events, or `reply_status` failed, count as delivery failures.

## 4. Dead letters and retry

- A deterministic ingest failure is kept as a `Failed` Gateway Event whose `error_message` starts
  with `dead_letter:` (`store_ingest_dead_letter` in `huf/ai/gateway_service.py`). The redacted raw
  payload and ingest context are kept, so nothing is dropped.
- Created by the webhook (`_dead_letter` in `huf/ai/gateway_webhook.py`) and by the reaper when an
  orphaned `Received` event fails to replay.
- Replay: `retry_gateway_event(name)` (POST, whitelisted, `huf/ai/gateway_service.py`).
  - Requires Gateway administrator permission.
  - Only `Failed` rows with the `dead_letter:` prefix are replayed. Other failed events are refused.
  - Idempotent: a non-failed row returns `replayed: false` without change.
  - On failure the savepoint rolls back and the row returns to `Failed` with its previous error.

## 5. Reaper recovery

Cron `*/10 * * * *` runs `reap_stuck_gateway_events` (`huf/hooks.py`). At most 50 events per sweep.

| Condition | Threshold (since `modified`) | Action |
|---|---|---|
| `Running`, not reply-retrying | 15 min | Failed ("Stuck in Running"); sender notice flagged |
| `Queued` | 10 min | Re-enqueue `process_gateway_event` |
| `Received` | 5 min | Replay ingest; failure becomes a dead letter |
| `Running` + `reply_status = retrying` | 10 min | Re-enqueue reply retry from the Agent Run; if the unsent part cannot be rebuilt, Failed |

- Attempts are stored in `recovery_attempts` (max 3); `retry_deadline` is 60 min after the first. Exhausting either ends the event Failed and notifies the sender.
- Reply retries, busy-conversation requeues and the status forward retry (a status whose message row is not committed yet) wait as delayed jobs, never by sleeping in a worker (`huf/ai/resilience/delayed_jobs.py`, see `docs/architecture/runtime-pools.md`). The status forward retry runs on `long`, after inbound events.

## 6. STOP / START opt-out

Handled at ingest by `_handle_consent_event` (`huf/ai/gateway_service.py`). WhatsApp only.

- Defaults. STOP: `STOP`, `UNSUBSCRIBE`, `CANCEL`, `END`, `QUIT`. START: `START`, `UNSTOP`, `SUBSCRIBE`.
  The gateway can set its own keyword lists and opt-out reply text.
- STOP from an admitted sender records the opt-out, sends the confirmation and starts no agent run.
- START from an opted-out sender records the opt-in, sends the resubscribe confirmation and starts no agent run.
- Other messages from an opted-out sender are rejected ("Sender has opted out").
- STOP or START from a sender with no access entry is ignored, with no row and no reply.
- Outbound sends check `is_opted_out`. The opt-out confirmation is exempt for that one send.
- Meta `user_preferences` marketing stop/resume is stored as `Gateway Consent` rows
  (`whatsapp/account_events.py`); `is_marketing_allowed` returns False when the latest value is `stop`.
  That payload shape is marked UNVERIFIED in the code.

## 7. 24-hour window and fallback template

- Window: 24 hours (`WINDOW_HOURS`, `huf/ai/gateway_adapters/whatsapp_bridge.py`) from the sender's last
  verified inbound Gateway Event, capped at `received_at` so redelivered webhooks cannot reopen it.
  Record-only kinds (edit, revoke, system, unknown) and reactions do not count.
- Free-form send with the window closed:
  - Fallback template configured and `APPROVED`: the template is sent, the agent reply is suppressed,
    and the event note reads "Fallback template sent; agent reply suppressed (24h window closed)".
  - Template known but not `APPROVED`: nothing is sent; the event fails with the template status.
  - No fallback template: `WhatsAppWindowClosed` is raised and the event fails. It is not retried.
- Meta error 131047 on the first part of a reply also triggers the fallback when one is configured.
- Health raises `fallback_template_unavailable` (warning) when Meta marks the template REJECTED,
  PAUSED or DISABLED. Check it in WhatsApp Manager.
- Parameters: `fallback_template_params` if set, else each body variable gets the contact name or "there".

## 8. Voice note replies

Gateway field **Voice note replies** (`voice_reply_mode`): `Off` (default), `Voice only` or `Text and voice`. It applies only when the customer's message was a voice note (audio with `voice: true`); anything else is answered with text as usual.

- Nothing has to be installed on the server. Huf asks the speech provider for Opus; mono Ogg/Opus audio is sent as a voice note exactly as received. If a provider returns something else, Huf converts it only when this host happens to have ffmpeg with Opus; otherwise MP3, AAC, M4A or AMR is sent as an ordinary audio message (it plays, but without the voice-note look), and any other format (for example the WAV that Gemini returns) is sent as text.
- There is no health warning for this and saving the gateway shows no alert. The kind of audio actually sent is not user-visible; check the WhatsApp chat.
- The speech comes from the agent's own TTS model and voice (Agent `tts_model` / `tts_voice`) using that model's provider key.
- Replies longer than 1500 characters (markdown removed) are sent as text only.
- The usual gates apply: STOP opt-out, the 24-hour window (closed window: the text fallback path, including the fallback template), BSUID refusal.
- `Voice only`: one voice note replaces the text. `Text and voice`: the text goes first, then the voice note (skipped if the text is still being retried).
- Any failure (no TTS model, provider error, unsupported audio format, send refused) is logged as a warning ("WhatsApp voice reply: ...") and the reply is sent as text. The reply is never lost.
- A replayed or retried event never sends a second voice note.

## 9. Triage order

1. Read the gateway health reasons and next step.
2. Run the token check with `force` if credentials are involved.
3. Check `connection_state` and its reason.
4. Review Failed events; replay dead letters with `retry_gateway_event` only after the cause is fixed.
5. If events sit in Queued, Received or Running, confirm the reaper cron is running.

## 10. Broadcasts

Full design, API and limits: [WhatsApp Broadcast](../whatsapp/BROADCAST.md). Management methods are in `huf/ai/whatsapp/management.py`.

- A broadcast sends one approved template to a bounded list, one request per recipient, through `POST /<PHONE_NUMBER_ID>/messages` (or `/marketing_messages` when `send_via=marketing_messages`, MARKETING templates only). It is automation only: no inbox, no scheduling.
- Start is for `Draft` broadcasts only; a `Paused` one is resumed with `resume_broadcast` (records `resumed_by`; ticks run as the resumer). Adding recipients is Draft-only and resets the consent attestation, so attest again before start. Broadcast and Recipient rows cannot be changed through REST or the desk form, only through the broadcast API (Recipient permissions are read-only).
- Limits: Huf follows Meta's rules only; every other limit is a visible setting (Channels, a number's Broadcasts, Limits tab (`/channels/whatsapp/n/:gw/broadcasts/limits`), **Broadcast limits**; API `get_broadcast_limits` / `update_broadcast_limits`, System Manager or Huf Admin to change). The full table is [BROADCAST_LIMITS.md](../whatsapp/BROADCAST_LIMITS.md). Broadcasts do not use the agent recipient allowlist.
- Start needs: an `APPROVED` template, complete template values, a connected gateway, consent attested (by the broadcast or by its audiences), audiences collected for the template's purpose, at least one queued recipient, no other Running broadcast on the gateway (while `one_active_per_gateway` is on), write permission on the Gateway, and the typed recipient count (UI and session callers; API-key callers skip it). Preview returns `blocking` and `warnings` as `{code, message, limit_key}`. Number quality RED, quality YELLOW, an unknown tier and recipients above the 24-hour budget are warnings: the operator must pass exactly the current warning codes as `override_warnings` (the wizard shows an "I understand" box for each) or the start is refused with `warnings_changed`. With `over_budget` acknowledged, the first rows that fit are sent and the rest wait 24 hours. Resume re-runs the blocking checks, needs no acknowledgement and does not defer rows.
- Recipient limits (defaults, all editable): `max_recipients_default` 1000, `max_recipients_ceiling` 10000 (`0` = no limit), 10000 recipients per request, CSV 2 MB, 50000 stored rows per broadcast, shortest phone number 8 digits.
- Audiences (Channels, a number's Broadcasts, Audiences tab (`/channels/whatsapp/n/:gw/broadcasts/audiences`); full detail in BROADCAST.md section 15): a saved list with its own consent record (basis, source, purposes, attester and time set by the server and not editable), contacts with tags, import by CSV (large files in the background). A broadcast picks lists with include/exclude and tag filters; contacts are deduplicated and the first list wins. Opt-outs stay in the gateway's consent records per contact and sender number; members stay in the list and show as suppressed. The template category must match a list purpose (MARKETING needs `marketing`; UTILITY and AUTHENTICATION need `utility`), checked at preview and again at start. A list cannot be renamed or deleted while a Draft, Queued, Running or Paused broadcast uses it. Read-only users see phone numbers as the last four digits.
- Recipient states: `queued`, `sending`, `sent`, `delivered`, `read`, `failed`, `deferred`, `unknown`, `skipped`. A row in `sending` for more than 10 minutes becomes `unknown` (cron `*/5 * * * *`, `resume_stale`, which also revives a Running broadcast that has no live tick).
- `unknown` rows are never resent. Check them in WhatsApp Manager's message log. A later `delivered`, `read` or `failed` webhook updates them.
- Failed rows are not retried by any action. A retryable error is retried until the row has made 5 attempts. To reach the same contacts again, create a new broadcast.
- Skipped at intake or send: STOP (`opted_out`), marketing stop (`marketing_opted_out`), BSUID (`bsuid_recipient`), US/Canada `+1` numbers for MARKETING templates (`us_plus_one_marketing`), over the cap (`max_recipients`), cancelled (`cancelled`). A STOP keyword, a marketing stop from `user_preferences`, or a 131050 (on a send or in a status webhook) also skips that contact's queued and deferred rows in unfinished broadcasts. A 131049 (per-user marketing limit) is a terminal skip (`skipped`, reason `per_user_marketing_limit`); it is never resent. `deferred` is used for retryable errors and gateway disconnect only. A `sent` webhook resolves an `unknown` row.
- The runner pauses (resume is manual) on: send errors 132015, 132016, 135000, 131042; a status webhook with 135000; a template webhook that marks the template paused, disabled or rejected, turns its quality RED or changes its category to MARKETING; gateway disconnected; template not approved or missing at send time; loss of the runner user's Gateway write permission; and the manual and kill-switch pauses. The reason is in `pause_reason`. 135000 is treated as a pause signal conservatively.
- Kill switch: `pause_all_broadcasts(gateway)` (the "Stop all broadcasts" button) pauses every running broadcast on the gateway with reason `kill_switch`. Use it first when a template or number is in trouble.
- Counters self-correct (after each chunk, at completion, every 5 minutes for Running broadcasts). To force a recount: `frappe.get_doc("WhatsApp Broadcast", name).recount(commit=True)` in a bench console.
- Messaging limit: the preview reads `whatsapp_business_manager_messaging_limit`. If it is unknown the preview warns (`tier_unknown`) and the recipient cap is the only ceiling.
- Costs: the preview shows cost as unavailable (`cost.total` null) until rates are filled in `huf/ai/whatsapp/broadcast/support/rates.json` from Meta's official rate card. Check Meta billing for real charges.
- Live verification is described in [broadcast-live-verification.md](../whatsapp/broadcast-live-verification.md). Run it only against allow-listed test recipients.

## 11. External app hooks

Huf fires three hooks for external apps (for example a CRM app). Register them in the external app's `hooks.py`. Each value is a dotted path or a list of dotted paths; handlers run in registration order.

```python
# external_app/hooks.py
huf_gateway_pre_send = ["external_app.whatsapp_guard.check_send"]
huf_gateway_opt_out = ["external_app.whatsapp_guard.on_opt_change"]
huf_gateway_delivery_status = ["external_app.whatsapp_guard.on_delivery_status"]
```

With a `huf_gateway_pre_send` hook registered, any send that lacks a gateway name is refused (`blocked_by_hook`, fail closed); without one, such sends are unchanged.

Helpers are in `huf/ai/whatsapp/gateway_hooks.py`:

- `fire_hook(name, **payload)` notifies. A handler that raises, or a bad dotted path, is written to the Error Log and skipped. The other handlers still run.
- `gate_hook(name, **payload)` gates. It fails closed (see `huf_gateway_pre_send`).

All handlers are called with keyword arguments only. Only the pre-send GATE (`huf_gateway_pre_send`) must be side-effect-free: no database writes, no messages, no network calls. Notification hooks (`huf_gateway_delivery_status`, `huf_gateway_opt_out`) are expected to write. Hooks can fire inside a webhook or send transaction.

### huf_gateway_pre_send (gate)

Called by `outbound_policy.check_pre_send(gateway, to, kind, context)` right before a Graph POST or a `WhatsApp Message` insert.

- Kwargs: `gateway` (Gateway name), `to` (recipient; normalized on bridge paths, raw on adapter, tool and management paths), `kind` (`text`, `template`, `media` or `other`), `context` (dict).
- `context` keys: `source` (for example `bridge.send_text`, `bridge.send_template`, `bridge.send_media`, `bridge._send_payload`, `bridge.send_sticker`, `adapter`, `agent_tool`, `management`), `subtype` (for example the media kind, `interactive`, `location`, `call_permission_request`), and `consent_confirmation` (bool, only on bridge and adapter paths). Use `context.get(...)`: tool and management calls omit the key.
- Verdict (fail closed): return `None` to allow. ANY other return value blocks, including `False`, `True`, `''`, `0`, `{}`, a reason string and `{"allowed": False}`. An exception, a bad dotted path or a failing hook lookup also blocks. No handlers means allow.
- Refusal: `OutboundRefused(message, code="blocked_by_hook")`. The message is always `Blocked by gateway hook`; a handler's returned string is not passed through. The code is non-retryable. Bridge calls raise `BridgeError` with `error == "blocked_by_hook"`, and `reply_api` and `broadcast` map it to a refusal or skip.
- Idempotency key: none. The payload has no message id, and the hook runs once per send call, so a retried send calls it again. Keep the decision a pure function of the payload.
- Consent: `consent_confirmation` is True only for the STOP/START confirmation reply, so a guard can let it through to an opted-out contact.
- Kinds: `text`, `template`, `media` (image, audio, video, document, sticker), `other` (interactive, location, contacts, reaction, call permission request).
- Known residual gaps:
  - A call with no gateway (`gateway` is None) skips the hook with a debug log. This includes any caller that does not pass `gateway_name`.
  - Each part of a multi-part text fires the hook separately.
  - A closed-window fallback fires as `template`, not `text`.
  - `consent_confirmation` is not set on tool or management calls. Honour it only for `kind == 'text'`.
  - File sends fire the hook twice (pre-upload and in the bridge), so handlers must be idempotent and must not count calls.
  - A refused voice note falls back to a gated text send, so a guard that blocks only `kind='media'` still lets the text through.
  - Multi-part replies are gated per part: part 2 can be blocked after part 1 went out.
  - Callers that pass no gateway name skip the hook. None are known in production paths; the agent tool binds the gateway from the run context and fails closed (`blocked_by_hook`) if it is missing.
- Tests: `huf/ai/whatsapp/tests/test_pre_send_hook.py`, `huf/ai/whatsapp/tests/test_pre_send_bridge.py`.

### huf_gateway_opt_out (notify)

Fired by `_record_opt_out` and `_record_opt_in` in `huf/ai/gateway_service.py`, after the database write, and only on a real transition.

- Kwargs: `gateway` (Gateway name), `sender_id` (str), `kind` (`opt_out` or `opt_in`), `keyword` (str, may be empty).
- `opt_out` fires only when the sender was not already opted out. `opt_in` fires only when the sender was opted out.
- For linked identities, one event fires: `opt_out` for the primary sender id, and `opt_in` always for the FIRST linked id (`ids[0]`, passed by `gateway_service`), whether or not other linked ids changed.
- Idempotency key: `(gateway, sender_id, kind)`.
- Handler failures are logged and NOT retried; consumers should reconcile from Gateway Access Entry state.
- Residual gap: the hook covers only changes made through the consent handling paths (STOP/START keywords). Other changes to a sender's opt-out state do not fire it.

### huf_gateway_delivery_status (notify)

Fired from the statuses loop in `huf/ai/gateway_webhook.py`. Two sources: (1) `_update_reply_status`, after the Gateway Event status is written, for replies recorded on a Gateway Event (matched by `reply_message_id`; `event_name` set); (2) `untracked_status_hook` (`gateway_core/webhook_helpers.py`) for a wamid that matches neither a Gateway Event nor a broadcast recipient, i.e. agent-tool `send_template` / bridge sends (`event_name` is None; no Gateway Event is created). Broadcast recipients are handled by `broadcast/status.py` and never fire this hook. Untracked statuses are deduped per `(gateway, wamid)` in `frappe.cache()` (highest status, 7-day TTL) with the same ordering rules as replies.
- Delivery is AT-LEAST-ONCE for untracked sends: a cache flush or eviction can refire a status. Consumers must be idempotent (key below).

- Kwargs: `gateway`, `provider_message_id` (the wamid), `status` (`sent`, `delivered`, `read`, `played` or `failed`), `error_code` (the first Meta error's code, or None), `error_title` (the first error's title or message, or None), `event_name` (Gateway Event name).
- Fires only when the status advances, or when a `failed` is newly recorded. Replays, out-of-order statuses and an identical repeated `failed` fire nothing.
- Idempotency key: `(provider_message_id, status)`.
- Handler failures are logged and NOT retried; consumers should reconcile from Gateway Event state.
- Residual gaps:
  - Only the first Meta error is passed as `error_code` and `error_title`. All errors are kept in the Gateway Event's `delivery_error` text, which is redacted and capped.
  - The status is written with `db.set_value`, which triggers no doc events, so this hook is the only signal.
  - The hook runs inside the webhook request. A later rollback does not unsend the message.

### huf_audience_refresh (refresh before a broadcast starts)

Source: `huf/ai/whatsapp/broadcast/audiences/external.py`. An app built on Huf can manage an audience's members itself (an "externally managed" audience, see the `upsert_audience_members` API below). Register the refresh in the app's `hooks.py`:

```python
huf_audience_refresh = ["external_app.huf_hooks.refresh_audience"]
```

- Called as `fn(audience=<audience name>, managed_by=<source label>)`; the return value is ignored. A hook that does not manage that audience should simply return.
- Runs before a broadcast that includes an externally managed audience starts, once per registered hook per such audience. Each call runs in its own background job (its own site and database connection, queue `short`); the start waits for it.
- The hook normally calls `upsert_audience_members` itself. Its writes are committed in the job's connection, so keep them to the audience it was called for.
- Hooks MUST be idempotent. If the wait times out, the start is refused but a hook that was already running keeps going and its writes stand.
- Wait limit: the `audience_refresh_timeout_seconds` limit (policy default 30 s).
- Fail closed: no registered hook, a hook error, or a timeout refuses the start with `audience_refresh_failed`, naming the audience. Hook errors are logged as "Audience refresh hook failed".

### upsert_audience_members (whitelisted, POST)

`huf.ai.whatsapp.broadcast.audiences.external.upsert_audience_members` is the only write path for an externally managed audience; the UI, CSV and manual member endpoints refuse such audiences.

- Args: `audience` (name; empty to create), `members` (list of `{recipient, display_name, params, tags, consent_source, consent_at}`), `mode` (`replace` default, or `merge`), `source` (required label of the managing app, at most 60 characters), `idempotency_key` (optional, at most 140 characters), `create` (for a new audience: `{gateway, title, consent_source, consent_basis, consent_purposes, consent_attested, description, default_consent_at}`, as for `create_audience`).
- `replace` makes the audience exactly the given members (stale members are removed after the new set is written, in one transaction); `merge` only adds or updates. Each member keeps its own consent source and date; the broadcast's consent attestation is unchanged.
- Ownership: the audience records `managed_by` (the `source`) and `managed_by_user` (the creating user). Only that user (or a System Manager) with the same `source` may change it, and the caller needs write on the audience's Gateway.
- Size cap: more than `audience_external_max_members` contacts (policy default 50000) in one call is refused (`too_many`).
- Idempotency: a repeated `idempotency_key` for the audience is a no-op (`{"success": true, "noop": true}`). The last 20 keys are kept per audience, so an A, B, A replay is also caught; a failed refresh releases its key.
- Error codes (`{"success": false, "error": ..., "message": ...}`): `source_required`, `invalid` (bad `mode` or over-long key), `too_many`, `empty_replace` (`replace` with no members), `no_valid_members` (`replace` where no contact was usable; includes up to 50 `invalid` rows), `not_externally_managed`, `owner_mismatch`, `source_mismatch`. In each case the audience is left as it was.
- Success returns `audience`, `created`, `added`, `updated`, `removed`, `invalid_total`, `invalid` (first 50) and `skipped_total`, plus the refreshed counts.
