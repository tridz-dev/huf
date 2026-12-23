---
card_id: builder-errors-fixes
title: "Builder Authoring Errors and Fixes"
aliases: ["builder rejection", "builder error", "builder validation failed", "route taken", "public filter missing", "stale revision builder"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-errors-fixes (builder errors fixes)

## When
A Builder propose tool was rejected and the call must be fixed in one retry.

## Steps
Each line reads `path: message`, often with the fix and allowed values. Fix every line, then retry once.
1. "is not a known ..." - use the suggested or a listed value.
2. "needs a source" - listing and detail pages need `source` (builder-data-binding).
3. Public filter missing - add `public_filter`; ask the user before using `all_public`.
4. "holds private or system data" or "cannot be used on a public page" - choose another DocType or field. Do not look for a way around.
5. "Some ... records are hidden from you" - someone who can read all records must create the page.
6. "already uses /..." or "belongs to the system" - choose another route or edit that page.
7. "Text cannot contain HTML" or "template markers" - send plain text.
8. "is not a safe address" - use a `/path`, `#section-id`, `https://`, `mailto:` or `tel:`; pictures need `/files/...` or `https://`.
9. "The page changed since you read it" - inspect again, propose with the new revision.
10. "No block ..." - ids come from the latest outline.
11. "is a shorthand" or "needs a unit" - e.g. `paddingTop: "24px"`, not `padding: 24`.
12. "Frappe Builder is not installed" - use a Web Template.
13. "is not enabled on this site" - an administrator allows the action in Huf DeskAI Settings.
14. "has no create permission" - the user needs a role such as Website Manager.

## Verify
The retry returns an approval card.

## Pitfalls
- Eight rejections per hour end the attempt; then ask the user.
- Do not delete content just to pass a check.
