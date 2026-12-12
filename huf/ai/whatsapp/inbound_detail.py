# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""System of record for what a user shares on WhatsApp (a location, contact cards).

The business must have exactly what was sent, so the FULL structured payload is kept in
``WhatsApp Inbound Detail``: encrypted at rest (a Password field), readable only by authorised roles through
:func:`get_inbound_detail` (permission check plus an audit Comment that never carries the payload). Nothing is
rounded, dropped or masked for the business. Retention is a business setting
(``Gateway.inbound_detail_retention_days``, falling back to the site config key of the same name): empty keeps
forever and the daily job :func:`purge_expired` erases only rows that carry an explicit expiry.

Rounded / masked copies exist only for technical diagnostics (Gateway Event raw_payload, logs) and are written
only after the detail row exists. Technical logs here never contain payload values; an insert failure is flagged on
the Gateway Event raw_payload (``inbound_detail_error``, error type only) and the original message is kept there.

``expires_on`` semantics: it is fixed when the row is inserted, from the retention in force at that moment. Changing
the retention affects NEW rows only (nothing is erased or kept longer by surprise). To re-apply a changed retention
to existing rows run :func:`recompute_expires_on_action` (System Manager / Huf Admin), or from a shell
``bench --site <site> execute huf.ai.whatsapp.inbound_detail.recompute_expires_on --kwargs "{'gateway_name': '<gateway>'}"``.
"""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe.utils import add_days, now_datetime

from huf.ai.gateway_adapters import whatsapp_inbound as inbound

DOCTYPE = "WhatsApp Inbound Detail"
ERROR_KEY = "inbound_detail_error"


def retention_days(gateway_name: str | None) -> int | None:
	"""Business retention in days; None (the default) means keep forever."""
	value = None
	if gateway_name:
		value = frappe.db.get_value("Gateway", gateway_name, "inbound_detail_retention_days")
	if not value:
		value = frappe.conf.get("inbound_detail_retention_days")
	try:
		days = int(value)
	except (TypeError, ValueError):
		return None
	return days if days > 0 else None


class GatewayMismatch(frappe.ValidationError):
	"""A detail row for this message id already belongs to another gateway; it is never re-pointed."""

	def __init__(self, row_name: str):
		super().__init__(f"Inbound detail for this message belongs to another gateway ({row_name})")


def _existing_row(gateway: str, provider_event_id: str, for_update: bool = False) -> str | None:
	"""The row for this wamid if it belongs to ``gateway``; raises GatewayMismatch if it belongs to another."""
	row = frappe.db.get_value(
		DOCTYPE, {"provider_event_id": provider_event_id}, ["name", "gateway"], as_dict=True, for_update=for_update
	)
	if not row:
		return None
	if row.gateway != gateway:
		raise GatewayMismatch(row.name)
	return row.name


def store_detail(
	gateway: str, provider_event_id: str, kind: str, payload: dict, sender_id: str = "", conversation_id: str = ""
) -> str:
	"""Insert the detail row for one wamid; idempotent per gateway (a replay returns the existing row).

	Raises GatewayMismatch when the wamid already has a row on another gateway. Two simultaneous duplicate
	deliveries are safe: the loser of the unique-key race re-reads the winner's row."""
	existing = _existing_row(gateway, provider_event_id)
	if existing:
		return existing
	days = retention_days(gateway)
	now = now_datetime()
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"gateway": gateway,
			"provider_event_id": provider_event_id,
			"kind": kind,
			"sender_id": sender_id,
			"conversation_id": conversation_id,
			"created_at": now,
			"expires_on": add_days(now, days) if days else None,
			"payload": json.dumps(payload, ensure_ascii=False),
		}
	)
	frappe.db.savepoint("inbound_detail_insert")
	try:
		doc.insert(ignore_permissions=True)  # signed ingress, internal
	except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
		frappe.db.rollback(save_point="inbound_detail_insert")
		winner = _existing_row(gateway, provider_event_id, for_update=True)  # locking read sees the committed row
		if not winner:
			raise
		return winner
	return doc.name


def recompute_expires_on(gateway_name: str | None = None) -> int:
	"""Re-apply the current retention to existing rows (all gateways, or one). Returns the rows updated.

	``expires_on = created_at + retention``; a gateway with no retention gets ``expires_on`` cleared (kept)."""
	filters = {"gateway": gateway_name} if gateway_name else {}
	count = 0
	for row in frappe.get_all(DOCTYPE, filters=filters, fields=["name", "gateway", "created_at", "expires_on"]):
		days = retention_days(row.gateway)
		new = add_days(row.created_at, days) if days and row.created_at else None
		if new != row.expires_on:
			frappe.db.set_value(DOCTYPE, row.name, "expires_on", new, update_modified=False)
			count += 1
	return count


