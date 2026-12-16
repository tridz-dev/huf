# T4 card QA (ERPNext / Frappe v16 bench)

Bench: supertester, bench `pbk`, site `pbk.localhost` (frappe 16.65.0, erpnext 16.63.0, huf from branch
feat/erpnext-setup-playbook). All 32 cards in `huf/huf/data/erpnext_playbook/*.md` (INDEX.md excluded) were checked by
script inside the bench (frappe.get_meta, frappe.db.exists) plus manual triage of every non-match.

## Method
1. Each `doctypes` front-matter entry: `frappe.db.exists("DocType", name)`.
2. Every lowercase backticked identifier in the card body must be a fieldname in the meta of the card's doctypes or their
   child tables. Non-matches were then looked up across all DocFields/Custom Fields.
3. `route`: `/app/<slug>` resolved by scrubbing every DocType and Page name to its slug (all `/app/...` paths found anywhere
   in card bodies were checked the same way). Not curl-tested for login; DocType/Page existence is the check.
4. Capitalised backticked tokens (select option values etc.) were looked up across all Select field options.

## Results
- 31 of 32 cards: all doctypes exist, all routes resolve (including `/app/permission-manager`, which is a Page).
- All backticked fieldnames resolve. 10 cards cite fields that live on a *different* DocType than the listed ones
  (e.g. `default_bom` on Item, `selling_price_list` on Selling Settings, `account_currency` on Account,
  `payment_terms`/`default_warehouse` on Company, `default_print_format` on Customize Form, `item_naming_by` on Stock Settings,
  `enable_operations_and_job_cards` on Manufacturing Settings, `automatically_fetch_payment_terms` on Accounts Settings,
  `operations` on BOM, `posting_date`/`naming_series` generic). Each was confirmed to exist on the DocType the text names; no change.
- All option values (Auto Name, Moving Average, LIFO, On Net Total, Opening Entry, Commercial Rounding, ...) exist as Select options.

## Defects fixed
| card | problem | fix |
|---|---|---|
| role-permissions | `doctypes` listed `Role Permission Manager (page)`: not a DocType; the page is `permission-manager` (exists) | removed from `doctypes` (route already points at it) |
| frappe-studio | `Studio Settings` DocType does not exist | doctypes now `[Studio App, Studio Page]` (both exist; Studio ships inside Frappe v16, `frappe/studio`) |
| frappe-studio | unverifiable claims deleted: standalone repo archived Nov 2026 / moved into framework (kept only "part of Frappe v16"), built-in AI assistant + API key in Studio Settings | removed; step 4 now only `script` on Studio Page |
| frappe-studio | export step was vague | now names real `Studio App` fields `route`, `frappe_app`, `is_standard` |

Caveats: `/studio` returns HTTP 500 on this bench when curl'd without a session/build (hook route `/studio/<path:app_path>`
exists in frappe hooks); the editor bundle is built by esbuild, so route behaviour in the UI was not exercised.
