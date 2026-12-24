"""Propose-only tools: each runs the existing propose handler and never applies."""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai.tools.read_tools import _outline, _studio_blocks
from huf.ai.deskai.tools.session import (
	ToolError,
	_proposal,
	_tool,
	resolve_field,
)


# --------------------------------------------------------------------------- propose tools
@_tool(("plan",))
def deskai_propose_plan(context, conversation_id, plan=None):
	"""Store a markdown plan for the user to review; the run then stops until they approve it."""
	from huf.ai.deskai.modes import plan_gate

	if not isinstance(plan, str) or not plan.strip():
		raise ToolError("Supply the plan as non-empty markdown")
	state = plan_gate.store_plan(conversation_id, plan)
	return {
		"version": state["version"],
		"status": "plan_proposed",
		"applied": False,
		"ends_run": True,
		"plan": state["plan"],
		"notice": "The plan is shown to the user for approval. Reply with a one-line summary and stop: "
		"do not call write tools until the user approves it.",
	}


@_tool(("blueprint",))
def deskai_propose_app_blueprint(context, conversation_id, blueprint=None):
	"""Propose creating native forms, lists, reports and a workspace together."""
	from huf.ai.deskai.app_builder import api

	if not isinstance(blueprint, Mapping) or not isinstance(blueprint.get("title"), str):
		raise ToolError("Supply an app blueprint object with a workspace title")
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_app_blueprint",
		propose=api.propose_app_blueprint,
		context=context,
		conversation_id=conversation_id,
		target=(api.TARGET_DOCTYPE, blueprint["title"], "new"),
		args={"blueprint": dict(blueprint)},
		artifact_kind="record",
		artifact_fields=lambda r: {"doctype": "Workspace", "title": r["blueprint"]["title"]},
	)


def _action_fields(action: Mapping) -> list[str]:
	"""Fields an action touches: create actions list them, row actions name one field."""
	fields = action.get("fields")
	if isinstance(fields, list | tuple):
		return [str(f) for f in fields]
	return [str(action["field"])] if action.get("field") else []


@_tool(("blueprint",))
def deskai_propose_studio_app_draft(context, conversation_id, blueprint=None):
	"""Propose an editable Studio app with unpublished pages."""
	from huf.ai.deskai.studio_authoring import api

	app = blueprint.get("app", blueprint) if isinstance(blueprint, Mapping) else None
	if not isinstance(app, Mapping) or not isinstance(app.get("slug"), str):
		raise ToolError("Supply a Studio blueprint with an app route slug")
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=api.CONFIRM_METHOD,
		propose=api.propose_studio_app_draft,
		context=context,
		conversation_id=conversation_id,
		target=(api.TARGET_DOCTYPE, app["slug"], "new"),
		args={"blueprint": dict(blueprint)},
		artifact_kind="record",
		artifact_fields=lambda review: {
			"doctype": "Studio App",
			"title": review["blueprint"].get("app", review["blueprint"])["title"],
			**{
				f"Action {index}": f"{action['id']} ({action['kind']}) on {action['doctype']}: {', '.join(_action_fields(action))}"
				for index, action in enumerate(review["blueprint"].get("actions", []), start=1)
			},
		},
	)


@_tool(("params",))
def deskai_propose_studio_page(context, conversation_id, params=None):
	"""Propose one Studio page from a small archetype parameter JSON. Never creates it."""
	from huf.ai.deskai.studio_authoring import api, archetypes, existing_app
	from huf.ai.deskai.studio_authoring.plan import validate_plan

	if isinstance(params, str):
		try:
			params = json.loads(params)
		except ValueError as exc:
			raise ToolError(
				'params must be a JSON object such as {"app": "new:Library", "archetype": "work_queue", '
				'"title": "Open loans", "doctype": "Loan", "fields": ["book", "status"]}'
			) from exc
	if not isinstance(params, Mapping):
		raise ToolError("params must be an object with app, archetype, title, doctype and fields")
	params = dict(params)
	plan = archetypes.build_plan(params, archetypes.frappe_fields)
	existing = existing_app.find(plan)
	if existing:
		existing_app.authorize(existing)
	blueprint = validate_plan(plan, existing_app=bool(existing))
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=api.CONFIRM_METHOD,
		propose=api.propose_studio_app_draft,
		context=context,
		conversation_id=conversation_id,
		target=(api.TARGET_DOCTYPE, blueprint["app"]["slug"], "new"),
		args={"blueprint": blueprint, "params": params},
		artifact_kind="record",
		artifact_fields=lambda review: {
			"doctype": "Studio App",
			"title": review["blueprint"]["app"]["title"],
			**{
				f"Action {index}": f"{action['id']} ({action['kind']}) on {action['doctype']}: {', '.join(_action_fields(action))}"
				for index, action in enumerate(review["blueprint"].get("actions", []), start=1)
			},
		},
	)


