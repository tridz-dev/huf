---
name: huf_page_authoring
title: Huf page authoring
category: Development
version: 1.0.0
description: >
  Build, change and publish Frappe Studio pages (signed-in internal tools) and Frappe Builder pages (public
  website) through Huf's huf_page_* MCP tools. Use when asked for an app page, dashboard, board, work queue,
  website, landing page or public listing on a Frappe site.
---

## Flow

1. Know the field names: this guide or `huf_page_inspect`, all DocTypes at once: `doctypes:[...]`. Cards: `topics:[...]`.
2. `huf_page_create(surface, spec, idempotency_key)`. On error nothing is saved and every problem comes back with `path`, `fix` and `allowed`: fix all, call again. The answer includes `findings` and the render and data check.
3. Change with `huf_page_patch`, not by creating again.
4. Only when asked to publish: `publish:true` on the last create or patch, then `huf_page_publish` with the `approval_id` and `wait_seconds:20`. A person approves it in Huf.

Write a small spec; Huf writes the blocks, queries, states and phone layout.

## Studio

Signed-in pages over DocTypes that already exist. Spec keys:
`app` "new:<title>" or an existing slug; `archetype`; `title`; `doctype`; `fields` [names, most useful first; 6 become columns].
Optional: `route` "/due-soon" (the first page of a new app is always "/"), `filters` [[field, op, value]], `group_by`, `date_field`, `title_field`, `search_field`, `filter_field` (a Select, as chips), `sort` {field, order: ASC|DESC}, `limit` 1-100, `load_more` true (button and true total), `opens` "/requests/:request", `primary_action`.
`primary_action`: {kind:"create_doc", fields?, label?} is the page's button; {kind:"set_field", field, to, label?} is a button on each row.
Several pages: {app, pages:[{archetype, title, doctype, fields, route, ...}]}, all in one create. They share one sidebar.
Record page: a list page with `opens` plus {archetype:"record", route:"/requests/:request", title, doctype, fields, `title_field`?, `back`?, `related`?:[up to 3 {doctype, title, fields, link_field?, sort?, limit?, empty?, opens?}]}. The whole row opens it.
Rules: at most one create button per page, none when nobody adds records there; pick the archetype by what the person does there; a status in `group_by` gives counts; filter only on values the app really sets; sentence case.

## Studio example

```json
{"app":"new:Service desk","pages":[
 {"archetype":"work_queue","title":"Open requests","doctype":"Service Request","fields":["subject","customer","priority","status","due_date"],"filters":[["status","!=","Closed"]],"group_by":"status","load_more":true,"opens":"/requests/:request","primary_action":{"kind":"create_doc","fields":["subject","customer","priority","due_date"],"label":"New request"}},
 {"archetype":"record","route":"/requests/:request","title":"Request","doctype":"Service Request","fields":["subject","customer","priority","status","due_date"]},
 {"archetype":"board","route":"/board","title":"Request board","doctype":"Service Request","fields":["subject","customer","status"],"group_by":"status"}]}
```

## Studio data

- A source is one DocType with up to 20 readable fields, 10 filters, one sort and 1-100 rows; `load_more` reaches the rest. Search and chips filter all records, not only loaded ones. No child tables.
- Operators: = != in "not in" > >= < <= like. Lists for in and not in. Numbers and 0/1 for Int and Check.
- Select values must match an option. Use `like` with % for part of a text.
- Overdue is a date, not a status: filter the date field, or use `schedule`.
- Everyone sees only the records they may read. The check in each answer runs every source as you and returns its row count.
- The DocType must exist. These tools never create or change DocTypes.

## Studio design

- Work first: the list people act on goes on "/", summaries on their own `overview` page.
- 3 to 6 columns. Lead with the name a person recognises, end with status and date.
- At most one solid button per page. A read-only list has none. Name the action: "New request", not "Submit".
- Colours in patches are tokens: var(--ink-gray-8) text, var(--ink-gray-6) hints, var(--surface-gray-1) fill, var(--outline-gray-1) line. Hex is refused.
- Tables become lists on a phone, empty states are written for you.

## Studio patch

`ops` (max 20, all or nothing). `block` is an id from `huf_page_read`.
- {op:"set_text", block, text}
- {op:"set_prop", block, prop, value}
- {op:"set_style", block, style:{gap:"16px"}, breakpoint?: base|tablet|mobile}
- {op:"set_filter", resource, field, operator, value}; operator "remove" drops it. Refused once the page is published.
- {op:"insert", parent, kind, spec, index?} for blocks without data, such as heading {text}
- {op:"remove", block}
No scripts, HTML, events or {{ }} expressions. A new data view is a new page: create it in the same app.

## Studio plan

