"""Whitelisted methods for a gateway's templates (Huf's own store; no ``frappe_whatsapp`` needed).

``/api/method/huf.ai.whatsapp.templates_direct.api.<name>``. The caller needs read access to the gateway; create and
sync also need the ``whatsapp.templates.manage`` capability. A refusal by Meta comes back as ``{"success": false,
"error": ...}``.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.whatsapp.templates_direct import ops


def _as_dict(payload: Any) -> dict[str, Any]:
	if isinstance(payload, str):
		try:
			payload = json.loads(payload)
		except ValueError:
			frappe.throw("payload must be a JSON object.", frappe.ValidationError)
	if not isinstance(payload, dict):
		frappe.throw("payload must be an object.", frappe.ValidationError)
	return payload


@frappe.whitelist()
def list_gateway_templates(gateway: str, status: str | None = None, name: str | None = None) -> dict[str, Any]:
	"""The templates Huf holds for a gateway: name, language, status, category, body."""
	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return ops.list_templates(gateway, status, name)


@frappe.whitelist(methods=["POST"])
def create_gateway_template(gateway: str, payload: Any = None) -> dict[str, Any]:
	"""Create a template at Meta with the gateway's own credential and record it. Same payload as the bridge's create."""
	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return ops.create(gateway, _as_dict(payload))


@frappe.whitelist(methods=["POST"])
def sync_gateway_templates(gateway: str) -> dict[str, Any]:
	"""Read every template of the gateway's WhatsApp Business Account from Meta and update Huf's records."""
	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return ops.sync(gateway)


@frappe.whitelist()
def browse_template_library(gateway: str, filters: Any = None) -> dict[str, Any]:
	"""Read-only: Meta's template library through the gateway's credential. Filters: search, topic, usecase, industry, language, name."""
	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return ops.browse_library(gateway, _as_dict(filters) if filters else {})


@frappe.whitelist(methods=["POST"])
def edit_gateway_template(gateway: str, payload: Any = None) -> dict[str, Any]:
	"""Send a changed definition of a template (full payload, same keys as create; name and language stay)."""
	from huf.ai.whatsapp.templates_direct import edits

	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return edits.edit(gateway, _as_dict(payload))


@frappe.whitelist(methods=["POST"])
def delete_gateway_template(gateway: str, name: str, language: str) -> dict[str, Any]:
	"""Delete one language of a template at Meta and in Huf. Needs system.integrations.manage."""
	from huf.ai.whatsapp.templates_direct import edits

	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return edits.delete(gateway, name, language)
