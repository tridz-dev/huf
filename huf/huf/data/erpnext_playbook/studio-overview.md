---
card_id: studio-overview
title: "Studio Overview for DeskAI"
aliases: ["build a studio app", "studio page with ai", "what can deskai build in studio", "studio routes", "dev preview route", "huf studio"]
route: /studio
doctypes: [Studio App, Studio Page]
required_role: System Manager (developer)
---
Card: studio-overview (studio overview)

## When
User wants a custom page or app (portal, work queue, board, dashboard) and you must decide how DeskAI builds it in Studio.

## Steps
1. Decide: DocType missing, use `deskai_propose_app_blueprint` first and say the Studio page is the next step. DocType exists, go on.
2. New page: `deskai_propose_studio_page` (params JSON, see studio-archetypes). Multi-page or custom layout: `deskai_propose_studio_app_draft`.
3. Existing customized page: `deskai_read_studio_page`, then `deskai_propose_studio_patch` (see studio-edit-customized-page). Text only: `deskai_propose_studio_text`.
4. Publish only when asked: `deskai_propose_studio_publish` (see studio-publish-verify).

## Agent can apply
Every write is a proposal; the user approves one card at a time. Drafts are saved to `draft_blocks`; publishing is a separate approval.

## Verify
Routes: `/studio` is the editor, `/dev/<app>` previews the draft (needs Studio Page read), `/<app>` serves the published page.

## Pitfalls
- Standard (file-backed) apps and pages cannot be edited by DeskAI.
- Page scripts and app source files (such as `router.js`) stay human-only.
- Studio ships inside newer Frappe Framework versions only; check `/studio` exists before promising anything.
- Not for a simple field change: use customize-form-and-custom-fields.
