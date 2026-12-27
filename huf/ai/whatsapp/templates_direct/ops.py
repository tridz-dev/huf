"""Create, list, sync and status updates of a gateway's templates, backed by ``Huf WhatsApp Template``."""

from __future__ import annotations

from typing import Any, Callable

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.gateway_adapters import whatsapp_templates as wt
from huf.ai.gateway_adapters.whatsapp_parts import header_upload
from huf.ai.whatsapp.templates_direct import client, library, store


def _require_manager() -> None:
	from huf.permissions import has_capability

	if not has_capability(frappe.session.user, "whatsapp.templates.manage"):
		raise frappe.PermissionError("Not permitted to manage WhatsApp templates")


def _gateway_ok(gateway: str) -> dict[str, Any] | None:
	if not gateway or not frappe.db.exists("Gateway", gateway):
		return bridge._err("gateway_not_found")
	if frappe.db.get_value("Gateway", gateway, "provider") != "WhatsApp":
		return bridge._err("not_whatsapp_gateway")
	return None


def create(gateway: str, payload: dict[str, Any], http_post: Callable[..., Any] | None = None,
		http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Validate, push to Meta (``POST /{waba}/message_templates``) and record the template.

	Same payload and checks as the bridge's ``create_template`` (``template_name``, ``category``,
	``language_code`` and the template fields). A Meta refusal leaves no record. When Meta accepted the
	template but the record could not be written, the result says ``recorded: false``; the next sync imports it.
	"""
	_require_manager()
	if (bad := _gateway_ok(gateway)):
		return bad
	if "library_template_name" in payload:
		return create_from_library(gateway, payload, http_post, http_get)
	checked = bridge.validate_create_payload(payload)
	if checked.get("error"):
		return checked["error"]
	name, category, code, spec = checked["name"], checked["category"], checked["language_code"], checked["spec"]
	if store.find(gateway, name, code):
		return bridge._err("create_failed", message=f"The template {name} ({code}) already exists for this gateway.")
	try:
		acct = client.account(gateway)
		if spec["header_type"] in wt.MEDIA_HEADER_TYPES and not spec["header_handle"]:
			spec["header_handle"] = header_upload.upload_header_handle(acct, spec["header_type"], spec["header_sample"], http_post, http_get)
		if spec.get("cards"):
			header_upload.upload_card_handles(acct, spec, http_post, http_get)
		meta = wt.build_meta_payload(spec)
		data = client.post_template(acct, {"name": name, "language": code, "category": category, **meta}, http_post)
	except client.DirectError as exc:
		return exc.payload
	except bridge.BridgeError as exc:
		return exc.payload
	status = str(data.get("status") or "PENDING").upper()
	result: dict[str, Any] = {"success": True, "gateway": gateway, "name": name, "language": code, "status": status, "id": str(data["id"])}
	if spec.get("notes"):
		result["notes"] = spec["notes"]
	try:
		result["record"], _ = store.upsert(
			gateway, {"id": data["id"], "name": name, "language": code, "status": status,
				"category": str(data.get("category") or category).upper(), "components": meta["components"]},
			created_via="Huf",
		)
	except Exception as exc:
		result.update(recorded=False, record_error=bridge._redact(exc))
	return result


def browse_library(gateway: str, filters: dict[str, Any] | None = None, http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Read-only: Meta's template library through the gateway's credential (``search, topic, usecase, industry, language, name``).

	Returns ``{success, templates, paging}`` with each entry as Meta describes it. Nothing is stored or created.
	"""
	_require_manager()
	if (bad := _gateway_ok(gateway)):
		return bad
	try:
		data = client.get_library(client.account(gateway), filters or {}, http_get)
	except client.DirectError as exc:
		return exc.payload
	return {"success": True, "gateway": gateway, "templates": data.get("data") or [], "paging": data.get("paging") or {}}


