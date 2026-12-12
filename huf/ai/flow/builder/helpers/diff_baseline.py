"""What a draft is compared against in the publish preview, and the link a draft copy keeps to its original.

A draft with its own published version is compared against that version. A draft copy that was never published
is compared against the current definition of the flow it was copied from, so only what the user changed shows.
Any other unpublished flow is compared against an empty flow (everything is new).

The link is stored as an ``Info`` comment on the copy (the graph schema has no room for it and the DocType has
no field for it), so it survives renames; the older ``(copy)`` name rule is the fallback for copies made before.
"""

from __future__ import annotations

import json

import frappe

LINK_PREFIX = "huf:forked_from="
COMPARED_AGAINST_ORIGINAL = "Compared with the original flow '{0}' by name, so only your changes are listed."
UNREADABLE_NOTE = "The original flow could not be read, so every step of this copy is listed as new."


def record_link(draft_name: str, original_name: str) -> None:
	"""Remember which flow ``draft_name`` was copied from. Never raises: a missing link only means a coarser diff."""
	try:
		frappe.get_doc({
			"doctype": "Comment", "comment_type": "Info", "reference_doctype": "Flow Definition",
			"reference_name": draft_name, "content": LINK_PREFIX + original_name,
		}).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="Flow copy link not recorded")


def linked_original(draft_name: str) -> str | None:
	rows = frappe.get_all(
		"Comment",
		filters={"comment_type": "Info", "reference_doctype": "Flow Definition", "reference_name": draft_name, "content": ["like", LINK_PREFIX + "%"]},
		fields=["content"], order_by="creation asc", limit_page_length=1,
	)
	return rows[0]["content"][len(LINK_PREFIX):].strip() if rows else None


def original_id(doc) -> str | None:
	"""Id of the flow a draft is a copy of: the recorded link, else the ``(copy)`` name rule against an Active flow."""
	linked = linked_original(doc.name)
	if linked:
		return linked
	from huf.ai.tools.hub.flow_guidance import COPY_SUFFIX

	name = doc.get("flow_name") or ""
	if not COPY_SUFFIX.search(name):
		return None
	rows = frappe.get_all("Flow Definition", filters={"flow_name": COPY_SUFFIX.sub("", name), "status": "Active"}, fields=["name"], limit_page_length=1)
	return rows[0]["name"] if rows else None


def _parse(raw) -> dict:
	try:
		graph = json.loads(raw) if isinstance(raw, str) and raw else raw
	except (TypeError, ValueError):
		graph = None
	return graph if isinstance(graph, dict) else {}


def newest_version_graph(flow_id: str) -> dict | None:
	rows = frappe.get_all("Flow Version", filters={"flow": flow_id}, fields=["definition_json"], order_by="version_number desc", limit_page_length=1)
	return _parse(rows[0]["definition_json"]) if rows else None


def _readable(flow_id: str) -> bool:
	try:
		from huf.ai.flow.app_scope.api_guards import guard_flow

		guard_flow(flow_id, "view")
		return bool(frappe.db.exists("Flow Definition", flow_id)) and frappe.has_permission("Flow Definition", "read", doc=flow_id)
	except Exception:
		return False


def baseline(doc) -> tuple[dict, dict]:
	"""``(graph, info)`` to diff ``doc`` against. ``info`` has ``flow_id``/``flow_name`` when the original is the
	baseline, or a ``note`` when it is named but cannot be read by the caller (its content is never used)."""
	own = newest_version_graph(doc.name)
	if own is not None:
		return own, {}
	original = original_id(doc)
	if not original or original == doc.name:
		return {}, {}
	if not _readable(original):
		return {}, {"note": UNREADABLE_NOTE}
	graph = newest_version_graph(original)
	row = frappe.db.get_value("Flow Definition", original, ["flow_name", "definition_json"], as_dict=True)
	name = row.flow_name or original
	return (graph if graph is not None else _parse(row.definition_json)), {
		"flow_id": original, "flow_name": name, "note": COMPARED_AGAINST_ORIGINAL.format(name),
	}
