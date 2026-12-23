---
card_id: builder-overview
title: "Builder Overview for DeskAI"
aliases: ["website page", "landing page", "build a website", "frappe builder", "public page", "builder or studio"]
route: /builder
doctypes: [Builder Page]
required_role: Website Manager
---
Card: builder-overview (builder overview)

## When
User wants a public website page and you must decide how DeskAI builds it.

## Steps
1. Pick the surface. Public page (landing, pricing, about, contact, article, catalogue): Builder. App, portal or signed-in tool: Studio. Builder not installed: `deskai_propose_web_page` with a Web Template.
2. Read first: `deskai_builder_inspect` returns DocTypes and fields that may be public, existing pages with routes, and the design new pages follow.
3. Propose one page with `deskai_propose_builder_page` and a small spec (see builder-archetypes). The server compiles blocks, styles and the data query.
4. Approval creates an unpublished draft with a link to the Builder editor.
5. Change it with `deskai_propose_builder_patch`; go live with `deskai_propose_builder_publish`, only when asked.

## Agent can apply
Each step is its own approval and must be allowed in Huf DeskAI Settings: `builder_page_draft_create`, `builder_draft_patch`, `builder_publish_page`. The user also needs their own Builder Page permission; System Manager and Website Manager have it.

## Verify
`deskai_builder_check` returns findings and whether the page renders.

## Pitfalls
- One proposal is one page. For a site, start with the most important page and name the rest.
- Not supported: raw HTML, scripts, forms on the page, shared components, template pages and pages packaged with an app. For a form, link an existing Web Form with a `form_link` section.
- Never invent prices, figures, quotes or contact details.
