"""Archetype compiler: a small parameter JSON becomes a typed Studio plan v2, in code, with no model tokens.

    {"app": "existing-slug" | "new:<title>", "archetype": "work_queue", "route": "/open-loans",
     "title": "Open loans", "doctype": "Loan", "fields": ["book", "borrower", "due_date", "status"],
     "filters": [["status", "=", "Open"]], "group_by": "status",
     "primary_action": {"kind": "set_field", "field": "status", "to": "Returned"}}

``build_plan`` is pure: DocType metadata arrives through the ``fields_of`` callable, so the core runs and is
tested without a bench. The returned dict is a raw v2 plan; the caller still runs ``validate_typed_plan`` on it,
which owns permissions, filter typing and action rules. Fields may be given as fieldnames or labels and are
resolved (case, punctuation and near-miss spelling) against ``fields_of``; an unknown field raises one error that
names the valid fields.

A new app gets its page at "/" (a plan needs a home page); ``route`` is used when adding to an existing app.
A ``record`` page has a route with one parameter ("/customers/:customer") and is opened from a list by ``opens``.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.studio_authoring.blocks._routes import STATIC_ROUTE, is_record_route
from huf.ai.deskai.studio_authoring.blocks._util import sentence_case
from huf.ai.deskai.studio_authoring.params import record as _record_params

# Friendly names accepted for the layout patterns (the code constant the plan describes).
ALIASES = {
	"list": "work_queue",
	"form": "entry",
	"dashboard": "overview",
	"kanban": "board",
	"calendar": "schedule",
	"master-detail": "browse_detail",
	"detail": "record",
}
ARCHETYPES = ("work_queue", "browse_detail", "overview", "board", "schedule", "entry", "record")

REQUIRED = {"app", "archetype", "title", "doctype", "fields"}
OPTIONAL = {"route", "filters", "group_by", "primary_action", "date_field", "title_field", "search_field", "app_title", "sort", "limit", "opens", "load_more", "filter_field", "back", "related"}
LIST_PAGES = ("work_queue", "browse_detail", "entry")  # pages whose main content is one table
MAX_LIMIT = 100
ACTION_KINDS = ("create_doc", "set_field", "transition")
OPERATORS = ("=", "!=", "in", "not in", ">", ">=", "<", "<=", "like")
STANDARD = {"name": ("ID", "Data"), "creation": ("Created", "Datetime"), "modified": ("Modified", "Datetime")}
MAX_COLUMNS = 6
MAX_STATS = 3
TONES = ("blue", "gray", "green")
DATE_TYPES = {"Date", "Datetime"}
TEXT_TYPES = {"Data", "Small Text", "Link", "Select", "Dynamic Link"}
FieldsOf = Callable[[str], Mapping[str, Any]]


def _get(info: Any, key: str, default: Any = "") -> Any:
	value = info.get(key, default) if isinstance(info, Mapping) else getattr(info, key, default)
	return default if value is None else value


def _norm(text: Any) -> str:
	return re.sub(r"[^a-z0-9]+", "_", str(text).casefold()).strip("_")


def slugify(text: str, joiner: str = "-") -> str:
	slug = re.sub(r"[^a-z0-9]+", joiner, str(text).casefold()).strip(joiner)
	return slug if slug and slug[0].isalpha() else f"x{joiner}{slug}".strip(joiner)


class Fields:
	"""Resolver over one DocType's field metadata (permission-aware: pass only what the user may read)."""

	def __init__(self, doctype: str, fields: Mapping[str, Any]):
		self.doctype = doctype
		self.map = {name: info for name, info in fields.items()}
		for name, (label, ftype) in STANDARD.items():
			self.map.setdefault(name, {"label": label, "fieldtype": ftype})

	def label(self, name: str) -> str:
		return str(_get(self.map[name], "label") or name.replace("_", " "))

	def type(self, name: str) -> str:
		return str(_get(self.map[name], "fieldtype"))

	def options(self, name: str) -> list[str]:
		return [o.strip() for o in str(_get(self.map[name], "options")).split("\n") if o.strip()]

	def valid(self) -> str:
		return ", ".join(f"{n} ({self.label(n)})" for n in self.map)

	def resolve(self, token: Any) -> str | None:
		if not isinstance(token, str) or not token.strip():
			return None
		token = token.strip()
		if token in self.map:
			return token
		keys: dict[str, set[str]] = {}
		for name in self.map:
			for form in (name.casefold(), _norm(name), self.label(name).casefold(), _norm(self.label(name))):
				keys.setdefault(form, set()).add(name)
		for form in (token.casefold(), _norm(token)):
			if len(keys.get(form, ())) == 1:
				return next(iter(keys[form]))
		close = difflib.get_close_matches(_norm(token), [k for k in keys if k == _norm(k)], n=3, cutoff=0.78)
		hits = {n for c in close for n in keys[c]}
		return next(iter(hits)) if len(hits) == 1 else None

	def hint(self, token: Any) -> str:
		close = difflib.get_close_matches(_norm(token), [_norm(n) for n in self.map] + [_norm(self.label(n)) for n in self.map], n=1, cutoff=0.5) if isinstance(token, str) else []
		for name in self.map:
			if close and close[0] in {_norm(name), _norm(self.label(name))}:
				return f" Did you mean {name!r}?"
		return ""


