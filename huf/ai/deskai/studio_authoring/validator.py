"""Validate the closed, typed Studio authoring contract v2."""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError

_ID = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
_SLUG = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_OPERATORS = {"=", "!=", "in", "not in", ">", ">=", "<", "<=", "like"}
_SYSTEM_FIELDS = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"}
_MAX_PAGES = 8
_MAX_BINDINGS = 12
_MAX_ACTIONS = 12
_MAX_ROWS = 30
_BOOK_DOCTYPES = {"Book", "Borrower", "Loan"}
_NAVIGATION = {"sidebar", "header"}
_TONES = {"gray", "blue", "green", "orange", "red"}
_COLUMN_KINDS = {"text", "date", "badge", "link"}
_DATE_FIELDTYPES = {"Date", "Datetime"}
_ROW_ACTIONS = {"return_book"}
_MAX_STAT_CARDS = 4
_MAX_COLUMNS = 6


def validate_typed_plan(value: Any) -> dict[str, Any]:
	"""Return a normalized plan after resolving every local reference and field."""
	plan = _object(value, {"version", "app", "pages", "bindings", "actions"})
	if type(plan["version"]) is not int or plan["version"] != 2:
		raise ContractError("unsupported Studio plan version")
	app = _object(plan["app"], {"title", "slug", "show_on_desktop"}, {"navigation"})
	navigation = app.get("navigation")
	if "navigation" in app and navigation not in _NAVIGATION:
		raise ContractError("navigation must be sidebar or header")
	title = _text(app["title"], 80)
	slug = app["slug"]
	if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
		raise ContractError("Use lowercase letters, numbers and hyphens for the app route")
	if type(app["show_on_desktop"]) is not bool:
		raise ContractError("show_on_desktop must be a boolean")

	bindings = _unique_rows(plan["bindings"], _MAX_BINDINGS, "binding", {"id", "kind", "doctype", "fields", "filters", "sort", "limit"})
	normal_bindings = [_binding(row) for row in bindings]
	binding_ids = {row["id"] for row in normal_bindings}
	actions = _unique_rows(plan["actions"], _MAX_ACTIONS, "action", {"id", "kind", "doctype", "fields"})
	normal_actions = [_action(row) for row in actions]
	action_ids = {row["id"] for row in normal_actions}

	pages = _unique_rows(plan["pages"], _MAX_PAGES, "page", {"id", "title", "route", "guest_access", "layout"})
	known_routes = {row["route"] for row in pages if isinstance(row["route"], str)}
	binding_rows = {row["id"]: row for row in normal_bindings}
	action_rows = {row["id"]: row for row in normal_actions}
	routes: set[str] = set()
	normal_pages = []
	for page in pages:
		if not isinstance(page["route"], str) or (page["route"] != "/" and not re.fullmatch(r"/[a-z0-9]+(?:-[a-z0-9]+)*", page["route"])):
			raise ContractError("Page routes must be / or a simple lowercase route")
		if page["route"] in routes:
			raise ContractError("Page routes must be unique")
		routes.add(page["route"])
		if type(page["guest_access"]) is not bool:
			raise ContractError("guest_access must be a boolean")
		layout = _list(page["layout"], 1, 20, "page layout")
		blocks = []
		for block in layout:
			kind = block.get("kind") if isinstance(block, Mapping) else None
			if kind == "heading":
				row = _object(block, {"kind", "text"})
				blocks.append({"kind": kind, "text": _text(row["text"], 160)})
			elif kind == "record_list":
				row = _object(block, {"kind", "binding"})
				if row["binding"] not in binding_ids:
					raise ContractError("Page list references an unknown data source")
				blocks.append(dict(row))
			elif kind == "action_button":
				row = _object(block, {"kind", "action"})
				if row["action"] not in action_ids:
					raise ContractError("Page button references an unknown typed action")
				blocks.append({"kind": kind, "action": row["action"]})
			elif kind == "page_header":
				blocks.append(_page_header(block, known_routes, action_ids))
			elif kind == "stat_cards":
				blocks.append(_stat_cards(block, binding_ids))
			elif kind == "data_table":
				blocks.append(_data_table(block, binding_rows, action_rows, known_routes))
			else:
				raise ContractError("Unsupported page component")
		_check_page_shape(blocks)
		if page["guest_access"] and any(
			block["kind"] in {"record_list", "action_button", "stat_cards", "data_table"}
			or (block["kind"] == "page_header" and "action" in block.get("primary_action", {}))
			for block in blocks
		):
			raise ContractError("Guest pages cannot contain book lending controls")
		# Store only validated component properties; arbitrary props/scripts are rejected.
		normal_pages.append({"id": _id(page["id"]), "title": _text(page["title"], 80), "route": page["route"], "guest_access": page["guest_access"], "layout": blocks})
	if "/" not in routes:
		raise ContractError("Include a home page at /")
	if len({p["title"].casefold() for p in normal_pages}) != len(normal_pages):
		raise ContractError("Page titles must be unique")
	normal_app = {"title": title, "slug": slug, "show_on_desktop": app["show_on_desktop"]}
	if navigation:
		normal_app["navigation"] = navigation
	return {"version": 2, "app": normal_app, "pages": sorted(normal_pages, key=lambda p: p["route"] != "/"), "bindings": normal_bindings, "actions": normal_actions}


