# DeskAI approval modes: UI / IA / aesthetics review

Scope: `feat/erpnext-setup-playbook`, `5650a7f5dc..HEAD` (14fbd15924, merge 1938fe27f8, 8f4d9abb47). This is a code-pass review.
The screenshots folder (`screenshots/`) was empty when the review was written, so no captures were used. Findings about the narrow panel and dark mode come from reading the CSS and should be checked against `mode-picker-*.png` once the bench worker has captured them.

References: Frappe v16 Espresso (`apps/frappe/frappe/public/scss/common/css_variables.scss`: `--btn-height: 28px`, `--input-height`, `--control-bg`, `--border-color`; `espresso/_shadows.scss` `--focus-*` rings; `desk/dark.scss`), Huf `DESIGN.md` (sentence case, plain words not jargon, no coloured left-border status accent, signal = focus/"look here"), `frontend/scripts/check-design-parity.mjs` (token and raw-palette guard, which covers the React tree only, not `huf_deskai.bundle.*`).

Files: `huf/public/js/huf_deskai.bundle.js` (JS), `huf/public/css/huf_deskai.bundle.css` (CSS), `frontend/src/components/settings/AddOnsTab.tsx` (TSX), `huf/huf/doctype/huf_deskai_settings/huf_deskai_settings.json` (DocJSON).

---

## 1. UI

**Verdict: works, but not finished.** The behaviour is right: the server clamps the mode, and Undo goes through a confirm. The picker, though, is a bare native `<select>` that misses the panel's own focus, size and dark-mode rules. Several states are silent: a failed sync, an Undo in progress, and a restore that has no cancel.

| # | Sev | Where | Finding | Fix |
|---|---|---|---|---|
| U1 | High | JS 2549-2556 (`syncMode`) | When a mode sync fails, the error is swallowed. The picker shows "Auto" while the server is still on `ask`, so the next change arrives as a card with no explanation, and the user believes the mode is broken. | On failure, set the select back to the last synced value and show one line under it: "Couldn't change approval mode. Still asking." Set `aria-invalid` on the select. |
| U2 | High | JS 2531, 2527-2529 | `chat.mode = 'ask'` is set on every first mount, and nothing reads the stored conversation mode back. After a reload with a server-cached mode (if the conversation is reused), or with a voice/other channel forced to ask, the UI and server can disagree. | Return the effective mode from bootstrap/`set_conversation_mode` and render that. Show the clamped mode when the server lowered it. |
| U3 | High | CSS 27, 272 | The focus ring rule covers `button, textarea` and `.huf-deskai-input` only. The new `select` gets no `--deskai-signal` ring and falls back to the UA outline, which is inconsistent and low contrast in dark mode. | Add `class="huf-deskai-input"` to the select, or extend line 27 to `select:focus-visible`. |
| U4 | Med | CSS 119-121, 272 | Dark mode: the native select has no `background`, `color` or `border`, and the root has no `color-scheme: dark`. It renders as a light OS control on the dark panel. | Style it as `.huf-deskai-input` (paper bg, ink, field-line border) and add `color-scheme: dark` in the dark block. |
| U5 | Med | CSS 272 vs 53, 133, 201 | The select is `min-height: 32px`, while every other panel control (Close, inputs, Undo) is 44px. That gives inconsistent touch targets on the full-screen mobile panel (CSS 78). | Use 44px to match the panel (or 34px if the panel ever moves to the v16 28-34px scale, and then do it everywhere). |
| U6 | Med | JS 2541-2548, CSS 50, 270-273 | Narrow panel (390px): the header is `flex; justify-content: space-between` with the title block, the picker label and Close. The help span (`flex-basis:100%`) wraps inside the squeezed middle item, about 150px wide, so it runs to 3-4 lines and the header grows well past 76px. On mobile (100vw) it is better but still tall. | Move the picker out of the header into its own row (see IA2), or put help in a `title`/disclosure and keep only the select in the header. |
| U7 | Med | JS 2178-2205 | Undo states: clicking hides Undo and shows nothing while `propose_studio_restore` runs. "Confirm restore" has no Cancel, so the user is stuck with a pending restore prompt. The confirm button disables with no busy label. | Show "Preparing restore…" while proposing, add a Cancel that restores the notice, and set the busy label "Restoring…" with `aria-busy`. |
| U8 | Med | JS 2166, chat.log `aria-live=polite` (≈2564) | Each notice has `role="status"` inside a log that is already `aria-live="polite"`, so screen readers announce it twice. | Drop `role="status"` (the log announces it), or make the log `role="log"` with no extra live roles. |
| U9 | Low | JS 2182 | The copy "Open the Studio Page this publish belongs to to undo it." has a doubled "to", and offers no link. | "To undo, open <page link>." Render the link with the `app_route`/`page_route` from the outcome. |
| U10 | Low | JS 1909-1918 | The `studio_draft_patch` card cuts the diff at 12 rows silently. | Add a final row "+N more changes" when `diff.length > 12`. |
| U11 | Low | JS 2288-2291, CSS 139 | The fallback note reuses `.huf-deskai-review-note`, which is `position: sticky; top:0; z-index:2` with a **danger** left border, so it pins inside the card as if it were an error. | Use a non-sticky info note class (see A2). |

