# API idempotency: one `Idempotency-Key` contract

Side-effecting calls accept an `Idempotency-Key` so a client can retry after a timeout without doing the work twice. The logic lives in `huf/api/idempotency.py` and is shared by `/api/method` calls and the v1 developer API (`/huf/api/v1`).

## What a client sends

- The `Idempotency-Key` header, or an `idempotency_key` argument on an `/api/method` call. The header wins. A key is at most 200 characters.
- No key: the call behaves exactly as before.

## What the server does

| Case | Result |
|---|---|
| First call with a key | Runs, and a successful result is kept for 24 hours |
| Same key, same body | Returns the kept result with `idempotent_replay: true` (and the `Idempotent-Replayed: true` header on v1 routes). Nothing runs again |
| Same key, different body | `409 idempotency_conflict`. Nothing runs |
| Same key at the same time | A lock serializes the calls: one runs, the others replay its result. If the lock cannot be taken in 30 seconds the call gets `409` |
| The call raises, or returns a failure (`success` false, an `error`, or a `refused`, `failed`, `error` or `needs_template` status) | Nothing is kept, so the same key can be retried |
| Another user, another credential (API key or session) or another route with the same key | Independent: never a replay, never a conflict |

The key is scoped to user, credential and route. Keys and secrets are never logged; the store only holds hashes and the response.

## Where results are kept

- Ordinary calls keep `{body hash, response}` in Redis for 24 hours (`run_idempotent`, or the `@idempotent()` decorator for whitelisted methods).
- WhatsApp sends keep a durable row in the `WhatsApp Send Key` table (`@idempotent_send` in `huf/ai/whatsapp/send_keys.py`), because losing the key to a cache eviction could mean a second message to a customer. A REST send and an agent-tool send share the table. A claim whose outcome is unknown (a timeout, a 5xx from Meta) stays `Pending` and a retry is answered `send_in_progress` instead of sending again. A refused send releases its claim.

## Where it is applied

| Call | Store |
|---|---|
| `send_text_message`, `send_template_message`, `send_media_message`, `send_interactive_message`, `channels.reply_api.send_reply` | Send Key table |
| `create_template`, `solutions.crud.create_solution`, `start_broadcast`, `schedule_broadcast` | Redis |
| v1 `POST /config/apply`, v1 `POST /runs/{run_id}/resume` | Redis |
| v1 `POST /decisions/run` | Its own stamped Decision Call record (unchanged) |

Add the decorator under `@frappe.whitelist` (and `@rate_limit`) and above any wrapper that turns errors into result dicts. A feature that needs a durable store passes its own `store` to `idempotent()`; core code must not import the feature.
