# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Write one thin event to the outbox.

``emit`` is called from the places where something changes (a delivery status, a template review, a flow step, a handoff,
a config apply). It never raises: an outbox that cannot be written must not break the thing it reports. The row is written
in the caller's transaction, so an event exists only if the change it reports was kept.

An event carries ids and states, never message bodies. ``data`` is redacted (secret-shaped values masked) and capped.
``transition_key`` makes the event once per transition: a second ``emit`` of the same type, subject and key is dropped, so a
provider that redelivers a webhook adds nothing.
"""

from __future__ import annotations

import hashlib
import json

import frappe

DOCTYPE = "Huf Event"
MAX_DATA_BYTES = 2048
DISABLED_CONF = "huf_events_disabled_types"


def _disabled(event_type: str) -> bool:
	off = frappe.conf.get(DISABLED_CONF) or []
	return event_type in off or "*" in off


def dedupe_key(event_type: str, subject_kind: str, subject_name: str, transition_key) -> str | None:
	if transition_key in (None, ""):
		return None
	raw = json.dumps([event_type, subject_kind, subject_name, str(transition_key)], ensure_ascii=False)
	return hashlib.sha256(raw.encode()).hexdigest()[:48]


def _thin(data: dict | None) -> str | None:
	if not data:
		return None
	from huf.ai.secrets import redact

	text = json.dumps(redact(data), default=str, ensure_ascii=False)
	if len(text.encode()) > MAX_DATA_BYTES:
		text = json.dumps({"truncated": True}, ensure_ascii=False)
	return text


def emit(
	event_type: str,
	subject_kind: str,
	subject_name: str,
	*,
	data: dict | None = None,
	gateway: str | None = None,
	flow: str | None = None,
	bundle: str | None = None,
	run_id: str | None = None,
	operation_id: str | None = None,
	transition_key=None,
) -> str | None:
	"""Append an event. Returns its id, or None when it was dropped (disabled type, repeat, or a write failure)."""
	try:
		if _disabled(event_type):
			return None
		key = dedupe_key(event_type, subject_kind, str(subject_name), transition_key)
		if key and frappe.db.exists(DOCTYPE, {"dedupe_key": key}):
			return None
		doc = frappe.get_doc(
			{
				"doctype": DOCTYPE,
				"event_type": event_type,
				"occurred_at": frappe.utils.now_datetime(),
				"subject_kind": subject_kind,
				"subject_name": str(subject_name)[:140],
				"gateway": gateway or None,
				"flow": flow or None,
				"bundle": bundle or None,
				"actor": frappe.session.user,
				"run_id": run_id or None,
				"operation_id": operation_id or None,
				"dedupe_key": key,
				"data": _thin(data),
			}
		)
		doc.flags.ignore_permissions = True
		doc.flags.ignore_links = True
		doc.insert()
		return str(doc.name)
	except frappe.DuplicateEntryError:
		return None  # a concurrent writer recorded the same transition first
	except Exception:
		try:
			frappe.logger("huf.events").warning("event %s not recorded", event_type, exc_info=True)
		except Exception:
			pass
		return None