## 2. IA

**Verdict: the model is sound (ceiling, per-conversation mode, destructive changes always ask), but the words and the placement don't teach it.** "Ask / Auto / Full" is terse. "Full" reads as "full access", which is the opposite of the actual promise that destructive changes still ask. Reversible changes, the class that is the whole point of Auto, have no Undo. The settings field also sits with launcher cosmetics instead of with policy.

| # | Sev | Where | Finding | Fix |
|---|---|---|---|---|
| I1 | High | JS 2518-2524; TSX 103-107; DocJSON field | Naming. Coding agents use behaviour-describing names ("Ask before edits", "Edit automatically", "Bypass permissions") plus a visible state. "Full" suggests unlimited access, and the header label "Approvals", the aria "Approval mode" and the setting "Maximum approval mode" use three different terms. | Rename the labels (keep the values): **Ask first / Auto-apply drafts / Auto-apply drafts and publishing**. Use one term everywhere ("Approval mode"; setting: "Highest approval mode users can pick"). |
| I2 | High | JS 2549 | Placement: a safety control sits between the panel title and Close, and the full help paragraph is always on, so it competes with the title. The active mode is not visible near the composer, where the user commits the action. | Put a compact mode chip at the composer's left ("Ask first ▾"). Show the help in the menu items (label plus one-line description per option, like Claude Code's mode list). When the mode is not Ask, also tint the chip (signal ring, not fill). |
| I3 | High | JS 2162-2171 | After an auto-apply the user reads "Applied · Create Studio draft. Draft saved…". The heading is an imperative verb, nothing says *why* no card appeared (the mode), and nothing links to the result. | Copy: "Auto-applied (Auto-apply drafts): Studio draft created. Nothing is published yet. [Open]". Pull a past-tense heading from a new `KIND_DONE` map. |
| I4 | High | JS 2172 | Undo exists only for publish (risky). Reversible kinds (`studio_draft_text`, `studio_draft_patch`, report save), which Auto applies silently, get no undo affordance. That breaks the "reversible" promise in the UI. | Show Undo (or at least "Review change" leading to the draft diff and "Revert in Studio") for reversible kinds. If no server undo exists yet, say "Undo: open the draft history" rather than nothing. |
| I5 | Med | JS 2533 | Ceiling-limited modes are hidden. With a ceiling of `ask` the picker disappears entirely, so users never learn that modes exist, and admins get no signal about it. | Show modes above the ceiling disabled, with "Turned off by your admin". With a ceiling of `ask`, show the mode as static text "Ask first" (no select). |
| I6 | Med | JS 2524 vs DocJSON description | Risk wording drifts. The header says "risky changes (including publishing)", the settings say "risky actions", and neither defines destructive (restore) in user words. | One shared line per mode: "Publishing, Desk pages and new apps" = risky; "Restoring or deleting" always asks. |
| I7 | Med | TSX 333-338 | Settings placement: the ceiling sits after Launcher location/style, which are cosmetic, and before Live voice. It is policy and belongs with "Allowed actions". The option labels are long sentences inside a select trigger, so they truncate on `sm` widths. | Move it under the Allowed actions fieldset as a RadioGroup with title plus description per option. Add a note: "Each user picks a mode per chat, up to this limit. Voice always asks." |
| I8 | Med | DocJSON `options: "ask\nauto\nfull"` | The Desk form shows raw lowercase values, which is jargon (DESIGN.md "plain words"). | Use options `Ask first\nAuto-apply drafts\nAuto-apply drafts and publishing` with a mapping in `settings_api`, or keep the values and add a `formatter` in `huf_deskai_settings.js`. |
| I9 | Low | JS 2290 | The fallback copy "Automatic approval was not possible, so this needs your approval. <raw reason>" shows a server reason string unfiltered. | "Needs your approval: <short reason>". Map the known reason codes to plain text. |

