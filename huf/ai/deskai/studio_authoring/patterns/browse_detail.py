"""Search a table, pick a row, read it beside the table (or open its record page)."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "browse_detail"
REQUIRED = {"title", "binding", "search_field", "columns", "detail_fields"}
OPTIONAL = s.HEADER_SLOTS | s.EMPTY_SLOTS | {"list_title", "detail_title", "placeholder", "filter_field"} | s.LIST_SLOTS


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	search = {"kind": "search", "binding": source["id"], "fields": [s.field(row["search_field"], source, "search_field")]}
	if "placeholder" in row:
		search["placeholder"] = s.text(row["placeholder"], 60, "placeholder")
	detail = {"kind": "detail_panel", "binding": source["id"], "fields": s.detail_fields(row["detail_fields"], source)}
	if "detail_title" in row:
		detail["title"] = s.text(row["detail_title"], 80, "detail_title")
	opens = "opens" in row  # the record page then replaces the panel
	blocks = [s.header(row, ctx), search, *s.chips(row, source), s.table(row, source, ctx, select=not opens)]
	return blocks if opens else [*blocks, detail]
