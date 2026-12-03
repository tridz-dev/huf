"""Server checks for an Agent Procedure Binding whose target is a Flow."""

from __future__ import annotations

import frappe
from frappe import _

from huf.ai.flow.tool_exposure.eligibility import ineligibility_reasons


def load_flow_state(flow_id: str) -> dict:
	"""Everything eligibility needs, read once: the flow row, parsed graph, latest version number."""
	from huf.ai.flow.versions.service import _latest, parse_graph

	row = frappe.db.get_value(
		"Flow Definition",
		flow_id,
		["name", "flow_id", "flow_name", "status", "owner_app", "definition_json", "expose_as_tool", "tool_name",
		 "tool_description", "tool_requires_approval", "exposed_version"],
		as_dict=True,
	)
	if not row:
		return {}
	try:
		graph = parse_graph(row.definition_json)
	except Exception:  # noqa: BLE001 - an unreadable definition is simply ineligible
		graph = None
	return {"row": row, "graph": graph, "latest": _latest(flow_id)}


def eligibility(flow_id: str) -> dict:
	state = load_flow_state(flow_id)
	if not state:
		return {"eligible": False, "reasons": ["The flow was not found."], "state": {}}
	row = state["row"]
	reasons = ineligibility_reasons(row, state["graph"], bool(state["latest"]), row.get("owner_app"))
	return {"eligible": not reasons, "reasons": reasons, "state": state}


def validate_flow_binding(doc) -> None:
	"""Denormalise and guard a Flow binding: the flow must be opted in, eligible and the pinned version real."""
	if not doc.flow:
		frappe.throw(_("flow is required for a Flow binding"))
	info = eligibility(doc.flow)
	state = info["state"]
	if not state:
		frappe.throw(_("Flow {0} does not exist").format(doc.flow))
	if not doc.enabled:
		doc.procedure_id = doc.flow
		return
	row = state["row"]
	if not row.expose_as_tool:
		frappe.throw(_("Flow {0} is not exposed as a tool; the flow owner must opt in first.").format(doc.flow))
	if not info["eligible"]:
		frappe.throw(_("Flow {0} cannot be bound: {1}").format(doc.flow, " ".join(info["reasons"])))
	if not doc.flow_version:
		doc.flow_version = row.exposed_version or state["latest"]["version_number"]
	if not frappe.db.exists("Flow Version", {"flow": doc.flow, "version_number": int(doc.flow_version)}):
		frappe.throw(_("Flow {0} has no version {1}").format(doc.flow, doc.flow_version))
	doc.procedure_id = doc.flow
	doc.version = int(doc.flow_version)
