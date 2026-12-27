"""The ``Huf WhatsApp Template`` records."""

from __future__ import annotations

import json
from typing import Any

import frappe
from frappe.utils import now_datetime

DOCTYPE = "Huf WhatsApp Template"
_FIELDS = (
	"name", "gateway", "template_name", "language", "status", "category", "template_id", "body",
	"library_template_name", "quality_score", "rejected_reason", "created_via", "last_synced",
)


def find(gateway: str, name: str, language: str) -> str | None:
	return frappe.db.get_value(DOCTYPE, {"gateway": gateway, "template_name": name, "language": language}, "name")


def find_by_meta_id(template_id: str, gateway: str | None = None) -> str | None:
	if not template_id:
		return None
	filters: dict[str, Any] = {"template_id": str(template_id)}
	if gateway:
		filters["gateway"] = gateway
	return frappe.db.get_value(DOCTYPE, filters, "name")


def _body_text(components: Any) -> str:
	for comp in components if isinstance(components, list) else []:
		if isinstance(comp, dict) and str(comp.get("type", "")).upper() == "BODY":
			return str(comp.get("text") or "")
	return ""


def upsert(gateway: str, tpl: dict[str, Any], created_via: str = "Meta sync", synced: bool = True) -> tuple[str, bool]:
	"""Write one template as Meta describes it (``id, name, language, status, category, components``).

	Returns ``(docname, created)``. A field Meta did not send keeps its stored value.
	"""
	name, language = str(tpl.get("name") or ""), str(tpl.get("language") or "")
	if not name or not language:
		raise ValueError("A template needs a name and a language.")
	docname = find(gateway, name, language)
	doc = frappe.get_doc(DOCTYPE, docname) if docname else frappe.new_doc(DOCTYPE)
	if not docname:
		doc.update({"gateway": gateway, "template_name": name, "language": language, "created_via": created_via})
	for key, field in (("id", "template_id"), ("status", "status"), ("category", "category"),
			("library_template_name", "library_template_name"), ("rejected_reason", "rejected_reason")):
		if tpl.get(key) not in (None, ""):
			doc.set(field, str(tpl[key]))
	if tpl.get("quality_score") not in (None, ""):
		score = tpl["quality_score"]
		doc.quality_score = str(score.get("score") if isinstance(score, dict) else score)
	if isinstance(tpl.get("components"), list):
		doc.components = json.dumps(tpl["components"])
		doc.body = _body_text(tpl["components"])
	if tpl.get("library_params") is not None:
		doc.library_params = json.dumps(tpl["library_params"])
	if synced:
		doc.last_synced = now_datetime()
	doc.flags.ignore_permissions = True
	doc.save() if docname else doc.insert()
	return doc.name, not docname


def apply_status(template_id: str | None, gateway: str | None, name: str, language: str, status: str | None = None,
		reason: str | None = None, quality: str | None = None, category: str | None = None) -> str | None:
	"""Update the stored row a status, quality or category webhook is about; None when we hold no such row."""
	docname = find_by_meta_id(str(template_id or ""), gateway) or (find(gateway, name, language) if gateway and name else None)
	if not docname:
		return None
	values = {"status": status and str(status).upper(), "rejected_reason": reason, "quality_score": quality,
		"category": category and str(category).upper()}
	changes = {k: v for k, v in values.items() if v}
	if changes:
		frappe.db.set_value(DOCTYPE, docname, changes, update_modified=True)
	return docname


def rows(gateway: str, status: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
	filters: dict[str, Any] = {"gateway": gateway}
	if status:
		filters["status"] = str(status).upper()
	if name:
		filters["template_name"] = name
	return frappe.get_all(DOCTYPE, filters=filters, fields=list(_FIELDS), order_by="template_name asc, language asc",
		limit_page_length=0, ignore_permissions=True)