## 3. Aesthetics

**Verdict: light touch, mostly on-token, but off-scale.** The new CSS adds no raw colours (good). It does use raw `12px`, `6px` and `opacity` instead of the panel's tokens, and the danger left-accent on the fallback note breaks DESIGN.md.

| # | Sev | Where | Finding | Fix |
|---|---|---|---|---|
| A1 | Med | CSS 271-273 | Raw `font-size:12px`, `gap:6px`, and `opacity:.75` for help text. The panel already has `--deskai-muted` (`.huf-deskai-help`, CSS 133) and uses 8/10/12 gaps. | Use `.huf-deskai-help` for the help span and `gap: 8px`. Drop the opacity, which also lowers contrast. |
| A2 | Med | CSS 139 via JS 2290 | A danger-coloured left border on an informational note violates DESIGN.md (no `border-l` + status colour; `left_accent` rule). | Use an info note with a full hairline border and a plain sentence; reserve danger for errors. |
| A3 | Low | CSS 200, JS 2165 | The auto-applied notice reuses `.huf-deskai-chip` (deep bg, space-between). Visually it matches a read chip, so a write looks the same as a read. | Add a small leading glyph (check) and a "success" text colour on the verb only (`--deskai-success`), not a fill. |
| A4 | Low | JS 2548 | The visible "Approvals" label is sentence case and fine. The eyebrow style next to it is uppercase "DESK ASSISTANT", so the header ends up with three type treatments. | If the picker stays in the header, style the label as `.huf-deskai-eyebrow` ("APPROVALS"), or move the picker out (I2). |
| A5 | Low | — | The bundle has pre-existing raw hexes (CSS 5-14, 29-30, 120-121) outside `check-design-parity.mjs` coverage. Not introduced here. | Out of scope; consider extending the parity script to `huf/public/css/huf_deskai.bundle.css`. |

## v16 parity

| Aspect | Frappe v16 / Espresso | This change | Parity |
|---|---|---|---|
| Control height | `--btn-height` 28px, `--input-height` (≈28-32) | select 32px; panel buttons 44px | Partial (panel is its own 44px scale; the select matches neither) |
| Select | Desk `.form-control` select with `--control-bg`, no border, radius `--border-radius` | Unstyled native select | No |
| Focus | `--focus-default` shadow ring | none on select (panel uses 3px signal outline elsewhere) | No |
| Dark mode | `desk/dark.scss` remaps `--control-bg`, `--border-color` | select not remapped, no `color-scheme` | No |
| Type | 13px `--text-sm` body, 12px `--text-xs` help, sentence case | 12px raw, opacity help | Partial |
| Colour | Semantic tokens only | No new raw colours | Yes |
| Status notice | Indicator pill or alert with icon, no left accent | Chip without icon; danger left-border for fallback | Partial |
| Setting field | Select with plain-word options and description | Raw `ask/auto/full` options; good description | Partial |
| React settings | frappe-ui Select / radio group with descriptions | shadcn Select with long sentence labels | Partial |

## Prioritized fix list

1. **I1 + I8**: rename the modes to behaviour words (Ask first / Auto-apply drafts / Auto-apply drafts and publishing) and use one term, "Approval mode", across header, settings and Desk form.
2. **U1 + U2**: never show a mode the server does not hold. Revert on sync failure with a visible line, and render the server's effective (clamped) mode.
3. **I4 + I3**: the auto-applied notice says *why* (mode), in past tense, with a link. Give reversible kinds an undo or revert path.
4. **U3 + U4 + U5 + A1**: style the select as `.huf-deskai-input` (focus ring, dark tokens, `color-scheme`, 44px) and use `.huf-deskai-help` for its text.
5. **I2 + U6**: move the picker out of the crowded header into a compact chip next to the composer, with per-option descriptions in the menu.
6. **U7**: Undo flow gets a busy state, a Cancel, and a link to the page.
7. **A2 + U11 + I9**: the fallback note becomes non-sticky and info-styled, with a mapped reason.
8. **I5 + I7**: show ceiling-locked modes as disabled with an "admin limit" hint, and move the settings field next to Allowed actions as a radio group.
