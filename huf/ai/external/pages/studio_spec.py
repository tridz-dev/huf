# Copyright (c) 2026, Tridz Technologies Pvt Ltd and contributors
# For license information, please see license.txt


"""Turn a Studio spec into one typed plan.

A spec is one archetype page (``{app, archetype, title, doctype, fields, ...}``), several of them in one app
(``{app, pages: [{archetype, title, ...}, ...]}``) or a full typed plan (``{version: 2, app, pages, bindings,
actions}``). The first two go through the archetype compiler, so the agent never writes blocks or bindings.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from huf.ai.deskai.contracts import ContractError, SchemaError
from huf.ai.deskai.studio_authoring import archetypes
from huf.ai.deskai.studio_authoring.blocks._routes import is_record_route, shape
from huf.ai.external.pages.errors import PageError, row, rows

MAX_PAGES = 8
_BINDING_KEYS = frozenset({"binding", "open_filter"})
_ACTION_KEYS = frozenset({"primary_action", "row_action", "empty_cta"})


def unwrap(spec: Any) -> dict[str, Any]:
	"""Accept ``{params: ...}`` and ``{plan: ...}`` wrappers around the spec itself."""
	if not isinstance(spec, Mapping):
		raise _invalid([row("spec", "invalid_type", "spec must be an object")])
	for key in ("params", "plan"):
		if set(spec) == {key} and isinstance(spec[key], Mapping):
			return dict(spec[key])
	return dict(spec)


def is_plan(spec: Mapping) -> bool:
	pages = spec.get("pages")
	return "version" in spec or "bindings" in spec or (
		isinstance(pages, list) and any(isinstance(p, Mapping) and ({"layout", "pattern"} & set(p)) for p in pages)
	)


def to_plan(spec: Any, fields_of=None) -> tuple[dict[str, Any], dict[str, Any] | None]:
	"""``(raw plan, archetype params or None)``. Raises with every problem of every page."""
	spec = unwrap(spec)
	fields_of = fields_of or archetypes.frappe_fields
	if is_plan(spec):
		return spec, None
	if "pages" not in spec:
		return archetypes.build_plan(spec, fields_of), spec
	return _several(spec, fields_of), None


def _invalid(errors: list[dict]) -> PageError:
	return PageError("invalid_spec", f"{len(errors)} problem(s). Fix all of them and call again.", errors)


def _several(spec: dict[str, Any], fields_of) -> dict[str, Any]:
	errors = []
	extra = sorted(set(spec) - {"app", "app_title", "pages"})
	if extra:
		errors.append(
			row("spec", "unknown_key", f"Unknown key(s) {', '.join(extra)} beside pages.", "Move them into a page.",
				["app", "app_title", "pages"])
		)
	pages, app = spec["pages"], spec.get("app")
	if not isinstance(app, str) or not app.strip():
		errors.append(row("app", "missing", "app is required.", "Use 'new:<title>' or an existing app slug."))
		app = "new:App"
	if not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES:
		errors.append(row("pages", "invalid_value", f"pages must be a list of 1 to {MAX_PAGES} pages."))
		raise _invalid(errors)
	plans = []
	slug = archetypes.slugify(app.strip()[4:]) if app.strip().startswith("new:") else app
	for index, page in enumerate(_linked(pages, app)):
		if not isinstance(page, Mapping):
			errors.append(row(f"pages[{index}]", "invalid_type", "A page must be an object."))
			continue
		params = {key: value for key, value in page.items() if key != "app"}
		# Only the first page of a new app is its home page; the others keep their own route.
		params["app"] = app if index == 0 else slug
		if spec.get("app_title"):
			params["app_title"] = spec["app_title"]
		try:
			plans.append(_suffix(archetypes.build_plan(params, fields_of), index))
		except (SchemaError, ContractError) as exc:
			errors += rows(exc, f"pages[{index}]")
	if errors:
		raise _invalid(errors)
	first = plans[0]
	return {
		"version": 2,
		"app": first["app"],
		**{key: [item for plan in plans for item in plan[key]] for key in ("pages", "bindings", "actions")},
	}


def _linked(pages: list, app: str) -> list:
	"""Fill in what the pages say about each other, without guessing.

	The first page of a new app is served at "/", so links to the route the caller gave it follow; a record page
	without ``back`` goes back to the page whose ``opens`` names it.
	"""
	new = app.strip().startswith("new:")
	given = pages[0].get("route") if new and isinstance(pages[0], Mapping) else None
	home = given if isinstance(given, str) and not is_record_route(given) else None

	def address(index: int, page: Mapping) -> str:
		return "/" if new and index == 0 else str(page.get("route") or "/" + archetypes.slugify(str(page.get("title"))))

	out = []
	for page in pages:
		if not isinstance(page, Mapping) or archetypes.ALIASES.get(page.get("archetype"), page.get("archetype")) != "record":
			out.append(page)
			continue
		page, back = dict(page), page.get("back")
		if back is None and is_record_route(page.get("route")):
			back = next((
				{"route": address(i, other), "label": str(other["title"])[:40]} for i, other in enumerate(pages)
				if isinstance(other, Mapping) and other.get("title") and isinstance(other.get("opens"), str) and shape(other["opens"]) == shape(page["route"])
			), None)
		if home not in (None, "/") and back == home:
			back = "/"
		elif home not in (None, "/") and isinstance(back, Mapping) and back.get("route") == home:
			back = {**back, "route": "/"}
		if back is not None:
			page["back"] = back
		out.append(page)
	return out


def _suffix(plan: dict[str, Any], index: int) -> dict[str, Any]:
	"""Make binding and action ids of the second and later pages unique across the app."""
	if index == 0:
		return plan
	plan = copy.deepcopy(plan)
	names = {
		kind: {item["id"]: f"{item['id']}_{index + 1}" for item in plan[kind]} for kind in ("bindings", "actions")
	}
	for kind, mapping in names.items():
		for item in plan[kind]:
			item["id"] = mapping[item["id"]]
	for page in plan["pages"]:
		_rename(page["pattern"]["slots"], names)
	return plan


def _rename(node: Any, names: dict[str, dict[str, str]]) -> None:
	if isinstance(node, list):
		for item in node:
			_rename(item, names)
	elif isinstance(node, dict):
		for key, value in node.items():
			kind = "bindings" if key in _BINDING_KEYS else "actions" if key in _ACTION_KEYS else None
			if kind and isinstance(value, str):
				node[key] = names[kind].get(value, value)
			else:
				_rename(value, names)
