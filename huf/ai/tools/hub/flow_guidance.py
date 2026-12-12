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
	"The webhook trigger has no secret yet, and the builder cannot set one. To set it: 1) open the flow in the "
	"canvas, 2) select the webhook trigger step, 3) set Secret (32 to 256 characters), 4) save. The caller then "
	"sends that value in the X-Huf-Secret header. Until then the flow cannot be published."
)
COPY_SUFFIX = re.compile(r" \(copy( \d+)?\)$")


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

	A copy is recognised by the link recorded when it was forked (it survives renames), else by its ``(copy)``
	name suffix and an Active flow with the original name.
	"""
	from huf.ai.flow.builder.helpers import diff_baseline

	fields = ["name", "flow_name", "definition_json"]
	if doc.get("status") != "Draft":
		return {}
	linked = diff_baseline.linked_original(doc.name)
	if linked:
		rows = frappe.get_all("Flow Definition", filters={"name": linked, "status": "Active"}, fields=fields, limit_page_length=1)
	else:
		name = doc.get("flow_name") or ""
		if not COPY_SUFFIX.search(name):
			return {}
		rows = frappe.get_all(
			"Flow Definition", filters={"flow_name": COPY_SUFFIX.sub("", name), "status": "Active"}, fields=fields, limit_page_length=1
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


def message_first(result: dict) -> dict:
	"""``result`` with ``user_message`` as its first key, so the line the model must quote comes first."""
	if not isinstance(result, dict) or "user_message" not in result:
		return result
	return {"user_message": result["user_message"], **{k: v for k, v in result.items() if k != "user_message"}}


def join_messages(*parts) -> str | None:
	text = " ".join(p for p in parts if p)
	return text or None


def trigger_changed(graph: dict, applied: list | None) -> bool:
	"""True when ``applied`` (the applied-op records) set, added or edited a trigger step."""
	types = {n.get("id"): n.get("type") for n in (graph or {}).get("nodes") or [] if isinstance(n, dict)}
	for record in applied or []:
		if record.get("op") in ("set_trigger", "add_trigger"):
			return True
		if record.get("op") == "update_node_config" and str(types.get(record.get("node_id")) or "").startswith("trigger."):
			return True
	return False


def trigger_line(graph: dict, saved: bool = True) -> str:
	"""``Trigger now: daily at 08:00 Asia/Kolkata.`` (or ``If saved, the trigger will be: ...`` for a preview): the flow's real triggers in plain words."""
	from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary

	return ("Trigger now: " if saved else "If saved, the trigger will be: ") + trigger_summary(graph) + "."


def saved_extras(doc, graph: dict, applied: list | None = None, saved: bool = True) -> dict:
	"""``next_step`` plus a ``user_message`` for a draft that was just saved (or previewed, ``saved=False``).

	Order of the message: the draft-copy line ("Original still runs: ...") first, then the trigger line when a
	trigger changed, then the webhook secret note.
	"""
	info = copy_info(doc)
	extras = {**info, "status": "Draft", "next_step": NEXT_STEP_PREVIEW}
	line = trigger_line(graph, saved) if trigger_changed(graph, applied) else None
	message = join_messages(info.get("user_message"), line, WEBHOOK_SECRET_MESSAGE if webhook_secret_missing(graph) else None)
	if message:
		extras["user_message"] = message
	return extras
