# Declarative config: plan, apply, bundles and revisions

`POST /huf/api/v1/config/plan` and `POST /huf/api/v1/config/apply` take manifests (`apiVersion: huf.dev/v1`, a `kind`, `metadata.name`, a `spec`) as JSON or YAML. The server compares them with what is live, shows the difference, and applies it. Both calls need the `config:apply` scope, and every write runs with the caller's own permissions. Code: `huf/api/v1/config/`.

## Plan, then apply

| Call | What it does |
|---|---|
| `plan` | Reads live state and returns one item per resource: `create`, `update`, `noop`, `delete`, `unlink` or `error`, with the field-level changes. It writes nothing and returns a `plan_id`. |
| `apply` with manifests | Plans, then writes. `dry_run` stops after the plan. `atomic` rolls every write back if any one fails. |
| `apply` with `plan_id` | Applies the plan you reviewed. If live state moved since (someone edited a resource, or the bundle got a new revision) it stops with `409 plan_stale` and writes nothing. Plan again to see the new diff. |

A `plan_id` is a hash of the manifests, the options, the bundle's current revision and the state of each resource when it was planned. The server keeps the request for an hour, for the user who planned. An unknown or expired id is `404 plan_not_found`. A `plan_id` replaces the request body: do not send manifests with it.

Re-applying the same manifests is all `noop`. A secret is never part of the plan output.

**Unchanged resources skip their checks.** A `Flow` whose manifest hash equals the ledger's, whose record nobody modified since the engine last wrote it, whose references still exist and which the caller may read is a `noop` (with `unchanged: true`) without running the graph validator (`config/unchanged.py`; a kind opts in with `Applier.skip_unchanged`). Anything else, external kinds and manifests that deliver a secret reference included, takes the full path. The `plan_id` is the same either way. Send `full_check: true` to run every check anyway, for example after a referenced resource changed outside the bundle.

## Bundles

A bundle is a named set of resources applied together, such as `team/prod` (one to three parts of letters, digits, `.`, `_`, `-`, separated by `/`; a part may not be `revisions`). Name it with `bundle` on the request or `metadata.bundle` on every manifest.

- The ledger (`Huf Config Resource`) records the bundle of each resource. A resource that is already live and unchanged is adopted into the bundle on the next apply.
- A resource another bundle owns is never adopted or changed silently: its item is an error with code `owned_by_other_bundle` (naming the owner). Send `takeover: true` to move it into this bundle on purpose; the item then carries `takeover_from`. A resource applied without a bundle is still adopted, and an apply without a bundle leaves the owner as it is.
- `prune: true` plans a `delete` for every resource recorded under the bundle that the request no longer lists. It never touches other bundles or resources applied without a bundle. Prune runs after all other writes, and is skipped if anything failed.
- A kind that reaches a third party (`external`, for example a template submitted to Meta) is only unlinked by prune: the live copy stays and the bundle stops managing it. `prune_external: true` deletes it too.
- `expected_revision` makes the apply refuse with `409 revision_conflict` unless the bundle is at that revision, so two automations cannot overwrite each other.
- Applies on the same bundle are serialized (`409 bundle_busy` if the wait runs out).

## Revisions and rollback

A successful apply on a bundle writes a `Huf Config Revision` (bundle, number, `source_ref`, who, when, summary, and the manifests that were applied). A revision is written when something changed, when `source_ref` differs from the latest revision's, and on the first apply. An apply that changes nothing from the same source adds none.

| Call | Returns |
|---|---|
| `GET /config/bundles` | Every bundle with its current revision |
| `GET /config/bundles/{bundle}` | The current revision and the resources recorded under the bundle |
| `GET /config/bundles/{bundle}/revisions` | The history, newest first (`limit`, `offset`) |
| `GET /config/bundles/{bundle}/revisions/{n}` | One revision with its manifests |

To roll back, apply revision n's manifests again. That creates a new revision. Only fields a manifest lists are managed, so a field the older manifests never mentioned is not reset.

## Kinds, order and permissions

`GET /config/kinds` lists every kind with its DocType, apply order, whether it is external, and a JSON Schema for validating a manifest offline.

`atomic` rolls back with savepoints, and MariaDB commits the transaction on DDL, so a `DataTable` create or change makes everything applied up to it permanent: the savepoint is set again after it, items applied after it are still rolled back on a failure, and the response says `atomic_partial`. Put tables in their own apply when you need all-or-nothing.