def _studio_target(context: dict[str, Any]) -> tuple[Any, str]:
	if context["doctype"] != "Studio Page" or not context["docname"]:
		raise ToolError("open the Studio page first: the active record is not a Studio Page")
	page = frappe.get_doc("Studio Page", context["docname"])
	page.check_permission("read")
	return page, str(page.modified)


def _resolve_block(blocks: list, section_id, text_block_id, current_text) -> tuple[str, str]:
	rows = _outline(blocks)
	if section_id and text_block_id:
		return str(section_id), str(text_block_id)
	if not isinstance(current_text, str) or not current_text.strip():
		raise ToolError("give section_id and text_block_id, or the exact current_text of the block to change")
	matches = [r for r in rows if r["text"].strip() == current_text.strip() and len(r["text"]) < 300]
	if len(matches) != 1:
		raise ToolError(
			f"current_text matched {len(matches)} text blocks; call deskai_get_context and use section_id and text_block_id"
		)
	return matches[0]["section_id"], matches[0]["text_block_id"]


@_tool(("text", "section_id", "text_block_id", "current_text"))
def deskai_propose_studio_text(
	context, conversation_id, text=None, section_id=None, text_block_id=None, current_text=None
):
	"""Propose changing one literal text block in the open Studio page draft. Never applies."""
	from huf.ai.deskai import studio_action_api as api

	page, revision = _studio_target(context)
	section, block = _resolve_block(_studio_blocks(page), section_id, text_block_id, current_text)
	args = {"app_name": page.studio_app, "section_id": section, "text_block_id": block, "text": text}
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_studio_draft",
		propose=api.propose_studio_draft,
		context=context,
		conversation_id=conversation_id,
		target=("Studio Page", page.name, revision),
		args=args,
		artifact_kind="draft_diff",
		artifact_fields=lambda r: {
			"target": {"doctype": "Studio Page", "docname": page.name},
			"section_id": section,
			"text_block_id": block,
			"before_text": r["before_text"],
			"after_text": r["after_text"],
			"draft_only": True,
		},
	)


@_tool(())
def deskai_propose_studio_publish(context, conversation_id):
	"""Propose publishing the open Studio page draft. Never publishes."""
	from huf.ai.deskai import studio_publish_api as api

	page, revision = _studio_target(context)
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_studio_publish",
		propose=api.propose_studio_publish,
		context=context,
		conversation_id=conversation_id,
		target=("Studio Page", page.name, revision),
		args={"app_name": page.studio_app},
		artifact_kind="studio_preview",
		artifact_fields=dict,
	)


def _route_from_title(title: str) -> str:
	slug = re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")[:100]
	if not slug:
		raise ToolError("a title is needed to derive the route")
	return slug


@_tool(("template", "title", "values", "route", "published"))
def deskai_propose_web_page(
	context, conversation_id, template=None, title=None, values=None, route=None, published=False
):
	"""Propose a Web Page built from a Web Template's declared fields. Never creates it."""
	from huf.ai.deskai import webpage_action_api as api

	if not isinstance(template, str) or not frappe.db.exists("Web Template", template):
		raise ToolError("template must be an existing Web Template; call deskai_list_web_templates")
	if not isinstance(values, Mapping):
		raise ToolError("values must be an object keyed by the template's field names")
	revision = str(frappe.db.get_value("Web Template", template, "modified"))
	args = {
		"title": title,
		"route": route or _route_from_title(title),
		"published": published is True,
		"values": dict(values),
	}
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_web_page_create",
		propose=api.propose_web_page_create,
		context=context,
		conversation_id=conversation_id,
		target=("Web Template", template, revision),
		args=args,
		artifact_kind="record",
		artifact_fields=lambda r: {"doctype": "Web Page", "operation": "create", **r},
	)


@_tool(("report_name", "ref_doctype", "fields", "filters", "order_by", "page_length"))
def deskai_propose_report(
	context,
	conversation_id,
	report_name=None,
	ref_doctype=None,
	fields=None,
	filters=None,
	order_by=None,
	page_length=20,
):
	"""Propose creating or updating a Report Builder report. Never saves it."""
	from huf.ai.deskai import report_action_api as api

	if not isinstance(report_name, str) or not report_name.strip():
		raise ToolError("report_name is required")
	if not isinstance(ref_doctype, str) or not frappe.db.exists("DocType", ref_doctype):
		raise ToolError("ref_doctype must be an existing DocType")
	existing = frappe.db.get_value("Report", report_name, "modified")
	revision = str(existing) if existing else api.NEW_REVISION
	rules = []
	if filters not in (None, {}):
		if not isinstance(filters, Mapping):
			raise ToolError("filters must be an object: {field: value} or {field: [operator, value]}")
		for raw_field, spec in filters.items():
			field = resolve_field(ref_doctype, raw_field)
			op, value = (
				("=", spec)
				if not isinstance(spec, list)
				else (spec[0] if spec else None, spec[1] if len(spec) == 2 else None)
			)
			rules.append([field, op, value])
	if isinstance(fields, list) and isinstance(ref_doctype, str) and frappe.db.exists("DocType", ref_doctype):
		fields = [resolve_field(ref_doctype, f) for f in fields]
	args = {
		"report_name": report_name,
		"ref_doctype": ref_doctype,
		"fields": fields,
		"filters": rules,
		"page_length": page_length,
	}
	if order_by:
		if isinstance(order_by, Mapping) and isinstance(order_by.get("field"), str):
			order_by = {**order_by, "field": resolve_field(ref_doctype, order_by["field"])}
		args["order_by"] = order_by
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_report_save",
		propose=api.propose_report_save,
		context=context,
		conversation_id=conversation_id,
		target=("Report", report_name, revision),
		args=args,
		artifact_kind="report_result",
		artifact_fields=lambda r: dict(r),
	)


