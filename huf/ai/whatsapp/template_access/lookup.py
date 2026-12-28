"""The WhatsApp ``huf_template_lookup`` provider.

A gateway with a WhatsApp Account on a site with ``frappe_whatsapp`` reads that account's ``WhatsApp Templates``
(provider ``whatsapp_bridge``; ``blocked`` also reflects the webhook/sync state Huf keeps). Every WhatsApp gateway also
reads Huf's own store ``Huf WhatsApp Template`` (provider ``whatsapp_direct``, direct mode), so a template is found
whichever store holds it.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.channels.templates.lookup import TemplateAmbiguous
from huf.ai.whatsapp.template_access import status_refresh

BRIDGE, DIRECT = "whatsapp_bridge", "whatsapp_direct"
BLOCKING_EVENTS = frozenset({"FLAGGED"})
_BUTTON_KINDS = {"URL": "url", "COPY_CODE": "copy_code", "QUICK_REPLY": "quick_reply"}


def _gateway(gateway: str) -> dict[str, Any] | None:
	row = frappe.db.get_value("Gateway", gateway, ["name", "provider", "whatsapp_account"], as_dict=True)
	if not isinstance(row, dict) or str(row.get("provider") or "").lower() != "whatsapp":
		return None
	return row


def _bridge_account(gw: dict[str, Any]) -> str | None:
	account = gw.get("whatsapp_account")
	return account if account and frappe.db.exists("DocType", "WhatsApp Templates") else None


# --- frappe_whatsapp (bridge mode) ------------------------------------------------------------------------


def state_blocks(account: str, docname: str) -> bool:
	"""True when the webhook/sync state contradicts APPROVED. A read error raises, so a guard blocks."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	if not frappe.db.exists("DocType", bridge.STATE_DOCTYPE):
		return False
	state = frappe.db.get_value(
		bridge.STATE_DOCTYPE, bridge.state_key(account, docname), ["status", "last_event"], as_dict=True
	)
	if not state:
		return False
	status = str(state.get("status") or "").upper()
	return status not in ("", "APPROVED") or str(state.get("last_event") or "").upper() in BLOCKING_EVENTS


def _bridge_item(gateway: str, account: str, docname: str) -> dict[str, Any] | None:
	from huf.ai.whatsapp.broadcast.checks.template_check import template_requirements

	req = template_requirements(docname)
	if not req or req["tpl"].get("whatsapp_account") != account:
		return None
	tpl, header = req["tpl"], req.get("header")
	if header and header.get("type") == "IMAGE":
		header = {**header, "default_link": tpl.get("sample") or None}
	status = str(status_refresh.refresh_pending(account, docname, tpl.get("status")) or "").upper()
	blocked = status == "APPROVED" and state_blocks(account, docname)
	if blocked and status_refresh.refresh_disagreement(account, docname):  # the two records disagree: Meta decides
		status = str(frappe.db.get_value("WhatsApp Templates", docname, "status") or "").upper()
		blocked = status == "APPROVED" and state_blocks(account, docname)
	return {
		"provider": BRIDGE, "channel": "whatsapp", "gateway": gateway, "ref": docname,
		"name": tpl.get("actual_name") or tpl.get("template_name") or docname, "language": tpl.get("language_code") or "",
		"status": status, "category": tpl.get("category") or "", "body": tpl.get("template") or "",
		"blocked": blocked,
		"parameter_format": req.get("parameter_format") or "POSITIONAL",
		"parameters": {"body": req["body"], "header": header, "buttons": req["buttons"], "carousel": bool(req["tv"].get("carousel"))},
		"extra": {"account": account, "header_type": tpl.get("header_type") or "", "header": tpl.get("header") or ""},
	}


def _bridge_find(gateway: str, account: str, name: str, language: str | None) -> dict[str, Any] | None:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	try:
		docname = bridge._template_docname(account, name, language)
	except bridge.BridgeError as exc:
		raise TemplateAmbiguous(name, (exc.payload or {}).get("languages")) from exc
	item = _bridge_item(gateway, account, docname)
	if item and language and item["language"] != language:
		return None  # the bridge falls back to another language; a lookup that names one does not
	return item


def _bridge_rows(account: str, status: str | None, name: str | None) -> list[dict[str, Any]]:
	filters: dict[str, Any] = {"whatsapp_account": account}
	if status:
		filters["status"] = str(status).upper()
	rows = frappe.get_all(
		"WhatsApp Templates", filters=filters, fields=["name", "actual_name", "template_name", "language_code", "status",
		"category", "template", "header_type", "header"], order_by="modified desc", limit_page_length=500,
	)
	if name:
		rows = [r for r in rows if name in (r.get("actual_name"), r.get("template_name"), r.get("name"))]
	return rows


# --- Huf's own store (direct mode) ----------------------------------------------------------------------


