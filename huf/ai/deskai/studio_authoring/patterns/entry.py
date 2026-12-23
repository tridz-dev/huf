"""Capture page: the create action is the page's primary action, followed by a recent list."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "entry"
REQUIRED = {"title", "primary_action", "binding", "columns"}
OPTIONAL = {"subtitle"} | s.EMPTY_SLOTS | s.LIST_SLOTS | {"list_title", "row_action"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	row.setdefault("list_title", "Recent")
	return [s.header(row, ctx), s.table(row, source, ctx)]