@_tool(("module", "page_name", "title", "island", "roles"))
def deskai_propose_desk_page(
	context, conversation_id, module=None, page_name=None, title=None, island=None, roles=None
):
	"""Propose registering an installed Frappe UI island as a Desk Page. Never registers it."""
	from huf.ai.deskai import page_action_api as api

	if not isinstance(module, str) or not frappe.db.exists("Module Def", module):
		raise ToolError("module must be an existing Module Def")
	revision = str(frappe.db.get_value("Module Def", module, "modified"))
	args = {"module": module, "page_name": page_name, "title": title, "island": island, "roles": roles}
	return _proposal(
		kind=api.ACTION_KIND,
		confirm_method=f"{api.__name__}.confirm_desk_page",
		propose=api.propose_desk_page,
		context=context,
		conversation_id=conversation_id,
		target=("Module Def", module, revision),
		args=args,
		artifact_kind="record",
		artifact_fields=lambda r: {"doctype": "Page", "operation": "create", **r},
	)


# --------------------------------------------------------------------------- published argument schemas
# Huf builds the provider function schema from `tool_params_schema` (see Agent Tool Function.prepare_function_params),
# so the model sees typed keys, enums and limits instead of a prose-only object. Both are generated from the
# live block/pattern registries and validation constants; nothing here is hand-copied.
def _wrap(schema: dict) -> dict:
	return {"type": "object", "properties": {"blueprint": schema}, "required": ["blueprint"]}


def _studio_page_schema() -> dict:
	from huf.ai.deskai.studio_authoring import archetypes as a

	text = {"type": "string"}
	params = {
		"app": {"type": "string", "description": "existing app slug, or new:<App title>"},
		"archetype": {"type": "string", "enum": [*a.ARCHETYPES, *a.ALIASES]},
		"title": {"type": "string", "maxLength": 80},
		"doctype": {"type": "string", "description": "an existing DocType"},
		"fields": {"type": "array", "items": text, "description": f"fieldnames or labels, up to {a.MAX_COLUMNS} columns"},
		"route": {"type": "string", "description": "page route such as /open-loans (existing app only; a new app's page is /); a record page needs one parameter: /customers/:customer"},
		"filters": {"type": "array", "items": {"type": "array"}, "description": "[field, operator, value]; operators: " + ", ".join(a.OPERATORS)},
		"group_by": text,
		"date_field": text,
		"title_field": text,
		"search_field": text,
		"primary_action": {"type": "object", "description": "{kind: " + "|".join(a.ACTION_KINDS) + ", field, to}"},
		"app_title": text,
		"sort": {},
		"limit": {"type": "integer", "minimum": 1, "maximum": a.MAX_LIMIT},
		"load_more": {"type": "boolean", "description": "list pages: a Load more button and the true total"},
		"filter_field": {"type": "string", "description": "Select field shown as filter chips over all records"},
		"opens": {"type": "string", "description": "list pages: route of a record page of this app, e.g. /customers/:customer; the whole row opens it"},
		"back": {"type": "string", "description": "record page: route of the list page it is opened from"},
		"related": {"type": "array", "items": {"type": "object"}, "description": "record page: up to 3 lists {doctype, title, fields, link_field?, sort?, limit?, empty?, opens?}"},
	}
	return {
		"type": "object",
		"properties": {
			"params": {"type": "object", "properties": params, "required": sorted(a.REQUIRED), "additionalProperties": False}
		},
		"required": ["params"],
	}


def _publish_schemas() -> None:
	from huf.ai.deskai.app_builder.schema import published_blueprint_schema
	from huf.ai.deskai.studio_authoring.schema import published_plan_schema

	deskai_propose_app_blueprint.tool_params_schema = _wrap(published_blueprint_schema())
	deskai_propose_studio_app_draft.tool_params_schema = _wrap(published_plan_schema())
	deskai_propose_studio_page.tool_params_schema = _studio_page_schema()


_publish_schemas()
