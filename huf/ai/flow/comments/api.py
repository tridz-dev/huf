# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

from __future__ import annotations

import json

import frappe
from frappe import _


# ---------------------------------------------------------------------------
# Node-level comments (T05-PR13)
#
# Stored as Frappe ``Comment`` rows on the Flow Definition, tagged with the custom field
# ``node_id`` (created by the T05-PR13 patch). A comment whose node is no longer in the flow
# is still returned, flagged ``orphaned``, so discussion is not silently lost.
# ---------------------------------------------------------------------------

NODE_COMMENT_FIELD = "node_id"
NODE_COMMENT_MAX_LENGTH = 2000
NODE_COMMENT_LIST_LIMIT = 500


def ensure_node_comment_field() -> bool:
	"""Make sure the ``node_id`` custom field and its column exist on Comment. Idempotent.

	A site can record the original patch as run without the field or column being present (for example
	after a restore), and then every read fails with "Unknown column". Returns whether the column exists.
	"""
	if frappe.db.has_column("Comment", NODE_COMMENT_FIELD):
		return True
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

	try:
		create_custom_fields(
			{
				"Comment": [
					{
						"fieldname": NODE_COMMENT_FIELD,
						"label": "Flow Node ID",
						"fieldtype": "Data",
						"insert_after": "reference_name",
						"read_only": 1,
						"no_copy": 1,
						"hidden": 1,
					}
				]
			},
			ignore_validate=True,
		)
		frappe.clear_cache(doctype="Comment")
	except Exception:
		frappe.log_error(title="Flow node comments: could not add the node_id field")
		return False
	return frappe.db.has_column("Comment", NODE_COMMENT_FIELD)


def _live_node_ids(flow_id: str) -> set[str]:
	"""Ids of the nodes in the flow's stored definition; empty when the definition is missing or unreadable."""
	raw = frappe.db.get_value("Flow Definition", flow_id, "definition_json")
	try:
		graph = json.loads(raw) if isinstance(raw, str) else (raw or {})
	except ValueError:
		return set()
	nodes = graph.get("nodes") if isinstance(graph, dict) else None
	return {n["id"] for n in nodes or [] if isinstance(n, dict) and n.get("id")}


def _guard_node_comments(flow_id: str | None, action: str) -> None:
	"""Same gate as the flow itself: the flow must exist and the caller must hold ``action`` on it."""
	from huf.ai.flow.app_scope.api_guards import guard_flow
	from huf.ai.flow.runs.access import require_flow_read

	if not flow_id or not frappe.db.exists("Flow Definition", flow_id):
		frappe.throw(_("Flow {0} was not found").format(flow_id), frappe.DoesNotExistError)
	guard_flow(flow_id, action)
	require_flow_read(flow_id)


def _shape_node_comment(row: dict, live_nodes: set[str]) -> dict:
	from huf.ai.flow.api import _utc_iso

	node_id = row.get(NODE_COMMENT_FIELD)
	return {
		"name": row.get("name"),
		"node_id": node_id,
		"content": row.get("content") or "",
		"owner": row.get("owner"),
		"creation": _utc_iso(row.get("creation")),
		"orphaned": node_id not in live_nodes,
	}


@frappe.whitelist()
def list_node_comments(flow_id: str, node_id: str | None = None) -> list[dict]:
	"""Node comments on a flow, oldest first. Optionally only those on ``node_id``. Needs read access to the flow."""
	_guard_node_comments(flow_id, "view")
	if not ensure_node_comment_field():
		return []
	filters = {
		"comment_type": "Comment",
		"reference_doctype": "Flow Definition",
		"reference_name": flow_id,
		NODE_COMMENT_FIELD: node_id if node_id else ["is", "set"],
	}
	rows = frappe.get_all(
		"Comment",
		filters=filters,
		fields=["name", "content", "owner", "creation", NODE_COMMENT_FIELD],
		order_by="creation asc",
		limit=NODE_COMMENT_LIST_LIMIT,
	)
	live = _live_node_ids(flow_id)
	return [_shape_node_comment(row, live) for row in rows]


@frappe.whitelist(methods=["POST"])
def add_node_comment(flow_id: str, node_id: str, content: str) -> dict:
	"""Add a comment to a node of a flow. Needs edit access to the flow, or create permission on Comment."""
	from frappe.utils import escape_html

	_guard_node_comments(flow_id, "edit")
	if not ensure_node_comment_field():
		frappe.throw(_("Node comments are not available on this site yet"))
	if not (
		frappe.has_permission("Flow Definition", "write", doc=flow_id)
		or frappe.has_permission("Comment", "create")
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	if not node_id or node_id not in _live_node_ids(flow_id):
		frappe.throw(_("Node {0} is not in this flow").format(node_id), frappe.ValidationError)
	text = (content or "").strip()
	if not text:
		frappe.throw(_("A comment cannot be empty"), frappe.ValidationError)
	if len(text) > NODE_COMMENT_MAX_LENGTH:
		frappe.throw(
			_("A comment can be at most {0} characters").format(NODE_COMMENT_MAX_LENGTH),
			frappe.ValidationError,
		)

	doc = frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Comment",
			"reference_doctype": "Flow Definition",
			"reference_name": flow_id,
			"content": escape_html(text),
			NODE_COMMENT_FIELD: node_id,
		}
	)
	doc.insert(ignore_permissions=True)
	return _shape_node_comment(
		{
			"name": doc.name,
			"content": doc.content,
			"owner": doc.owner,
			"creation": doc.creation,
			NODE_COMMENT_FIELD: node_id,
		},
		{node_id},
	)
