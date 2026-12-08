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
	top = s.slots_object(row["top"], {"binding", "columns"}, {"title", "row_action"})
	top_source = s.binding(top["binding"], ctx, "top binding")
	top_row = {"columns": top["columns"]}
	if "row_action" in top:
		top_row["row_action"] = top["row_action"]
	if "title" in top:
		top_row["list_title"] = top["title"]
	return [s.header(row, ctx), {"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)}, chart_block, s.table(top_row, top_source, ctx)]
