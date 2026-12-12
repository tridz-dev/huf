"""Request-time binding and card text for ``publish_flow_draft``.

The approval request is bound to the CURRENT draft fingerprint, computed when the model asks. A fingerprint the
model supplies must match it, or the request is refused before any approval card exists. A snapshot of the
requested draft is kept briefly so that, if the draft changes before approval, the change can be told in words.
"""

from __future__ import annotations

import json

import frappe

SNAPSHOT_TTL = 3600
TOOL = "publish_flow_draft"


class PublishRequestRejected(frappe.ValidationError):
	"""The publish request was refused before an approval card was made; ``str()`` is the plain message."""


def _snapshot_key(flow_id: str, fp: str) -> str:
	return f"huf_flow_publish_snapshot:{flow_id}:{fp}"


def current_state(flow_id: str):
	"""``(doc, graph, fingerprint)`` of the draft as it is now. Raises when the flow is missing or unreadable."""
	from huf.ai.flow.builder import publish

	doc = publish._load(flow_id)
	graph = publish._parse(doc.definition_json)
	return doc, graph, publish.fingerprint(graph)


def bind_request(tool_name: str, args: dict) -> dict:
	"""``args`` for ``publish_flow_draft`` with the fingerprint set to the current one; other tools pass through."""
	if tool_name != TOOL:
		return args
	flow_id = str((args or {}).get("flow_id") or "")
	if not flow_id:
		raise PublishRequestRejected("Say which flow to publish (flow_id), then ask again.")
	try:
		doc, graph, current = current_state(flow_id)
	except frappe.DoesNotExistError:
		raise PublishRequestRejected(f"Flow {flow_id} was not found.") from None
	supplied = str(args.get("fingerprint") or "").strip()
	if supplied and supplied != current:
		raise PublishRequestRejected(
			f"That fingerprint does not match the flow as it is now, so no approval was requested. "
			f"The current fingerprint is {current}. Run preview_flow_publish again, show the user the result, "
			"and call publish_flow_draft with that fingerprint (or leave it out)."
		)
	frappe.cache.set_value(_snapshot_key(flow_id, current), json.dumps(graph), expires_in_sec=SNAPSHOT_TTL)
	return {**args, "fingerprint": current}


def changed_words(flow_id: str, fp: str, graph: dict) -> str:
	"""Plain words for what changed in the draft since the approval was requested."""
	from huf.ai.flow.builder import diff_fallback

	raw = frappe.cache.get_value(_snapshot_key(flow_id, fp))
	try:
		before = json.loads(raw) if isinstance(raw, str) else raw
	except ValueError:
		before = None
	if not isinstance(before, dict):
		return "The flow was edited after the approval was requested."
	diff = diff_fallback.diff_flow(before, graph)
	if diff.get("identical"):
		return "The flow's settings changed after the approval was requested."
	parts = []
	for key, verb in (("added", "added"), ("removed", "removed"), ("changed", "changed")):
		items = diff.get(key) or []
		if items:
			ids = ", ".join(str(i.get("id")) for i in items[:5])
			parts.append(f"{len(items)} step{'s' if len(items) != 1 else ''} {verb} ({ids})")
	edges = diff.get("edges") or {}
	if edges.get("added") or edges.get("removed"):
		parts.append(
			f"{len(edges.get('added') or [])} connection(s) added and {len(edges.get('removed') or [])} removed"
		)
	return "After the approval was requested: " + "; ".join(parts or ["the flow was edited"]) + "."


def summary(args: dict, user: str | None = None) -> dict:
	"""Approval card text: flow name, how it starts and what becomes active."""
	from huf.ai.flow.builder.helpers.trigger_summary import trigger_summary

	args = args or {}
	flow_id = str(args.get("flow_id") or "")
	try:
		doc, graph, _fp = current_state(flow_id)
		name, starts = doc.flow_name or flow_id, trigger_summary(graph)
	except Exception:
		name, starts = flow_id, None
	lines = [f"Makes flow '{name}' Active."]
	if starts:
		lines.append(f"It will start {starts}.")
	lines.append("Nothing runs from it until you approve. Version " + str(args.get("fingerprint") or "")[:12])
	return {
		"action": f"Publish flow '{name}'",
		"recipient_count": None,
		"template": None,
		"channel": None,
		"sample": " ".join(lines),
	}
