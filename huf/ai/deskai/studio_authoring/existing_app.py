"""Add pages to a Studio app that already exists and that the caller owns (or that Huf built from an approved plan).

The approval flow is unchanged: the same typed plan, hash-bound card and confirm endpoint. The only difference is
the slug: when it names an existing app, ``create_draft`` calls ``add_pages`` instead of creating the app, and the
plan needs no home page. Live and hand-edited pages stay as they are; untouched Huf drafts only gain
navigation links to the new pages. Otherwise only new draft pages, new data sources and (additively) new action specs are written.

Checks, all server side and before anything is written:
  * the app is database-backed (not ``is_standard``) and the user has write permission on that Studio App;
  * the user may create Studio Pages;
  * ownership: the user created the app, or the app was built from a stored Huf plan;
  * new routes and titles do not collide with the app's existing pages;
  * new action IDs do not redefine an action the app already stores.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks._routes import is_record_route, shape
from huf.ai.deskai.studio_authoring.validator import title_stem


def find(plan: Any) -> str | None:
	"""Name of the existing Studio App the plan targets, else None. A route-only clash with another app is an error."""
	app = plan.get("app") if isinstance(plan, Mapping) else None
	slug = app.get("slug") if isinstance(app, Mapping) else None
	if not isinstance(slug, str) or not slug:
		return None
	if frappe.db.exists("Studio App", slug):
		return slug
	if frappe.db.exists("Studio App", {"route": slug}):
		raise ContractError("A Studio app already uses this name or route")
	return None


def authorize(app_name: str) -> Any:
	"""Return the Studio App doc when the current user may add pages to it; raise otherwise."""
	from huf.ai.deskai.studio_authoring import access

	doc = frappe.get_doc("Studio App", app_name)
	if int(doc.get("is_standard") or 0):
		raise ContractError("This Studio app is file-backed; add pages to it in its source files")
	frappe.has_permission("Studio App", "write", doc=doc, throw=True)
	frappe.has_permission("Studio Page", "create", throw=True)
	if doc.get("owner") != frappe.session.user and access._stored(app_name) is None:
		raise ContractError("You can add pages only to Studio apps you created or that were built from an approved Huf plan")
	return doc


def existing_pages(app_name: str) -> list[dict[str, Any]]:
	return frappe.get_all("Studio Page", filters={"studio_app": app_name}, fields=["name", "page_name", "page_title", "route"], order_by="creation asc", ignore_permissions=True)


def linkable_routes(app_name: str) -> tuple[set[str], dict[str, str | None]]:
	"""(plain routes, {record route: DocType it shows}) of the app's current pages, so new pages can link to them."""
	plain, records = set(), {}
	for page in existing_pages(app_name):
		if not is_record_route(page["route"]):
			plain.add(page["route"])
			continue
		sources = frappe.get_all(
			"Studio Page Resource", filters={"parent": page["name"], "resource_type": "Document List"},
			fields=["document_type", "filters"], ignore_permissions=True,
		)
		shown = (s["document_type"] for s in sources if (frappe.parse_json(s["filters"] or "{}") or {}).get("name"))
		records[page["route"]] = next(shown, None)
	return plain, records


def check_conflicts(app_name: str, review: dict[str, Any]) -> list[dict[str, Any]]:
	"""Reject duplicate routes or titles against the app's current pages; return those pages."""
	pages = existing_pages(app_name)
	routes = {shape(str(p["route"])) for p in pages}
	titles = {title_stem(str(p["page_title"])): p["page_title"] for p in pages}
	problems = []
	for page in review["pages"]:
		if shape(page["route"]) in routes:
			problems.append(f"page route {page['route']!r} is already used in {app_name}")
		if title_stem(page["title"]) in titles:
			problems.append(f"page title {page['title']!r} is already used in {app_name} (by {titles[title_stem(page['title'])]!r})")
	if problems:
		raise ContractError("; ".join(problems) + ". Choose another route or title.")
	return pages


def _stub(name: Any, title: str, route: str) -> dict[str, Any]:
	"""A page known only by its address, enough for navigation."""
	return {"id": "existing_" + re.sub(r"[^A-Za-z0-9_]", "_", str(name)), "title": title, "route": route, "guest_access": False, "layout": []}


