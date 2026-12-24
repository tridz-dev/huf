---
card_id: studio-block-catalog
title: "Studio Block Catalog"
aliases: ["studio blocks", "block kinds", "page components", "stat cards", "data table block", "studio component names"]
route: /studio
doctypes: [Studio Page]
required_role: System Manager
---
Card: studio-block-catalog (studio block catalog)

## When
User asks which building blocks a Huf-authored Studio page can contain, or an edit needs a block kind for `insert`.

## Blocks
- `heading` - Section heading block [TextBlock]
- `record_list` - Plain repeater of one data source's records
- `page_header` - Page header archetype: title, optional subtitle and one primary action
- `stat_cards` - Stat strip: up to four server-side counts of a data source
- `data_table` - Data table archetype: grid rows on desktop, list items on phone
- `action_button` - Lending action trigger rendered through the packaged lending component
- `empty_state` - Empty state shown by a data table when its data source has no rows (nested only)
- `detail_panel` - Detail panel: labelled fields of the selected record (or the first record when none is selected)
- `search` - Search box: a text input whose page variable filters a data source with `like`
- `filter_chips` - Filter chips: one Select field's options as a single-choice chip row filtering a data source
- `tabs` - Tabs: up to five labelled sections that nest other registered blocks (one level only)
- `board` - Read-only kanban board: one column per Select option, cards of a data source's records
- `schedule` - Agenda grouped by day (Today, Tomorrow, dated); overdue items flagged red
- `chart` - Chart of record counts grouped by one field, on Studio's native chart components [BarChart, LineChart, DonutChart]
- `record` - One record from the route's parameter: title, facts, up to three related lists

## Agent can apply
Kinds are the `kind` values of the authoring registry. Archetypes already pick the right blocks; name kinds explicitly only in a hand-built v2 plan. A Huf-authored page compiles blocks into Studio components such as `TextBlock`.

## Verify
`deskai_read_studio_page` shows each block's `componentName` and id once the draft is saved.

## Pitfalls
- Nested-only blocks (empty_state) are rejected as top-level page blocks.
- Guest pages reject action_button, stat_cards and a page_header with an action.
- One page_header (first block) and one stat strip per page; stat_cards holds 1-4 counts.
- At most one primary action per page: header action or button, not both.
- Source of truth: `studio_authoring/blocks/README.md`.
