# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""One service call that creates or updates a WhatsApp number: its Integration Settings credential and its Gateway.

Used by the ``WhatsAppGateway`` config kind. The caller has already passed its capability gate, so the writes
here use ``ignore_permissions``. Secrets arrive as a dict (from a consumed stash), are written only into the
encrypted credential rows, and are never returned, logged or put in a diff. The Gateway's business hours,
holidays and consent settings are written in the same call, so a number is never half configured.
"""

from __future__ import annotations

from typing import Any

import frappe

SERVICE = "whatsapp"
SECRET_KEYS = ("access_token", "app_secret", "webhook_verify_token")
PLAIN_KEYS = ("phone_number_id", "business_account_id", "app_id", "graph_api_url", "graph_api_version")


def _settings_doc(name: str | None, label: str):
	if name and frappe.db.exists("Integration Settings", name):
		return frappe.get_doc("Integration Settings", name)
	return frappe.get_doc({"doctype": "Integration Settings", "service": SERVICE, "display_label": label[:140], "is_active": 1})


def upsert_settings(existing: str | None, label: str, plain: dict[str, str], secrets: dict[str, str] | None) -> str:
	"""Create or update the credential. ``plain`` keys set to "" are removed; ``secrets`` is written only when given."""
	doc = _settings_doc(existing, label)
	rows = {row.key: row for row in doc.credentials or []}
	values = {k: v for k, v in plain.items() if k in PLAIN_KEYS}
	values.update({k: v for k, v in (secrets or {}).items() if k in SECRET_KEYS})
	for key, value in values.items():
		value = str(value or "").strip()
		if not value:
			if key in rows:
				doc.remove(rows[key])
			continue
		if key in rows:
			rows[key].value = value
		else:
			doc.append("credentials", {"key": key, "value": value})
	doc.flags.ignore_permissions = True
	doc.save() if doc.get("name") and not doc.is_new() else doc.insert()
	return doc.name


def upsert_gateway(
	name: str,
	fields: dict[str, Any],
	tables: dict[str, list[dict]],
	plain: dict[str, str],
	secrets: dict[str, str] | None = None,
):
	"""Create or update Gateway ``name`` (and its credential) in one call; returns the saved Gateway doc.

	``fields`` are Gateway fieldnames, ``tables`` maps a child table fieldname to its full row list, ``plain`` the
	non-secret credential values and ``secrets`` the secret ones (only when a new set was delivered)."""
	exists = frappe.db.exists("Gateway", name)
	doc = frappe.get_doc("Gateway", name) if exists else frappe.new_doc("Gateway")
	settings = upsert_settings(doc.get("integration_settings") if exists else None, name, plain, secrets)
	if not exists:
		doc.update({"gateway_name": name, "provider": "WhatsApp"})
	doc.update(fields)
	doc.integration_settings = settings
	for fieldname, rows in tables.items():
		doc.set(fieldname, [])
		for row in rows:
			doc.append(fieldname, row)
	doc.flags.ignore_permissions = True
	doc.save() if exists else doc.insert()
	return doc


def remove_gateway(name: str) -> None:
	"""Delete the Gateway and the credential it used, unless another Gateway still uses that credential."""
	settings = frappe.db.get_value("Gateway", name, "integration_settings")
	frappe.delete_doc("Gateway", name, ignore_permissions=True)
	if settings and not frappe.db.exists("Gateway", {"integration_settings": settings}):
		frappe.delete_doc("Integration Settings", settings, ignore_permissions=True, force=True)
