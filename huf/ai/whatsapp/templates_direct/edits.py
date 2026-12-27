"""Edit and delete a gateway's template in direct mode (Huf's own store, no ``frappe_whatsapp``).

Edit is Meta's ``POST /{template-id}`` with the FULL definition: the payload is a complete template (the keys ``create``
takes); name and language cannot change. Meta allows an edit only for an APPROVED, REJECTED or PAUSED template, and an
approved one at most once a day and ten times a month; Huf checks the status and reports Meta's own refusal as is. After
an edit the template is PENDING review again. Delete removes one language (``hsm_id``) at Meta, then the stored row.
"""

from __future__ import annotations

from typing import Any, Callable

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters import whatsapp_templates as wt
from huf.ai.whatsapp.templates_direct import client, store

EDITABLE_STATUSES = ("APPROVED", "REJECTED", "PAUSED")


def _row(gateway: str, name: str, language: str) -> dict[str, Any] | None:
	docname = store.find(gateway, name, language)
	if not docname:
		return None
	return frappe.db.get_value(store.DOCTYPE, docname, ["name", "template_id", "status", "category"], as_dict=True)


def _require_manager() -> None:
	from huf.ai.whatsapp.templates_direct.ops import _require_manager as require

	require()


def edit(gateway: str, payload: dict[str, Any], http_post: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Send a changed definition of an existing template (``template_name``, ``language_code`` and the template keys)."""
	_require_manager()
	checked = bridge.validate_create_payload(payload)
	if checked.get("error"):
		return checked["error"]
	name, code, spec, category = checked["name"], checked["language_code"], checked["spec"], checked["category"]
	row = _row(gateway, name, code)
	if not row:
		return bridge._err("not_found", message=f"Huf holds no template {name} ({code}) for this gateway.")
	if not row.template_id:
		return bridge._err("no_template_id", message="This template has no Meta ID yet; sync templates first.")
	status = str(row.status or "").upper()
	if status not in EDITABLE_STATUSES:
		return bridge._err("not_editable", status=status, message=f"Meta allows edits only when a template is approved, rejected or paused (it is {status or 'unknown'}).")
	if spec["header_type"] in wt.MEDIA_HEADER_TYPES and not spec["header_handle"]:
		return bridge._err("media_header_edit_unsupported", message="A media header needs a header_handle to be edited.")
	meta = wt.build_meta_payload(spec)
	body: dict[str, Any] = {"components": meta["components"]}
	if category and category != str(row.category or "").upper():
		body["category"] = category
	try:
		client.post_edit(client.account(gateway), row.template_id, body, http_post)
	except client.DirectError as exc:
		return exc.payload
	store.upsert(gateway, {"name": name, "language": code, "status": "PENDING", "components": meta["components"],
		**({"category": category} if category else {})}, synced=False)
	return {"success": True, "gateway": gateway, "name": name, "language": code, "status": "PENDING", "record": row.name}


def delete(gateway: str, name: str, language: str, http_delete: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Delete one language of a template at Meta and its stored row. Needs ``system.integrations.manage``."""
	from huf.permissions import has_capability

	if not has_capability(frappe.session.user, "system.integrations.manage"):
		raise frappe.PermissionError("Not permitted to delete WhatsApp templates")
	row = _row(gateway, name, language)
	if not row:
		return bridge._err("not_found", message=f"Huf holds no template {name} ({language}) for this gateway.")
	if row.template_id:
		try:
			client.delete_template(client.account(gateway), name, row.template_id, http_delete)
		except client.DirectError as exc:
			return exc.payload
	frappe.delete_doc(store.DOCTYPE, row.name, ignore_permissions=True)
	return {"success": True, "gateway": gateway, "name": name, "language": language}
