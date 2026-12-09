"""Records needing action: header with a create action, optional stats, a table of open items, an empty state."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "work_queue"
REQUIRED = {"title", "binding", "columns"}
OPTIONAL = s.HEADER_SLOTS | s.EMPTY_SLOTS | {"stats", "row_action", "list_title", "overdue", "select"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	blocks = [s.header(row, ctx)]
	if "stats" in row:
		blocks.append({"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)})
	blocks.append(s.table(row, source, ctx))
	return blocks