The same holds for items that reach a third party (a template submitted to Meta, a form uploaded): they run after every local item, and when a later one fails an atomic apply rolls the local writes back but cannot take back what already left. Those items get the status `kept_external` instead of `rolled_back`, and the response lists them in `external_kept` (kind, name, docname, `operation_id`) with a note in `atomic_external`. Huf does not delete them at the third party for you: an approved template cannot be deleted at all, and a delete on the caller's behalf could remove something the caller wanted. A retry plans them again and the kind may report that the object already exists; remove it there or keep it, then apply again.

Writes run in this order: local kinds in dependency order, then external kinds, then prune deletes in reverse order. An external item runs only when every local item succeeded. Its result is `submitted` with an `operation_id` when the third party finishes later.

Because templates run last, a check that runs while a local item is written may meet a template that the same request submits only later. A published `Flow` whose `send.message` step names such a template is not refused with `TEMPLATE_MISSING`: while an apply writes, `engine.declared(kind)` lists the request's manifests that planned without an error, and the publish preflight counts a declared `WhatsAppTemplate` with the same name, gateway and language. A template outside the request, in another language or failing its own plan still blocks the publish. In an atomic apply a template that then fails rolls the Flow back with everything else; without `atomic` the Flow stays published and its sends are refused at send time until the template exists and is approved, as for any template that is not approved yet.

A kind is an `Applier` subclass (`appliers/`). To add one, register it in `appliers/__init__.py`. Its `check_permission(action, manifest, doc)` decides whether the caller may `create`, `read`, `write` or `delete`; the default is the DocType's Frappe permission. A kind that writes through a service layer with its own gate overrides it, and the engine still never uses `ignore_permissions` on the resource. The ledger and revision rows are the engine's own bookkeeping and are written after that check has passed.

## Kinds owned by a feature

A feature package registers its own kinds so core never imports it: it lists them in `APPLIERS` in the module named in `FEATURE_KIND_MODULES` (`appliers/__init__.py`). They are applied after the core kinds.

### `WhatsAppGateway`

One manifest sets up a WhatsApp number: the Integration Settings credential and the Gateway, with business hours, holidays and consent settings, through one service call (`huf/ai/whatsapp/setup/upsert.py`, kind in `setup/config_kinds.py`).

```yaml
apiVersion: huf.dev/v1
kind: WhatsAppGateway
metadata: {name: biz-123}
spec:
  mode: sandbox                     # live (default) or sandbox
  graph_api_url: http://emulator.internal:8615   # sandbox only; host must be on the site allowlist
  phone_number_id: "100000000001"
  business_account_id: "200000000001"
  app_id: "300000000001"
  credentials: {secretRef: "stash://SS-0042"}    # holds access_token, app_secret, webhook_verify_token
  execution_user: wf-service@example.com
  is_enabled: true
  direct_policy: Allow list
  business_hours_enabled: true
  business_hours: [{weekday: Monday, start_time: "09:00", end_time: "17:30"}]
  holidays: [{holiday_date: "2026-12-25", description: Christmas}]
  opt_out_keywords: "stop, unsubscribe"
  catalog_id: "400000000001"        # optional: the Meta Commerce catalog product messages use
```