def _params(value: Any, errors: list[str]) -> dict[str, Any]:
	if not isinstance(value, Mapping):
		raise ContractError("Studio page parameters must be an object")
	unknown = sorted(set(value) - REQUIRED - OPTIONAL)
	missing = sorted(REQUIRED - set(value))
	if unknown:
		errors.append(f"Unknown parameter(s) {', '.join(map(repr, unknown))}; allowed: {', '.join(sorted(REQUIRED | OPTIONAL))}")
	if missing:
		errors.append(f"Missing required parameter(s): {', '.join(missing)}")
	return dict(value)


def build_plan(params: Any, fields_of: FieldsOf, *, app_title: str | None = None) -> dict[str, Any]:
	"""Compile the parameter JSON to a raw v2 plan. Raises SchemaError listing every problem with the valid values."""
	errors: list[str] = []
	p = _params(params, errors)
	archetype = ALIASES.get(p.get("archetype"), p.get("archetype"))
	if "archetype" in p and archetype not in ARCHETYPES:
		errors.append(f"archetype {p['archetype']!r} is unknown; use one of: {', '.join(ARCHETYPES)} (or aliases {', '.join(ALIASES)})")
	for key in ("title", "doctype", "app"):
		if key in p and (not isinstance(p[key], str) or not p[key].strip()):
			errors.append(f"{key} must be non-empty text")
	if errors:
		raise SchemaError(errors)
	app = _app(p["app"], p.get("app_title") or app_title, errors)
	doctype = p["doctype"].strip()
	meta = Fields(doctype, fields_of(doctype))
	fields = _fields(p["fields"], meta, "fields", errors)
	one = {key: _one(p[key], meta, key, errors) for key in ("group_by", "date_field", "title_field", "search_field", "filter_field") if key in p}
	filters = _filters(p.get("filters", []), meta, errors)
	if errors:
		raise SchemaError(errors)
	title = sentence_case(p["title"].strip())[:80]
	if archetype == "record":
		page_route = _record_params.record_route(p.get("route"), errors)
		if app["new"]:
			errors.append("a new app needs its list page first; send {app, pages: [list page, record page]} and give the list page opens")
	else:
		page_route = "/" if app["new"] else _route(p.get("route"), title, errors)
		_list_options(p, archetype, one, meta, errors)
	build = _BUILDERS[archetype]
	ctx = _Build(meta, fields, filters, one, p, title, errors)
	ctx.fields_of = fields_of
	slots, extra_bindings, actions = build(ctx)
	# Fields the page needs but does not list as columns still have to be loaded.
	extra = [f for f in (one.get("filter_field"), one.get("title_field") if archetype == "record" else None) if f and f not in fields]
	items = ctx.binding("items", [*fields, *extra], filters, ctx.sort(archetype)) if not errors else None
	if errors:
		raise SchemaError(errors)
	bindings = [items, *extra_bindings]
	page = {"id": "home" if page_route == "/" else slugify(page_route[1:], "_"), "title": title, "route": page_route, "guest_access": False, "pattern": {"name": archetype, "slots": slots}}
	plan_app = {"title": app["title"], "slug": app["slug"], "navigation": "sidebar"}
	return {"version": 2, "app": plan_app, "pages": [page], "bindings": bindings, "actions": actions}


