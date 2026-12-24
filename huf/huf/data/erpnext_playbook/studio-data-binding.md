---
card_id: studio-data-binding
title: "Studio Data Binding"
aliases: ["studio data source", "document list resource", "studio filters", "source data", "bind doctype to page", "studio expression"]
route: /studio
doctypes: [Studio Page]
required_role: System Manager
---
Card: studio-data-binding (studio data binding)

## When
User wants a Studio page to show, filter or search records of a DocType, or asks why a table is empty.

## Steps
1. Each data source is a typed Document List: a DocType, readable fields, up to 10 filters, a sort, and a limit of 1 to 30 rows. Child tables are not supported.
2. In a new page or app, filters are `[field, operator, value]`. Operators: `=`, `!=`, `>`, `<`, `>=`, `<=`, `like`, `in`, `not in`. The value must fit the field type.
3. Blocks read the rows through the resource (`source.data`). `search` and `filter_chips` bind a page variable into a filter, so they refine the same source.
4. Edit a filter on a saved draft with the patch op `set_filter {resource, field, operator, value}` (operator `remove` drops it). Only this op also accepts `not like`, `is` and `between`.
5. Only thin accessors such as `{{ source.data }}` are allowed in values or text; no other expressions.

## Verify
`deskai_read_studio_page` lists resources and variable names. Open `/dev/<app>` and confirm rows load.

## Pitfalls
- The user needs read permission on the DocType; without it the page shows an empty state, not an error.
- A DocType that does not exist yet cannot be bound: create it first.
- Unknown field errors list valid fields; copy one exactly.
- `in` and `not in` need 1 to 20 values.