def _page_header(block: Mapping, routes: set[str], action_ids: set[str]) -> dict[str, Any]:
	row = _object(block, {"kind", "title"}, {"subtitle", "primary_action"})
	result: dict[str, Any] = {"kind": "page_header", "title": _text(row["title"], 80)}
	if "subtitle" in row:
		result["subtitle"] = _text(row["subtitle"], 160)
	if "primary_action" in row:
		primary = row["primary_action"]
		if isinstance(primary, Mapping) and "action" in primary:
			primary = _object(primary, {"action"})
			if primary["action"] not in action_ids:
				raise ContractError("Page header action references an unknown typed action")
			result["primary_action"] = {"action": primary["action"]}
		else:
			primary = _object(primary, {"route", "label"})
			if primary["route"] not in routes:
				raise ContractError("Page header link must point at a page in this app")
			result["primary_action"] = {"route": primary["route"], "label": _text(primary["label"], 40)}
	return result


def _stat_cards(block: Mapping, binding_ids: set[str]) -> dict[str, Any]:
	row = _object(block, {"kind", "cards"})
	cards = []
	for card in _list(row["cards"], 1, _MAX_STAT_CARDS, "stat cards"):
		item = _object(card, {"label", "binding"}, {"tone"})
		if item["binding"] not in binding_ids:
			raise ContractError("Stat card references an unknown data source")
		tone = item.get("tone", "gray")
		if tone not in _TONES:
			raise ContractError("Stat card tone must be gray, blue, green, orange or red")
		if f"{item['binding']}_count" in binding_ids:
			raise ContractError("A data source ID collides with a generated stat count")
		cards.append({"label": _text(item["label"], 40), "binding": item["binding"], "tone": tone})
	return {"kind": "stat_cards", "cards": cards}


