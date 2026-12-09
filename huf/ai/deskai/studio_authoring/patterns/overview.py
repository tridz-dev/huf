"""Summary page: stat cards, one chart, and a top-N table."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "overview"
REQUIRED = {"title", "stats", "chart", "top"}
OPTIONAL = s.HEADER_SLOTS


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	chart = s.slots_object(row["chart"], {"binding", "chart_kind", "group_by"}, {"title"})
	source = s.binding(chart["binding"], ctx, "chart binding")
	chart_block = {"kind": "chart", "binding": source["id"], "chart_kind": chart["chart_kind"], "group_by": s.field(chart["group_by"], source, "chart group_by")}
	if "title" in chart:
		chart_block["title"] = s.text(chart["title"], 80, "chart title")
	top = s.slots_object(row["top"], {"binding", "columns"}, {"title", "row_action", "open_filter"})
	# open_filter names a data source already limited to open records; it replaces the top binding.
	top_source = s.binding(top.get("open_filter", top["binding"]), ctx, "top open_filter" if "open_filter" in top else "top binding")
	top_row = {"columns": top["columns"]}
	if "row_action" in top:
		top_row["row_action"] = top["row_action"]
	# Rows without a date sort after dated ones.
	date = next((c["field"] for c in top["columns"] if isinstance(c, dict) and c.get("kind") == "date" and c.get("field") in top_source["fields"]), None)
	if date:
		top_row["nulls_last"] = date
	if "title" in top:
		top_row["list_title"] = top["title"]
	return [s.header(row, ctx), {"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)}, chart_block, s.table(top_row, top_source, ctx)]
