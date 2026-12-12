"""One plain-words line describing how a flow starts ("daily at 09:00 Asia/Kolkata"). Pure, read-only."""

from __future__ import annotations

import json

_WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
_LABELS = {
	"trigger.webhook": "when an outside system calls its webhook",
	"trigger.app": "only when its Huf app starts it",
	"trigger.gateway": "when a chat message arrives",
	"trigger.whatsapp": "when a WhatsApp message arrives",
	"trigger.telegram": "when a Telegram message arrives",
	"trigger.manual": "only when started by hand",
	"trigger.unset": "no trigger set (it never starts by itself)",
}


def _cron_words(cron: str, zone: str) -> str:
	parts = str(cron or "").split()
	suffix = f" {zone}" if zone else ""
	if len(parts) != 5:
		return f"on schedule '{cron}'{suffix}"
	minute, hour, dom, month, dow = parts
	if minute.isdigit() and hour.isdigit() and dom == "*" and month == "*":
		clock = f"{int(hour):02d}:{int(minute):02d}{suffix}"
		if dow == "*":
			return f"daily at {clock}"
		if dow.isdigit() and int(dow) in range(8):
			return f"every {_WEEKDAYS[int(dow) % 7]} at {clock}"
		if dow == "1-5":
			return f"every weekday at {clock}"
	return f"on schedule '{cron}'{suffix}"


def _graph(raw) -> dict:
	try:
		raw = json.loads(raw) if isinstance(raw, str) and raw else raw
	except ValueError:
		return {}
	return raw if isinstance(raw, dict) else {}


def trigger_summary(graph_or_json) -> str:
	"""How the flow starts, in one phrase; "no trigger set" when it has none."""
	graph = _graph(graph_or_json)
	nodes = [
		n
		for n in graph.get("nodes") or []
		if isinstance(n, dict) and str(n.get("type", "")).startswith("trigger.")
	]
	if not nodes:
		return _LABELS["trigger.unset"]
	phrases = []
	for node in nodes:
		kind = node.get("type")
		config = node.get("config") if isinstance(node.get("config"), dict) else {}
		if kind == "trigger.schedule":
			phrases.append(
				_cron_words(config.get("cron"), config.get("time_zone") or "")
				if config.get("cron")
				else "on a schedule that is not set yet"
			)
		elif kind == "trigger.doc-event":
			phrases.append(
				f"when a {config.get('doctype') or 'document'} is changed ({config.get('event') or 'event not set'})"
			)
		else:
			phrases.append(_LABELS.get(kind, f"by {kind}"))
	return "; ".join(phrases)
