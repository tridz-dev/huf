"""Page routes: a plain page (`/customers`) or a record page (`/customers/:customer`, one parameter at the end)."""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from typing import Any

from huf.ai.deskai.contracts import ContractError

SEGMENT = r"/[a-z0-9]+(?:-[a-z0-9]+)*"
STATIC_ROUTE = rf"/|{SEGMENT}"
RECORD_ROUTE = rf"(?:{SEGMENT}){{1,3}}/:[a-z][a-z0-9_]*"
RECORD_EXAMPLE = "/customers/:customer"


def is_record_route(route: Any) -> bool:
	return isinstance(route, str) and re.fullmatch(RECORD_ROUTE, route) is not None


def shape(route: str) -> str:
	"""Two record routes that differ only in the parameter's name are the same address."""
	return route.rsplit("/", 1)[0] + "/:" if is_record_route(route) else route


def suggest_record_route(value: Any) -> str:
	"""The record route the caller most likely meant: `/x/{id}`, `/x/<id>` and `/x` all become `/x/:id`."""
	words = [re.sub(r"[^a-z0-9]+", "-", part.casefold()).strip("-") for part in str(value or "").split("/")]
	words = [word for word in words if word]
	if not words:
		return RECORD_EXAMPLE
	has_param = len(words) > 1 and re.search(r"[:{<\[$]", str(value).rsplit("/", 1)[-1])
	base = words[:-1] if has_param else words
	param = re.sub(r"[^a-z0-9]+", "_", words[-1] if has_param else base[-1])
	if not has_param and param.endswith("s") and len(param) > 3:
		param = param[:-1]
	return "/" + "/".join(base[:3]) + "/:" + (param if param[0].isalpha() else f"id_{param}")


def param(route: str) -> str:
	return route.rsplit("/:", 1)[1]


def param_js(route: str) -> str:
	"""JS expression for the record in the address. Never empty: an empty filter value would match unlinked records."""
	return f"(route.params.{param(route)} || '-none-')"


def path_js(route: str, name: str) -> str:
	"""JS expression for the address of one record; `name` is the expression of its ID."""
	return f"'{route.rsplit(':', 1)[0]}' + encodeURIComponent({name})"


def check_opens(value: Any, ctx, doctype: str) -> str:
	"""`opens` must be a record page of this app that shows the rows' own DocType."""
	known = ctx.record_routes
	if value in known:
		if known[value] not in (None, doctype):
			right = [route for route, shown in known.items() if shown == doctype]
			raise ContractError(
				f"opens {value!r} shows {known[value]} records, but these rows are {doctype} records; "
				+ (f"use {right[0]!r}" if right else f"add a record page for {doctype}")
			)
		return value
	fits = [route for route, shown in known.items() if shown == doctype]
	near = next((route for route in known if shape(route) == shape(suggest_record_route(value))), None) or (fits[0] if len(fits) == 1 else None)
	if near:
		raise ContractError(f"opens {value!r} is not a record page of this app; did you mean {near!r}?")
	raise ContractError(
		f"opens {value!r} is not a record page of this app; record pages: {', '.join(sorted(known)) or 'none'}. "
		f"Add a page with archetype record, doctype {doctype} and route {suggest_record_route(value)!r} in the same request"
	)