def refresh_navigation(app_name: str, existing: list[dict[str, Any]], created: list[dict[str, Any]]) -> list[str]:
	"""Add the new pages to the navigation of the app's earlier drafts; returns the pages changed.

	Only drafts that are exactly what their stored plan compiles to: hand-edited and live content is left alone.
	"""
	from huf.ai.deskai.studio_authoring import plan_store

	changed = []
	for row in existing:
		record, _ = plan_store.load_for_studio_page(row["name"])
		page = frappe.get_doc("Studio Page", row["name"])
		if not plan_store.regenerable(record, page.draft_blocks):
			continue
		known = {p["route"] for p in record["plan"]["pages"]}
		new = [_stub(p["name"], p["title"], p["route"]) for p in created if p["route"] not in known and not is_record_route(p["route"])]
		if not new:
			continue
		plan = {**record["plan"], "pages": [*record["plan"]["pages"], *new]}
		blocks = plan_store.compile_page_blocks(plan, record["page_id"])["blocks"]
		page.draft_blocks = blocks
		page.save()
		plan_store.store_page_plan(app_name, plan_store.make_record(page.name, record["page_id"], plan, blocks, record["params"]))
		changed.append(page.name)
	return changed


def compile_plan_for(review: dict[str, Any], app_doc: Any, pages: list[dict[str, Any]]) -> dict[str, Any]:
	"""The plan the new pages compile from: their own layout plus navigation stubs for the app's existing pages."""
	stubs = [_stub(p["page_name"] or p["name"], p["page_title"], p["route"]) for p in pages]
	app = {**review["app"], "title": app_doc.get("app_title") or review["app"]["title"]}
	return {**review, "app": app, "pages": [*stubs, *review["pages"]]}


def add_pages(review: dict[str, Any], app_name: str, *, params: Mapping[str, Any] | None = None) -> dict[str, Any]:
	"""Create the reviewed pages as drafts inside the existing app. Runs in the approval transaction."""
	from huf.ai.deskai.studio_authoring import access, component_packaging, generic_actions, generic_packaging, plan_store
	from huf.ai.deskai.studio_authoring.drafts import THEME_SCRIPT, component_needs

	if any(page["guest_access"] for page in review["pages"]):
		raise ContractError("Studio draft creation supports signed-in pages only")
	app_doc = authorize(app_name)
	for doctype in ("Studio Page", "Studio Page Resource"):
		if not frappe.db.exists("DocType", doctype):
			raise ContractError("Studio app authoring is unavailable on this site")
	existing = check_conflicts(app_name, review)
	plan = compile_plan_for(review, app_doc, existing)
	compiled = {page["id"]: plan_store.compile_page_blocks(plan, page["id"]) for page in review["pages"]}
	for item in compiled.values():
		for resource in item["resources"]:
			if frappe.db.exists("Studio Page Resource", resource["name"]):
				raise ContractError("A Studio data source ID is already in use")
	needs_generic, needs_lending = component_needs(review)
	if needs_lending and not frappe.db.exists("Studio Component", f"{app_name}/{component_packaging.COMPONENT_ID}"):
		component_packaging.preflight_lending_component(app_name)
		component_packaging.package_lending_component(app_name)
	if needs_generic and not frappe.db.exists("Studio Component", f"{app_name}/{generic_packaging.COMPONENT_ID}"):
		generic_packaging.preflight_generic_component(app_name)
		generic_packaging.package_generic_component(app_name)
	generic_actions.add_specs(app_name, review["actions"])
	access.store_access(app_name, review, merge=True)
	created = []
	for item in review["pages"]:
		spec = compiled[item["id"]]
		page = frappe.get_doc(
			{
				"doctype": "Studio Page",
				"studio_app": app_name,
				"page_title": item["title"],
				"route": item["route"],
				"allow_guest": 0,
				"blocks": [],
				"draft_blocks": spec["blocks"],
				"script": THEME_SCRIPT.read_text(encoding="utf-8"),
				"resources": spec["resources"],
				**({"variables": spec["variables"]} if spec.get("variables") else {}),
			}
		).insert()
		if page.route != item["route"]:
			raise ContractError("Studio changed a reviewed page route")
		plan_store.store_page_plan(app_name, plan_store.make_record(page.name, item["id"], plan, spec["blocks"], params))
		created.append({"name": page.name, "route": page.route, "revision": str(page.modified)})
	titled = [{**made, "title": item["title"]} for made, item in zip(created, review["pages"], strict=True)]
	changed = refresh_navigation(app_name, existing, titled)
	return {
		"app": app_name, "preview_url": f"/dev/{app_doc.route}", "pages": created, "mode": "add_pages",
		**({"navigation_updated": changed} if changed else {}),
	}
