# Known test failures and CI environment notes

Triage of the 37 failing backend modules from the first sharded run (PR #966, 36 distinct modules in the
`backend-failing-modules` artifact). Reproduced on a CI-shaped bench (frappe + huf only, `CI=true`, `developer_mode`
off, no built assets, no `allow_tests` in the site config).

Nothing is currently known-failing. The list below records why modules failed, so the same traps are recognised again.

| Cause | Class | Modules | Resolution |
|---|---|---|---|
| `frappe_whatsapp` not installed: `DocType WhatsApp Account/Templates/Message not found` while generating Gateway test records | environment (CI) | 25 (gateway, doctype `*_record_auth`, meeting*, huf_document*, whatsapp broadcast/consent/pre-send/mirror, outbox, resources, erpnext demo, code execution tool) | CI installs `frappe_whatsapp` (pinned commit) so it tests bridge mode, the production setup |
| Site config lacks `allow_tests`; perf gate smoke tests refuse to seed (`CI=true` only lets `bench run-tests` start) | environment (CI) | test_w1_gate, test_w2_gate | CI sets `allow_tests true` on the test site |
| `--skip-assets` bench: `get_assets_json()` is None so the website error page cannot render | environment (CI), test made independent | test_embed_headers | test patches `frappe.utils.get_assets_json` |
| Settings validator refuses `http://` outside developer mode, so the test setup itself raised | stale test (passes on dev sites only) | test_embedded_signup | store the value under developer mode, assert the runtime guard with it off |
| JWKS also cached in `frappe.cache()` (Redis); a JWKS from an earlier run is signed by a different per-run key | isolation artefact | test_teams_auth (13), test_teams_adapter_v2 | tests bypass the Redis layer |
| Production code moved, test not updated | stale test | test_hooks_permission_conditions (hooks moved to `hooks_permissions.py`), test_flow_state (nodes moved to `engine_parts/state_nodes.py`), test_gateway_fxa (code now passes list filters), test_app_read (lookup returns `[]` instead of raising since acf482c71), test_flow_member_state (index is named `member_key`), test_telegram_message_template (HTML check runs only in HTML parse mode) | tests updated |
| App-seeding fixtures leave committed Event Aliases that match every ToDo event; surfaced once frappe_whatsapp let the seeding module run to completion before test_event_alias in the same shard | isolation artefact (new in PR run, not in the 37) | test_event_alias | `setUpModule` starts from an empty alias table |
| `captured` overwritten by later `get_all` calls | isolation artefact | test_run_control | capture only the `Agent Run` query |

Known deferral (unchanged): the Huf Standards guards job is red and does not block merges.
Not covered by CI: Huf without `frappe_whatsapp` (no-bridge mode); its tests would need their own matrix leg.