def create_from_library(gateway: str, payload: dict[str, Any], http_post: Callable[..., Any] | None = None,
		http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Create a template from Meta's library: ``library_template_name`` plus optional body and button inputs.

	Checks the inputs and the library entry's button count before any create, sends no ``components``, then reads
	the template back to record the components Meta produced and the entry's parameter types (used by the
	send-time check in ``library.check_parameters``). Mechanism only: the caller decides when a library
	template is the right one.
	"""
	_require_manager()
	if (bad := _gateway_ok(gateway)):
		return bad
	body, errors = library.validate_library_payload(payload)
	if errors:
		return wt.validation_error(errors)
	name, code = body["name"], body["language"]
	if store.find(gateway, name, code):
		return bridge._err("create_failed", message=f"The template {name} ({code}) already exists for this gateway.")
	try:
		acct = client.account(gateway)
		entries = client.get_library(acct, {"name": body["library_template_name"], "language": code}, http_get).get("data") or []
		entry = next((e for e in entries if isinstance(e, dict) and e.get("name") == body["library_template_name"]), None)
		if entry is None:
			return bridge._err("library_template_not_found", message=f"Meta's library has no template {body['library_template_name']} in {code}.")
		if (problem := library.button_count_problem(entry, body.get("library_template_button_inputs") or [])):
			return wt.validation_error([problem])
		data = client.post_template(acct, body, http_post)
		made = {}
		try:  # the components Meta produced; a failed read-back does not undo the create
			made = next((t for t in client.get_templates(acct, name, http_get) if t.get("language") == code), {})
		except client.DirectError:
			pass
	except client.DirectError as exc:
		return exc.payload
	status = str(made.get("status") or data.get("status") or "PENDING").upper()
	result: dict[str, Any] = {"success": True, "gateway": gateway, "name": name, "language": code, "status": status,
		"id": str(data["id"]), "library_template_name": body["library_template_name"]}
	try:
		result["record"], _ = store.upsert(gateway, {
			"id": data["id"], "name": name, "language": code, "status": status,
			"category": str(made.get("category") or data.get("category") or "UTILITY").upper(),
			"components": made.get("components"), "library_template_name": body["library_template_name"],
			"library_params": entry.get("body_param_types") or [],
		}, created_via="Huf")
	except Exception as exc:
		result.update(recorded=False, record_error=bridge._redact(exc))
	return result


def list_templates(gateway: str, status: str | None = None, name: str | None = None) -> dict[str, Any]:
	"""The stored templates of a gateway (no Graph call)."""
	if (bad := _gateway_ok(gateway)):
		return bad
	frappe.has_permission("Gateway", "read", gateway, throw=True)
	return {"success": True, "gateway": gateway, "templates": store.rows(gateway, status, name)}


def sync(gateway: str, http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Read every template of the gateway's WABA from Meta and write the store. Never deletes a stored row."""
	_require_manager()
	if (bad := _gateway_ok(gateway)):
		return bad
	try:
		listing = client.get_templates(client.account(gateway), http_get=http_get)
	except client.DirectError as exc:
		return exc.payload
	created = updated = skipped = 0
	for tpl in listing:
		try:
			_, new = store.upsert(gateway, tpl)
		except Exception:
			skipped += 1
			continue
		created, updated = created + new, updated + (not new)
	return {"success": True, "gateway": gateway, "seen": len(listing), "imported": created, "updated": updated, "skipped": skipped}


def apply_webhook_update(update: dict[str, Any], gateway: str | None = None) -> str | None:
	"""Reflect a ``message_template_*`` webhook change in the store (a gateway may be unknown: matched by Meta id).

	Never raises: a store problem must not fail the webhook.
	"""
	try:
		return _apply_webhook_update(update, gateway)
	except Exception:
		frappe.logger("huf").warning("template store webhook update failed", exc_info=True)
		return None


def _apply_webhook_update(update: dict[str, Any], gateway: str | None) -> str | None:
	kind = update.get("kind") or ("quality" if "new_quality_score" in update else "category" if "new_category" in update else "status")
	info = update.get("rejection_info") if isinstance(update.get("rejection_info"), dict) else {}
	args: dict[str, Any] = {
		"template_id": update.get("message_template_id"), "gateway": gateway,
		"name": str(update.get("message_template_name") or update.get("name") or ""),
		"language": str(update.get("message_template_language") or update.get("language") or ""),
	}
	if kind == "quality":
		args["quality"] = update.get("new_quality_score")
	elif kind == "category":
		args["category"] = update.get("new_category")
	else:
		args["status"] = update.get("event") or update.get("status")
		args["reason"] = update.get("reason") or info.get("reason")
	return store.apply_status(**args)
