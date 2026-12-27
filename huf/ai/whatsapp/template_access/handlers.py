"""Handlers of the ``/gateways/{gateway}/templates`` routes (see ``routes``).

The caller needs read access to the gateway; writes also go through the same capability checks as the whitelisted
methods (``whatsapp.templates.manage`` to create and edit, ``system.integrations.manage`` to delete or refresh). A
gateway with a WhatsApp Account on a site with frappe_whatsapp uses that app's templates (bridge mode); every other
WhatsApp gateway uses Huf's own store (direct mode). The route scope (``templates:read`` / ``templates:write``) is
checked by core before a handler runs.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.channels.templates import lookup
from huf.api.v1.context import RequestContext
from huf.api.v1.errors import ApiError, AuthorizationError, ConflictError, NotFoundError, ValidationError
from huf.api.v1.scopes import require_scope

_TRUE = ("1", "true", "yes", "on")


def _flag(value: Any) -> bool:
	return value is True or str(value or "").strip().lower() in _TRUE


def _gateway(gateway: str) -> dict[str, Any]:
	row = frappe.db.get_value("Gateway", gateway, ["name", "provider", "whatsapp_account"], as_dict=True)
	if not row:
		raise NotFoundError(f"Gateway '{gateway}' not found.")
	if not frappe.has_permission("Gateway", "read", gateway):
		raise AuthorizationError("Not permitted to read this gateway.")
	if str(row.provider or "").lower() != "whatsapp":
		raise ValidationError("This gateway has no message templates.")
	return row


def _bridge_mode(gw: dict[str, Any]) -> bool:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	return bool(gw.get("whatsapp_account")) and bridge.is_available()


def _form() -> dict[str, Any]:
	return dict(frappe.local.form_dict or {})


def _payload(form: dict[str, Any]) -> dict[str, Any]:
	raw = form.get("payload", form)
	if isinstance(raw, str):
		try:
			raw = json.loads(raw)
		except ValueError as exc:
			raise ValidationError("payload must be a JSON object.") from exc
	if not isinstance(raw, dict):
		raise ValidationError("payload must be an object.")
	return {k: v for k, v in raw.items() if k not in ("cmd", "endpoint", "acknowledge_shared", "idempotency_key")}


def _result(res: Any) -> dict[str, Any]:
	"""A store's ``{"success": false, "error": code}`` becomes an API error carrying that code."""
	if isinstance(res, dict) and res.get("success") is not False:
		return res
	res = res if isinstance(res, dict) else {}
	err = res.get("error")
	code = (err.get("code") if isinstance(err, dict) else err) or "template_error"
	message = str(res.get("message") or (err.get("message") if isinstance(err, dict) else "") or code)
	cls = NotFoundError if code in ("not_found", "gateway_not_found") else ConflictError if code == "shared_template" else ValidationError
	exc: ApiError = cls(message, details={k: v for k, v in res.items() if k not in ("success", "error", "message")} or None)
	exc.code = str(code)
	raise exc


def _call(fn, *args, **kwargs) -> dict[str, Any]:
	try:
		return _result(fn(*args, **kwargs))
	except frappe.PermissionError as exc:
		raise AuthorizationError(str(exc) or "Not permitted.") from exc
	except frappe.ValidationError as exc:
		raise ValidationError(str(exc)) from exc


def _find(gateway: str, name: str, language: str | None) -> dict[str, Any]:
	try:
		found = lookup.find_template(gateway, name, language or None)
	except lookup.TemplateAmbiguous as exc:
		err = ValidationError(str(exc), details={"languages": exc.languages})
		err.code = "language_required"
		raise err from exc
	if not found:
		raise NotFoundError(f"Template '{name}' not found for this gateway.")
	return found


def handle_list(context: RequestContext, gateway: str) -> dict[str, Any]:
	_gateway(gateway)
	form = _form()
	rows = lookup.list_templates(gateway, status=form.get("status") or None, name=form.get("name") or None)
	for row in rows:
		row["extra"].pop("components", None)
	return {"gateway": gateway, "templates": rows}


def handle_get(context: RequestContext, gateway: str, name: str) -> dict[str, Any]:
	_gateway(gateway)
	return _find(gateway, name, _form().get("language"))


def handle_create(context: RequestContext, gateway: str) -> dict[str, Any]:
	gw = _gateway(gateway)
	payload = _payload(_form())
	if _bridge_mode(gw):
		from huf.ai.whatsapp import management

		return _call(management.create_template, payload=payload, gateway_name=gateway)
	from huf.ai.whatsapp.templates_direct import ops

	return _call(ops.create, gateway, payload)


def handle_edit(context: RequestContext, gateway: str, name: str) -> dict[str, Any]:
	gw = _gateway(gateway)
	form = _form()
	payload = _payload(form)
	language = payload.get("language_code") or payload.get("language") or form.get("language")
	found = _find(gateway, name, language)
	payload.update({"template_name": found["name"], "language_code": found["language"]})
	payload.pop("language", None)
	if _bridge_mode(gw) and found["provider"] != "whatsapp_direct":
		from huf.ai.whatsapp import management

		return _call(management.edit_template, name=found["ref"], payload=payload,
			acknowledge_shared=1 if _flag(form.get("acknowledge_shared")) else 0)
	from huf.ai.whatsapp.templates_direct import edits

	return _call(edits.edit, gateway, payload)


def handle_delete(context: RequestContext, gateway: str, name: str) -> dict[str, Any]:
	gw = _gateway(gateway)
	form = _form()
	found = _find(gateway, name, form.get("language"))
	if _bridge_mode(gw) and found["provider"] != "whatsapp_direct":
		from huf.ai.whatsapp import management

		return _call(management.delete_template, name=found["ref"],
			acknowledge_shared=1 if _flag(form.get("acknowledge_shared")) else 0)
	from huf.ai.whatsapp.templates_direct import edits

	return _call(edits.delete, gateway, found["name"], found["language"])


def handle_status(context: RequestContext, gateway: str, name: str) -> dict[str, Any]:
	gw = _gateway(gateway)
	form = _form()
	refreshed = _flag(form.get("refresh"))
	if refreshed:
		require_scope(context, "templates:write")  # a refresh writes the stored copy
		if _bridge_mode(gw):
			from huf.ai.whatsapp import management

			_call(management.sync_templates, gateway_name=gateway)
		else:
			from huf.ai.whatsapp.templates_direct import ops

			_call(ops.sync, gateway)
	found = _find(gateway, name, form.get("language"))
	extra = found["extra"]
	return {
		"gateway": gateway, "name": found["name"], "language": found["language"], "status": found["status"],
		"category": found["category"], "blocked": found["blocked"], "rejected_reason": extra.get("rejected_reason") or "",
		"quality_score": extra.get("quality_score") or "", "refreshed": refreshed,
	}