def _data_table(
	block: Mapping,
	bindings: dict[str, dict[str, Any]],
	actions: dict[str, dict[str, Any]],
	routes: set[str],
) -> dict[str, Any]:
	row = _object(block, {"kind", "binding", "columns"}, {"title", "row_action", "empty"})
	binding = bindings.get(row["binding"])
	if binding is None:
		raise ContractError("Table references an unknown data source")
	result: dict[str, Any] = {"kind": "data_table", "binding": binding["id"]}
	if "title" in row:
		result["title"] = _text(row["title"], 80)
	fields = _field_map(binding["doctype"])
	columns = []
	for column in _list(row["columns"], 1, _MAX_COLUMNS, "table columns"):
		item = _object(column, {"field", "label"}, {"kind", "route"})
		if item["field"] not in binding["fields"]:
			raise ContractError("Table column fields must be fields of the table's data source")
		kind = item.get("kind", "text")
		if kind not in _COLUMN_KINDS:
			raise ContractError("Table column kind must be text, date, badge or link")
		if kind == "date" and getattr(fields.get(item["field"]), "fieldtype", None) not in _DATE_FIELDTYPES:
			raise ContractError("Date columns must use a Date or Datetime field")
		if kind == "link":
			if item.get("route") not in routes:
				raise ContractError("Link columns need the route of a page in this app")
		elif "route" in item:
			raise ContractError("Only link columns take a route")
		normal = {"field": item["field"], "label": _text(item["label"], 40), "kind": kind}
		if kind == "link":
			normal["route"] = item["route"]
		columns.append(normal)
	if len({c["field"] for c in columns}) != len(columns):
		raise ContractError("Table columns must not repeat a field")
	result["columns"] = columns
	if "row_action" in row:
		action = actions.get(row["row_action"])
		if action is None or action["id"] not in _ROW_ACTIONS:
			raise ContractError("Table row action must be a declared return_book action")
		if action["doctype"] != binding["doctype"]:
			raise ContractError("Table row action must act on the table's data source DocType")
		result["row_action"] = action["id"]
	if "empty" in row:
		empty = _object(row["empty"], {"title"}, {"caption", "cta"})
		normal_empty = {"title": _text(empty["title"], 80)}
		if "caption" in empty:
			normal_empty["caption"] = _text(empty["caption"], 160)
		if "cta" in empty:
			if empty["cta"] not in actions:
				raise ContractError("Empty state button references an unknown typed action")
			normal_empty["cta"] = empty["cta"]
		result["empty"] = normal_empty
	return result


def _check_page_shape(blocks: list[dict[str, Any]]) -> None:
	headers = [i for i, block in enumerate(blocks) if block["kind"] == "page_header"]
	if len(headers) > 1:
		raise ContractError("A page can have at most one page header")
	if headers and headers[0] != 0:
		raise ContractError("The page header must be the first block on the page")
	if sum(block["kind"] == "stat_cards" for block in blocks) > 1:
		raise ContractError("A page can have at most one stat strip")
	if sum(block["kind"] == "data_table" for block in blocks) > 3:
		raise ContractError("A page can have at most three tables")
	if headers and "primary_action" in blocks[0] and any(block["kind"] == "action_button" for block in blocks):
		raise ContractError("A page can have only one primary action: use the header action or a button, not both")


def _binding(row: dict[str, Any]) -> dict[str, Any]:
	if row["kind"] != "document_list":
		raise ContractError("Only typed document list data sources are supported")
	if row["doctype"] not in _BOOK_DOCTYPES:
		raise ContractError("Book lending data sources must use Book, Borrower or Loan")
	doctype = _doctype(row["doctype"], "read")
	fields = _fields(doctype, row["fields"], require_read=True)
	filters = row["filters"]
	if not isinstance(filters, list) or len(filters) > 10:
		raise ContractError("Data source filters must be a list of at most 10 conditions")
	parsed = []
	for condition in filters:
		if not isinstance(condition, list) or len(condition) != 3:
			raise ContractError("Each data source filter must have a field, operator and value")
		field, operator, operand = condition
		if field not in _field_map(doctype) or operator not in _OPERATORS or not _typed_value(_field_map(doctype)[field], operator, operand):
			raise ContractError("Data source filter does not match an available field type")
		parsed.append([field, operator, operand])
	sort = _object(row["sort"], {"field", "order"})
	if sort["field"] not in _field_map(doctype) and sort["field"] not in _SYSTEM_FIELDS:
		raise ContractError("Data source sort field is unavailable")
	if sort["field"] not in _SYSTEM_FIELDS:
		_fields(doctype, [sort["field"]], require_read=True)
	if sort["order"] not in {"ASC", "DESC"}:
		raise ContractError("Data source sort order must be ASC or DESC")
	if type(row["limit"]) is not int or not 1 <= row["limit"] <= _MAX_ROWS:
		raise ContractError(f"Data source limit must be between 1 and {_MAX_ROWS}")
	return {"id": _id(row["id"]), "kind": "document_list", "doctype": doctype, "fields": fields, "filters": parsed, "sort": dict(sort), "limit": row["limit"]}


