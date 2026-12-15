# S11 bench results (live verification)

Bench `pbk` on supertester (site `pbk.localhost`, Frappe 16.65, ERPNext 16, huf linked from `~/rts/wt/pbk/huf`). Branch
`feat/erpnext-setup-playbook`, synced by git bundle at 8f4d9abb47, then re-synced at fd0ca9a140 (approval-mode UI rework) plus
the S11 fixes below (8b021ad688). Nothing was pushed. Studio is part of Frappe 16.65 itself (`frappe/studio`: Studio App,
Studio Page, Studio Page Resource); nothing had to be installed.

## Bench environment notes (not Huf bugs)
- `common_site_config.webserver_port` was the string `"8790"`; Studio's `get_vite_dev_server_port()` does `port - 8000`, so every
  Studio route returned 500. Set to the integer 8790.
- Plain `gunicorn frappe.app` serves no `/assets` or `/files`. A second gunicorn (`sites/static_wsgi.py`, port 18790) wraps the app
  with static serving for both; the browser tunnel and publish verification use it (`deskai_verify_base_url` site config).
- `pbk.localhost` resolves to `::1` on the host while gunicorn listens on IPv4; requests falls back, curl too.
- Administrator password set to a throwaway value for HTTP and browser sessions.

## 1. Migrate and ingestion
- `bench migrate` run 3 more times (twice clean back to back at 8f4d9abb47, once after the re-sync): rc=0, no tracebacks.
  The log tail still shows the pre-existing "Tool sync after migrate had errors" Error Log entry (integration tool rows with type
  `int`/`bool`); unrelated to this branch.
- `erpnext-setup-playbook` has 41 Knowledge Inputs, all `Indexed`; 41 card files on disk.
- Search by card_id (`knowledge_search(query=<card_id>, source=erpnext-setup-playbook)`, rank of the card by title):
  **39 of 41 rank 1.** `opening-stock` rank 2; `accounts-settings` rank 3 (score 1.00, 0.97, 0.97, so a near tie).
  `chart-of-accounts` and `company-setup` are now rank 1 (they were rank 2 in T6).
  Four cards (`role-permissions`, `system-settings`, `user-permissions`, `users-and-roles`) score 0.0 and are rank 1 only
  because ties keep the stored order: fragile, same as T6. Retrieval tuning (add card_id/title to the indexed body) not done.

## 2. Studio
Four archetypes through `deskai_propose_studio_page` then the dedicated confirm POST as Administrator (propose returns `proposed`,
quality findings listed, 4 to 12 warn-level):

| archetype | doctype | result |
|---|---|---|
| work_queue | Item | draft created, publish `published_verified`, route and `/dev/` serve 200 |
| board | Sales Order | same |
| browse_detail | Customer | same |
| overview | Work Order | same |

- Publish check: first attempts were `published_unverified` because of the bench issues above (webserver_port, no `/files`,
  verify base host). After fixing the bench, 4 of 4 `published_verified` and the stored `blocks` digest equals the reviewed draft.
- Determinism: 5 in-process builds of the same params give one plan hash. Two separate apps built from identical params differ only
  in the app name text; after normalising the app slug/title the stored `draft_blocks` are byte-identical.
- `deskai_read_studio_page`: Huf page with 70 blocks returned **4884 bytes** (over the 4 KB goal): the budget covered only the tree.
  **Fixed** (tree budget now leaves room for the page facts); now 3736 bytes, `truncated: true`, provenance `huf_authored`.
- Hand-edited page (changed a text and added a sibling in `draft_blocks`): the read still says `huf_authored` with
  `hand_edits_detectable: false` (known: the plan hash is not stored yet). Then `studio_draft_patch` with `set_text`,
  `set_style` (token) and `remove` applied; exactly 3 blocks touched (2 changed, 1 removed), all other blocks byte-identical.
- Negative patches rejected before any approval: `script` prop, `<script>` text, `#ff0000` and `red` colours. A patch whose page was
  modified after the proposal: confirm returns TimestampMismatchError and nothing is written.
- Add a page to an existing app (`s11-stock-z2`, route `/orders`): works, risk `risky`; in `auto` mode it stays a card.
- Non-admin System Users: a Stock User gets refused on page/patch; a System Manager can read and propose patches but cannot create
  a new app ("Only the Administrator can create an app blueprint").
- Patching a published page works (draft rebuilt), and a second publish returns `published_verified`.

## 3. Approval modes
- Ceiling `max_approval_mode` set through `settings_api` (ask, auto, full all tried); a requested mode above the ceiling is
  clamped (ceiling auto, request full gives auto; ceiling ask gives ask; picker offers only modes up to the ceiling).
- Set mode over HTTP POST as the conversation owner: works (also for a non-admin owner). Calling `set_conversation_mode` from
  `bench execute`/console: refused ("can only be changed from the DeskAI panel").
- Matrix (page create or patch = reversible, publish = risky):

| mode | draft create / patch | publish | restore |
|---|---|---|---|
| ask | card | card | card (UI) |
| auto | `auto_applied` | card | card |
| full | `auto_applied` | `auto_applied` | not auto: `maybe_auto_apply` leaves a `destructive` proposal untouched |

  `approval_source = auto_approved` recorded on every auto-applied approval (status `Applied`).
- **Bug fixed:** an auto-applied publish was always `published_unverified` ("'types.SimpleNamespace' object has no attribute
  'cookies'"): the in-process confirm scope replaced the request without the session cookie, and `_verify_served` needs it for
  signed-in pages. The scope now carries cookies, host and headers, and `_verify_served` tolerates a missing request. With a real
  request context the auto publish is `published_verified`. Unit test added. In a background worker (no request) a
  signed-in-only page still cannot be verified and will report `published_unverified`.
- **Not fixed (design):** `undo` is never offered after a verified publish: the verified return value carries no `restore`
  block, and `studio_restore_api` only accepts source approvals with status `Applied (unverified)`. `deskai-modes.md` says undo is
  for verified publishes. Needs a decision (allow restore from `Applied`, return `restore` on success).
- Restore has no agent tool, so the destructive row was checked at the `maybe_auto_apply` level (full mode, `studio_restore_page`
  and an unlisted kind both classify `destructive` and are not applied).
- Picker UI (new chip next to the composer), screenshots in `docs/plans/erpnext-setup-playbook/screenshots/`:
  `mode-picker-1-composer-chip.png`, `-2-menu-ceiling-auto.png` (Full disabled, "Turned off by your admin"),
  `-3-menu-ceiling-full.png`, `-4-dark-full.png`, `-5-auto-applied-notice.png` (real auto-applied tool result, agent run mocked),
  `-6-390px.png`. The panel is 390 px wide in the desktop captures as well.

## 4. Real agent turns
None: no AI Provider on the bench has an API key (all 17 providers empty, none in site config), so no Studio page builds through
an LLM and no token numbers were recorded. S1 baseline comparison is still open.

## Fixes committed (Track-Item: S11)
1. `read_studio_page` reply stays within 4 KB (tree budget accounts for the page facts).
2. Auto-applied publish keeps the session cookie for live verification (`approval_modes._confirmation_scope`,
   `studio_publish_api._verify_served`); test in `test_approval_modes.py`.
The deskai test suite has 19 failures in the shared test env both before and after these changes (same set).

## Left running
Bench pbk at 8790 (tmux fb-pbk) plus the static wrapper on 18790; max_approval_mode=full; test apps `s11-*`, users `s11plain@` and
`s11sm@example.com` remain on the site.
