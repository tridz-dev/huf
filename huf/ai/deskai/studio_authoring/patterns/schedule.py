"""Dated items as an agenda, with optional stats."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "schedule"
REQUIRED = {"title", "binding", "date_field", "title_field"}
OPTIONAL = s.HEADER_SLOTS | {"stats"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	blocks = [s.header(row, ctx)]
	if "stats" in row:
		blocks.append({"kind": "stat_cards", "cards": s.stats(row["stats"], ctx)})
	blocks.append({"kind": "schedule", "binding": source["id"], "date_field": s.field(row["date_field"], source, "date_field"), "title_field": s.field(row["title_field"], source, "title_field")})
	return blocks
