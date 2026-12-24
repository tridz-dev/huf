"""Checks the ``source`` part of a spec and normalizes it. Every problem is collected, none is raised."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.builder_authoring.data import fields as rules
from huf.ai.deskai.builder_authoring.errors import near
from huf.ai.deskai.quality.checks import finding

KEYS = frozenset(
	{"doctype", "fields", "public_filter", "all_public", "order_by", "limit", "detail_route", "key"}
)
FIELD_ROLES = ("title", "meta", "summary", "image", "body", "facts")
ENTRY_KEYS = ("field", "label", "suffix", "values")
MAX_ADDED_TEXT, MAX_VALUES = 40, 30
MAX_META, MAX_FACTS, MAX_LIMIT, MAX_IN = 4, 12, 50, 50
OPERATORS = ("=", "!=", ">", "<", ">=", "<=", "in", "not in", "is")
ORDER = re.compile(r"^\s*([a-z_][a-z0-9_]*)(?:\s+(asc|desc))?\s*$", re.I)
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2}:\d{2})?$")
ROUTE_VARIABLE = re.compile(r":([A-Za-z][A-Za-z0-9_]*)|<([A-Za-z][A-Za-z0-9_]*)>")


def route_variables(route: Any) -> list[str]:
	return [a or b for a, b in ROUTE_VARIABLE.findall(route if isinstance(route, str) else "")]


def normalize_source(raw: Any, ctx: Any, *, detail: bool, route: str = "") -> dict[str, Any] | None:
	"""The checked source, or None with the reasons in ``ctx``. Runs as, and is limited to, the calling user."""
	path, before = "source", ctx.attempts
	if not isinstance(raw, Mapping):
		ctx.error(path, "wrong_type", "source must be an object with doctype, fields and public_filter.")
		return None
	for key in raw:
		if key not in KEYS:
			ctx.choice(f"{path}.{key}", key, sorted(KEYS), "source key", "unknown_key")
	doctype = raw.get("doctype")
	refusal = rules.doctype_refusal(doctype)
	if refusal:
		code, message = refusal
		names = rules.readable_doctypes(None, 40) if code == "unknown_doctype" else None
		guess = near(doctype, names) if names else None
		ctx.error(f"{path}.doctype", code, message, f"Use {guess!r}." if guess else None, names)
		return None
	if not rules.sees_every_record(doctype):
		ctx.error(
			f"{path}.doctype",
			"restricted_records",
			f"Some {doctype} records are hidden from you, but the page would show them to everybody.",
			"Ask somebody who can read all of them to create this page.",
		)
		return None

	out: dict[str, Any] = {"doctype": doctype, "mode": "detail" if detail else "list"}
	out["fields"], out["shows"] = _fields(raw.get("fields"), doctype, ctx, detail)
	out["public_filter"], out["all_public"] = _filter(raw, doctype, ctx)
	out["key"] = raw.get("key") or "name"
	_field(f"{path}.key", out["key"], doctype, "key", ctx)
	if detail:
		variables = route_variables(route)
		out["param"] = variables[0] if len(variables) == 1 else None
	else:
		out["order_by"] = _order(raw.get("order_by"), doctype, ctx)
		limit = raw.get("limit", 24)
		if type(limit) is not int or not 1 <= limit <= MAX_LIMIT:
			ctx.error(f"{path}.limit", "out_of_range", f"limit must be a whole number from 1 to {MAX_LIMIT}.")
			limit = 24
		out["limit"] = limit
		out["detail_route"] = _detail_route(raw.get("detail_route"), ctx)
	if ctx.attempts > before:
		return None
	out["labels"], out["types"] = {}, {}
	for name in [*shown_fields(out), out["key"]]:
		info = rules.field_info(doctype, name)
		out["labels"][name] = info.get("label") or name
		out["types"][name] = info.get("fieldtype")
	for role in ("meta", "facts"):
		for name, how in zip(out["fields"][role], out["shows"][role], strict=True):
			out["labels"][name] = how.get("label") or out["labels"][name]
	return out


def shown_fields(source: Mapping[str, Any]) -> list[str]:
	"""Every field whose value reaches a visitor, once, in display order."""
	chosen = source["fields"]
	names = [chosen["title"], *chosen["meta"], *chosen["facts"], chosen["summary"], chosen["body"], chosen["image"]]
	return list(dict.fromkeys(name for name in names if name))


def _field(path: str, name: Any, doctype: str, role: str, ctx: Any) -> str | None:
	info = rules.field_info(doctype, name) if isinstance(name, str) else None
	if info is None:
		allowed = rules.usable(doctype, role)
		guess = near(name, allowed)
		ctx.error(
			path, "unknown_field", f"{name!r} is not a field of {doctype}.", f"Use {guess!r}." if guess else None, allowed
		)
		return None
	refusal = rules.field_refusal(info, role)
	if refusal:
		ctx.error(path, refusal[0], refusal[1], None, rules.usable(doctype, role))
		return None
	return name


def _fields(raw: Any, doctype: str, ctx: Any, detail: bool) -> tuple[dict[str, Any], dict[str, list]]:
	"""(field names per role, how each meta and facts entry is shown)."""
	path = "source.fields"
	out: dict[str, Any] = {"title": None, "meta": [], "facts": [], "summary": None, "body": None, "image": None}
	shows: dict[str, list] = {"meta": [], "facts": []}
	if not isinstance(raw, Mapping):
		ctx.error(path, "missing", "fields must be an object with at least a title.", 'Example: {"title": "title"}.')
		return out, shows
	for key in raw:
		if key not in FIELD_ROLES:
			ctx.choice(f"{path}.{key}", key, FIELD_ROLES, "field role", "unknown_key")
	if not raw.get("title"):
		ctx.error(f"{path}.title", "missing", "A title field is required.", None, rules.usable(doctype, "title"))
	for role in ("title", "summary", "body", "image"):
		if raw.get(role):
			out[role] = _field(f"{path}.{role}", raw[role], doctype, role, ctx)
	for role, most in (("meta", MAX_META), ("facts", MAX_FACTS)):
		names = raw.get(role) or []
		if isinstance(names, str | Mapping):
			names = [names]
		if not isinstance(names, list) or len(names) > most:
			ctx.error(f"{path}.{role}", "wrong_type", f"{role} must be a list of up to {most} fields.")
			continue
		for i, entry in enumerate(names):
			name, how = _entry(f"{path}.{role}[{i}]", entry, doctype, role, ctx)
			out[role].append(name)
			shows[role].append(how)
	for role in ("body", "facts"):
		if raw.get(role) and not detail:
			ctx.error(f"{path}.{role}", "detail_only", f"{role} is only shown on a detail page.", "Remove it here.")
	return out, shows


def _entry(path: str, raw: Any, doctype: str, role: str, ctx: Any) -> tuple[str | None, dict[str, Any]]:
	"""A field name, or {field, label?, suffix?, values?} to say how its value reads on the page."""
	if not isinstance(raw, Mapping):
		return _field(path, raw, doctype, role, ctx), {}
	for key in raw:
		if key not in ENTRY_KEYS:
			ctx.choice(f"{path}.{key}", key, ENTRY_KEYS, "key of a field entry", "unknown_key")
	name = _field(f"{path}.field", raw.get("field"), doctype, role, ctx)
	how: dict[str, Any] = {}
	for key in ("label", "suffix"):
		if raw.get(key) is not None:
			how[key] = _added_text(f"{path}.{key}", raw[key], ctx)
	if raw.get("values") is not None and name:
		how["values"] = _values(f"{path}.values", raw["values"], rules.field_info(doctype, name), ctx)
	return name, {key: value for key, value in how.items() if value}


def _added_text(path: str, value: Any, ctx: Any) -> str:
	from huf.ai.deskai.builder_authoring.schema import text_problem

	if not isinstance(value, str) or len(value) > MAX_ADDED_TEXT:
		ctx.error(path, "wrong_type", f"This must be text of up to {MAX_ADDED_TEXT} characters.")
		return ""
	problem = text_problem(value)
	if problem:
		ctx.error(path, *problem)
		return ""
	return " ".join(value.split())


def _values(path: str, raw: Any, df: Any, ctx: Any) -> dict[str, str]:
	"""{stored value: shown text}. A checkbox takes 1/0, true/false or yes/no as stored values."""
	if not isinstance(raw, Mapping) or not 1 <= len(raw) <= MAX_VALUES:
		ctx.error(path, "wrong_type", f'values must be an object like {{"Open": "Open now"}}, with up to {MAX_VALUES} entries.')
		return {}
	kind, out = df.get("fieldtype"), {}
	options = [option for option in str(df.get("options") or "").split("\n") if option]
	for stored, shown in raw.items():
		here, key = f"{path}.{stored}", str(stored)
		if kind == "Check":
			key = {"1": "1", "true": "1", "yes": "1", "0": "0", "false": "0", "no": "0"}.get(key.lower(), "")
			if not key:
				ctx.error(here, "unknown_value", f"{df.get('fieldname')} is a checkbox.", None, ["1", "0"])
				continue
		elif kind == "Select" and options and not ctx.choice(here, key, options, f"{df.get('fieldname')} option"):
			continue
		out[key] = _added_text(here, shown, ctx)
	return out


def _filter(raw: Mapping[str, Any], doctype: str, ctx: Any) -> tuple[dict[str, list], bool]:
	path = "source.public_filter"
	given, everything = raw.get("public_filter"), raw.get("all_public", False)
	if type(everything) is not bool:
		ctx.error("source.all_public", "wrong_type", "all_public must be true or false.")
		return {}, False
	if not given:
		if not everything:
			hints = rules.publish_hints(doctype)
			ctx.error(
				path,
				"exposure_unconfirmed",
				f"Say which {doctype} records the public may see.",
				(f"Filter on {', '.join(hints)}" if hints else "Give a public_filter")
				+ ", or set all_public to true if every record may be public.",
			)
		return {}, everything
	if everything:
		ctx.error("source.all_public", "conflict", "Use either public_filter or all_public, not both.")
	if not isinstance(given, Mapping) or len(given) > 8:
		ctx.error(path, "wrong_type", 'public_filter must be an object like {"published": 1}, with up to 8 fields.')
		return {}, False
	out = {}
	for name, value in given.items():
		here = f"{path}.{name}"
		if _field(here, name, doctype, "filter", ctx):
			condition = _condition(here, rules.field_info(doctype, name), value, ctx)
			if condition:
				out[name] = condition
	return out, False


def _condition(path: str, df: Any, value: Any, ctx: Any) -> list | None:
	operator = "="
	if isinstance(value, list | tuple):
		if len(value) != 2:
			ctx.error(path, "wrong_type", 'A condition is a value or [operator, value], like ["in", ["A", "B"]].')
			return None
		operator, value = value
		if not ctx.choice(path, operator, OPERATORS, "operator"):
			return None
	if operator == "is":
		return [operator, value] if ctx.choice(path, value, ("set", "not set"), "value for 'is'") else None
	if operator in ("in", "not in"):
		if not isinstance(value, list | tuple) or not 1 <= len(value) <= MAX_IN:
			ctx.error(path, "wrong_type", f"{operator!r} needs a list of 1 to {MAX_IN} values.")
			return None
		values = [_literal(path, df, item, ctx) for item in value]
		return None if None in values else [operator, values]
	literal = _literal(path, df, value, ctx)
	return None if literal is None else [operator, literal]


def _literal(path: str, df: Any, value: Any, ctx: Any) -> str | int | float | None:
	"""A plain value of the field's own type. Only these ever reach the script, through repr."""
	kind = df.get("fieldtype")
	if kind == "Check":
		if value in (0, 1, True, False):
			return int(value)
		ctx.error(path, "wrong_type", f"{df.get('fieldname')} is a checkbox: use 1 or 0.")
		return None
	if kind in rules.NUMBER_TYPES:
		if isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value):
			return value
		ctx.error(path, "wrong_type", f"{df.get('fieldname')} needs a number.")
		return None
	if not isinstance(value, str) or len(value) > 140:
		ctx.error(path, "wrong_type", f"{df.get('fieldname')} needs a text value of up to 140 characters.")
		return None
	if kind in rules.DATE_TYPES and not DATE.match(value):
		ctx.error(path, "wrong_type", f"{df.get('fieldname')} needs a date like 2026-01-31.")
		return None
	if kind == "Select" and df.get("options"):
		options = [option for option in str(df.get("options")).split("\n") if option]
		if value and not ctx.choice(path, value, options, f"{df.get('label') or df.get('fieldname')} option"):
			return None
	return value


