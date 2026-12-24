"""Validate the closed, typed Studio authoring contract v2."""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.studio_authoring import generic_actions, schema
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level
from huf.ai.deskai.studio_authoring.blocks._routes import is_record_route, shape, suggest_record_route
from huf.ai.deskai.studio_authoring.blocks._util import _id, _list, _object, _text
from huf.ai.deskai.studio_authoring.blocks.context import BlockValidationContext
from huf.ai.tools.doctype_guard import is_denylisted
from huf.ai.deskai.studio_authoring.patterns import expand_pattern

_SLUG = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
_OPERATORS = {"=", "!=", "in", "not in", ">", ">=", "<", "<=", "like"}
# Standard columns every DocType has; readable by anyone with read permission, so bindings may use them.
_STANDARD_COLUMNS = ("name", "owner", "creation", "modified")
_SYSTEM_FIELDS = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx"}
_MAX_PAGES = 8
_MAX_BINDINGS = 24
_MAX_ACTIONS = 12
_MAX_ROWS = 100
_NAVIGATION = {"sidebar", "header"}
_ROUTE_KEYS = re.compile(r"'(?:route|opens|back)': ")


def _observe_pattern(page) -> None:
	"""W19 shadow hook: queue a Jev comparison for the pattern the LLM picked. Never raises, never alters the plan."""
	try:
		from huf.ai.deskai.tools.pattern_choice import enabled, observe_llm_pick

		if enabled() and isinstance(page.get("pattern"), dict):
			observe_llm_pick(str(page.get("title") or ""), str(page.get("title") or ""), page["pattern"].get("name"))
	except Exception:  # noqa: BLE001
		pass


def title_stem(title: str) -> str:
	"""The name Studio derives from a page title (frappe.scrub); it must be unique in the app."""
	return title.replace(" ", "_").replace("-", "_").lower()


def check_page_titles(titles: Iterable[str]) -> None:
	"""Apply Studio's page title rules, so a reviewed plan cannot fail when its draft is saved."""
	seen: dict[str, str] = {}
	for title in titles:
		if title in {".", ".."} or "/" in title or "\\" in title:
			raise ContractError(f"Page title {title!r} cannot contain a slash or be only dots")
		stem = title_stem(title)
		if stem in seen:
			raise ContractError(f"Page titles must be unique: {seen[stem]!r} and {title!r} get the same name in Studio (case, spaces and hyphens do not count)")
		seen[stem] = title


def validate_typed_plan(value: Any, *, existing_app: bool = False) -> dict[str, Any]:
	"""Return a normalized plan after resolving every local reference and field.

	``existing_app``: the plan adds pages to a Studio app that already exists, so it needs no home page "/"
	(the caller has checked the app and its permissions; see existing_app.py).
	"""
	value = schema.normalize_plan(value)
	schema.check_plan(value)  # every structural problem at once, with paths and allowed values
	plan = _object(value, {"version", "app", "pages", "bindings", "actions"})
	if type(plan["version"]) is not int or plan["version"] != 2:
		raise ContractError("unsupported Studio plan version")
	app = _object(plan["app"], {"title", "slug"}, {"navigation"})
	navigation = app.get("navigation")
	if "navigation" in app and navigation not in _NAVIGATION:
		raise ContractError("navigation must be sidebar or header")
	title = _text(app["title"], 80)
	slug = app["slug"]
	if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
		raise ContractError("Use lowercase letters, numbers and hyphens for the app route")

	bindings = _unique_rows(plan["bindings"], _MAX_BINDINGS, "binding", {"id", "kind", "doctype", "fields", "filters", "sort", "limit"})
	normal_bindings = _each("bindings", bindings, _binding)
	binding_ids = {row["id"] for row in normal_bindings}
	actions = _unique_rows(plan["actions"], _MAX_ACTIONS, "action", {"id", "kind", "doctype"}, {"fields", *generic_actions._OPTIONAL})
	normal_actions = _each("actions", actions, _action)
	action_ids = {row["id"] for row in normal_actions}

	pages = _unique_rows(plan["pages"], _MAX_PAGES, "page", {"id", "title", "route", "guest_access"}, {"layout", "pattern"})
	binding_rows = {row["id"]: row for row in normal_bindings}
	action_rows = {row["id"]: row for row in normal_actions}
	known_routes, record_routes = _known_routes(pages, binding_rows, slug, existing_app)
	vctx = BlockValidationContext(binding_ids, binding_rows, action_ids, action_rows, known_routes, _field_map, record_routes)
	routes: set[str] = set()
	normal_pages, errors, first = [], [], None
	for index, page in enumerate(pages):
		try:
			normal_pages.append(_page(page, index, vctx, routes))
		except ContractError as exc:
			first = first or exc
			errors += exc.errors if isinstance(exc, SchemaError) else [f"pages[{index}]: {exc}"]
	if first is not None:
		raise first if len(errors) == 1 else SchemaError(errors)
	if "/" not in routes and not existing_app:
		raise ContractError("Include a home page at /")
	check_page_titles(p["title"] for p in normal_pages)
	normal_app = {"title": title, "slug": slug}
	if navigation:
		normal_app["navigation"] = navigation
	return {"version": 2, "app": normal_app, "pages": sorted(normal_pages, key=lambda p: p["route"] != "/"), "bindings": normal_bindings, "actions": normal_actions}


