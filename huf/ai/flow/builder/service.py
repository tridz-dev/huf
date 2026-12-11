"""Load, patch, save and fork Draft flows for the Hub flow builder (T06-PR2b).

The pure engine in ``patch.py`` decides what a patch means; this module decides whether it may be stored.

Rules, all enforced here and not in the tool layer:

* only a ``Draft`` flow is patched (an Active flow is never changed: fork it first; an Archived one is refused),
* a flow owned by an app (``owner_app``) is refused: those go through the app,
* the caller needs write permission on that flow,
* ``definition_json`` is permlevel 1. The permlevel bypass is limited to that one field and only used after the
  role and permission checks above; ``owner_app`` (also permlevel 1) is never bypassed and is asserted unchanged,
* the permission envelope of the stored contract is recomputed from the steps, never taken from the model,
* a patch is all or nothing: a structural problem rejects it, unfinished settings come back as warnings.

No ``ignore_permissions``.
"""

from __future__ import annotations

import copy
import json

import frappe
from frappe import _

from huf.ai.flow.builder import patch as patch_engine
from huf.ai.flow.builder import flow_lookup
from huf.ai.flow.builder.helpers import diff_baseline
from huf.ai.tools.hub import flow_guidance as guidance
from huf.ai.flow.builder.patch import PatchError

DEFAULT_LIMITS = {
	"max_nodes": 200,
	"max_rows": 10_000,
	"max_output_bytes": 1_000_000,
	"max_parallel_calls": 4,
	"max_foreach_iterations": 1_000,
	"max_external_calls": 200,
	"max_writes": 100,
	"max_wall_time_ms": 5 * 60 * 1000,
	"fail_closed": True,
}
BYPASS_FIELDS = ["definition_json"]
MAX_NAME = 140
MAX_DESCRIPTION = 1000
PREVIEW_CREATE = (
	"Preview only: nothing was saved and there is no flow_id yet. Call create_flow_draft again with the same "
	"arguments and confirm=true to create the flow; its result carries the flow_id that update_flow_draft needs."
)
PREVIEW_UPDATE = "Preview only: nothing was saved. Call update_flow_draft again with the same ops and confirm=true to save."


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _schemas() -> dict:
	from huf.ai.flow.support.node_schemas import build_node_schemas

	return build_node_schemas()


def _load_graph(doc) -> dict:
	raw = doc.definition_json
	graph = json.loads(raw) if isinstance(raw, str) and raw else (raw or {})
	return graph if isinstance(graph, dict) else {}


def derive_envelope(graph: dict) -> dict:
	"""Permission envelope computed from the steps (mirrors the canvas's ``deriveContract``)."""
	nodes = [n for n in graph.get("nodes") or [] if isinstance(n, dict)]

	def doctypes(*types):
		found = {
			(n.get("config") or {}).get("doctype")
			for n in nodes
			if n.get("type") in types
		}
		return sorted(d for d in found if isinstance(d, str) and d)

	tool_ids = {
		(n.get("config") or {}).get("tool_id") for n in nodes if n.get("type") == "tool.call"
	}
	return {
		"read": [{"doctype": d} for d in doctypes("doc.get")],
		"write": [{"doctype": d} for d in doctypes("doc.create", "doc.update")],
		"http": ["http_request"] if "http_request" in tool_ids else "none",
		"code": ["run_python"] if "run_python" in tool_ids else "none",
	}


def _with_envelope(graph: dict) -> dict:
	graph = copy.deepcopy(graph)
	contract = graph.get("contract")
	if not isinstance(contract, dict):
		contract = graph["contract"] = patch_engine.new_graph(DEFAULT_LIMITS)["contract"]
	contract["permission_envelope"] = derive_envelope(graph)
	return graph


def _usable_tool_names() -> set[str]:
	"""Tool ids a flow step may call: built-in Agent Tool Function records and enabled MCP tools."""
	from huf.ai.flow.listing.tools import list_flow_tools

	return {t.get("name") for t in list_flow_tools() if t.get("name")}


def _check_tools(before: dict, after: dict) -> None:
	"""Every tool a patched step names must exist (so its effect can be classified). Unchanged steps are not re-checked."""

	def tool_ids(graph):
		return {
			n.get("id"): (n.get("config") or {}).get("tool_id")
			for n in graph.get("nodes") or []
			if isinstance(n, dict) and n.get("type") == "tool.call"
		}

	old, new = tool_ids(before), tool_ids(after)
	changed = {nid: tid for nid, tid in new.items() if tid and old.get(nid) != tid}
	if not changed:
		return
	known = _usable_tool_names()
	for node_id, tool_id in sorted(changed.items()):
		if tool_id not in known:
			raise PatchError("TOOL_NOT_FOUND", f"Tool '{tool_id}' does not exist or is not usable in a flow.", node_id)