def _order(raw: Any, doctype: str, ctx: Any) -> str:
	if not raw:
		return "modified desc"
	match = ORDER.match(raw) if isinstance(raw, str) else None
	if not match:
		ctx.error("source.order_by", "wrong_type", 'order_by must be one field and a direction, like "title asc".')
		return "modified desc"
	name, direction = match.group(1), (match.group(2) or "asc").lower()
	_field("source.order_by", name, doctype, "order", ctx)
	return f"{name} {direction}"


def _detail_route(raw: Any, ctx: Any) -> str | None:
	"""``courses/:course``: a fixed prefix and one variable at the end."""
	if raw in (None, ""):
		return None
	from huf.ai.deskai.builder_authoring.schema import check_route

	route = check_route(raw, ctx, "source.detail_route", variables=1)
	if route and len(route_variables(route.rsplit("/", 1)[-1])) != 1:
		ctx.error("source.detail_route", "bad_route", "The variable must be the last part, like courses/:course.")
		return None
	return route


def exposure(source: Mapping[str, Any] | None) -> dict[str, Any] | None:
	"""What the public can see through this page, in plain words, for results and for the approval card."""
	if not source:
		return None
	names = shown_fields(source)
	if source["mode"] == "detail" or source.get("detail_route"):
		names = list(dict.fromkeys([*names, source["key"]]))
	labels = [source["labels"].get(name, name) for name in names]
	conditions = [f"{field} {op} {value}" for field, (op, value) in source["public_filter"].items()]
	matching = frappe.db.count(source["doctype"], filter_rows(source))
	which = "every record" if source["all_public"] else "records where " + " and ".join(conditions)
	if hides_nothing(source, matching):
		which += ", which is every record now: the filter excludes nothing"
	counted = " It also shows how many there are." if source.get("count_labels") else ""
	return {
		"doctype": source["doctype"],
		"fields": names,
		"filter": source["public_filter"],
		"all_public": source["all_public"],
		"matching_records": matching,
		"personal_fields": [name for name in names if rules.PERSONAL_FIELD.search(name)],
		"text": f"Anyone can see {', '.join(labels)} of {source['doctype']}: {which}"
		f" ({matching} now, and any later record that matches).{counted}",
	}


