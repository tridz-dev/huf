---
card_id: frappe-studio
title: "Frappe Studio"
aliases: ["studio", "visual app builder", "build a page", "drag and drop app", "custom ui"]
route: /studio
doctypes: [Studio App, Studio Page]
required_role: System Manager (developer)
---
Card: frappe-studio (frappe studio)
## When
User wants to build custom pages or apps visually on top of Frappe data instead of writing frontend code.

## Steps
1. Open `/studio` (Studio ships inside newer Frappe Framework versions; on a site without it the route is missing).
2. Create a page, drag frappe-ui components onto the canvas.
3. Connect data sources to Frappe DocTypes; edit component props and slots.
4. Optionally add page `script` code on the Studio Page.
5. A `Studio App` groups pages under its own `route`; set `frappe_app` and `is_standard` to export it into an app.

## Agent can apply
DeskAI can draft, edit and (on request) publish Studio pages through approval cards. Start with studio-overview; do not claim a page is live until the publish result says `published_verified`. Dragging components and writing page scripts remain manual steps in `/studio`.

## Verify
Open the published page route and confirm data loads for a user with the right permissions.

## Pitfalls
- `/studio` fails or is missing if Studio is not available on the site's Frappe version.
- Data shown still obeys role and user permissions.
- Related cards: studio-overview, studio-archetypes, studio-block-catalog, studio-data-binding, studio-edit-customized-page, studio-publish-verify, studio-permissions-preview, studio-errors-fixes, studio-theme-and-design.
- Not for simple field changes: use customize-form-and-custom-fields.