@frappe.whitelist(methods=["POST"])
def recompute_expires_on_action(gateway_name: str | None = None) -> int:
	"""Admin action: re-apply a changed retention to existing rows."""
	frappe.only_for(("System Manager", "Huf Admin"))
	return recompute_expires_on(gateway_name)


def persist_before_scrub(gateway_name: str, event) -> tuple[dict, dict | None, str | None]:
	"""Create the detail row BEFORE any copy is scrubbed.

	Returns ``(raw_payload to store, full message or None, detail name or None)``; the full message travels on
	``event.detail_source`` and is never part of the raw payload. When the insert fails the stored raw payload keeps the ORIGINAL message (nothing
	is lost) and an error type without values is flagged on it."""
	raw = dict(getattr(event, "raw_payload", None) or {})
	source = getattr(event, "detail_source", None)
	if not isinstance(source, dict):
		return raw, None, None
	found = inbound.structured_detail(source)
	if not found:
		return raw, source, None
	kind, payload = found
	frappe.db.savepoint("inbound_detail")
	try:
		name = store_detail(
			gateway_name, event.provider_event_id, kind, payload, getattr(event, "sender_id", "") or "", getattr(event, "conversation_id", "") or ""
		)
	except Exception as exc:
		try:
			frappe.db.rollback(save_point="inbound_detail")
		except Exception:
			pass
		frappe.log_error(title="WhatsApp inbound detail not stored", message=f"{type(exc).__name__} for {kind}")  # no values
		raw["message"] = source  # keep the original: the business must not lose what was sent
		raw[ERROR_KEY] = f"insert_failed:{type(exc).__name__}"
		return raw, source, None
	return raw, source, name


def link_event(detail_name: str | None, event_name: str | None = None, whatsapp_message: str | None = None) -> None:
	"""Attach the Gateway Event / WhatsApp Message the row belongs to (best effort, no payload involved)."""
	if not detail_name:
		return
	values = {k: v for k, v in (("gateway_event", event_name), ("whatsapp_message", whatsapp_message)) if v}
	if values:
		try:
			frappe.db.set_value(DOCTYPE, detail_name, values, update_modified=False)
		except Exception:
			frappe.log_error(title="WhatsApp inbound detail link failed", message="link")


def _row(name: str) -> dict:
	doc = frappe.get_doc(DOCTYPE, name)
	raw = doc.get_password("payload", raise_exception=False)
	try:
		payload = json.loads(raw) if raw else {}
	except ValueError:
		payload = {}
	return {
		"name": doc.name,
		"kind": doc.kind,
		"gateway": doc.gateway,
		"provider_event_id": doc.provider_event_id,
		"gateway_event": doc.gateway_event,
		"sender_id": doc.sender_id,
		"conversation_id": doc.conversation_id,
		"created_at": doc.created_at,
		"expires_on": doc.expires_on,
		"payload": payload,
	}


@frappe.whitelist(methods=["POST"])
def get_inbound_detail(name: str) -> dict[str, Any]:
	"""The full payload for authorised business roles. Every successful read leaves an audit Comment (no payload)."""
	frappe.has_permission(DOCTYPE, "read", doc=name, throw=True)
	detail = _row(name)
	frappe.get_doc(
		{
			"doctype": "Comment",
			"comment_type": "Info",
			"reference_doctype": DOCTYPE,
			"reference_name": name,
			"content": f"Read by {frappe.session.user}",
		}
	).insert(ignore_permissions=True)
	return detail


def get_for_event(gateway_name: str, provider_event_id: str) -> dict | None:
	"""Internal read for server-side flow/agent code running on behalf of the gateway (no audit: not a person's read)."""
	if not provider_event_id:
		return None
	name = frappe.db.get_value(DOCTYPE, {"provider_event_id": provider_event_id, "gateway": gateway_name}, "name")
	return _row(name) if name else None


def purge_expired() -> int:
	"""Daily job: erase rows whose explicit expiry has passed. Rows without an expiry are kept forever."""
	names = frappe.get_all(DOCTYPE, filters=[["expires_on", "is", "set"], ["expires_on", "<", now_datetime()]], pluck="name")
	for name in names:
		frappe.delete_doc(DOCTYPE, name, ignore_permissions=True, force=True)
	return len(names)
