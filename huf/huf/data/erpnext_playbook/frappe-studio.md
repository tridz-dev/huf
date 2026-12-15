---
card_id: frappe-studio
title: "Frappe Studio"
aliases: ["studio", "visual app builder", "build a page", "drag and drop app", "custom ui"]
route: /studio
doctypes: [Studio Page, Studio Settings]
required_role: System Manager (developer)
---
## When
User wants to build custom pages or apps visually on top of Frappe data instead of writing frontend code.

## Steps
1. Open `/studio` (needs the Studio app installed; the standalone repo was archived in Nov 2026 and Studio moved into the Frappe Framework, so availability depends on version).
2. Create a page, drag frappe-ui components onto the canvas.
3. Connect data sources to Frappe DocTypes; edit component props and slots.
4. Optionally add page scripts and use the built-in AI assistant (needs an API key in Studio Settings).
5. Export to an app's source to serve the page at its own route.

## Agent can apply
Not applicable via data tools. Give the route and steps; do not claim to build Studio pages.

## Verify
Open the published page route and confirm data loads for a user with the right permissions.

## Pitfalls
- `/studio` returns 404 if the app is not installed on the site.
- Data shown still obeys role and user permissions.
- Not for simple field changes: use customize-form-and-custom-fields.