Only when no archetype fits. A spec with `version: 2` is a full plan:
{version:2, app:{title, slug, navigation:"sidebar"}, pages:[{id, title, route, layout:[blocks]}], bindings:[{id, kind:"document_list", doctype, fields, filters, sort, limit}], actions:[{id, kind, doctype, ...}]}
Blocks point at bindings and actions by id. A new app needs a page at "/". Topic `blocks` lists every block and its keys.

## Builder

Public website pages. Spec: `route` "courses" (a detail page ends in one variable: "courses/:course"), `title`, `archetype`, `meta` {description}, then the copy as one of:
- `content` {brand, links, action, <section kind>:{...slots}}: the archetype orders the sections. Shortest.
- `sections` [{kind, id?, variant?, tone?, ...slots}] in page order, `nav` first, `footer` last. Replaces `content`.
Optional `design` {palette, type, density, radius}.
Listing and detail need `source`: {doctype, fields:{title, meta?:[..4], summary?, image?, body?, facts?:[..12]}, public_filter:{field:value} or all_public:true, order_by?, limit?, detail_route?, key?}. An entry of meta or facts is a field or {field, label?, suffix?, values?:{stored: shown}}.
`count_label` "courses open now" on hero, page_header or collection (or in `content`) shows the live number of records. collection also takes `columns` 2-4 (grid, feature_first) and `status:true` (last meta field set apart as the state).
Rules: anyone can see the records, so `public_filter` must keep internal ones out. Exactly one of hero, page_header or record_header. Plain text, no HTML. Real copy; never invent numbers, quotes or people.

## Builder data

- `public_filter` decides which records the whole internet can read, for example {"published":1} or {"status":["in",["Open","Full"]]}. Use `all_public:true` only when every record may be public. The result lists what is exposed: tell the user.
- Only fields named in `source.fields` leave the server. Never name internal notes, costs, emails or phone numbers.
- `detail_route` on the listing must equal the `route` of the detail page. Use the same `key` on both; a unique slug field reads better than the record name.
- Create two pages for a listing and its records: archetype `listing`, then `detail` with the same source.
- Records stay live: they are read on every visit, never copied into the page.
- `form_link` opens a published Web Form that exists already. These tools do not create one.

## Builder design

- Leave `design` out when the site already has pages: a new page then follows them.
- Choose by subject, not by habit. Vary section variants; three equal cards in a row is the template look.
- One strong idea per page: a large statement, a full-width picture, or an oversized footer wordmark. Not all of them.
- `tone` sets a section's ground: paper, surface, ink or accent. Use ink or accent once or twice per page.
- Headings say something specific. Kickers only when they carry a fact such as a date or place.
- Without good pictures use type-led variants. Never point at an image that does not exist.

## Builder patch

`ops` (max 20, all or nothing). `block` is an id from `huf_page_read`.
- {op:"set_text", block, text}
- {op:"set_style", block, style:{paddingTop:"32px"}, device?: desktop|tablet|mobile}; one side at a time, no shorthands such as padding
- {op:"set_attr", block, name: href|src|alt|title|target|loading|aria-label, value}
- {op:"insert_section", after?, section:{kind, ...slots}, source?}
- {op:"replace_section", block, section:{...}, source?}
- {op:"move_section", block, after}
- {op:"remove_section", block}
`source` sits beside `section`, not in it, and has the same keys as in a spec. It lets any page show records. The answer then has `exposure`: tell the user. `data_waits_for_publish:true` means visitors get the data with the next publish.
On a published page the changes wait in the draft until the next approved publish.

## Publish

1. Pass `publish:true` on create or patch, or call `huf_page_publish(surface, page, revision)`. Either returns `approval_required` and an `approval_id`. Nothing is live yet.
2. Tell the user the address, whether guests can see it and which records it shows, and ask them to approve it in Huf within 15 minutes. You cannot approve it.
3. Then call `huf_page_publish` with page, revision, `approval_id` and `wait_seconds:20`. `approval_pending` means the user has not decided: tell them, do not loop.
Any edit after the request voids it: call again without `approval_id`.
Publishing never changes the site's home page. When the user wants a website page at the root, pass `home:true` in both calls, on a draft or on a page that is live already. The approval then says so. Until a home page is set, a new site shows the login page at its root: offer it once.
A Studio publish may answer `build: "queued"`; `huf_page_check` shows when it is built. `verified: "stored"` means saved, not opened in a browser.

## Errors

- `invalid_spec`: `errors` lists every problem; `allowed` holds the valid values. Fix all of them in one go.
- `stale_revision`: the page changed. Read it again and reapply your ops to the new revision.
- `scope_missing`: the access key lacks a permission. Ask the user for a key with it.
- `permission_denied`: the key's user may not do this on the site. Do not look for a way around it.
- `idempotency_conflict`: use a new key for a new page.
- `rate_limited`: wait a minute.
- `unsupported`: these tools do not do this. Tell the user what is left to do by hand.
