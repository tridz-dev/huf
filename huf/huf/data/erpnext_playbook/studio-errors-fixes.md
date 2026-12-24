---
card_id: studio-errors-fixes
title: "Studio Authoring Errors and Fixes"
aliases: ["studio rejection", "studio error", "unknown field studio", "studio validation failed", "studio patch rejected", "studio draft error"]
route: /studio
doctypes: [Studio Page]
required_role: System Manager
---
Card: studio-errors-fixes (studio errors fixes)

## When
`deskai_propose_studio_page`, `deskai_propose_studio_patch` or a draft save was rejected and you must fix the call in one retry.

## Steps
Message, then fix:
1. "unknown field ... Valid fields: ..." - use a name from that list.
2. "Unknown parameter(s) ... allowed: ..." or "Missing required parameter(s)" - send only the listed parameters.
3. "archetype ... is unknown; use one of ..." - pick from studio-archetypes.
4. "Data source DocType ... is unavailable" or "You do not have read access" - the DocType is missing or unreadable; create it or change the user.
5. "route ... must be a slash followed by lowercase words joined by hyphens" - e.g. `/open-loans`.
6. "A page can have only one primary action" - keep the header action or the button.
7. "Studio draft editing requires a database-backed app and page" - the app is standard; edit its files instead.
8. "Page titles must be unique" or "Page title ... cannot contain a slash" - rename the page; "Open loans" and "Open-loans" count as the same title.
9. Stale `modified` - re-read with `deskai_read_studio_page`, then propose again.
10. "style ... must be a design token" - use `var(--ink-gray-8)`, not a color.
11. "cannot carry events, conditions or scripts" or "expressions or raw HTML" - drop them; scripts are human-only.

## Verify
The retry returns an approval card, not another rejection.

## Pitfalls
- Retry at most 3 times; then ask the user.
- Do not shorten field lists to dodge an error.
