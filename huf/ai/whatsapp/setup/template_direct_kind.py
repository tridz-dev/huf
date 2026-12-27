"""The ``WhatsAppTemplate`` config kind for a gateway in direct mode: Huf's own store, no ``frappe_whatsapp`` (Q-7).

A gateway is in direct mode when the site has no ``frappe_whatsapp`` or the gateway has no WhatsApp Account. Its
templates live in ``Huf WhatsApp Template`` (one row per gateway, name and language) and reach Meta with the gateway's
own credential (``templates_direct``). Plan validates with the same rules as the bridge (no Graph call); apply creates,
edits a changed definition (Meta's edit rules apply) and reports ``submitted``; prune with ``prune_external`` deletes.

A manifest with ``library_template_name`` creates the template from Meta's template library (UTILITY only, no body or
components; ``library_template_body_inputs`` / ``library_template_button_inputs`` are passed on). Template Usage rows of a
direct gateway are keyed ``gateway:<gateway name>`` in place of a WhatsApp Account.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.whatsapp.templates_direct import edits, library, ops, store

LIBRARY_KEYS = {"library_template_name", "library_template_body_inputs", "library_template_button_inputs"}


def is_direct(gateway: str, siblings=frozenset()) -> bool:
	"""True when templates of ``gateway`` go through Huf's store rather than frappe_whatsapp."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if not bridge.is_available():
		return True
	if frappe.db.exists("Gateway", gateway):
		return not frappe.db.get_value("Gateway", gateway, "whatsapp_account")
	return ("WhatsAppGateway", gateway) not in siblings  # a gateway created in this apply links an account (bridge)


def usage_key(gateway: str) -> str:
	return f"gateway:{gateway}"


def payload(manifest, body_keys) -> dict[str, Any]:
	spec = manifest.spec
	if spec.get("library_template_name"):
		return {"name": manifest.name, "language": spec["language"], "category": spec["category"],
			**{k: spec[k] for k in LIBRARY_KEYS if k in spec}}
	return {"template_name": manifest.name, "category": spec["category"], "language_code": spec["language"],
		**{k: spec[k] for k in body_keys if k in spec}}


def issues(manifest, body_keys, pointer) -> list[dict[str, Any]]:
	"""Plan-time validation, no Graph call. Library templates are checked against Meta's documented input set."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	label, spec = manifest.label, manifest.spec
	if spec.get("library_template_name"):
		extra = sorted(k for k in body_keys if k in spec)
		problems = [{"field": k, "code": "library_no_components", "message": f"{k} is not allowed with library_template_name."} for k in extra]
		_body, errors = library.validate_library_payload(payload(manifest, body_keys))
		problems += errors
	else:
		error = bridge.validate_create_payload(payload(manifest, body_keys)).get("error")
		problems = (error.get("errors") or [{"field": None, "code": error.get("error"), "message": error.get("message") or error.get("error")}]) if error else []
	return [{"path": pointer(p.get("field")), "code": f"template.{p.get('code') or 'invalid'}", "severity": "error",
		"message": f"{label}: {p.get('message')}"} for p in problems]


def locate(manifest) -> str | None:
	return store.find(manifest.spec["gateway"], manifest.name, manifest.spec["language"])


def _shape(components) -> list:
	"""What decides whether a template changed, without the examples and ids Meta adds when it echoes components."""
	out = []
	for comp in components if isinstance(components, list) else []:
		if not isinstance(comp, dict):
			continue
		buttons = [{k: b.get(k) for k in ("type", "text", "url", "phone_number") if b.get(k)} for b in comp.get("buttons") or [] if isinstance(b, dict)]
		out.append({"type": str(comp.get("type") or "").upper(), "format": str(comp.get("format") or "").upper(),
			"text": comp.get("text") or "", "buttons": buttons})
	return out


def _want_components(manifest, body_keys) -> list:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge
	from huf.ai.gateway_adapters import whatsapp_templates as wt

	checked = bridge.validate_create_payload(payload(manifest, body_keys))
	return wt.build_meta_payload(checked["spec"])["components"] if not checked.get("error") else []


def changed_fields(live, manifest, body_keys) -> list[str]:
	if manifest.spec.get("library_template_name"):
		return [] if (live.get("library_template_name") or "") == manifest.spec["library_template_name"] else ["library_template_name"]
	fields = []
	try:
		stored = json.loads(live.get("components") or "[]")
	except ValueError:
		stored = []
	if _shape(stored) != _shape(_want_components(manifest, body_keys)):
		fields.append("components")
	if str(live.get("category") or "").upper() != manifest.spec["category"]:
		fields.append("category")
	return fields


def sync(manifest, body_keys, exists: bool, fail) -> str:
	"""Create or edit at Meta (``fail`` raises on a refusal); returns the store row name."""
	gateway, data = manifest.spec["gateway"], payload(manifest, body_keys)
	if not exists:
		result = ops.create(gateway, data)
		fail(manifest, result)
		if result.get("recorded") is False:
			fail(manifest, {"success": True, "mirrored": False, "mirror_error": result.get("record_error")})
	else:
		live = frappe.get_doc(store.DOCTYPE, locate(manifest))
		if changed_fields(live, manifest, body_keys):
			if manifest.spec.get("library_template_name"):
				fail(manifest, {"success": False, "error": "library_immutable",
					"message": "A template made from Meta's library cannot be edited; use a new template name."})
			fail(manifest, edits.edit(gateway, data))
	return locate(manifest) or manifest.name


def delete(docname: str) -> dict[str, Any] | None:
	row = frappe.db.get_value(store.DOCTYPE, docname, ["gateway", "template_name", "language"], as_dict=True)
	return edits.delete(row.gateway, row.template_name, row.language) if row else None