def _page(page: dict[str, Any], index: int, vctx: BlockValidationContext, routes: set[str]) -> dict[str, Any]:
	route = page["route"]
	record = is_record_route(route)
	if not record and (not isinstance(route, str) or not re.fullmatch(schema.STATIC_ROUTE, route)):
		hint = f"; for a record page use {suggest_record_route(route)!r}" if re.search(r"[:{<\[]", str(route)) else ""
		raise ContractError(f"Page route {route!r} is invalid; use / or one lowercase segment such as /open-loans (letters, digits, hyphens){hint}")
	if shape(route) in routes:
		raise ContractError("Page routes must be unique")
	routes.add(shape(route))
	if type(page["guest_access"]) is not bool:
		raise ContractError("guest_access must be a boolean")
	if ("layout" in page) == ("pattern" in page):
		raise ContractError("A page needs exactly one of layout or pattern")
	if "pattern" in page:
		_observe_pattern(page)
	layout = _list(expand_pattern(page["pattern"], vctx) if "pattern" in page else page["layout"], 1, 20, "page layout")
	blocks = _each(f"pages[{index}].layout", layout, lambda block: _block_module(block).validate(block, vctx))
	_check_page_shape(blocks)
	if record != any(block["kind"] == "record" for block in blocks):
		raise ContractError(
			f"Route {route!r} has a parameter, so the page needs a record block (archetype record)" if record
			else f"A record page needs a route that ends in one parameter, such as {suggest_record_route(route)!r}"
		)
	if page["guest_access"] and any(getattr(top_level(block["kind"]), "guest_blocked", lambda _b: True)(block) for block in blocks):
		raise ContractError("Guest pages cannot contain book lending controls")
	# Store only validated component properties; arbitrary props/scripts are rejected.
	return {"id": _id(page["id"]), "title": _text(page["title"], 80), "route": route, "guest_access": page["guest_access"], "layout": blocks}


def _known_routes(pages: list[dict], bindings: dict[str, dict], slug: str, existing_app: bool) -> tuple[set[str], dict[str, str | None]]:
	"""(routes a plain link may open, {record route: DocType}) of the plan and, when it adds to an app, of that app."""
	plain = {page["route"] for page in pages if isinstance(page["route"], str) and not is_record_route(page["route"])}
	records: dict[str, str | None] = {}
	if existing_app and any(_ROUTE_KEYS.search(str(page.get("layout") or page.get("pattern"))) for page in pages):
		from huf.ai.deskai.studio_authoring import existing_app as current

		plain_now, records = current.linkable_routes(slug)
		plain |= plain_now
	for page in pages:
		if is_record_route(page["route"]):
			records[page["route"]] = (bindings.get(_record_binding(page)) or {}).get("doctype")
	return plain, records


def _record_binding(page: dict) -> Any:
	pattern = page.get("pattern")
	if isinstance(pattern, Mapping):
		return pattern["slots"].get("binding") if pattern.get("name") == "record" else None
	return next((b.get("binding") for b in page.get("layout") or [] if isinstance(b, Mapping) and b.get("kind") == "record"), None)


def _block_module(block: Any):
	module = top_level(block.get("kind") if isinstance(block, Mapping) else None)
	if module is None:
		kind = block.get("kind") if isinstance(block, Mapping) else None
		valid = ", ".join(sorted(k for k in REGISTRY if top_level(k)))
		got = f" {kind!r}" if kind is not None else " (the block key is 'kind', never 'type')"
		raise ContractError(f"Unsupported page component{got}; use one of: {valid}")
	return module


def _each(path: str, rows: list, validate) -> list:
	"""Validate every row, then raise all failures together, each prefixed with its path."""
	out, errors = [], []
	for index, row in enumerate(rows):
		try:
			out.append(validate(row))
		except SchemaError:
			raise
		except ContractError as exc:
			errors.append(f"{path}[{index}]: {exc}")
	if errors:
		raise SchemaError(errors)
	return out


