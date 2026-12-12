"""Cards grouped into columns by a status field, with an optional filter."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "board"
REQUIRED = {"title", "binding", "status_field", "title_field"}
OPTIONAL = s.HEADER_SLOTS | {"meta_fields", "badge_field", "filter_field"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	blocks = [s.header(row, ctx)]
	if "filter_field" in row:
		blocks.append({"kind": "filter_chips", "binding": source["id"], "field": s.field(row["filter_field"], source, "filter_field")})
	board = {"kind": "board", "binding": source["id"], "group_by": s.field(row["status_field"], source, "status_field"), "title_field": s.field(row["title_field"], source, "title_field")}
	if "meta_fields" in row:
		meta = row["meta_fields"]
		board["meta_fields"] = [s.field(f, source, "meta_fields") for f in meta] if isinstance(meta, list) else meta
	if "badge_field" in row:
		board["badge_field"] = s.field(row["badge_field"], source, "badge_field")
	blocks.append(board)
	return blocks
