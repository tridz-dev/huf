---
card_id: studio-publish-verify
title: "Publish and Verify a Studio Page"
aliases: ["publish studio page", "studio publish", "published_unverified", "published_verified", "restore studio page", "studio build", "go live studio"]
route: /studio
doctypes: [Studio App, Studio Page]
required_role: System Manager
---
Card: studio-publish-verify (studio publish verify)

## When
User explicitly asks to publish a Studio page, or to undo a publish.

## Steps
1. Never publish unless asked. Call `deskai_propose_studio_publish`; the user reviews the draft, destination route and a draft hash on one card.
2. On approval the server promotes the draft, keeps a restore point of the previous published blocks, builds the app, then fetches the live route.
3. The result is `published_verified` only when the served page matches the approved draft sha256.
4. `published_unverified` means the page IS published in the database but the build or live check failed. It may already be live. Open the route, then rebuild from Studio, restore, or unpublish. Do not retry blindly.
5. Undo with the restore card (`studio_restore_page`), which returns the page to the previous revision.

## Agent can apply
Publishing and restoring are approval-gated actions and need the matching DeskAI policy enabled.

## Verify
Open `/<app>` as a normal user. The result lists `status`, `build`, `served` and `live_visibility` (`guests` or `signed_in_users`).

## Pitfalls
- The page must be saved as a draft first, and unchanged since review.
- The build needs `bench build` access; without it the page can stay unverified.
- Say plainly whether guests can see the page.