def _app(value: str, title: str | None, errors: list[str]) -> dict[str, Any]:
	value = value.strip()
	if value.startswith("new:"):
		name = value[4:].strip()
		if not name:
			errors.append("app 'new:<title>' needs a title after 'new:'")
			name = "App"
		return {"new": True, "title": sentence_case(name)[:80], "slug": slugify(name)}
	if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", value):
		errors.append("app must be an existing app slug (lowercase letters, numbers, hyphens) or 'new:<title>'")
	return {"new": False, "title": (title or value.replace("-", " ").title())[:80], "slug": value}


def _route(value: Any, title: str, errors: list[str]) -> str:
	route = value if isinstance(value, str) and value else "/" + slugify(title)
	if is_record_route(route):
		errors.append(f"route {route!r} has a parameter; use archetype record for the page of one record")
	elif not re.fullmatch(STATIC_ROUTE, route):
		errors.append(f"route {route!r} must be a slash followed by lowercase words joined by hyphens, e.g. /open-loans")
	return route


def _list_options(p: dict, archetype: str, one: dict, meta: Fields, errors: list[str]) -> None:
	"""opens, load_more and filter_field, checked where the page has a table that can use them."""
	for key in ("back", "related"):
		if key in p:
			errors.append(f"{key} is only for archetype record")
	unused = [key for key in ("opens", "load_more") if key in p] if archetype not in LIST_PAGES else []
	if "filter_field" in p and archetype not in ("work_queue", "browse_detail", "board"):
		unused.append("filter_field")
	if unused:
		errors.append(f"{', '.join(unused)} cannot be used with archetype {archetype}; use one of: {', '.join(LIST_PAGES)}")
	if "load_more" in p and type(p["load_more"]) is not bool:
		errors.append("load_more must be true or false")
	if one.get("filter_field") and meta.type(one["filter_field"]) != "Select":
		selects = ", ".join(f for f in meta.map if meta.type(f) == "Select") or "none"
		errors.append(f"filter_field {one['filter_field']!r} must be a Select field; Select fields: {selects}")


def _fields(value: Any, meta: Fields, name: str, errors: list[str]) -> list[str]:
	if not isinstance(value, list) or not 1 <= len(value) <= 20:
		errors.append(f"{name} must be a list of 1 to 20 field names")
		return []
	out: list[str] = []
	for index, token in enumerate(value):
		resolved = meta.resolve(token)
		if resolved is None:
			errors.append(f"{name}[{index}]: unknown field {token!r} on {meta.doctype}.{meta.hint(token)} Valid fields: {meta.valid()}")
		elif resolved not in out:
			out.append(resolved)
	return out


def _one(value: Any, meta: Fields, name: str, errors: list[str]) -> str | None:
	resolved = meta.resolve(value)
	if resolved is None:
		errors.append(f"{name}: unknown field {value!r} on {meta.doctype}.{meta.hint(value)} Valid fields: {meta.valid()}")
	return resolved


def _filters(value: Any, meta: Fields, errors: list[str]) -> list[list[Any]]:
	if isinstance(value, Mapping):
		value = [[k, "in", v] if isinstance(v, list) else [k, "=", v] for k, v in value.items()]
	if not isinstance(value, list) or len(value) > 10:
		errors.append("filters must be a list of at most 10 [field, operator, value] triples")
		return []
	out = []
	for index, item in enumerate(value):
		if not isinstance(item, (list, tuple)) or len(item) != 3:
			errors.append(f"filters[{index}] must be [field, operator, value]")
			continue
		token, op, operand = item
		field = meta.resolve(token)
		if field is None:
			errors.append(f"filters[{index}]: unknown field {token!r} on {meta.doctype}.{meta.hint(token)} Valid fields: {meta.valid()}")
			continue
		if op not in OPERATORS:
			errors.append(f"filters[{index}]: operator {op!r} is not supported; use one of: {', '.join(OPERATORS)}")
			continue
		if meta.type(field) == "Select" and op in {"=", "!="} and isinstance(operand, str) and meta.options(field) and operand not in meta.options(field):
			match = next((o for o in meta.options(field) if o.casefold() == operand.casefold()), None)
			if match is None:
				errors.append(f"filters[{index}]: {operand!r} is not an option of {field}; options: {', '.join(meta.options(field))}")
				continue
			operand = match
		if meta.type(field) == "Check" and isinstance(operand, bool):
			operand = int(operand)
		out.append([field, op, operand])
	return out


