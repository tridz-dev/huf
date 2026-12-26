"""Typed slot validators shared by layout patterns. Pure functions, no Frappe access, no domain words."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import _list, _object, array, enum, obj, string
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain


def slots_object(raw: Any, required: set[str], optional: set[str]) -> dict[str, Any]:
	try:
		return _object(raw, required, optional)
	except ContractError as exc:
		raise ContractError(f"Pattern slots: {exc}") from exc


ROUTE_LABEL = obj({"route": string(None, "route of a page in this app"), "label": string(40)}, ["route", "label"])
COLUMN = obj({"field": string(None, "field of the binding"), "label": string(40), "kind": enum(["text", "date", "badge", "link"]), "route": string(None, "link columns only")}, ["field", "label"])
DETAIL = obj({"field": string(None, "field of the binding"), "label": string(40), "kind": enum(["text", "date", "badge"])}, ["field", "label"])
STAT = obj({"label": string(40), "binding": string(None, "binding id"), "tone": enum(["blue", "gray", "green", "orange", "red"])}, ["label", "binding"])
CHART = obj({"binding": string(None, "binding id"), "chart_kind": enum(["bar", "line", "donut"]), "group_by": string(None, "field of the binding"), "title": string(80)}, ["binding", "chart_kind", "group_by"])
TOP = obj({"binding": string(None, "binding id"), "columns": array(COLUMN, 1, 6), "title": string(80), "row_action": string(None, "action id"), "open_filter": string(None, "binding id already limited to open records; replaces the top binding")}, ["binding", "columns"])
SECONDARY = obj({"binding": string(None, "binding id"), "columns": array(COLUMN, 1, 3), "title": string(80), "empty_title": string(80)}, ["binding", "columns"])
RELATED = obj(
	{
		"binding": string(None, "binding id of the related records"),
		"link_field": string(None, "Link field of those records that points at this record"),
		"title": string(80),
		"columns": array(COLUMN, 1, 6),
		"empty_title": string(80),
		"opens": string(None, "route of a record page for these records"),
		"load_more": {"type": "boolean"},
	},
	["binding", "link_field", "title", "columns"],
)
_ACTION_ID = string(None, "action id declared in the plan")
_FIELD = string(None, "field of the binding")
# Every slot any pattern accepts. tests/test_schema.py fails when a pattern declares a slot missing here.
SLOT_SCHEMA = {
	"title": string(80),
	"subtitle": string(160),
	"binding": string(None, "binding id declared in the plan"),
	"columns": array(COLUMN, 1, 6),
	"primary_action": {**string(None, "action id, or an object {route, label} linking to another page"), "x-accepts": ["string", "object"], "x-object": ROUTE_LABEL},
	"empty_title": string(80),
	"empty_caption": string(160),
	"empty_cta": _ACTION_ID,
	"stats": array(STAT, 1, 4),
	"row_action": _ACTION_ID,
	"list_title": string(80),
	"search_field": _FIELD,
	"detail_fields": array(DETAIL, 1, 12, "browse_detail: at most 8"),
	"detail_title": string(80),
	"placeholder": string(60),
	"chart": CHART,
	"top": TOP,
	"secondary": SECONDARY,
	"status_field": _FIELD,
	"title_field": _FIELD,
	"meta_fields": array(_FIELD, 0, 3),
	"badge_field": _FIELD,
	"filter_field": _FIELD,
	"date_field": _FIELD,
	"overdue": obj({"date_field": _FIELD}, ["date_field"]),
	"opens": string(None, "route of a record page in this app, e.g. /customers/:customer; the whole row opens it"),
	"load_more": {"type": "boolean", "description": "true: a Load more button and the true total"},
	"back": ROUTE_LABEL,
	"related": array(RELATED, 0, 3),
	"select": {"type": "boolean", "description": "true to let a row be selected (feeds detail_panel)"},
}


def spec_slots(raw: Any, spec: dict) -> dict[str, Any]:
	required = set(spec.get("required", ()))
	return slots_object(raw, required, set(spec["properties"]) - required)


def binding(value: Any, ctx, name: str = "binding") -> dict:
	row = ctx.binding_rows.get(value) if isinstance(value, str) else None
	if row is None:
		raise ContractError(f"Pattern slot {name} must be a data source ID declared in the plan; declared: {', '.join(sorted(ctx.binding_rows)) or 'none (add one to bindings)'}")
	return row


def field(value: Any, source: dict, name: str) -> str:
	if not isinstance(value, str) or value not in source["fields"]:
		raise ContractError(f"Pattern slot {name} must be a field of data source {source['id']}; valid: {', '.join(source['fields'])}")
	return value


def text(value: Any, maximum: int, name: str) -> str:
	try:
		return _plain(value, maximum)
	except ContractError as exc:
		raise ContractError(f"Pattern slot {name}: {exc}") from exc


def action(value: Any, ctx, name: str) -> str:
	if not isinstance(value, str) or value not in ctx.action_ids:
		raise ContractError(f"Pattern slot {name} must be an action ID declared in the plan; declared: {', '.join(sorted(ctx.action_ids)) or 'none (add one to actions)'}")
	return value


def primary_action(value: Any, ctx) -> dict:
	"""A plan action ID, or {route, label} linking to another page."""
	if isinstance(value, str):
		return {"action": action(value, ctx, "primary_action")}
	row = spec_slots(value, ROUTE_LABEL)
	if row["route"] not in ctx.routes:
		raise ContractError(f"Pattern slot primary_action route must be a page in this app; routes: {', '.join(sorted(ctx.routes))}")
	return {"route": row["route"], "label": text(row["label"], 40, "primary_action label")}


def columns(value: Any, source: dict, maximum: int = 6) -> list[dict]:
	out = []
	for item in _list(value, 1, maximum, "columns"):
		item = spec_slots(item, COLUMN)
		col = {"field": field(item["field"], source, "columns"), "label": text(item["label"], 40, "column label")}
		for key in ("kind", "route"):
			if key in item:
				col[key] = item[key]
		out.append(col)
	return out


def detail_fields(value: Any, source: dict, maximum: int = 8) -> list[dict]:
	out = []
	for item in _list(value, 1, maximum, "detail_fields"):
		item = spec_slots(item, DETAIL)
		row = {"field": field(item["field"], source, "detail_fields"), "label": text(item["label"], 40, "detail label")}
		if "kind" in item:
			row["kind"] = item["kind"]
		out.append(row)
	return out


def stats(value: Any, ctx) -> list[dict]:
	out = []
	for item in _list(value, 1, 4, "stats"):
		item = spec_slots(item, STAT)
		binding(item["binding"], ctx, "stats binding")
		card = {"label": text(item["label"], 40, "stat label"), "binding": item["binding"]}
		if "tone" in item:
			card["tone"] = item["tone"]
		out.append(card)
	return out


def header(row: dict, ctx) -> dict:
	block = {"kind": "page_header", "title": text(row["title"], 80, "title")}
	if "subtitle" in row:
		block["subtitle"] = text(row["subtitle"], 160, "subtitle")
	if "primary_action" in row:
		block["primary_action"] = primary_action(row["primary_action"], ctx)
	return block


def empty(row: dict, ctx) -> dict:
	"""Optional empty-state slots: empty_title, empty_caption, empty_cta (action ID)."""
	if "empty_title" not in row:
		return {}
	out = {"title": text(row["empty_title"], 80, "empty_title")}
	if "empty_caption" in row:
		out["caption"] = text(row["empty_caption"], 160, "empty_caption")
	if "empty_cta" in row:
		out["cta"] = action(row["empty_cta"], ctx, "empty_cta")
	return out


HEADER_SLOTS = {"subtitle", "primary_action"}
EMPTY_SLOTS = {"empty_title", "empty_caption", "empty_cta"}
LIST_SLOTS = {"opens", "load_more"}


def chips(row: dict, source: dict) -> list[dict]:
	"""Optional filter_field slot: one Select field as filter chips, applied to all records on the server."""
	if "filter_field" not in row:
		return []
	return [{"kind": "filter_chips", "binding": source["id"], "field": field(row["filter_field"], source, "filter_field")}]


def table(row: dict, source: dict, ctx, *, select: bool = False) -> dict:
	block: dict[str, Any] = {"kind": "data_table", "binding": source["id"], "columns": columns(row["columns"], source)}
	if "list_title" in row:
		block["title"] = text(row["list_title"], 80, "list_title")
	if "row_action" in row:
		block["row_action"] = action(row["row_action"], ctx, "row_action")
	if select or row.get("select") is True:
		block["select"] = True
	elif "select" in row:
		raise ContractError("Pattern slot select must be true")
	for key in LIST_SLOTS & set(row):
		block[key] = row[key]
	if "overdue" in row:
		flag = slots_object(row["overdue"], {"date_field"}, set())
		block["overdue"] = {"date_field": field(flag["date_field"], source, "overdue date_field")}
	if "nulls_last" in row:
		block["nulls_last"] = field(row["nulls_last"], source, "nulls_last")
	empty_row = empty(row, ctx)
	if empty_row:
		block["empty"] = empty_row
	return block
