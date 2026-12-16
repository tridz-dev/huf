---
card_id: frappe-studio
title: "Frappe Studio"
aliases: ["studio", "visual app builder", "build a page", "drag and drop app", "custom ui"]
route: /studio
doctypes: [Studio App, Studio Page]
required_role: System Manager (developer)
---
## When
User wants to build custom pages or apps visually on top of Frappe data instead of writing frontend code.

## Steps
1. Open `/studio` (Studio is part of the Frappe Framework in v16; on a site without it the route is missing).
2. Create a page, drag frappe-ui components onto the canvas.
3. Connect data sources to Frappe DocTypes; edit component props and slots.
4. Optionally add page `script` code on the Studio Page.
5. A `Studio App` groups pages under its own `route`; set `frappe_app` and `is_standard` to export it into an app.

## Agent can apply
Not applicable via data tools. Give the route and steps; do not claim to build Studio pages.

## Verify
Open the published page route and confirm data loads for a user with the right permissions.

## Pitfalls
- `/studio` fails or is missing if Studio is not available on the site's Frappe version.
- Data shown still obeys role and user permissions.
- Not for simple field changes: use customize-form-and-custom-fields.
