"""Records needing action: header with a create action, optional stats, a table of open items, an empty state."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "work_queue"
REQUIRED = {"title", "binding", "columns"}
OPTIONAL = s.HEADER_SLOTS | s.EMPTY_SLOTS | {"secondary", "stats", "row_action", "list_title", "overdue", "select"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	blocks = [s.header(row, ctx)]
	if "stats" in row:
		blocks.append({"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)})
	blocks.append(s.table(row, source, ctx))
	if "secondary" in row:
		# A second, compact list shown in the right rail on wide screens, below the table otherwise.
		sec = s.spec_slots(row["secondary"], s.SECONDARY)
		sec_source = s.binding(sec["binding"], ctx, "secondary binding")
		sec_row = {"columns": sec["columns"]}
		if "title" in sec:
			sec_row["list_title"] = sec["title"]
		blocks.append(s.table(sec_row, sec_source, ctx))
	return blocks