def _action(row: dict[str, Any]) -> dict[str, Any]:
	# These are domain commands, never caller-selected method or API names.
	kind = row["kind"]
	if kind not in {"issue_book", "return_book"} or row["doctype"] != "Loan" or row["id"] != kind:
		raise ContractError("Actions must use fixed lending action IDs: issue_book or return_book on Loan")
	doctype = _doctype("Loan", "write")
	fields = _fields(doctype, row["fields"], require_read=False)
	allowed = {"issue_book": {"book", "borrower", "issued_on", "due_date"}, "return_book": {"returned_on"}}[kind]
	if not fields or set(fields) - allowed or (kind == "issue_book" and set(fields) != allowed):
		raise ContractError("Book lending action contains unsupported Loan fields")
	return {"id": _id(row["id"]), "kind": kind, "doctype": "Loan", "fields": fields}


def _doctype(name: Any, permission: str):
	if not isinstance(name, str) or not name.strip() or not frappe.db.exists("DocType", name):
		raise ContractError(f"Data source DocType {name!r} is unavailable")
	if not frappe.has_permission(name, permission):
		raise ContractError(f"You do not have {permission} access to {name!r}")
	return name


def _field_map(doctype: str) -> dict[str, Any]:
	meta = frappe.get_meta(doctype)
	return {f.fieldname: f for f in meta.fields if f.fieldname and f.fieldtype not in {"Section Break", "Column Break", "Tab Break", "Table", "Table MultiSelect", "HTML", "Button", "Password", "Code", "Attach", "Attach Image"}}


def _fields(doctype: str, value: Any, *, require_read: bool) -> list[str]:
	if not isinstance(value, list) or not 1 <= len(value) <= 20 or len(set(value)) != len(value):
		raise ContractError("Fields must be a non-empty list without duplicates")
	available = _field_map(doctype)
	permitted = _permitted_fields(doctype) if require_read else set(available)
	for field in value:
		if not isinstance(field, str) or field not in available or field in _SYSTEM_FIELDS or (require_read and field not in permitted):
			raise ContractError(f"Field {field!r} is unavailable or not readable on {doctype}")
	return list(value)


def _permitted_fields(doctype: str) -> set[str]:
	from frappe.model import get_permitted_fields

	return set(get_permitted_fields(doctype))


def _typed_value(field: Any, operator: str, value: Any) -> bool:
	if operator in {"in", "not in"}:
		return isinstance(value, list) and 1 <= len(value) <= 20 and all(_typed_value(field, "=", item) for item in value)
	if field.fieldtype in {"Int", "Check"}:
		return type(value) is int and (field.fieldtype != "Check" or value in {0, 1})
	if field.fieldtype in {"Float", "Currency"}:
		return type(value) in {int, float} and abs(value) < 1e12
	if field.fieldtype in {"Date", "Datetime"}:
		return isinstance(value, str) and len(value) <= 32 and bool(re.fullmatch(r"[0-9T:+. -]+", value))
	return isinstance(value, str) and len(value) <= 160 and not any(c in value for c in "<>\x00")


def _unique_rows(value: Any, limit: int, name: str, required: set[str]) -> list[dict[str, Any]]:
	rows = _list(value, 0, limit, f"{name}s")
	result = [_object(row, required) for row in rows]
	ids = [_id(row["id"]) for row in result]
	if len(ids) != len(set(ids)):
		raise ContractError(f"{name} IDs must be unique")
	return result


def _object(value: Any, required: set[str], optional: set[str] | None = None) -> dict[str, Any]:
	if not isinstance(value, Mapping) or set(value) - required - (optional or set()) or required - set(value):
		raise ContractError(f"Expected exactly these fields: {', '.join(sorted(required))}")
	return dict(value)


def _list(value: Any, minimum: int, maximum: int, name: str) -> list[Any]:
	if not isinstance(value, list) or not minimum <= len(value) <= maximum:
		raise ContractError(f"{name} must contain between {minimum} and {maximum} items")
	return value


def _id(value: Any) -> str:
	if not isinstance(value, str) or not _ID.fullmatch(value):
		raise ContractError("IDs must use lowercase letters, numbers and underscores")
	return value


def _text(value: Any, maximum: int) -> str:
	if not isinstance(value, str) or not 1 <= len(value.strip()) <= maximum or any(c in value for c in "<>{}"):
		raise ContractError(f"Expected plain text of up to {maximum} characters")
	return value.strip()
