# Plug-in points: template lookup and extra v1 routes

Core code (outside the WhatsApp and Solutions feature folders) may not import a feature module
(`scripts/check_core_boundary.py`). Two generic hooks let an app or a feature module plug into core instead; core
names no feature, and Huf's own `hooks.py` registers the WhatsApp module once for both
(`huf.ai.whatsapp.extension`).

## `huf_template_lookup`: find a gateway's message templates

`huf/ai/channels/templates/lookup.py`. A hook entry names a module or object with
`find_template(gateway, name, language=None)` and `list_templates(gateway, status=None, name=None)`. A provider answers
None / `[]` for a gateway it does not serve, raises `TemplateAmbiguous` when a name exists in several languages and none
was given, and returns templates in one neutral shape (`lookup.FIELDS`): `provider`, `channel`, `gateway`, `name`,
`language`, `ref` (the store's record id), `status` and `category` (upper case), `blocked` (a later status event
contradicts the status, so a send must refuse), `body`, `parameter_format`, `parameters` (`body`, `header`, `buttons`,
`carousel`: what a send has to fill) and `extra` (provider details core never relies on). The first provider that knows
a template answers; a provider error propagates so a send guard fails closed.

Readers: the send guard's template step (`channels/outbound/guard_steps.py`), the flow preflight
(`flow/runs/preflight.py`, gateway given), the reply composer (`channels/reply_api.py`, listing and the direct-mode
send) and Template Usage identity (`solutions/template_usage.py`).

The WhatsApp provider (`huf/ai/whatsapp/template_access/lookup.py`) reads both stores: a gateway with a WhatsApp Account
on a site with `frappe_whatsapp` reads that account's `WhatsApp Templates` (`whatsapp_bridge`; `blocked` reflects the
stored webhook/sync state), and every WhatsApp gateway reads Huf's own `Huf WhatsApp Template` store
(`whatsapp_direct`), so a direct-mode template passes the guard and the preflight like a bridge one.

## `huf_api_v1_routes`: extra REST routes

`huf/api/v1/extensions/__init__.py`. A hook entry names a module or object with `api_v1_routes()` returning
`huf.api.v1.registry.Route` objects. They are appended to the core table by `registry.all_routes()`, so routing and the
generated OpenAPI document include them. Core enforces: authentication and a scope from `scopes.ALLOWED_SCOPES` on every
extension route, checked before the handler runs (the handler still checks permissions); a method and path, or an
`operation_id`, already taken is skipped and logged (core routes win, then the first app); a provider that fails to load
is logged and skipped. Inline (dict) request and response schemas are written into the OpenAPI document as is.

Huf's WhatsApp module adds `/huf/api/v1/gateways/{gateway}/templates` (scopes `templates:read`, `templates:write`;
handlers in `huf/ai/whatsapp/template_access/`). Frappe serves website paths for GET, HEAD and POST only, so writes are POST:

| Route | Scope | What |
|---|---|---|
| `GET .../templates?status=&name=` | `templates:read` | Both stores, neutral shape |
| `POST .../templates` | `templates:write` | Create at Meta and record it (same payload as the whitelisted create; `Idempotency-Key` honoured in bridge mode) |
| `GET .../templates/{name}?language=` | `templates:read` | One template with its parameters; `language_required` (400) when several languages share the name |
| `POST .../templates/{name}` | `templates:write` | Edit (full definition; back to review); `acknowledge_shared` for a template several solutions use |
| `POST .../templates/{name}/delete` | `templates:write` | Delete one language at Meta and in Huf |
| `GET .../templates/{name}/status?refresh=1` | `templates:read` (refresh also `templates:write`) | Review status, quality, rejection reason; refresh syncs from Meta first |

The caller needs read access to the gateway and the same capabilities as the whitelisted methods
(`whatsapp.templates.manage` to create and edit, `system.integrations.manage` to delete or refresh). A store refusal
(`{"success": false, "error": code}`) becomes an API error with that code.
