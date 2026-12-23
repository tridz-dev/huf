"""Machine-readable JSON Schema and structural check for the Studio v2 plan.

The schema is generated from the live registries (blocks, patterns, generic action kinds), so adding a block
or pattern changes the published schema with no edit here. ``check_plan`` walks a plan against the same
definitions and reports every structural problem at once with its path, the given value and the allowed values.

The published schema is deliberately flat (no oneOf/$ref/const/patternProperties) because Gemini function
calling rejects those; per-kind block requirements are listed in compact prose on the layout item instead and
enforced by ``check_plan``.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.schema_check import Checker, SchemaError, export, suggest, type_ok
from huf.ai.deskai.studio_authoring import generic_actions
from huf.ai.deskai.studio_authoring.blocks import REGISTRY, top_level
from huf.ai.deskai.studio_authoring.blocks._routes import RECORD_ROUTE, STATIC_ROUTE
from huf.ai.deskai.studio_authoring.blocks._util import _ID, array, enum, obj, string
from huf.ai.deskai.studio_authoring.patterns import REGISTRY as PATTERNS
from huf.ai.deskai.studio_authoring.patterns._slots import SLOT_SCHEMA

SLUG = r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*"
ROUTE = f"{STATIC_ROUTE}|{RECORD_ROUTE}"
OPERATORS = ["=", "!=", "in", "not in", ">", ">=", "<", "<=", "like"]
ID = {**string(None, "lowercase letters, digits and underscores, e.g. open_loans"), "pattern": _ID.pattern}
_SCALAR_TYPES = ["string", "integer", "number", "boolean"]


def _kinds() -> list[str]:
	return [k for k in REGISTRY if top_level(k) is not None]


def _flat_block() -> dict[str, Any]:
	"""One flat object holding every property any layout block may use; kind-specific rules go in the prose."""
	props: dict[str, Any] = {}
	lines = []
	for kind in _kinds():
		spec = copy.deepcopy(REGISTRY[kind].SPEC)
		for name, sub in spec["properties"].items():
			if name == "kind":
				continue
			props[name] = _merge(props[name], sub) if name in props else sub
		required = [r for r in spec.get("required", []) if r != "kind"]
		optional = [p for p in spec["properties"] if p != "kind" and p not in required]
		lines.append(f"{kind}: needs {', '.join(required)}" + (f"; may add {', '.join(optional)}" if optional else ""))
	props["kind"] = enum(_kinds(), "Block type. Use 'kind', never 'type'.")
	desc = "Block. Keys by kind: " + " | ".join(lines)
	return {"type": "object", "properties": {"kind": props.pop("kind"), **props}, "required": ["kind"], "description": desc, "x-hook": "block"}


def _merge(a: dict, b: dict) -> dict:
	if a == b:
		return a
	if a.get("type") == b.get("type") == "array":
		return {"type": "array", "items": {"type": "object"}, "description": "search: [one fieldname]; detail_panel and record: [{field,label,kind?}]; tabs: tab objects; stat_cards: card objects"}
	if a.get("type") == b.get("type") == "object":
		return {"type": "object", "description": "see the block kind"}
	if a.get("type") == b.get("type") == "string":
		out = {"type": "string"}
		if a.get("description") or b.get("description"):
			out["description"] = a.get("description") or b.get("description")
		return out
	return {"type": "string"}


def _slots_schema() -> dict[str, Any]:
	props = {}
	lines = []
	for name, module in PATTERNS.items():
		for slot in module.REQUIRED | module.OPTIONAL:
			if slot not in SLOT_SCHEMA:
				raise KeyError(f"pattern {name} slot {slot!r} has no entry in SLOT_SCHEMA")
			props[slot] = SLOT_SCHEMA[slot]
		lines.append(f"{name}: needs {', '.join(sorted(module.REQUIRED))}; may add {', '.join(sorted(module.OPTIONAL)) or 'nothing'}")
	return {"type": "object", "properties": dict(sorted(props.items())), "description": "Slots by pattern: " + " | ".join(lines), "x-hook": "slots"}


def _filter_triple() -> dict[str, Any]:
	return {
		"type": "array",
		"minItems": 3,
		"maxItems": 3,
		"items": {"type": "string"},
		"description": "[fieldname, operator, value]; value is a JSON number for Int/Check fields, a list for in/not in",
		"x-hook": "triple",
	}


def plan_schema() -> dict[str, Any]:
	"""Internal schema, including ``x-`` hints. ``published_plan_schema`` is the provider-safe form."""
	from huf.ai.deskai.studio_authoring import validator as v

	generic = sorted(generic_actions.GENERIC_KINDS | {"issue_book", "return_book"})
	binding = obj(
		{
			"id": ID,
			"kind": enum(["document_list"]),
			"doctype": string(None, "an existing readable DocType"),
			"fields": array(string(), 1, 20),
			"filters": {**array(_filter_triple(), 0, 10), "description": "Default []. Triples [field, operator, value]; operators: " + ", ".join(OPERATORS)},
			"sort": obj({"field": string(), "order": enum(["ASC", "DESC"])}, ["field", "order"], "Default {field: modified, order: DESC}"),
			"limit": {"type": "integer", "minimum": 1, "maximum": v._MAX_ROWS, "description": "Default 20"},
		},
		["id", "kind", "doctype", "fields"],
	)
	action = obj(
		{
			"id": ID,
			"kind": enum(generic, "create_doc | set_field | transition (issue_book/return_book are fixed lending presets)"),
			"doctype": string(),
			"fields": array(string(), 0, 20, "create_doc: fields shown in the form (required, 1-20). issue_book/return_book: omit; their fields are fixed"),
			"field": string(None, "set_field/transition: the field changed"),
			"value": {**string(None, "set_field: the new value"), "x-accepts": _SCALAR_TYPES},
			"to": string(None, "transition: target option"),
			"from": array(string(), 0, 10, "set_field/transition: allowed current values"),
			"defaults": {"type": "object", "description": "create_doc: {fieldname: value} prefilled"},
			"label": string(40),
		},
		["id", "kind", "doctype"],
	)
	page = obj(
		{
			"id": ID,
			"title": string(80),
			"route": {**string(None, "'/' for home, else /lowercase-words; a record page ends in one parameter: /customers/:customer"), "pattern": f"^({ROUTE})$"},
			"guest_access": {"type": "boolean", "description": "Default false"},
			"layout": {**array({**_flat_block()}, 1, 20), "description": "Blocks in order. Give exactly one of layout or pattern."},
			"pattern": obj(
				{"name": enum(sorted(PATTERNS)), "slots": _slots_schema()},
				["name", "slots"],
				"Generic page pattern; expands to blocks. Use instead of layout.",
			),
		},
		["id", "title", "route"],
	)
	app = obj(
		{
			"title": string(80),
			"slug": {**string(None, "lowercase-with-hyphens"), "pattern": f"^{SLUG}$"},
			"navigation": enum(sorted(v._NAVIGATION)),
		},
		["title", "slug"],
	)
	return obj(
		{
			"version": {"type": "integer", "minimum": 2, "maximum": 2, "description": "Always 2"},
			"app": app,
			"pages": array(page, 1, v._MAX_PAGES, "Include the home page with route '/'."),
			"bindings": array(binding, 0, v._MAX_BINDINGS, "Permission-checked document lists that blocks reference by id."),
			"actions": array(action, 0, v._MAX_ACTIONS, "Typed actions that buttons and row actions reference by id."),
		},
		["version", "app", "pages", "bindings", "actions"],
		"Studio v2 app plan. Unknown keys are rejected.",
	)


def published_plan_schema() -> dict[str, Any]:
	return export(plan_schema())


# --------------------------------------------------------------------------- normalization
def normalize_plan(value: Any) -> Any:
	"""Accept harmless alternate spellings; never guesses meaning (no key renames)."""
	if not isinstance(value, Mapping):
		return value
	plan = copy.deepcopy(dict(value))
	app = plan.get("app")
	if isinstance(app, dict):
		app.pop("show_on_desktop", None)  # older plans; Huf always creates the app off the desktop
	for row in plan.get("bindings") if isinstance(plan.get("bindings"), list) else []:
		if isinstance(row, dict):
			_normalize_binding(row)
	for row in plan.get("pages") if isinstance(plan.get("pages"), list) else []:
		if isinstance(row, dict):
			row.setdefault("guest_access", False)
	return plan


def filters_to_triples(filters: Any) -> Any:
	"""{field: value} / {field: [op, value]} become [field, op, value] triples; anything else is left alone."""
	if not isinstance(filters, dict):
		return filters
	out = []
	for field, operand in filters.items():
		if isinstance(operand, list) and len(operand) == 2 and isinstance(operand[0], str):
			out.append([field, operand[0], operand[1]])
		elif isinstance(operand, list):
			out.append([field, "in", operand])
		else:
			out.append([field, "=", operand])
	return out


def _normalize_binding(row: dict) -> None:
	row["filters"] = filters_to_triples(row["filters"]) if "filters" in row else []
	sort = row.get("sort", {"field": "modified", "order": "DESC"})
	if isinstance(sort, str) and sort.split():
		parts = sort.replace("-", " -", 1).split() if sort.startswith("-") else sort.split()
		field = parts[0].lstrip("-")
		order = "DESC" if parts[0].startswith("-") else (parts[1] if len(parts) > 1 else "ASC")
		sort = {"field": field, "order": order}
	if isinstance(sort, dict) and isinstance(sort.get("order"), str) and sort["order"].upper() in {"ASC", "DESC"}:
		sort = {**sort, "order": sort["order"].upper()}
	row["sort"] = sort
	limit = row.get("limit", 20)
	if isinstance(limit, str) and limit.strip().isascii() and limit.strip().isdecimal():
		limit = int(limit)
	row["limit"] = limit


# --------------------------------------------------------------------------- structural check
def check_plan(value: Any) -> None:
	"""Raise SchemaError listing every structural problem in ``value`` (already normalized)."""
	checker = Checker({"block": _check_block, "nested_block": lambda v, p, c: _check_block(v, p, c, nested=True), "slots": _check_slots, "triple": _check_triple})
	schema = plan_schema()
	checker.check(value, schema)
	_check_references(value, checker)
	if checker.errors:
		raise SchemaError(checker.errors)


def _check_block(value: Any, path: str, checker: Checker, nested: bool = False) -> None:
	if not isinstance(value, Mapping):
		checker.add(path, f"expected object, got {type(value).__name__}")
		return
	kind = value.get("kind")
	module = top_level(kind) if isinstance(kind, str) else None
	if module is None:
		if "kind" not in value:
			if "type" in value:
				checker.add(path, f"unknown key 'type'; did you mean 'kind'? (given type={value['type']!r}); allowed kinds: {', '.join(_kinds())}")
			else:
				checker.add(path, f"missing required key 'kind'; allowed kinds: {', '.join(_kinds())}")
		else:
			close = suggest(str(kind), _kinds()) if isinstance(kind, str) else ""
			checker.add(f"{path}.kind", f"got {kind!r}{close}; allowed: {', '.join(_kinds())}")
		return
	if nested and kind in {"tabs", "page_header"}:
		checker.add(f"{path}.kind", f"{kind!r} cannot be nested in tabs")
	checker.check(value, REGISTRY[kind].SPEC, path)


def _check_slots(value: Any, path: str, checker: Checker) -> None:
	# Pattern name is a sibling of slots; _check_pattern passes the matching spec, this is the fallback.
	checker.check(value, {"type": "object"}, path)


def _check_triple(value: Any, path: str, checker: Checker) -> None:
	if not isinstance(value, list) or len(value) != 3:
		checker.add(path, f"expected [fieldname, operator, value], got {value!r}")
		return
	field, operator, operand = value
	if not isinstance(field, str):
		checker.add(f"{path}[0]", f"field must be a fieldname string, got {field!r}")
	if operator not in OPERATORS:
		checker.add(f"{path}[1]", f"got {operator!r}; allowed: {', '.join(OPERATORS)}")
	elif operator in {"in", "not in"} and not isinstance(operand, list):
		checker.add(f"{path}[2]", f"operator {operator!r} needs a list value, got {operand!r}")
	elif operator not in {"in", "not in"} and not (operand is None or type_ok(operand, "string") or type_ok(operand, "number") or type_ok(operand, "boolean")):
		checker.add(f"{path}[2]", f"value must be a scalar, got {operand!r}")


def _check_references(value: Any, checker: Checker) -> None:
	"""Layout/pattern exclusivity and per-pattern slots, which the generic walk cannot express."""
	pages = value.get("pages") if isinstance(value, Mapping) else None
	for index, page in enumerate(pages if isinstance(pages, list) else []):
		if not isinstance(page, Mapping):
			continue
		path = f"pages[{index}]"
		if ("layout" in page) == ("pattern" in page):
			checker.add(path, "give exactly one of 'layout' or 'pattern'")
		pattern = page.get("pattern")
		if isinstance(pattern, Mapping) and pattern.get("name") in PATTERNS and isinstance(pattern.get("slots"), Mapping):
			module = PATTERNS[pattern["name"]]
			props = {name: SLOT_SCHEMA[name] for name in module.REQUIRED | module.OPTIONAL if name in SLOT_SCHEMA}
			spec = {"type": "object", "properties": props, "required": sorted(module.REQUIRED)}
			checker.check(pattern["slots"], spec, f"{path}.pattern.slots")