- **Credentials.** `spec.credentials.secretRef` is a `stash://` reference only (no site-config key, no inline value). The stash must hold `access_token`, `app_secret` and `webhook_verify_token` and needs no `#field`. A new number needs it; a later apply without it keeps the stored secrets, and a new reference rotates them. The non-secret connection details are plain keys and are diffed like any field.
- **Sandbox host.** `mode: sandbox` is refused (`sandbox_host_not_allowed`) unless `graph_api_url` is on the site's `whatsapp_sandbox_graph_hosts` list, which a System Manager manages with `GET`/`POST /sandbox/graph-hosts` and `POST /sandbox/graph-hosts/remove` (scope `gateways:sandbox`; entries are `host[:port]`, never link-local) or an operator sets in `site_config.json`. The file is read again whenever it changes, so a new host works at once in every web and background worker. `mode: live` refuses a `graph_api_url`. With `frappe_whatsapp` installed, the linked WhatsApp Account gets the same allowed host instead of `graph.facebook.com`.
- **Permission.** The caller needs an admin role or the `system.integrations.manage` capability (the Channel Builder Service preset has it). DocType permissions are not enough, because the write also covers the credential. The service then writes with `ignore_permissions` after that gate. `stash_secret` follows the same rule.
- **Hours.** `business_hours` takes one window per weekday (times are `HH:MM`), `holidays` one row per date. Rows not listed in the manifest are replaced when the key is present and left alone when it is absent.
- **Open number.** `direct_policy: Open` (anyone may message the number) is opt-in: the manifest must also carry `open_direct_ack: true` and keep `inbound_sender_limit` above 0 (the gateway's default is 20 per 10 minutes), or already have them stored. Plan reports `gateway.open_not_acknowledged` (an error) instead of apply failing on the gateway rule. Costs from strangers are the owner's.
- **Catalog.** `catalog_id` links the number's Meta Commerce catalog. `send_products` and the other product messages refuse a number without one (`catalog_required`). On a sandbox number it is whatever catalog id the Graph stand-in holds. Huf does not create the catalog or its items: the daily ERPNext sync (`commerce/catalog.py`) fills it on a site with ERPNext, and an app fills it some other way otherwise.
- **Prune.** Deleting the manifest from a bundle with `prune` deletes the Gateway and its credential (if no other Gateway uses it).
- **Not here.** Templates, forms and routing are other kinds. `default_agent` may name an Agent in the same request.
- **Messages during the first apply.** While an apply that **creates** a gateway runs, a POST to that gateway's webhook is answered `503` with `Retry-After: 20` and nothing is stored, so a message sent before the bundle's flows and tables exist is redelivered by Meta (or the emulator) instead of being lost (`huf/ai/gateway_parts/setup_hold.py`). The hold is a cache key with a 15 minute TTL, released when the apply ends; an apply that only updates a live gateway never holds it, and callback verification (GET) is never held. A kind opts in with `holds_inbound = True` on its applier.

### Plan issues

An applier may override `issues(manifest)` to report findings during plan: `{path, code, message, severity}`, where `path` is a JSON pointer into the manifest. An `error` makes the item an error (an atomic apply does not start); a `warning` is shown only. This is how a kind with a validator in the service layer makes plan the validator.

### `Flow`

A flow definition as code, in `huf/ai/flow/config/kind.py`.

```yaml
apiVersion: huf.dev/v1
kind: Flow
metadata: {name: ff_pickup_booking}      # the flow_id
spec:
  flow_name: Pickup booking
  definition: {schema_version: "1.0.0", entry: ..., nodes: [...]}   # the graph
  publish: true                          # Active + one Flow Version per changed graph; false = Draft; absent = untouched
  note: "Spec v42"                       # kept on the Flow Version
  live_send: true                        # switched on after the publish (a republish turns it off)
```

- **Diff.** The graph is compared canonically (key order does not matter; webhook secrets and pinned samples are left out), so re-applying is a no-op. A change lists the added, removed and changed steps under `changes[].steps`.
- **Publish.** Goes through the same checks as `publish_flow`: `record_publication` dedupes an unchanged graph, so unpublishing and publishing again adds no version.
- **Plan is the validator.** Structural errors, unfinished steps (an error when publishing, a warning for a draft) and the activation rules come back as `issues` with a pointer such as `/definition/nodes/3`.
- **Secrets.** A webhook secret is never part of a manifest; an update keeps the one the live flow holds.
- **Permission.** The DocType permission, or the `flows.create` (create) and `flows.manage` (write, delete) capabilities, so the Channel Builder Service preset can apply flows without DocType permissions. App-owned flows stay refused for anyone but privileged users.

### `Solution` and `RoutingRules`

```yaml
apiVersion: huf.dev/v1
kind: Solution
metadata: {name: pickup}                 # natural key; the document name is generated
spec:
  title: Pickup booking                  # defaults to the name
  purpose: bookings
  gateway: biz-123                       # a WhatsAppGateway
  target: {type: Flow, name: ff_pickup_booking}
  entry_points:                          # the complete set; identity = match_type + sorted match_values
    - {match_type: Keyword, match_values: [book, pickup], cap_per_day: 200}
  status: Live                           # Live or Paused; test_mode cannot be Live
---
apiVersion: huf.dev/v1
kind: RoutingRules
metadata: {name: biz-123}                # the gateway
spec:
  rules:                                 # replaces the whole rule table
    - {rule_type: keyword, match_value: invoice, target_type: solution, target: pickup, priority: 1}
    - {rule_type: fallback, target_type: human}
```

- **Natural key.** A Solution's document name is generated, so the engine finds it through the ledger (`Applier.locate`, `ledger.docname_of`). Re-applying, or retrying after a lost response, updates the same solution and never adds a second. A rule targets a solution by its manifest name; the applier writes the document name.
- **Writes** go through `solutions.crud` (`create_solution_unkeyed`, `update_solution`, `save_entry_point`, `delete_entry_point`, `go_live`, `pause_solution`) and `rules_api.save_rules`, so their checks run unchanged. `create_solution_unkeyed` is `create_solution` without its `Idempotency-Key` layer, because one apply creates many solutions under one request key.
- **Go-live preconditions** (an answering target, and an enabled entry point unless the purpose needs none) are plan `issues`, so an apply never fails halfway. A routing rule is checked like `save_rules` checks it; a rule to a solution created in the same request is checked at apply.
- **Prune.** A Solution is deleted with its entry points. `RoutingRules` clears the gateway's rules and keeps the gateway.
- **Permission.** `system.integrations.manage` or an admin role, as for the Solutions screens.

### `WhatsAppTemplate`

An external kind: a template reviewed by Meta (`huf/ai/whatsapp/setup/template_kinds.py`).

```yaml
apiVersion: huf.dev/v1
kind: WhatsAppTemplate
metadata: {name: pickup_reminder}        # the template name at Meta
spec:
  gateway: biz-123                       # the number whose business account owns it
  category: UTILITY
  language: en                           # one language per template name
  body: "Hi {{1}}, your pickup is booked for {{2}}."
  sample_values: "Ann,Friday 10 AM"
  footer: Thanks for choosing us
  solutions: [pickup]                    # declares Template Usage
```

- **Plan is the validator.** Meta's published limits (`validate_template_spec`) run at plan time and come back as `issues` with a pointer (`/spec/body`, code `template.body_starts_with_variable`). A plan makes no Graph call.
- **Apply is external.** It runs after every local write: one Graph POST creates a missing template, one edits a changed one (Meta's edit rules apply and a refusal is reported as is). The item is `submitted` with an `operation_id`; Meta's review result completes it as an `operation.completed` or `operation.failed` event (see `events.md`).
- **One language per name.** frappe_whatsapp keeps `WhatsApp Templates.template_name` unique, so a second language under one name cannot be mirrored locally. Name a template per language.
- **Prune** unlinks the template (it stays at Meta); `prune_external` deletes it.
- **Permission.** `whatsapp.templates.manage` (create, edit) or the DocType permission; deleting needs `system.integrations.manage`. The bridge backend needs `frappe_whatsapp` and a gateway with a WhatsApp Account.
- **Two backends.** A gateway with a WhatsApp Account (and `frappe_whatsapp` installed) keeps its templates in `WhatsApp Templates` through the bridge. A gateway without one, or any gateway on a site without `frappe_whatsapp`, is in **direct mode** (`template_direct_kind.py`): the template lives in Huf's own `Huf WhatsApp Template` (one row per gateway, name and language, so a second language under one name works) and reaches Meta with the gateway's credential. Plan validates with the same rules; apply creates, edits a changed definition (`POST /{template-id}`; only an approved, rejected or paused template, Meta's edit allowance applies) and `prune_external` deletes that language at Meta and in the store. Changes are judged on the text, format and buttons of each component, so Meta's echo after a sync is not a change. Template Usage rows of a direct gateway use the key `gateway:<name>` in place of a WhatsApp Account. The applier answers per document with `locate_manifest` and `doctype_for` (engine extension points).
- **Meta's template library (direct mode).** `library_template_name` with optional `library_template_body_inputs` / `library_template_button_inputs` and no body creates the template from Meta's library (UTILITY only); plan checks the inputs with no Graph call, apply sends no components. A library template cannot be edited (use a new name). On a bridge gateway such a manifest is refused at plan time (`template.library_needs_direct`).
- **Whitelisted, direct mode.** Besides create, list, sync and library browse, `huf.ai.whatsapp.templates_direct.api.edit_gateway_template(gateway, payload)` (full payload, same keys as create) and `delete_gateway_template(gateway, name, language)` (needs `system.integrations.manage`). The same operations for both backends are REST routes under `/huf/api/v1/gateways/{gateway}/templates` (see [`plugin-points.md`](plugin-points.md)).

### `DataTable`

A custom record type: a `Huf Data Table` and its generated `HF <name>` DocType (`huf/ai/data_tables/config_kind.py`).

```yaml
apiVersion: huf.dev/v1
kind: DataTable
metadata: {name: Bookings}               # the table name
spec:
  description: Pickup bookings
  fields:                                # the complete field list, as create_data_table takes it
    - {fieldname: customer_phone, label: Customer Phone, fieldtype: Data, reqd: 1}
    - {fieldname: status, label: Status, fieldtype: Select, options: "Booked\nDone"}
  allow_destructive: false
```

- **Add or change a field** is an `update` (`changes[].added` / `changed` list the field names); re-applying is a no-op. Only the properties the manifest sets are compared.
- **Destructive changes are plan-only.** Removing a field or changing its type can lose data, so plan reports `data_table.destructive` at `/spec/fields/<name>` as an error and an apply refuses it, unless `allow_destructive: true` (the plan then shows a warning and the record count).
- **Fixed at creation.** `autoname_method` and `title_field` cannot change on an existing table (`data_table.immutable`).
- **Prune** deletes a table only while it is empty (`data_table_not_empty` otherwise).
- **Cost.** A create saves only the new DocType, with the permission rows a sync would write; a permission sync saves only tables whose rows differ.
- **Permission.** The `data.tables.manage` capability. `huf_data_table.api` now writes the generated DocType after that gate with `ignore_permissions`, so the Channel Builder Service role can create and change tables without System Manager.

### `WhatsAppForm`

An external kind: a WhatsApp Flow (a form) on the gateway's business account (`huf/ai/whatsapp/setup/form_kinds.py`). It works in direct mode, with no `frappe_whatsapp` bridge.

```yaml
apiVersion: huf.dev/v1
kind: WhatsAppForm
metadata: {name: pickup_address}         # the flow name at Meta
spec:
  gateway: biz-123
  categories: [APPOINTMENT_BOOKING]
  definition: {version: "7.0", screens: [...]}   # the Flow JSON
  publish: true
  version: 1                             # raise it to replace a published form: a new flow pickup_address_v2
```

- **Plan** makes no Graph call. It checks the name, the categories and the shape of the JSON (a version, screens with unique ids and layouts, routing targets that exist) and Meta's screen rules from `huf/ai/flowjson/rules.py` (only `SingleColumnLayout`, exactly one Footer (directly in the layout or inside its `Form`), a terminal screen's Footer completes, the reserved id `SUCCESS`, label caps) and reports `issues` with pointers (`/spec/definition/screens/0/id`). The fake Graph API applies the same rules.
- **Apply** creates a draft (a draft left by an earlier refused apply is adopted, not duplicated), uploads the JSON, reads Meta's validation errors and publishes only when there are none. A form with validation errors stays a draft and the item fails with `form_validation_failed` and the errors.
- **Published forms are immutable at Meta.** Changing the definition of a published form is the plan error `form.published_immutable`; with `version` raised the plan shows `replace` and the apply creates `<name>_v<version>`. The old flow stays published.
- **Prune** unlinks the form; `prune_external` deprecates a published form and deletes a draft. A published flow whose link was dropped is not re-adopted (`form_name_taken`): raise `version`.
- **Permission.** `whatsapp.flows.manage` or `system.integrations.manage`. `sync_flows` now writes its cache after that gate with `ignore_permissions`, so the Channel Builder Service role can list and refresh flows.
- The fake Graph API gained the Flows endpoints (`huf/testing/graph_fakes/flows.py`).

## Secret references

A manifest never carries a credential. Where a kind takes a `secretRef` (`McpServer`: `spec.auth.secretRef`; `WhatsAppGateway`: `spec.credentials.secretRef`, a stash with several values and no `#field`), it is one of:

- `huf_<name>`: a key in the site config, set once by the operator and reusable.
- `stash://<credentials_ref>`: a one-use stash made by the same user with `huf.ai.secrets.stash_secret` (30 minutes). A stash with several values needs `stash://<credentials_ref>#<field>`. This is how a CI job or a CLI hands over a credential without a site-config edit.

Plan only checks the reference and shows `<from stash>`; it never consumes it and the value is never in any response, ledger row or revision. Apply consumes the stash inside the apply's savepoint, so a failed `atomic` apply gives it back. Refusals carry a code: `secret_ref_unknown`, `secret_ref_forbidden` (someone else's stash), `secret_ref_consumed`, `secret_ref_expired`, `secret_ref_field_required`, `secret_ref_field_missing`.

After a stash has been delivered, applying the same manifests is `noop`, and changing another field updates the resource without asking for the secret again. Leaving `auth` out also keeps the stored secret. Send a new stash reference to rotate it. The ledger keeps a fingerprint of the delivered reference (`secret_hash`), not the reference or the value.

Stashing is limited to 20 per user per hour. An operator can raise it in site config: `huf_secret_stash_rate_limit_per_hour` for everyone, or `huf_secret_stash_user_rate_limits` (`{"user@example.com": 500}`) for one user, such as an integration user that stashes one credential per managed channel.

## Retries

`apply` honours `Idempotency-Key` (see `api-idempotency.md`).
