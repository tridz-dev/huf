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

## Files

`action_registry.py`, `approval_modes.py` (new), `tools/session.py`, `settings_api.py`, `contracts.py`,
`voice/realtime.py` (hint), Settings and Action Approval doctype JSON, `huf_deskai_settings.js`,
`huf_deskai.bundle.js/.css`, `AddOnsTab.tsx`, `deskAiSettingsApi.ts`.

## Tests

`tests/test_approval_modes.py`: mode x risk matrix, ceiling clamp, voice/channel cap, scope path, expired/stale/
policy-drift rejection through the real `claim_approval`, no-permission refusal, post-claim failure, undo, deadline.
`deskAiInline.test.ts`: patch card, auto-applied notice, Undo, picker limited by the ceiling.

Open: no delete/cancel/permission kinds exist yet; when added they must be registered `destructive`.
