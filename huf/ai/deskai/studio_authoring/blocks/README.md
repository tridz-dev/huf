# Studio blocks

One module per block kind. To add a primitive, add `blocks/<kind>.py` and one import plus
one `REGISTRY` line in `blocks/__init__.py`. `validator.py` and `layout.py` need no edits.

## Module contract

- `KIND: str` - the `kind` value used in a page layout.
- `validate(raw, ctx) -> dict` - check the raw plan block, raise `ContractError`, return the normalized block.
- `compile(block, ctx) -> list[dict]` - return the Studio blocks appended to the page content, in order. Register data sources through `ctx`.
- Optional: `TOP_LEVEL = False` (nested block, such as `empty_state`, not valid in a page layout),
  `guest_blocked(block) -> bool` (True rejects the block on guest pages),
  `check_page(blocks)` (page-wide rules over the normalized blocks, such as maximum counts).

Registry order is the order `check_page` hooks run. Shared helpers: `_util.py` (validation text/object/list/id)
and `_render.py` (`_text`, `_trigger`, `_HAIRLINE`).

## ctx.validate (BlockValidationContext)

`binding_ids`, `binding_rows` (id -> normalized binding), `action_ids`, `action_rows` (id -> normalized action),
`routes` (page routes in the plan), `field_map(doctype)` (fieldname -> DocField, permission aware).

## ctx.compile (BlockCompileContext)

`plan`, `page`, `bindings`, `actions` (id -> normalized), `navigation_style` (None, "sidebar", "header"),
`has_header`, `header_primary`, `titles` (binding id -> link title map, for tables, schedules, boards and record lists), `resources` (list being built),
`add_list_resource(binding)` (Document List resource, deduped), `add_count_resource(binding) -> name`
(server-side count), `legacy_navigation()` (link bar or None), `index` (1-based block position, use it for
unique component IDs), `binding` (set by data_table for nested blocks).

## data_table `overdue`

`overdue: {date_field}` (a Date/Datetime field of the table's source) renders a red "Overdue" badge beside the first column and a light red row tint when the date is before today and, if the source has `status`, the status is not Returned/Closed/Done/Cancelled/Completed.

## Lists that open records and load more

- `data_table.opens`: route of a `record` page (`/customers/:customer`) of the same app and the same DocType. A real link is stretched over the row, so click, tap, keyboard and "open in new tab" work. Not together with `select`.
- `data_table.load_more`: `Showing 20 of 57` and a button. The button widens the first page (`start` stays 0), because `next()` followed by a changed filter would skip rows. The total comes from `<binding>_total`, a server count under the same filters, controls included.
- `record`: only on a route that ends in one parameter, and always the first block. It is a Document List source filtered by `name`, so a record that is missing or not readable gives an empty list and the "not found" state, never an error page. Record pages are left out of navigation.
- `ctx.record_routes` (validate) maps record routes to their DocType; `ctx.add_total(binding_id)` (compile) adds the count source after every control is bound.

## Previewing a draft as a non-admin role

Studio's rule (`frappe.studio.utils.validate_app_viewer_access`, used by `get_app_files`/`get_page`): users with read on the Studio Page DocType may open unpublished `/dev/<app>`; everyone else needs a published page, otherwise 403. Supported paths without widening data access (list/record endpoints still check each DocType's own permissions):
1. Publish the app (needs `bench build` for the published bundle), then role users open `/<app>`.
2. For preview of drafts, add a read-only Custom DocPerm on Studio Page for the role (no write/create). Verified for a Librarian: `/dev/<app>` renders and pickers load. It exposes page definitions of all Studio apps to that role, not business data. Do not grant Studio User (it has write).

W41 note: the `/dev/<app>` preview link on the draft card works only for users with Studio Page read; the "Something went wrong" screen for a role user is that 403. The supported path is the approved Studio publish (`studio_publish_page`, reviewed per page), after which any signed-in user opens `/<app>`; data blocks still obey each DocType's own permissions, so a user without the role sees empty states, not records.
