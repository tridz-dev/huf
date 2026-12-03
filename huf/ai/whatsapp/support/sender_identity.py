# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WhatsApp sender identity: phone or BSUID, and the ``user_changed_*`` system messages.

A sender key is the phone (``from`` / ``wa_id``) or, when Meta sends none, the BSUID (``from_user_id`` /
``user_id``). ``user_changed_number`` and ``user_changed_user_id`` system messages carry the new id.
UNVERIFIED payload shape (Meta docs not re-fetched): ``system.type`` is the change kind, ``system.wa_id``
(``new_wa_id``) is the new phone and ``system.user_id`` (``new_user_id``) the new BSUID; the sender's
previous ids are the message's own ``from`` / ``from_user_id``.

The mapping is stored on the recorded system Gateway Event (``raw_payload.bsuid`` + ``identity_change``);
``gateway_service._whatsapp_linked_sender_ids`` reads it, so consent and window lookups follow the change.
"""

from __future__ import annotations

from typing import Any

import frappe

CHANGE_KINDS = ("user_changed_number", "user_changed_user_id")


def mask_id(value: Any) -> str:
	"""G4: never log or emit a full phone or BSUID."""
	text = str(value or "")
	return f"...{text[-4:]}" if text else ""


def _bridge():
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	return bridge


def _first(*values: Any) -> str:
	return next((str(v).strip() for v in values if v and str(v).strip()), "")


def parse_change(msg: Any) -> dict[str, str] | None:
	"""``{kind, old, new, phone, bsuid}`` for a user_changed_* system message, else None (fail closed on a bad shape)."""
	if not isinstance(msg, dict) or msg.get("type") != "system":
		return None
	system = msg.get("system") if isinstance(msg.get("system"), dict) else {}
	kind = str(system.get("type") or "")
	if kind not in CHANGE_KINDS:
		return None
	bridge = _bridge()
	old_phone = bridge.normalize_phone(msg.get("from"))
	old_bsuid = bridge.normalize_phone(msg.get("from_user_id") or msg.get("user_id"))
	old_bsuid = old_bsuid if bridge.is_bsuid(old_bsuid) else ""
	if kind == "user_changed_number":
		new = bridge.normalize_phone(_first(system.get("wa_id"), system.get("new_wa_id")))
		if not new or bridge.is_bsuid(new):
			return None
		return {"kind": kind, "old": old_phone, "new": new, "phone": new, "bsuid": old_bsuid}
	new = bridge.normalize_phone(_first(system.get("user_id"), system.get("new_user_id")))
	if not bridge.is_bsuid(new):
		return None
	return {"kind": kind, "old": old_bsuid, "new": new, "phone": old_phone, "bsuid": new}


def emit_change(gateway: str, change: dict[str, Any]) -> None:
	"""Publish a masked identity-change event (G4). Never raises."""
	try:
		payload = {
			"gateway": gateway,
			"kind": change.get("kind"),
			"old": mask_id(change.get("old")),
			"new": mask_id(change.get("new")),
		}
		frappe.logger("huf.whatsapp").info(f"WhatsApp {payload['kind']} gateway={gateway} old={payload['old']} new={payload['new']}")
		frappe.publish_realtime("whatsapp_sender_identity_changed", payload, after_commit=True)
	except Exception:
		pass
