"""A list of records: header, optional create action, counts and filter chips, a table, an empty state."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "work_queue"
REQUIRED = {"title", "binding", "columns"}
OPTIONAL = s.HEADER_SLOTS | s.EMPTY_SLOTS | {"secondary", "stats", "row_action", "list_title", "overdue", "select", "filter_field"} | s.LIST_SLOTS


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	blocks = [s.header(row, ctx)]
	if "stats" in row:
		blocks.append({"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)})
	blocks += s.chips(row, source)
	main = s.table(row, source, ctx)
	if "secondary" not in row:
		# Compiler adds a compact "Recently updated" list to the desktop rail so wide screens have purpose.
		main["recent_rail"] = True
	blocks.append(main)
	if "secondary" in row:
		# A second, compact list shown in the right rail on wide screens, below the table otherwise.
		sec = s.spec_slots(row["secondary"], s.SECONDARY)
		sec_source = s.binding(sec["binding"], ctx, "secondary binding")
		sec_row = {"columns": sec["columns"]}
		if "title" in sec:
			sec_row["list_title"] = sec["title"]
		# A rail list always has an empty state; its next action is the page's primary action when that is an action.
		sec_row["empty_title"] = sec.get("empty_title") or "Nothing here yet"
		if isinstance(row.get("primary_action"), str):
			sec_row["empty_cta"] = row["primary_action"]
		blocks.append(s.table(sec_row, sec_source, ctx))
	return blocks