def bound_exposure(exposed: Mapping[str, Any] | None) -> dict[str, Any] | None:
	"""The part of an exposure an approval may bind to. Counts and wording change on their own; these do not."""
	if not exposed:
		return None
	if exposed.get("unknown"):
		return {"unknown": True, "also": exposed["also"]} if exposed.get("also") else {"unknown": True}
	bound = {key: exposed[key] for key in ("doctype", "fields", "filter", "all_public")}
	return {**bound, "also": exposed["also"]} if exposed.get("also") else bound


def merge_exposures(sources: list[Mapping[str, Any]], *, unknown: str | None = None) -> dict[str, Any] | None:
	"""One exposure for a page with several sources. The first leads; ``also`` holds the bound part of the others."""
	rows = [row for row in (exposure(source) for source in sources) if row]
	distinct = [row for i, row in enumerate(rows) if bound_exposure(row) not in [bound_exposure(r) for r in rows[:i]]]
	text = " ".join([*([unknown] if unknown else []), *(row["text"] for row in distinct)])
	if unknown:
		out: dict[str, Any] = {"unknown": True, "text": text}
		others = distinct
	elif distinct:
		out, others = {**distinct[0], "text": text}, distinct[1:]
		out["personal_fields"] = list(dict.fromkeys(name for row in distinct for name in row["personal_fields"]))
	else:
		return None
	return {**out, "also": [bound_exposure(row) for row in others]} if others else out


