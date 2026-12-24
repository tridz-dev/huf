"""One record, opened from a list by the route's parameter: heading, facts, related lists and a way back."""

from __future__ import annotations

from huf.ai.deskai.studio_authoring.blocks._util import _list
from huf.ai.deskai.studio_authoring.patterns import _slots as s

NAME = "record"
REQUIRED = {"title", "binding", "title_field", "detail_fields"}
OPTIONAL = {"back", "related"}


def expand(raw, ctx) -> list[dict]:
	row = s.slots_object(raw, REQUIRED, OPTIONAL)
	source = s.binding(row["binding"], ctx)
	block = {
		"kind": "record",
		"binding": source["id"],
		"title": s.text(row["title"], 80, "title"),
		"title_field": s.field(row["title_field"], source, "title_field"),
		"fields": s.detail_fields(row["detail_fields"], source, 12),
	}
	if "back" in row:
		block["back"] = row["back"]
	if row.get("related"):
		block["related"] = [_related(item, ctx) for item in _list(row["related"], 0, 3, "related")]
	return [block]


def _related(raw, ctx) -> dict:
	item = s.spec_slots(raw, s.RELATED)
	source = s.binding(item["binding"], ctx, "related binding")
	table = s.table({k: v for k, v in item.items() if k in {"columns", "empty_title", *s.LIST_SLOTS}}, source, ctx)
	return {**{k: v for k, v in table.items() if k != "kind"}, "title": s.text(item["title"], 80, "related title"), "link_field": item["link_field"]}
