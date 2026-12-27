# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Which flow step sent a message, remembered so its delivery statuses can name the run.

A flow step's send returns a provider message id (wamid). Meta's status webhooks carry that id and nothing about the flow, so
the id is kept for ``TTL_SECONDS`` with the gateway, flow, run and node; ``message.status_changed`` events then carry them.
The note lives in the cache (a lost note only loses the run link of later statuses, never an event).
"""

from __future__ import annotations

import json

import frappe

TTL_SECONDS = 14 * 24 * 3600


def _key(gateway: str, message_id: str) -> str:
	return f"huf_send_trace:{gateway}:{message_id}"


def wamid_of(raw) -> str | None:
	"""The provider message id in a ``whatsapp`` tool result (JSON text), or None."""
	try:
		data = (json.loads(raw) if isinstance(raw, str) else raw).get("data") or {}
		first = (data.get("messages") or [{}])[0]
		return str(data.get("message_id") or first.get("id") or "") or None
	except Exception:
		return None


def remember(gateway: str, message_id: str, run: str, node: str) -> None:
	"""Note that ``run`` sent ``message_id`` from ``node``. Never raises."""
	try:
		flow = frappe.db.get_value("Agent Flow Run", run, "flow_id") if run else None
		frappe.cache().set_value(_key(gateway, message_id), {"run": run, "node": node, "flow": flow}, expires_in_sec=TTL_SECONDS)
	except Exception:
		pass


def recall(gateway: str | None, message_id: str | None) -> dict:
	"""``{"run", "node", "flow"}`` of the step that sent the message, or {}."""
	try:
		return frappe.cache().get_value(_key(gateway or "", message_id or "")) or {}
	except Exception:
		return {}
