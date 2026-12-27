# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The result a flow run ended with, for the ``flow_run.completed`` event.

A flow's End step has a value (an object such as ``{"ok": true, "wf_effects": [...]}``) that an outside system may want
without reading the run. Events are thin and never carry message bodies or customer data by default, so the output is
opt-in: only the top-level keys named in the site config ``huf_events_run_output_keys`` are included, and the usual
redaction and size cap of ``emit`` apply. Without the setting nothing is added.
"""

from __future__ import annotations

import frappe

CONF_KEY = "huf_events_run_output_keys"


def allowed_keys() -> list[str]:
	raw = frappe.conf.get(CONF_KEY) or []
	return [str(k).strip() for k in (raw.split(",") if isinstance(raw, str) else raw) if str(k).strip()]


def of_run(flow_run, node_id: str | None) -> dict | None:
	"""The allow-listed keys of the End step's object value, or None. Never raises."""
	keys = allowed_keys()
	if not keys or not node_id:
		return None
	try:
		from huf.ai.flow.engine import _context_of, _pinned_version

		nodes = {n.get("id"): n for n in _pinned_version(flow_run).graph.get("nodes", [])}
		if (nodes.get(node_id) or {}).get("type") != "output":
			return None
		value = _context_of(flow_run, None).node_outputs.get(node_id)
	except Exception:
		return None
	if not isinstance(value, dict):
		return None
	picked = {k: value[k] for k in keys if k in value}
	return picked or None