def _check_page_shape(blocks: list[dict[str, Any]]) -> None:
	for module in REGISTRY.values():
		check = getattr(module, "check_page", None)
		if check:
			check(blocks)


def _binding(row: dict[str, Any]) -> dict[str, Any]:
	if row["kind"] != "document_list":
		raise ContractError("Only typed document list data sources are supported")
	if not isinstance(row["doctype"], str) or is_denylisted(row["doctype"], read_only=True):
		raise ContractError(f"Data source DocType {row['doctype']!r} is unavailable")
	doctype = _doctype(row["doctype"], "read")
	if getattr(frappe.get_meta(doctype), "istable", 0):
		raise ContractError("Data sources cannot use child tables")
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
			raise ContractError(
				f"Data source filter {condition!r} does not match the field type; field must be one of: {', '.join(sorted(_field_map(doctype)))}; "
				f"operator one of: {', '.join(sorted(_OPERATORS))}; the value must fit the field type"
			)
		parsed.append([field, operator, operand])
	sort = _object(row["sort"], {"field", "order"})
	if sort["field"] not in _field_map(doctype) and sort["field"] not in _SYSTEM_FIELDS:
		raise ContractError(f"Data source sort field {sort['field']!r} is unavailable; use one of: {', '.join(sorted(set(_field_map(doctype)) | set(_SYSTEM_FIELDS)))}")
	if sort["field"] not in _SYSTEM_FIELDS:
		_fields(doctype, [sort["field"]], require_read=True)
	if sort["order"] not in {"ASC", "DESC"}:
		raise ContractError("Data source sort order must be ASC or DESC")
	if type(row["limit"]) is not int or not 1 <= row["limit"] <= _MAX_ROWS:
		raise ContractError(f"Data source limit must be between 1 and {_MAX_ROWS}")
	return {"id": _id(row["id"]), "kind": "document_list", "doctype": doctype, "fields": fields, "filters": parsed, "sort": dict(sort), "limit": row["limit"]}


PRESET_FIELDS = {"issue_book": ["book", "borrower", "issued_on", "due_date"], "return_book": ["returned_on"]}


def _action(row: dict[str, Any]) -> dict[str, Any]:
	# These are domain commands, never caller-selected method or API names.
	kind = row["kind"]
	if kind in generic_actions.GENERIC_KINDS:
		doctype = _doctype(row["doctype"], "create" if kind == "create_doc" else "write")
		return generic_actions.normalize(row, doctype, _field_map(doctype), _permitted_fields(doctype), _typed_value)
	if kind not in {"issue_book", "return_book"}:
		raise ContractError(f"Unknown action kind {kind!r}; use create_doc, set_field, transition, or the lending presets issue_book / return_book (id and kind both equal the preset name, doctype Loan)")
	if row["doctype"] != "Loan" or row["id"] != kind:
		raise ContractError(f"The {kind} preset needs id {kind!r}, kind {kind!r} and doctype 'Loan'")
	doctype = _doctype("Loan", "write")
	fixed = PRESET_FIELDS[kind]
	supplied = row.get("fields")
	if supplied is not None:
		if not isinstance(supplied, list) or any(not isinstance(f, str) for f in supplied) or set(supplied) - set(fixed):
			raise ContractError(f"The {kind} preset has fixed fields {fixed}; omit fields or use exactly those")
	# The preset's field set is fixed server side, so a partial or reordered list is normalized, never trusted.
	_fields(doctype, list(fixed), require_read=False)
	return {"id": _id(row["id"]), "kind": kind, "doctype": "Loan", "fields": list(fixed)}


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
	standard = set(_STANDARD_COLUMNS) if require_read else set()
	for field in value:
		if isinstance(field, str) and field in standard:
			continue
		if not isinstance(field, str) or field not in available or field in _SYSTEM_FIELDS or (require_read and field not in permitted):
			valid = sorted((permitted & set(available)) - _SYSTEM_FIELDS) + sorted(standard)
			raise ContractError(f"field {field!r} is unavailable or not readable on {doctype}; available: {', '.join(valid)}")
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
	return isinstance(value, str) and len(value) <= 160 and "{{" not in value and not any(c in value for c in "<>\x00")


def _unique_rows(value: Any, limit: int, name: str, required: set[str], optional: set[str] | None = None) -> list[dict[str, Any]]:
	rows = _list(value, 0, limit, f"{name}s")
	result = [_object(row, required, optional) for row in rows]
	ids = [_id(row["id"]) for row in result]
	if len(ids) != len(set(ids)):
		raise ContractError(f"{name} IDs must be unique")
	return result