def _check_valid(graph: dict) -> list[str]:
	"""Raise PatchError for structural problems; return plain-language unfinished items as warnings."""
	from huf.ai.graph.error_copy import describe_errors
	from huf.ai.graph.validation.flow_validation import validate_flow
	from huf.ai.graph.validator import MODE_DRAFT, MODE_PUBLISH

	draft = validate_flow(graph, MODE_DRAFT)
	if not draft.ok:
		raise PatchError("INVALID_GRAPH", describe_errors(graph, draft.errors))
	return validate_flow(graph, MODE_PUBLISH, check_people=False, check_triggers=True).messages(graph)


def _problem_extras(graph: dict) -> dict:
	"""``validation_problems`` (each with a one-line fix) and ``publishable`` for ``graph``, from the publish checks."""
	from huf.ai.flow.builder.helpers import problems
	from huf.ai.graph.error_copy import describe_error
	from huf.ai.graph.validation.flow_validation import validate_flow
	from huf.ai.graph.validator import MODE_PUBLISH

	result = validate_flow(graph, MODE_PUBLISH, check_people=False, check_triggers=True)
	rows = problems.problems_for(graph, result, describe_error)
	extras = {"validation_problems": rows, "publishable": not rows}
	if rows:
		extras["problems_note"] = (
			"This draft cannot be published yet. Apply each fix (or ask the user) with update_flow_draft before "
			"offering to publish; never leave a required setting empty."
		)
	return extras


def _refuse_unless_editable(doc) -> None:
	if doc.get("owner_app"):
		raise PatchError("APP_OWNED", "This flow belongs to an app and is changed through that app.", doc.name)
	if doc.status == "Active":
		raise PatchError(
			"FLOW_ACTIVE",
			"This flow is Active and is never changed in place. Fork it to a Draft first (fork_flow_to_draft).",
			doc.name,
		)
	if doc.status != "Draft":
		raise PatchError("FLOW_NOT_DRAFT", f"A {doc.status} flow cannot be patched. Fork it to a Draft first.", doc.name)


def _get_writable_doc(flow_id: str):
	from huf.ai.flow.app_scope.api_guards import guard_flow

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		flow_lookup.throw_not_found(flow_id)
	guard_flow(flow_id, "edit")
	doc = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "write", doc=doc):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return doc


def _save_graph(doc, graph: dict) -> None:
	"""Store ``graph`` on ``doc``. The bypass covers ``definition_json`` only; callers have checked permissions."""
	owner_before = doc.get("owner_app") or None
	doc.flags.ignore_permlevel_for_fields = list(BYPASS_FIELDS)
	doc.definition_json = json.dumps(graph)
	try:
		doc.save()
	finally:
		doc.flags.ignore_permlevel_for_fields = None
	if (frappe.db.get_value("Flow Definition", doc.name, "owner_app") or None) != owner_before:
		frappe.throw(_("Owner App cannot be changed."), frappe.PermissionError)


def _patch_error_result(exc: PatchError) -> dict:
	return {"ok": False, "applied": False, "error": exc.as_dict()}


# ---------------------------------------------------------------------------
# public operations
# ---------------------------------------------------------------------------


def create_flow_draft(
	name: str, description: str = "", category: str = "", ops: list | None = None, confirm=False, trigger=None
) -> dict:
	"""A new Draft flow, optionally shaped by ``ops`` in the same call.

	With ``trigger`` ({kind, config}) the unset trigger is replaced by that trigger and, when ``ops`` add steps,
	the trigger is wired to the first of them unless ``ops`` connect it. Without it the draft keeps one unset trigger.
	Nothing is saved unless ``confirm`` is true; a preview has no ``flow_id``.
	"""
	from huf.ai.flow.builder import trigger_ops
	from huf.ai.flow.listing import clone

	if not frappe.has_permission("Flow Definition", "create"):
		frappe.throw(_("You are not allowed to create flows"), frappe.PermissionError)
	name = clone.unique_flow_name(name or "")
	graph = patch_engine.new_graph(DEFAULT_LIMITS)
	try:
		applied = []
		if trigger:
			ops = [trigger_ops.trigger_op(trigger), *(ops or [])]
		if ops:
			graph, applied = patch_engine.apply_ops(graph, ops, _schemas())
			_check_tools(patch_engine.new_graph(DEFAULT_LIMITS), graph)
		if trigger:
			trigger_ops.wire_first_step(graph, applied[0].get("node_ids", [None])[0])
		graph = _with_envelope(graph)
		warnings = _check_valid(graph)
	except PatchError as exc:
		return _patch_error_result(exc)
	preview = {
		"name": name, "applied_ops": applied, "summary": patch_engine.summarize(graph), "warnings": warnings,
		**_problem_extras(graph),
	}
	if not confirm:
		return {
			"ok": True, "applied": False, "saved": False, "flow_id": None, "message": PREVIEW_CREATE, "preview": preview,
			"validation_problems": preview["validation_problems"], "publishable": preview["publishable"],
		}
	doc = frappe.get_doc(
		{
			"doctype": "Flow Definition",
			"flow_id": clone._new_flow_id(),
			"flow_name": name,
			"description": (description or "")[:MAX_DESCRIPTION],
			"category": category or "",
			"status": "Draft",
			"definition_json": json.dumps(graph),
		}
	)
	doc.flags.ignore_permlevel_for_fields = list(BYPASS_FIELDS)
	doc.insert()
	doc.flags.ignore_permlevel_for_fields = None
	return guidance.message_first(
		{
			"ok": True,
			"applied": True,
			"saved": True,
			"flow_id": doc.name,
			"flow_name": doc.flow_name,
			"flow_url": flow_lookup.flow_url(doc.name),
			"version": doc.version,
			**preview,
			**guidance.saved_extras(doc, graph, applied),
		}
	)


