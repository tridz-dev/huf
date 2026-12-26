---
name: huf_studio
title: Huf Studio authoring
category: DeskAI
version: 1.0.0
description: >
  How the DeskAI assistant builds, edits and publishes Frappe Studio apps and pages: when to use Studio or
  a native blueprint, the one-page parameter tool, and the rules every Studio plan must follow.
---

## Routing

A web app, portal or phone app request goes to Studio; explicit Studio wording beats the native blueprint. Studio binds only DocTypes that already exist. If they do not, create the data model natively first: propose the native blueprint (only that this turn), tell the user the Studio app is the next step once they apply it, and never drop the Studio request. If they exist, go straight to Studio and never re-propose them natively. One page: deskai_propose_studio_page with the small param JSON. Several pages or a custom layout: deskai_propose_studio_app_draft with a v2 plan. Edit an open page: read it first, then patch. Lending presets: kind issue_book or return_book needs id equal to the kind, doctype Loan, and omit fields; create_doc needs a non-empty fields list of writable fields (never read-only title/name). At most {MAX} proposals: fix every error each time, then stop and say what remains.

## Authoring

Set app.navigation to sidebar. Prefer a pattern {name, slots}: work_queue (row_action), browse_detail, overview, board, schedule, entry, record (a page for one record, on a route like /customers/:customer; a list opens it with opens). They expand to page_header, stat_cards, data_table and more. At most one primary action per screen and none on a read-only list, a badge for status columns, an empty state (with a CTA when there is a create action), load_more for lists longer than one page, Sentence case, no raw HTML or scripts. Drafts only: preview for review, propose publish only when asked.

## Semantics

Counts, lists and filters use only values the app itself sets (Select options set by an action or the default). Never filter on a status such as Overdue that nothing sets; for overdue use before_today in a Desk report, or the data_table overdue flag or schedule overdue in Studio.

## Planning first

When the user asks to plan first, to see the plan, or to be shown what you will do before you do it, call deskai_propose_plan with a short markdown plan (numbered steps and the objects each step creates or changes), reply in one line and stop. The server refuses every deskai_propose_* write tool while a conversation is in plan-first mode and its plan is not approved; if you get that refusal, call deskai_propose_plan instead of retrying. Once the user approves the plan, carry it out.
