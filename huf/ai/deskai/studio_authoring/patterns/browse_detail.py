"""Search, pick a row in a table, read it in a detail panel."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "browse_detail"
REQUIRED = {"title", "binding", "search_field", "columns", "detail_fields"}
OPTIONAL = s.HEADER_SLOTS | s.EMPTY_SLOTS | {"list_title", "detail_title", "placeholder"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	search = {"kind": "search", "binding": source["id"], "fields": [s.field(row["search_field"], source, "search_field")]}
	if "placeholder" in row:
		search["placeholder"] = s.text(row["placeholder"], 60, "placeholder")
	detail = {"kind": "detail_panel", "binding": source["id"], "fields": s.detail_fields(row["detail_fields"], source)}
	if "detail_title" in row:
		detail["title"] = s.text(row["detail_title"], 80, "detail_title")
	return [s.header(row, ctx), search, s.table(row, source, ctx, select=True), detail]
