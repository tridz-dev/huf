"""Short, user-facing guidance the Hub flow builder adds to its tool results.

The model relays ``user_message`` and follows ``next_step``. Nothing here writes: the helpers read the graph
and, for a draft copy, look up the original flow by name.
"""

from __future__ import annotations

import re

import frappe

NEXT_STEP_PREVIEW = (
	"Now call preview_flow_publish for this flow and show the user its validation and changes. "
	"Offer publish_flow_draft (which asks for approval) only after the user agrees."
)
WEBHOOK_SECRET_MESSAGE = (
	"The webhook trigger has no secret yet. The secret must be set on the trigger step in the canvas "
	"before the flow can be published; the builder cannot set it."
)
_COPY_SUFFIX = re.compile(r" \(copy( \d+)?\)$")


def webhook_secret_missing(graph: dict) -> bool:
	"""True when the flow has a webhook trigger step with no secret set."""
	for node in (graph or {}).get("nodes") or []:
		if isinstance(node, dict) and node.get("type") == "trigger.webhook":
			config = node.get("config") if isinstance(node.get("config"), dict) else {}
			if not config.get("secret"):
				return True
	return False


def original_message(original_id: str, original_name: str, trigger: str | None = None) -> str:
	still = f"Original still runs: {trigger}. " if trigger else ""
	return still + (
		f"This is an unpublished draft copy of '{original_name}'. The original flow ({original_id}) is still Active "
		"and keeps running exactly as before until the copy is published. Publishing the copy does not replace "
		"or stop the original: both would then be Active, so unpublish or archive the original yourself if the "
		"copy should take over."
	)


def copy_info(doc) -> dict:
	"""Fields describing a draft copy of an Active flow; empty when ``doc`` does not look like one.

	A copy is recognised by its ``(copy)`` name suffix and an Active flow with the original name.
	"""
	name = doc.get("flow_name") or ""
	if doc.get("status") != "Draft" or not _COPY_SUFFIX.search(name):
		return {}
	stem = _COPY_SUFFIX.sub("", name)
	rows = frappe.get_all(
		"Flow Definition", filters={"flow_name": stem, "status": "Active"}, fields=["name", "flow_name", "definition_json"], limit_page_length=1
	)
	if not rows:
		return {}
	from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary

	trigger = trigger_summary(rows[0]["definition_json"])
	return {
		"original_trigger": trigger,
		"is_draft_copy": True,
		"original_flow_id": rows[0]["name"],
		"original_still_active": True,
		"user_message": original_message(rows[0]["name"], rows[0]["flow_name"], trigger),
	}


def join_messages(*parts) -> str | None:
	text = " ".join(p for p in parts if p)
	return text or None


def saved_extras(doc, graph: dict) -> dict:
	"""``next_step`` plus a ``user_message`` for a draft that was just saved."""
	info = copy_info(doc)
	extras = {**info, "status": "Draft", "next_step": NEXT_STEP_PREVIEW}
	message = join_messages(info.get("user_message"), WEBHOOK_SECRET_MESSAGE if webhook_secret_missing(graph) else None)
	if message:
		extras["user_message"] = message
	return extras
