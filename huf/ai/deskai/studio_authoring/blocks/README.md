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
`has_header`, `header_primary`, `titles` (binding id -> link title map, tables only), `resources` (list being built),
`add_list_resource(binding)` (Document List resource, deduped), `add_count_resource(binding) -> name`
(server-side count), `legacy_navigation()` (link bar or None), `index` (1-based block position, use it for
unique component IDs), `binding` (set by data_table for nested blocks).