def hides_nothing(source: Mapping[str, Any], matching: int) -> bool:
	"""True when an explicit filter lets every record of the DocType through."""
	return bool(matching) and not source["all_public"] and matching == frappe.db.count(source["doctype"])


def filter_rows(source: Mapping[str, Any]) -> list[list[Any]]:
	return [[field, op, value] for field, (op, value) in source["public_filter"].items()]


def source_findings(source: Mapping[str, Any] | None, exposed: Mapping[str, Any] | None) -> list[dict[str, str]]:
	"""Advice that does not block."""
	if not source or not exposed:
		return []
	out = []
	doctype, matching = source["doctype"], exposed["matching_records"]
	if exposed["personal_fields"]:
		names = ", ".join(exposed["personal_fields"])
		out.append(finding("personal_data", "source.fields", f"{names} may be personal data.", "Confirm it is meant to be public."))
	if not matching:
		message = f"No {doctype} record matches the filter now, so visitors see the empty state."
		out.append(finding("no_records", "source.public_filter", message, "Check the filter values."))
	if hides_nothing(source, matching):
		message = f"The public filter excludes nothing: every {doctype} record is public now."
		fix = "Filter on a field that separates public from private records, or say all_public."
		out.append(finding("filter_hides_nothing", "source.public_filter", message, fix))
	if source["mode"] == "list" and matching > source["limit"]:
		shown = f"The page shows the first {source['limit']} of {matching} records."
		out.append(finding("truncated", "source.limit", shown, f"Raise limit, up to {MAX_LIMIT}, or narrow the filter."))
	if source["mode"] == "detail" or source.get("detail_route"):
		out += _key_findings(source)
	return out


def _key_findings(source: Mapping[str, Any]) -> list[dict[str, str]]:
	out, doctype, key = [], source["doctype"], source["key"]
	if key != "name" and not (rules.field_info(doctype, key) or {}).get("unique"):
		message = f"{key} is not unique in {doctype}, so two records can share one address."
		out.append(finding("key_not_unique", "source.key", message, "Use a unique slug field."))
	slashed = [*filter_rows(source), [key, "like", "%/%"]]
	if frappe.get_list(doctype, filters=slashed, fields=["name"], limit=1):
		message = f"Some {key} values contain '/', so those records have no page of their own."
		out.append(finding("key_has_slash", "source.key", message, "Use a slug field as key."))
	return out