def update_flow_draft(flow_id: str, ops: list, confirm=False, trigger=None) -> dict:
	"""Apply ``ops`` to a Draft flow. Nothing is saved unless ``confirm`` is true; otherwise the preview is returned.

	``trigger`` ({kind, config}) is the same as a leading ``set_trigger`` op: it changes the flow's trigger in place.
	"""
	from huf.ai.flow.builder import trigger_ops
	from huf.ai.flow.builder.ops_input import coerce_ops

	doc = _get_writable_doc(flow_id)
	try:
		_refuse_unless_editable(doc)
		before = _load_graph(doc)
		if trigger:
			ops = [trigger_ops.trigger_op(trigger), *(coerce_ops(ops) if ops else [])]
		graph, applied = patch_engine.apply_ops(before, ops, _schemas())
		for record in applied:
			if record.get("op") in ("set_trigger", "add_trigger") and record.get("action") in ("created", "replaced"):
				trigger_ops.wire_first_step(graph, record["node_ids"][0])
		_check_tools(before, graph)
		graph = _with_envelope(graph)
		warnings = _check_valid(graph)
	except PatchError as exc:
		return _patch_error_result(exc)
	result = {
		"ok": True,
		"flow_id": doc.name,
		"flow_url": flow_lookup.flow_url(doc.name),
		"applied_ops": applied,
		"summary": patch_engine.summarize(graph),
		"warnings": warnings,
		**_problem_extras(graph),
	}
	if not confirm:
		extras = guidance.saved_extras(doc, graph, applied, saved=False)
		return guidance.message_first(
			{**result, "applied": False, "saved": False, "message": PREVIEW_UPDATE, "version": doc.version, **{k: v for k, v in extras.items() if k == "user_message"}}
		)
	_save_graph(doc, graph)
	return guidance.message_first(
		{**result, "applied": True, "saved": True, "version": doc.version, **guidance.saved_extras(doc, graph, applied)}
	)


def fork_flow_to_draft(flow_id: str) -> dict:
	"""Copy any readable flow (Active and Archived included) into a new Draft the caller owns."""
	from huf.ai.flow.app_scope.api_guards import guard_flow
	from huf.ai.flow.listing import clone

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		flow_lookup.throw_not_found(flow_id)
	guard_flow(flow_id, "view")
	if not frappe.has_permission("Flow Definition", "create"):
		frappe.throw(_("You are not allowed to create flows"), frappe.PermissionError)
	source = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "read", doc=source):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if source.get("owner_app"):
		return _patch_error_result(
			PatchError("APP_OWNED", "This flow belongs to an app and cannot be forked here.", flow_id)
		)
	prepared, needs_setup = clone.prepare_graph(_load_graph(source), from_template=False)
	prepared = _with_envelope(prepared)
	doc = frappe.get_doc(
		{
			"doctype": "Flow Definition",
			"flow_id": clone._new_flow_id(),
			"flow_name": clone.copy_name(source.flow_name),
			"description": (source.description or "")[:MAX_DESCRIPTION],
			"category": source.category or "",
			"status": "Draft",
			"definition_json": json.dumps(prepared),
		}
	)
	doc.flags.ignore_permlevel_for_fields = list(BYPASS_FIELDS)
	doc.insert()
	doc.flags.ignore_permlevel_for_fields = None
	diff_baseline.record_link(doc.name, source.name)
	return guidance.message_first({
		"ok": True,
		"flow_id": doc.name,
		"flow_name": doc.flow_name,
		"flow_url": flow_lookup.flow_url(doc.name),
		"forked_from": source.name,
		"needs_setup": needs_setup,
		"status": "Draft",
		"is_draft_copy": True,
		"original_flow_id": source.name,
		"original_still_active": source.status == "Active",
		"original_trigger": _original_trigger(source),
		"user_message": _fork_message(source),
		"next_step": "Apply the requested changes to this copy with update_flow_draft, then " + guidance.NEXT_STEP_PREVIEW[0].lower() + guidance.NEXT_STEP_PREVIEW[1:],
	})


def _original_trigger(source) -> str | None:
	from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary

	return trigger_summary(source.definition_json) if source.status == "Active" else None


def _fork_message(source) -> str:
	if source.status == "Active":
		from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary

		return guidance.original_message(source.name, source.flow_name, trigger_summary(source.definition_json))
	return f"This is a new draft copy of '{source.flow_name}'. The original is {source.status} and was not changed."
