"""Create an unpublished, database-backed Studio draft as the current editor."""

# ruff: noqa: TRY003

from __future__ import annotations

from pathlib import Path

import frappe

from huf.ai.deskai.contracts import ContractError
from huf.ai.deskai.studio_authoring.blocks import flatten
from huf.ai.deskai.studio_authoring.component_packaging import (
	package_lending_component,
	preflight_lending_component,
)
from huf.ai.deskai.studio_authoring import access, existing_app, generic_actions, plan_store
from huf.ai.deskai.studio_authoring.generic_packaging import package_generic_component, preflight_generic_component
from huf.ai.deskai.studio_authoring.plan import compile_page, compile_typed_plan, validate_plan


THEME_SCRIPT = Path(__file__).with_name("components") / "theme_sync.js"


def component_needs(review: dict) -> tuple[bool, bool]:
	"""(needs generic component, needs lending component) for the actions the plan's blocks actually use."""
	kinds = {a["id"]: a["kind"] for a in review.get("actions", [])} if review.get("version") == 2 else {}
	used_ids = [
		i
		for page in review.get("pages", [])
		for top in page.get("layout", [])
		for block in flatten([top])
		for i in _action_ids(block)
	] if kinds else []
	generic = any(kinds[i] in generic_actions.GENERIC_KINDS for i in used_ids)
	# The lending component is packaged only when a lending action is actually referenced.
	lending = any(kinds[i] not in generic_actions.GENERIC_KINDS for i in used_ids)
	return generic, lending


def create_draft(plan: object, params: dict | None = None) -> dict:
	"""Create the reviewed outline inside the caller's approval transaction.

	A slug that names an existing, owned Studio app adds the plan's pages to it instead (see existing_app.py).
	`params` are the archetype parameters the plan came from, kept with each page's stored plan.
	"""
	existing = existing_app.find(plan)
	if existing:
		existing_app.authorize(existing)
		return existing_app.add_pages(validate_plan(plan, existing_app=True), existing, params=params)
	review = validate_plan(plan)
	compiled = _compile_draft_pages(review)
	requires_resources = any(page["resources"] for page in compiled)
	kinds = {a["id"]: a["kind"] for a in review.get("actions", [])} if review.get("version") == 2 else {}
	requires_generic_component, requires_lending_component = component_needs(review)
	doctypes = ["Studio App", "Studio Page"]
	if requires_resources:
		doctypes.append("Studio Page Resource")
	if requires_lending_component or requires_generic_component:
		doctypes.append("Studio Component")
	for doctype in doctypes:
		if not frappe.db.exists("DocType", doctype):
			raise ContractError("Studio app authoring is unavailable on this site")
		if doctype != "Studio Page Resource":
			frappe.has_permission(doctype, "create", throw=True)
	is_typed_plan = review.get("version") == 2
	slug = review["app"]["slug"] if is_typed_plan else review["slug"]
	title = review["app"]["title"] if is_typed_plan else review["title"]
	if frappe.db.exists("Studio App", slug) or frappe.db.exists("Studio App", {"route": slug}):
		raise ContractError("A Studio app already uses this name or route")
	if requires_lending_component:
		preflight_lending_component(slug)
	if requires_generic_component:
		preflight_generic_component(slug)
	for page in compiled:
		for resource in page["resources"]:
			if frappe.db.exists("Studio Page Resource", resource["name"]):
				raise ContractError("A Studio data source ID is already in use")
	app = frappe.get_doc(
		{
			"doctype": "Studio App",
			"app_name": slug,
			"app_title": title,
			"route": slug,
			"is_standard": 0,
			"show_on_desktop": 0,
		}
	).insert()
	if app.name != slug or app.app_name != slug or app.route != slug:
		raise ContractError("Studio changed the reviewed app name or route")
	if requires_lending_component:
		package_lending_component(app.name)
	if requires_generic_component:
		package_generic_component(app.name)
	if kinds:
		generic_actions.store_specs(app.name, review["actions"])
	if is_typed_plan:
		access.store_access(app.name, review)
	pages = []
	for item, page_spec in zip(review["pages"], compiled, strict=True):
		page = frappe.get_doc(
			{
				"doctype": "Studio Page",
				"studio_app": app.name,
				"page_title": item["title"],
				"route": item["route"],
				"allow_guest": 0,
				"blocks": [],
				"draft_blocks": page_spec["blocks"],
				"script": THEME_SCRIPT.read_text(encoding="utf-8"),
				"resources": page_spec["resources"],
				**({"variables": page_spec["variables"]} if page_spec.get("variables") else {}),
			}
		).insert()
		if page.route != item["route"]:
			raise ContractError("Studio changed a reviewed page route")
		if is_typed_plan:
			plan_store.store_page_plan(app.name, plan_store.make_record(page.name, item["id"], review, page_spec["blocks"], params))
		pages.append({"name": page.name, "route": page.route, "revision": str(page.modified)})
	return {"app": app.name, "preview_url": f"/dev/{app.route}", "pages": pages}


def _uses_lending_component(block: dict) -> bool:
	"""True for blocks that compile to the packaged lending component."""
	kind = block["kind"]
	if any(_uses_lending_component(inner) for inner in flatten([block])[1:]):
		return True
	if kind == "action_button":
		return True
	if kind == "page_header":
		return "action" in block.get("primary_action", {})
	if kind == "data_table":
		return "row_action" in block or "cta" in block.get("empty", {})
	return False


def _action_ids(block: dict) -> list[str]:
	"""Action IDs a block references (page button, header action, table row action or empty-state button)."""
	found = [block.get("action"), block.get("primary_action", {}).get("action"), block.get("row_action"), block.get("empty", {}).get("cta")]
	return [i for i in found if i]


def _compile_draft_pages(review: dict) -> list[dict]:
	if review.get("version") != 2:
		return [{"blocks": compile_page(page), "resources": []} for page in review["pages"]]
	if any(page["guest_access"] for page in review["pages"]):
		raise ContractError("Studio draft creation supports signed-in pages only")
	compiled = compile_typed_plan(review)
	return [{key: value for key, value in page.items() if key in {"blocks", "resources", "variables"}} for page in compiled]