def direct_parameters(components: Any) -> tuple[str, dict[str, Any]]:
	"""``(parameter_format, parameters)`` from a Meta components list."""
	from huf.ai.gateway_adapters import whatsapp_templates as wt

	comps = components if isinstance(components, list) else []
	tv = wt._template_view(comps)
	named = tv["fmt"] == "NAMED"
	samples: dict[str, str] = {}
	for comp in comps:
		if isinstance(comp, dict) and str(comp.get("type") or "").upper() == "BODY":
			example = comp.get("example") or {}
			for item in example.get("body_text_named_params") or []:
				if isinstance(item, dict) and item.get("param_name"):
					samples[str(item["param_name"])] = str(item.get("example") or "")
			rows = example.get("body_text") or []
			for i, val in enumerate(rows[0] if rows and isinstance(rows[0], list) else []):
				samples.setdefault(str(i + 1), str(val))
	body = [({"name": v} if named else {"index": int(v)}) | {"sample": samples.get(v)} for v in tv["body_vars"]]
	htype, header = tv["header_type"], None
	if htype in ("", "TEXT") and tv["header_vars"]:
		v = tv["header_vars"][0]
		header = {"type": "TEXT", "required": True, ("name" if named else "index"): v if named else int(v)}
	elif htype in ("IMAGE", "VIDEO", "DOCUMENT", "LOCATION"):
		header = {"type": htype, "required": True, "default_link": None}
	buttons: list[dict[str, Any]] = []
	for comp in comps:
		if not (isinstance(comp, dict) and str(comp.get("type") or "").upper() == "BUTTONS"):
			continue
		for i, b in enumerate(comp.get("buttons") or []):
			kind = _BUTTON_KINDS.get(str((b or {}).get("type") or "").upper())
			if kind == "url" and "{{" not in str(b.get("url") or ""):
				continue
			if kind:
				buttons.append({"index": i, "sub_type": kind, "required": kind != "quick_reply", "label": b.get("text") or ""})
	return tv["fmt"], {"body": body, "header": header, "buttons": buttons, "carousel": bool(tv.get("carousel"))}


def _direct_item(row: dict[str, Any]) -> dict[str, Any]:
	raw = row.get("components")
	try:
		components = json.loads(raw) if isinstance(raw, str) and raw else raw
	except ValueError:
		components = None
	fmt, params = direct_parameters(components)
	return {
		"provider": DIRECT, "channel": "whatsapp", "gateway": row.get("gateway"), "ref": row.get("name"),
		"name": row.get("template_name"), "language": row.get("language"), "status": row.get("status") or "",
		"category": row.get("category") or "", "body": row.get("body") or "", "blocked": False,
		"parameter_format": fmt, "parameters": params,
		"extra": {"template_id": row.get("template_id") or "", "quality_score": row.get("quality_score") or "",
			"rejected_reason": row.get("rejected_reason") or "", "components": components if isinstance(components, list) else []},
	}


_DIRECT_FIELDS = ["name", "gateway", "template_name", "language", "status", "category", "template_id", "body",
	"components", "quality_score", "rejected_reason"]


def _direct_rows(gateway: str, status: str | None = None, name: str | None = None, language: str | None = None) -> list:
	if not frappe.db.exists("DocType", "Huf WhatsApp Template"):
		return []
	filters: dict[str, Any] = {"gateway": gateway}
	if status:
		filters["status"] = str(status).upper()
	if name:
		filters["template_name"] = name
	if language:
		filters["language"] = language
	return frappe.get_all("Huf WhatsApp Template", filters=filters, fields=_DIRECT_FIELDS,
		order_by="template_name asc, language asc", limit_page_length=0, ignore_permissions=True)


def _direct_find(gateway: str, name: str, language: str | None) -> dict[str, Any] | None:
	rows = _direct_rows(gateway, name=name, language=language)
	if not rows:
		rows = [r for r in _direct_rows(gateway) if r.get("name") == name]
	if len(rows) > 1:
		raise TemplateAmbiguous(name, [r.get("language") or "" for r in rows])
	return _direct_item(rows[0]) if rows else None


# --- the provider -------------------------------------------------------------------------------------------


def find_template(gateway: str, name: str, language: str | None = None) -> dict[str, Any] | None:
	gw = _gateway(gateway)
	if not gw:
		return None
	account = _bridge_account(gw)
	found = _bridge_find(gateway, account, name, language) if account else None
	return found or _direct_find(gateway, name, language)


def list_templates(gateway: str, status: str | None = None, name: str | None = None) -> list[dict[str, Any]]:
	"""Both stores. Bridge rows carry what a listing needs (no parameters: those come from ``find_template``)."""
	gw = _gateway(gateway)
	if not gw:
		return []
	out: list[dict[str, Any]] = []
	account = _bridge_account(gw)
	for r in _bridge_rows(account, status, name) if account else []:
		out.append({
			"provider": BRIDGE, "channel": "whatsapp", "gateway": gateway, "ref": r["name"],
			"name": r.get("actual_name") or r.get("template_name") or r["name"], "language": r.get("language_code") or "",
			"status": r.get("status") or "", "category": r.get("category") or "", "body": r.get("template") or "",
			"extra": {"account": account, "header_type": r.get("header_type") or "", "header": r.get("header") or ""},
		})
	out.extend(_direct_item(r) for r in _direct_rows(gateway, status, name))
	return out
