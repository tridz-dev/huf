"""Whitelisted API: read a flow's tool eligibility, switch its tool exposure on or off."""

import frappe
from frappe import _

from huf.ai.flow.app_scope.api_guards import guard_flow, guard_huf_flow
from huf.ai.flow.tool_exposure import binding_validation
from huf.ai.flow.tool_exposure.eligibility import tool_name_problem


@frappe.whitelist()
def get_flow_tool_exposure(flow_id: str) -> dict:
	guard_flow(flow_id, "view")
	if not frappe.has_permission("Flow Definition", "read", doc=flow_id):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	info = binding_validation.eligibility(flow_id)
	row = info["state"].get("row") if info["state"] else None
	if not row:
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	return {
		"flow_id": flow_id,
		"eligible": info["eligible"],
		"reasons": info["reasons"],
		"expose_as_tool": bool(row.expose_as_tool),
		"tool_name": row.tool_name,
		"tool_description": row.tool_description,
		"tool_requires_approval": bool(row.tool_requires_approval),
		"exposed_version": row.exposed_version,
	}


@frappe.whitelist(methods=["POST"])
def set_flow_tool_exposure(
	flow_id: str,
	expose_as_tool: int = 0,
	tool_name: str | None = None,
	tool_description: str | None = None,
	tool_requires_approval: int = 0,
) -> dict:
	guard_huf_flow(flow_id)
	if not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	doc = frappe.get_doc("Flow Definition", flow_id)
	if not frappe.has_permission("Flow Definition", "write", doc=doc):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	expose = bool(int(expose_as_tool or 0))
	problem = tool_name_problem(tool_name)
	if problem:
		frappe.throw(_(problem))
	if expose:
		info = binding_validation.eligibility(flow_id)
		if not info["eligible"]:
			frappe.throw(_("Flow {0} cannot be exposed as a tool: {1}").format(flow_id, " ".join(info["reasons"])))
		doc.exposed_version = info["state"]["latest"]["version_number"]
	else:
		doc.exposed_version = None
	doc.expose_as_tool = int(expose)
	doc.tool_name = (tool_name or "").strip() or None
	doc.tool_description = (tool_description or "").strip() or None
	doc.tool_requires_approval = int(bool(int(tool_requires_approval or 0)))
	doc.save()
	return get_flow_tool_exposure(flow_id)
