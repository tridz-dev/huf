# DeskAI approval modes

Like the permission modes in coding agents: the user picks how much the assistant may apply on its own.

## Modes

| Mode | Auto-confirmed risk classes | Still shows the approval card |
| --- | --- | --- |
| `ask` (default) | none | everything (today's behaviour) |
| `auto` | `reversible` | `risky`, `destructive` |
| `full` | `reversible`, `risky` | `destructive` (one confirm card) |

Voice sessions (and any channel other than the chat panel, `deskai`) are always `ask`.

## Risk table (`action_registry.KIND_RISK`, `ActionSpec.risk`)

| Kind | Risk | Why |
| --- | --- | --- |
| `studio_draft_text`, `studio_draft_patch` | reversible | edits an unpublished draft |
| `studio_app_draft_create` | reversible; `risky` when it adds pages to an existing app | new unpublished draft |
| `report_builder_save` | reversible | saves a report |
| `web_page_create` | `risky`; reversible when `published` is false | public when published |
| `studio_publish_page` | risky | goes live (undo = restore) |
| `desk_page_register` | risky | new role-visible Desk page |
| `app_blueprint_create` | risky | creates DocTypes, reports, workspace (DDL) |
| `studio_restore_page` | destructive | replaces the live page |
| delete, cancel, permission/role, site-wide settings kinds | destructive | none registered yet; unlisted kinds default to `destructive` |

`requires_confirmation` is kept unchanged for compatibility.

## Design

- Site ceiling: `Huf DeskAI Settings.max_approval_mode` (Select ask/auto/full, default ask), saved through
  `settings_api` (optional field in `validate_settings`), so a change bumps `policy_generation` and invalidates
  pending approvals. Surfaced in the Desk form and the React settings tab.
- Per-conversation mode: `approval_modes.set_conversation_mode` (owner of a `deskai` conversation only) stores
  `{user, mode}` in the cache next to the Desk context stamp. Every read clamps to the ceiling
  (`effective_mode`); a missing, foreign or unknown value is `ask`. The client value is only a request.
- Auto path: `tools.session._proposal` already issues the approval via the propose route; it then calls
  `approval_modes.maybe_auto_apply`, which calls the same `confirm_*` route in-process (inside a scope that presents
  the dedicated POST path the routes require). Binding, expiry, policy generation, `allowed_actions` and Frappe
  permission checks all run unchanged. On success the approval row gets `approval_source = auto_approved`
  (status stays `Applied`, so existing outcome filters keep working). Any refusal before the claim returns the normal
  card plus the reason; a failure after the claim returns an error. Any doubt computing the mode means `ask`.
- Result shape: `status: "auto_applied"`, `applied: true`, `outcome`, `undo` (restore info for a verified publish).
- UI (`huf_deskai.bundle.js`): mode picker in the chat header (only modes up to the ceiling), "Applied" notice with
  "Undo" for publishes (Undo is a restore review that still needs its own confirm), and the missing
  `studio_draft_patch` card (heading, confirm label, rows).

## Undo

Every auto-applied change shows a notice; where an undo exists it has an "Undo" button.

- **Draft edit** (`studio_draft_patch`, `studio_draft_text`): reversible, so Undo puts the draft back at once, with no
  approval card. Before the in-process confirm, `restore/draft_undo.capture_before` reads the page's current
  `draft_blocks`; after it, `record_after` stores that snapshot plus the hash of the draft the edit produced in the
  approval row's `restore_snapshot`. `restore.draft_undo.confirm_draft_undo` (POST only, `CONFIRM_PATHS`) restores only
  while the draft still hash-matches; otherwise it refuses with "The draft changed since; undo is no longer safe" and
  changes nothing. Only the user who made the request and owns the conversation can undo, the page write permission
  and the `allowed_actions` policy are re-checked, and a previous draft that was empty is discarded rather than
  replaced. New drafts (`studio_app_draft_create`) have nothing earlier to restore, so they have no Undo.
- **Publish** (`studio_publish_page`): Undo opens the normal restore review and approval card (`studio_restore_page`,
  destructive), in every mode. `studio_restore_api` now accepts a verified publish as the source when it was
  auto-approved (status `Applied`, `approval_source = auto_approved`) as well as the existing `Applied (unverified)`
  path; the existing "page unchanged since the publish" check still applies.
- **Single use**: a successful undo sets the source approval's status to `Undone` (new Select option), so neither kind
  can be undone twice.

## Files

`action_registry.py`, `approval_modes.py` (new), `restore/draft_undo.py` (new), `tools/session.py`, `settings_api.py`, `contracts.py`,
`voice/realtime.py` (hint), Settings and Action Approval doctype JSON, `huf_deskai_settings.js`,
`huf_deskai.bundle.js/.css`, `AddOnsTab.tsx`, `deskAiSettingsApi.ts`.

## Tests

`tests/test_approval_modes.py`: mode x risk matrix, ceiling clamp, voice/channel cap, scope path, expired/stale/
policy-drift rejection through the real `claim_approval`, no-permission refusal, post-claim failure, undo, deadline.
`tests/test_draft_undo.py`: snapshot, hash guard, owner and route checks, single use. `tests/test_studio_restore_api.py`:
auto-applied verified publishes as a restore source.
`deskAiInline.test.ts`: patch card, auto-applied notice, Undo (publish and draft), picker limited by the ceiling.

Open: no delete/cancel/permission kinds exist yet; when added they must be registered `destructive`.

### Undo: live bench check (pbk, 2026-12-16)

Checked over HTTP against the running site:

- An auto-applied draft patch returns an `undo` offer. `confirm_draft_undo` restores the earlier draft exactly (draft A, then B, then undo gives A, compared as JSON). With no earlier draft, undo clears the draft. The source approval is marked `Undone`.
- A second undo is refused: "This change was already undone".
- Undoing an older edit after a newer one has landed is refused ("The draft changed since; undo is no longer safe"), and the draft is left untouched.
- Another System Manager is refused: "Only the person who made this change can undo it" (403).
- An auto-applied publish returns a `studio_restore_page` undo offer. Propose then confirm restore gives `restored_verified`, and the source is marked `Undone`.
- Verified publish: a publish confirmed over HTTP came back `published_verified`. Its approval row was then marked `auto_approved` by hand, to stand in for an auto-apply made inside a browser request. Propose then confirm restore gave `restored_verified`, and the source was marked `Undone`.
- Real end-to-end check: the Demo Assistant agent ran `gpt-5.4-mini` and was called over HTTP through `run_agent_sync_chat`, the same route the composer uses. The conversation was in "Auto-apply drafts and publishing". Asked to "Publish the current draft of this Studio page now", the agent auto-published: approval `studio_publish_page` came back `Applied` / `auto_approved` with outcome `published_verified`. Undo through propose and confirm restore then gave `restored_verified`, and the source was marked `Undone`.
