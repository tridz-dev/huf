# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""Local ``WhatsApp Templates`` row helpers split out of ``whatsapp_bridge``: Meta component parsing and button rows."""

from __future__ import annotations

from typing import Any

import frappe
import frappe.utils

from huf.ai.gateway_adapters import whatsapp_templates as wt
from huf.ai.gateway_adapters.whatsapp_parts.bridge_utils import _button_sig

_DATA_COLUMN_LEN = 140


_LOCAL_HEADER_TYPES = ("TEXT", "IMAGE", "DOCUMENT")  # the WhatsApp Templates.header_type options


def _local_header_type(fmt: Any) -> str:
	"""header_type for the local row: Meta's format when the doctype can hold it, else '' (VIDEO / LOCATION are
	never mislabelled; the true format lives in the Template Extra's ``header_format``)."""
	fmt = str(fmt or "").upper()
	return fmt if fmt in _LOCAL_HEADER_TYPES else ""


_META_BUTTON_TYPES = {
	"URL": "Visit Website",
	"PHONE_NUMBER": "Call Phone",
	"QUICK_REPLY": "Quick Reply",
	"FLOW": "Flow",
	"MPM": "Multi-Product Message",
	"CATALOG": "Catalog",
	"COPY_CODE": wt.DOCTYPE_BUTTON_TYPE["COPY_CODE"],
}


SYNC_FIELDS = (
	"id,name,status,rejected_reason,quality_score,category,previous_category,correct_category,"
	"language,parameter_format,components,message_send_ttl_seconds"
)


def _local_template(account_name: str, name: str, language: str) -> str | None:
	"""Docname of the local row for a Meta template (name + language), or None."""
	langs = [language, language.replace("-", "_")] if language else [None]
	for field in ("actual_name", "template_name"):
		for lang in langs:
			filters: dict[str, Any] = {"whatsapp_account": account_name, field: name}
			if lang:
				filters["language_code"] = lang
			found = frappe.db.get_value("WhatsApp Templates", filters, "name")
			if found:
				return found
		if language:  # legacy rows without a language code still match by name
			found = frappe.db.get_value(
				"WhatsApp Templates",
				{"whatsapp_account": account_name, field: name, "language_code": ["in", ["", None]]},
				"name",
			)
			if found:
				return found
	return None


def _parse_meta_components(components: Any) -> dict[str, Any]:
	"""Meta ``components`` -> WhatsApp Templates fields (``header_type``, ``header``, ``footer``,
	``template``, ``sample_values``) plus ``buttons`` child-row dicts. Absent parts stay empty."""
	out: dict[str, Any] = {"header_type": "", "header": "", "footer": "", "template": "", "sample_values": "", "buttons": [], "header_format": ""}
	for comp in components if isinstance(components, list) else []:
		if not isinstance(comp, dict):
			continue
		ctype = str(comp.get("type") or "").upper()
		if ctype == "HEADER":
			fmt = str(comp.get("format") or "").upper()
			out["header_type"] = _local_header_type(fmt)
			out["header_format"] = fmt
			if fmt == "TEXT":
				out["header"] = comp.get("text") or ""
		elif ctype == "FOOTER":
			out["footer"] = comp.get("text") or ""
		elif ctype == "BODY":
			out["template"] = comp.get("text") or ""
			body_text = (comp.get("example") or {}).get("body_text")
			if body_text and body_text[0]:
				out["sample_values"] = ",".join(str(v) for v in body_text[0])
		elif ctype == "BUTTONS":
			for i, btn in enumerate(comp.get("buttons") or [], start=1):
				btype = _META_BUTTON_TYPES.get(btn.get("type"))
				if not btype:
					continue
				row: dict[str, Any] = {"button_type": btype, "button_label": btn.get("text"), "sequence": i}
				if btn.get("type") == "URL":
					row["website_url"] = btn.get("url")
					row["url_type"] = "Dynamic" if "{{" in str(btn.get("url") or "") else "Static"
					if btn.get("example"):
						row["example_url"] = ",".join(btn["example"])
						if len(row["example_url"]) > _DATA_COLUMN_LEN:
							# Meta sample link (often a long signed CDN URL): not needed to send, so dropped
							row.pop("example_url")
				elif btn.get("type") == "COPY_CODE":
					row["example_url"] = str(btn.get("example") or "")[:_DATA_COLUMN_LEN]
				elif btn.get("type") == "PHONE_NUMBER":
					row["phone_number"] = btn.get("phone_number")
				out["buttons"].append(row)
	return out


def _write_buttons(parent: str, rows: list[dict[str, Any]]) -> None:
	"""Replace the ``WhatsApp Button`` children of a template with ``rows`` (no controller hooks)."""
	frappe.db.delete("WhatsApp Button", {"parent": parent, "parenttype": "WhatsApp Templates"})
	now, user = frappe.utils.now(), frappe.session.user
	for i, row in enumerate(rows, start=1):
		child = frappe.new_doc("WhatsApp Button")
		child.update(row)
		child.sequence = row.get("sequence") or i
		child.parent, child.parenttype, child.parentfield = parent, "WhatsApp Templates", "buttons"
		child.idx = i
		child.owner = child.modified_by = user
		child.creation = child.modified = now
		child.docstatus = 0
		child.db_insert()


def _refresh_local_components(name: str, tpl: dict[str, Any]) -> bool:
	"""Bring a local row's header/body/footer/buttons in line with Meta's components; True when changed."""
	comps = tpl.get("components")
	if not isinstance(comps, list) or not comps:
		return False  # no component info from Meta: leave the row alone
	parsed = _parse_meta_components(comps)
	current = frappe.db.get_value(
		"WhatsApp Templates", name, ["template", "header_type", "header", "footer", "sample_values"], as_dict=True
	) or {}
	changes = {}
	for key in ("template", "header_type", "header", "footer"):
		if (current.get(key) or "") != (parsed[key] or ""):
			changes[key] = parsed[key] or ""
	# Meta only returns body examples when it has them; never wipe local samples with nothing
	if parsed["sample_values"] and (current.get("sample_values") or "") != parsed["sample_values"]:
		changes["sample_values"] = parsed["sample_values"]
	local_buttons = frappe.get_all(
		"WhatsApp Button",
		filters={"parent": name, "parenttype": "WhatsApp Templates"},
		fields=["button_type", "button_label", "website_url", "phone_number"],
		order_by="idx asc",
	)
	buttons_changed = _button_sig(local_buttons) != _button_sig(parsed["buttons"])
	if changes:
		frappe.db.set_value("WhatsApp Templates", name, changes)
	if buttons_changed:
		_write_buttons(name, parsed["buttons"])
	return bool(changes or buttons_changed)
