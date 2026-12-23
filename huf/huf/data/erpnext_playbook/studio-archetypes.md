---
card_id: studio-archetypes
title: "Studio Page Archetypes"
aliases: ["studio page types", "work queue page", "kanban page", "dashboard page", "master detail page", "page archetype", "studio param json"]
route: /studio
doctypes: [Studio Page, Studio App]
required_role: System Manager
---
Card: studio-archetypes (studio archetypes)

## When
User wants a new Studio page for an existing DocType and you must pick the page type and fill its parameters.

## Archetypes
- `work_queue` (alias `list`) - A list of records: header, optional create action, counts and filter chips, a table, an empty state
- `browse_detail` (alias `master-detail`) - Search a table, pick a row, read it beside the table (or open its record page)
- `overview` (alias `dashboard`) - Summary page: stat cards, one chart, and a top-N table
- `board` (alias `kanban`) - Cards grouped into columns by a status field, with an optional filter
- `schedule` (alias `calendar`) - Dated items as an agenda, with optional stats
- `entry` (alias `form`) - Capture page: the create action is the page's primary action, followed by a recent list
- `record` (alias `detail`) - One record, opened from a list by the route's parameter: heading, facts, related lists and a way back

## Steps
1. Pick the archetype above; the friendly alias is also accepted.
2. Call `deskai_propose_studio_page` with params JSON. Required: `app` (existing slug or `new:<title>`), `archetype`, `title`, `doctype`, `fields` (1-20 names or labels).
3. Optional: `route`, `filters` ([field, op, value]), `group_by`, `date_field`, `title_field`, `search_field`, `primary_action` ({kind: create_doc|set_field|transition}), `sort`, `limit`, `app_title`; on lists `opens` (route of a record page), `load_more`, `filter_field`.
4. Record page: `route` `/customers/:customer`, `back` (list route), `related` (up to 3 {doctype, title, fields}).
5. The user approves the draft card. Nothing is published.

## Verify
The card shows the expanded blocks. The same params always give the same draft.

## Pitfalls
- The DocType must already exist; create it natively first.
- An unknown field error lists the valid fields: copy one exactly.
- A new app gets its page at `/`; `route` applies only to an existing app.
- At most 6 columns and 3 stat cards are used.
