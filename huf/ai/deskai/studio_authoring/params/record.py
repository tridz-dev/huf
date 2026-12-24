"""Parameters of a record page -> slots of the record pattern. Pure: DocType fields come through ``ctx.fields_of``.

    {"archetype": "record", "route": "/customers/:customer", "title": "Customer", "doctype": "Customer",
     "fields": ["customer_name", "territory"], "back": "/customers",
     "related": [{"doctype": "Order", "title": "Orders", "fields": ["name", "status"], "opens": "/orders/:order"}]}
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._routes import RECORD_EXAMPLE, is_record_route, suggest_record_route
from huf.ai.deskai.studio_authoring.blocks._util import sentence_case

MAX_FACTS = 12
MAX_RELATED = 3
RELATED_LIMIT = 10
RELATED_REQUIRED = {"doctype", "title", "fields"}
RELATED_OPTIONAL = {"link_field", "filters", "sort", "limit", "empty", "opens", "load_more"}
LIST_ONLY = ("filters", "group_by", "date_field", "search_field", "filter_field", "sort", "limit", "opens", "load_more")


def record_route(value: Any, errors: list[str]) -> str:
	if is_record_route(value):
		return value
	hint = suggest_record_route(value)
	errors.append(f"route {value!r} must be the list's address and one parameter; did you mean {hint!r}?" if value else f"a record page needs a route with one parameter, e.g. {RECORD_EXAMPLE!r}")
	return hint


def build(ctx):
	"""(slots, extra bindings, actions) for the archetype compiler."""
	params, errors = ctx.params, ctx.errors
	if params.get("primary_action") is not None:
		errors.append("a record page takes no primary_action; put the action on the list page")
	unused = [key for key in LIST_ONLY if key in params]
	if unused:
		errors.append(f"a record page does not use {', '.join(unused)}; the route selects the record, and lists go in related")
	title_field = ctx.one.get("title_field") or ctx.of_type({"Data", "Small Text", "Link"}) or (ctx.fields[0] if ctx.fields else "name")
	facts = [f for f in ctx.fields if f != title_field] or [title_field]
	if len(facts) > MAX_FACTS:
		errors.append(f"fields: a record page shows at most {MAX_FACTS} fields beside its title")
	slots: dict[str, Any] = {
		"title": ctx.title,
		"binding": "items",
		"title_field": title_field,
		"detail_fields": [_fact(ctx.meta, field) for field in facts[:MAX_FACTS]],
		"back": _back(params.get("back"), errors),
	}
	related = params.get("related") or []
	if not isinstance(related, list) or len(related) > MAX_RELATED:
		errors.append(f"related must be a list of at most {MAX_RELATED} objects {{doctype, title, fields, link_field?, sort?, limit?, empty?, opens?}}")
		related = []
	lists = [_related(item, index, ctx) for index, item in enumerate(related)]
	if lists:
		slots["related"] = [item for item in lists if item]
	return slots, ctx.bindings, []


def _fact(meta, field: str) -> dict[str, str]:
	kind = {"Date": "date", "Datetime": "date", "Select": "badge"}.get(meta.type(field))
	return {"field": field, "label": sentence_case(meta.label(field))[:40], **({"kind": kind} if kind else {})}


def _back(value: Any, errors: list[str]) -> dict[str, str]:
	if isinstance(value, str) and value.startswith("/"):
		return {"route": value, "label": "Back"}
	if isinstance(value, Mapping) and set(value) == {"route", "label"}:
		return dict(value)
	errors.append("back must be the route of the list page this record is opened from, e.g. '/customers'; it is filled in when a list page of the same request has this route in opens")
	return {"route": "/", "label": "Back"}


def _related(item: Any, index: int, ctx) -> dict[str, Any] | None:
	"""One related list: its own data source plus the slots of the table."""
	where, found = f"related[{index}]", []
	if not isinstance(item, Mapping):
		ctx.errors.append(f"{where} must be an object with doctype, title and fields")
		return None
	unknown, missing = sorted(set(item) - RELATED_REQUIRED - RELATED_OPTIONAL), sorted(RELATED_REQUIRED - set(item))
	if unknown:
		found.append(f"unknown key(s) {', '.join(unknown)}; allowed: {', '.join(sorted(RELATED_REQUIRED | RELATED_OPTIONAL))}")
	if missing:
		found.append(f"missing {', '.join(missing)}")
	slots = None if missing else _related_slots(item, index, ctx, found)
	ctx.errors += [f"{where}: {problem}" for problem in found]
	return slots


def _related_slots(item: Mapping, index: int, ctx, found: list[str]) -> dict[str, Any] | None:
	title = item["title"]
	if not isinstance(title, str) or not title.strip():
		found.append("title must be non-empty text")
		return None
	try:
		sub = ctx.sub(item["doctype"], item, sentence_case(title.strip())[:80], found)
	except ContractError as exc:
		found.append(str(exc))
		return None
	slots = {
		"binding": f"related_{index + 1}",
		"link_field": _link_field(item.get("link_field"), sub.meta, ctx.meta.doctype, found),
		"title": sub.title,
		"columns": sub.columns(),
		"empty_title": str(item.get("empty") or f"No {sub.title[:1].lower()}{sub.title[1:]} yet")[:80],
		"load_more": item.get("load_more", True) is not False,
	}
	if "opens" in item:
		slots["opens"] = item["opens"]
	ctx.bindings.append(sub.binding(slots["binding"], sub.fields, sub.filters, sub.sort("record")))
	return slots


def _link_field(value: Any, meta, doctype: str, found: list[str]) -> str | None:
	links = [name for name in meta.map if meta.type(name) == "Link" and meta.options(name) == [doctype]]
	if value is None and len(links) == 1:
		return links[0]
	resolved = meta.resolve(value) if value is not None else None
	if resolved in links:
		return resolved
	if not links:
		found.append(f"{meta.doctype} has no Link field to {doctype}, so it cannot be a related list")
	elif value is None:
		found.append(f"link_field is needed; {meta.doctype} points at {doctype} through: {', '.join(links)}")
	else:
		found.append(f"link_field {value!r} is not a Link to {doctype}; use one of: {', '.join(links)}")
	return None