class _Build:
	"""Shared state and helpers for the per-archetype builders."""

	def __init__(self, meta: Fields, fields: list[str], filters: list, one: dict, params: dict, title: str, errors: list[str]):
		self.meta, self.fields, self.filters, self.one, self.params, self.title, self.errors = meta, fields, filters, one, params, title, errors
		self.actions: list[dict[str, Any]] = []
		self.bindings: list[dict[str, Any]] = []

	def sort(self, archetype: str) -> dict[str, str]:
		sort = self.params.get("sort")
		if isinstance(sort, Mapping) and set(sort) == {"field", "order"}:
			field = self.meta.resolve(sort["field"])
			if field is None:
				self.errors.append(f"sort: unknown field {sort['field']!r} on {self.meta.doctype}. Valid fields: {self.meta.valid()}")
			elif sort["order"] in {"ASC", "DESC"}:
				return {"field": field, "order": sort["order"]}
		elif "sort" in self.params:
			self.errors.append("sort must be {field, order} with order ASC or DESC")
		if archetype == "schedule":
			return {"field": self.one["date_field"], "order": "ASC"}
		return {"field": "modified", "order": "DESC"}

	def binding(self, bid: str, fields: list[str], filters: list, sort: dict) -> dict[str, Any]:
		limit = self.params.get("limit", 30)
		if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
			self.errors.append(f"limit must be a whole number from 1 to {MAX_LIMIT}")
			limit = 30
		return {"id": bid, "kind": "document_list", "doctype": self.meta.doctype, "fields": list(fields), "filters": [list(f) for f in filters], "sort": sort, "limit": limit}

	def sub(self, doctype: Any, params: Mapping, title: str, errors: list[str]) -> _Build:
		"""The same helpers over another DocType, for a related list."""
		meta = Fields(str(doctype), self.fields_of(doctype))
		fields = _fields(params["fields"], meta, "fields", errors)
		return _Build(meta, fields, _filters(params.get("filters", []), meta, errors), {}, {"limit": _record_params.RELATED_LIMIT, **params}, title, errors)

	def list_slots(self, slots: dict[str, Any]) -> dict[str, Any]:
		"""Add what the caller asked of the page's table."""
		if "opens" in self.params:
			slots["opens"] = self.params["opens"]
		if self.params.get("load_more"):
			slots["load_more"] = True
		if self.one.get("filter_field"):
			slots["filter_field"] = self.one["filter_field"]
		return slots

	def of_type(self, types: set[str], exclude: tuple[str, ...] = ()) -> str | None:
		return next((f for f in self.fields if self.meta.type(f) in types and f not in exclude and f not in STANDARD), None)

	def columns(self) -> list[dict[str, str]]:
		cols = []
		for field in [f for f in self.fields if f != "name"][:MAX_COLUMNS] or self.fields[:MAX_COLUMNS]:
			col = {"field": field, "label": sentence_case(self.meta.label(field))[:40]}
			ftype = self.meta.type(field)
			if ftype in DATE_TYPES:
				col["kind"] = "date"
			elif ftype == "Select":
				col["kind"] = "badge"
			cols.append(col)
		return cols

	def stats(self) -> list[dict[str, str]]:
		"""One card per Select option of group_by (up to 3), else a single total card."""
		group = self.one.get("group_by")
		options = self.meta.options(group)[:MAX_STATS] if group and self.meta.type(group) == "Select" else []
		cards = []
		for index, option in enumerate(options):
			bid = f"count_{slugify(option, '_')}"
			if any(b["id"] == bid for b in self.bindings):
				continue
			self.bindings.append(self.binding(bid, [group], [*self.filters, [group, "=", option]], {"field": "modified", "order": "DESC"}))
			cards.append({"label": sentence_case(option)[:40], "binding": bid, "tone": TONES[index % len(TONES)]})
		return cards or [{"label": "All records", "binding": "items"}]

	def primary(self) -> dict[str, Any] | None:
		spec = self.params.get("primary_action")
		if spec is None:
			return None
		if not isinstance(spec, Mapping) or spec.get("kind") not in ACTION_KINDS:
			self.errors.append(f"primary_action.kind must be one of: {', '.join(ACTION_KINDS)}")
			return None
		kind = spec["kind"]
		if kind == "create_doc":
			fields = self._writable(spec.get("fields") or self.fields)
			action = {"id": f"add_{slugify(self.meta.doctype, '_')}", "kind": "create_doc", "doctype": self.meta.doctype, "fields": fields}
			if "label" in spec:
				action["label"] = str(spec["label"])[:40]
			return action
		field = self.meta.resolve(spec.get("field"))
		if field is None:
			self.errors.append(f"primary_action.field: unknown field {spec.get('field')!r} on {self.meta.doctype}.{self.meta.hint(spec.get('field'))} Valid fields: {self.meta.valid()}")
			return None
		target = spec.get("to") if kind == "transition" else spec.get("to", spec.get("value"))
		if target is None:
			self.errors.append(f"primary_action for {kind} needs 'to' (the value to set)")
			return None
		if self.meta.type(field) == "Select" and self.meta.options(field):
			match = next((o for o in self.meta.options(field) if o.casefold() == str(target).casefold()), None)
			if match is None:
				self.errors.append(f"primary_action.to: {target!r} is not an option of {field}; options: {', '.join(self.meta.options(field))}")
				return None
			target = match
		action = {"id": f"{'set' if kind == 'set_field' else 'move'}_{slugify(field, '_')}_{slugify(str(target), '_')}", "kind": kind, "doctype": self.meta.doctype, "field": field}
		action["value" if kind == "set_field" else "to"] = target
		action["label"] = str(spec.get("label") or f"Mark {str(target).lower()}")[:40]
		return action

	def _writable(self, tokens: Any) -> list[str]:
		from huf.ai.deskai.studio_authoring.generic_actions import SCALAR_FIELDTYPES

		resolved = _fields(list(tokens), self.meta, "primary_action.fields", self.errors)
		return [f for f in resolved if f not in STANDARD and self.meta.type(f) in SCALAR_FIELDTYPES and not _get(self.meta.map[f], "read_only", 0)]

	def empty(self, create_id: str | None) -> dict[str, str]:
		slots = {"empty_title": f"No {self.title[:1].lower()}{self.title[1:]} yet"[:80], "empty_caption": "Records appear here once they exist."}
		if create_id:
			slots["empty_cta"] = create_id
		return slots

	def need(self, key: str, what: str, types: set[str] | None = None) -> str | None:
		if key in self.one:
			return self.one[key]
		found = self.of_type(types, tuple(self.one.values())) if types else None
		if found is None:
			cands = ", ".join(f for f in self.meta.map if types and self.meta.type(f) in types and f not in STANDARD) or "none on this DocType"
			self.errors.append(f"{key} is required for this archetype ({what}); candidates: {cands}")
		return found


