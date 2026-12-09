"""Typed slot validators shared by layout patterns. Pure functions, no Frappe access, no domain words."""

# ruff: noqa: TRY003

from __future__ import annotations

from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._util import _list, _object
from huf.ai.deskai.studio_authoring.blocks._util import _text as _plain


def slots_object(raw: Any, required: set[str], optional: set[str]) -> dict[str, Any]:
	try:
		return _object(raw, required, optional)
	except ContractError as exc:
		raise ContractError(f"Pattern slots: {exc}") from exc


def binding(value: Any, ctx, name: str = "binding") -> dict:
	row = ctx.binding_rows.get(value) if isinstance(value, str) else None
	if row is None:
		raise ContractError(f"Pattern slot {name} must be a data source ID declared in the plan")
	return row


def field(value: Any, source: dict, name: str) -> str:
	if not isinstance(value, str) or value not in source["fields"]:
		raise ContractError(f"Pattern slot {name} must be a field of data source {source['id']}")
	return value


def text(value: Any, maximum: int, name: str) -> str:
	try:
		return _plain(value, maximum)
	except ContractError as exc:
		raise ContractError(f"Pattern slot {name}: {exc}") from exc


def action(value: Any, ctx, name: str) -> str:
	if not isinstance(value, str) or value not in ctx.action_ids:
		raise ContractError(f"Pattern slot {name} must be an action ID declared in the plan")
	return value


def primary_action(value: Any, ctx) -> dict:
	"""A plan action ID, or {route, label} linking to another page."""
	if isinstance(value, str):
		return {"action": action(value, ctx, "primary_action")}
	row = slots_object(value, {"route", "label"}, set())
	if row["route"] not in ctx.routes:
		raise ContractError("Pattern slot primary_action route must be a page in this app")
	return {"route": row["route"], "label": text(row["label"], 40, "primary_action label")}


def columns(value: Any, source: dict, maximum: int = 6) -> list[dict]:
	out = []
	for item in _list(value, 1, maximum, "columns"):
		item = slots_object(item, {"field", "label"}, {"kind", "route"})
		col = {"field": field(item["field"], source, "columns"), "label": text(item["label"], 40, "column label")}
		for key in ("kind", "route"):
			if key in item:
				col[key] = item[key]
		out.append(col)
	return out


def detail_fields(value: Any, source: dict) -> list[dict]:
	out = []
	for item in _list(value, 1, 8, "detail_fields"):
		item = slots_object(item, {"field", "label"}, {"kind"})
		row = {"field": field(item["field"], source, "detail_fields"), "label": text(item["label"], 40, "detail label")}
		if "kind" in item:
			row["kind"] = item["kind"]
		out.append(row)
	return out


def stats(value: Any, ctx) -> list[dict]:
	out = []
	for item in _list(value, 1, 4, "stats"):
		item = slots_object(item, {"label", "binding"}, {"tone"})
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
	if "overdue" in row:
		flag = slots_object(row["overdue"], {"date_field"}, set())
		block["overdue"] = {"date_field": field(flag["date_field"], source, "overdue date_field")}
	if "nulls_last" in row:
		block["nulls_last"] = field(row["nulls_last"], source, "nulls_last")
	empty_row = empty(row, ctx)
	if empty_row:
		block["empty"] = empty_row
	return block