def _with_actions(ctx: _Build) -> tuple[dict[str, Any] | None, str | None, str | None]:
	"""Split the primary action into (action, header_action_id, row_action_id)."""
	action = ctx.primary()
	if action is None:
		return None, None, None
	ctx.actions.append(action)
	return (action, action["id"], None) if action["kind"] == "create_doc" else (action, None, action["id"])


def _work_queue(ctx: _Build):
	_, header, row = _with_actions(ctx)
	slots: dict[str, Any] = {"title": ctx.title, "binding": "items", "columns": ctx.columns(), "stats": ctx.stats(), **ctx.empty(header)}
	if ctx.one.get("group_by") is None:
		slots.pop("stats")
	if header:
		slots["primary_action"] = header
	if row:
		slots["row_action"] = row
	return ctx.list_slots(slots), ctx.bindings, ctx.actions


def _browse_detail(ctx: _Build):
	_, header, row = _with_actions(ctx)
	search = ctx.one.get("search_field") or ctx.of_type({"Data", "Small Text", "Link"})
	if search is None:
		ctx.errors.append(f"search_field is required for browse_detail; candidates: {', '.join(f for f in ctx.meta.map if ctx.meta.type(f) in TEXT_TYPES and f not in STANDARD)}")
	detail = [{"field": c["field"], "label": c["label"], **({"kind": c["kind"]} if "kind" in c else {})} for c in ctx.columns()]
	extra = [f for f in ctx.fields if f not in {d["field"] for d in detail} and f != "name"][: 8 - len(detail)]
	detail += [{"field": f, "label": sentence_case(ctx.meta.label(f))[:40]} for f in extra]
	slots: dict[str, Any] = {"title": ctx.title, "binding": "items", "search_field": search, "columns": ctx.columns(), "detail_fields": detail, **ctx.empty(header)}
	if header:
		slots["primary_action"] = header
	if row:
		slots["row_action"] = row
	return ctx.list_slots(slots), ctx.bindings, ctx.actions


def _overview(ctx: _Build):
	_, header, _row = _with_actions(ctx)
	group = ctx.need("group_by", "the field the chart groups by", {"Select", "Link", "Data"})
	slots: dict[str, Any] = {
		"title": ctx.title,
		"stats": ctx.stats(),
		"chart": {"binding": "items", "chart_kind": "bar", "group_by": group},
		"top": {"binding": "items", "columns": ctx.columns()[:5]},
	}
	if header:
		slots["primary_action"] = header
	return slots, ctx.bindings, ctx.actions


def _board(ctx: _Build):
	_, header, _row = _with_actions(ctx)
	status = ctx.need("group_by", "the Select field whose values become columns", {"Select"})
	if status and ctx.meta.type(status) != "Select":
		ctx.errors.append(f"group_by {status!r} must be a Select field for a board; Select fields: {', '.join(f for f in ctx.meta.map if ctx.meta.type(f) == 'Select') or 'none'}")
	title = ctx.one.get("title_field") or ctx.of_type({"Data", "Small Text", "Link"}, (status,) if status else ())
	if title is None:
		ctx.errors.append("title_field is required for a board (the field shown as the card title)")
	meta_fields = [f for f in ctx.fields if f not in {status, title} and f not in STANDARD][:2]
	slots: dict[str, Any] = {"title": ctx.title, "binding": "items", "status_field": status, "title_field": title, "meta_fields": meta_fields}
	ctx.list_slots(slots)
	if header:
		slots["primary_action"] = header
	return slots, ctx.bindings, ctx.actions


def _schedule(ctx: _Build):
	_, header, _row = _with_actions(ctx)
	date = ctx.need("date_field", "the Date or Datetime field items are placed on", DATE_TYPES)
	title = ctx.one.get("title_field") or ctx.of_type({"Data", "Small Text", "Link"}, (date,) if date else ())
	if title is None:
		ctx.errors.append("title_field is required for a schedule (the field shown for each entry)")
	ctx.one["date_field"] = date  # the sort default needs it
	slots: dict[str, Any] = {"title": ctx.title, "binding": "items", "date_field": date, "title_field": title}
	if header:
		slots["primary_action"] = header
	return slots, ctx.bindings, ctx.actions


def _entry(ctx: _Build):
	if ctx.params.get("primary_action") is None:
		ctx.params["primary_action"] = {"kind": "create_doc"}
	action, _header, _row = _with_actions(ctx)
	if action is None or action["kind"] != "create_doc":
		ctx.errors.append("entry needs primary_action.kind create_doc (the form the page collects)")
		return {}, ctx.bindings, ctx.actions
	slots = {"title": ctx.title, "primary_action": action["id"], "binding": "items", "columns": ctx.columns(), "list_title": "Recent", **ctx.empty(action["id"])}
	return ctx.list_slots(slots), ctx.bindings, ctx.actions


_BUILDERS = {"work_queue": _work_queue, "browse_detail": _browse_detail, "overview": _overview, "board": _board, "schedule": _schedule, "entry": _entry, "record": _record_params.build}


def frappe_fields(doctype: str) -> dict[str, Any]:
	"""Production ``fields_of``: fields the current user may read, as ``{fieldname: {label, fieldtype, options, read_only}}``."""
	from huf.ai.deskai.studio_authoring import validator

	if not isinstance(doctype, str) or not validator.frappe.db.exists("DocType", doctype):
		raise ContractError(f"DocType {doctype!r} does not exist")
	permitted = validator._permitted_fields(doctype)
	return {
		name: {"label": getattr(f, "label", "") or name, "fieldtype": f.fieldtype, "options": getattr(f, "options", "") or "", "read_only": getattr(f, "read_only", 0)}
		for name, f in validator._field_map(doctype).items()
		if name in permitted and name not in validator._SYSTEM_FIELDS
	}
