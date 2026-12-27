"""Graph calls for templates, using a gateway's own credential (no ``frappe_whatsapp``).

Shapes (Meta docs, message templates): ``POST /{waba}/message_templates`` -> ``{id, status, category}``;
``GET /{waba}/message_templates`` -> ``{data: [{id, name, language, status, category, components, ...}], paging}``.
Errors never carry the token or a URL.
"""

from __future__ import annotations

from typing import Any, Callable

import frappe

from huf.ai.gateway_adapters import whatsapp_bridge as bridge
from huf.ai.whatsapp.setup import token_check

TIMEOUT = 20
MAX_PAGES = 50
_FIELDS = "id,name,language,status,category,components,rejected_reason,quality_score,parameter_format,message_send_ttl_seconds,library_template_name"


class DirectError(Exception):
	def __init__(self, payload: dict[str, Any]):
		super().__init__(payload.get("error", "error"))
		self.payload = payload


def account(gateway: str) -> dict[str, Any]:
	"""``{url, version, token, business_id, app_id, phone_id}`` for the gateway, or a DirectError."""
	try:
		creds = token_check.resolve_credentials(gateway)
	except frappe.DoesNotExistError:
		raise DirectError(bridge._err("gateway_not_found")) from None
	except frappe.ValidationError as exc:
		raise DirectError(bridge._err("not_configured", message=token_check.redact(exc))) from None
	if not creds.get("waba_id"):
		raise DirectError(bridge._err("not_configured", message="The gateway has no WhatsApp Business Account ID."))
	root, _, version = str(creds["base"]).rpartition("/")
	return {"url": root, "version": version, "token": creds["token"], "business_id": creds["waba_id"],
		"app_id": creds.get("app_id") or "", "phone_id": creds.get("phone_id") or ""}


def _headers(acct: dict[str, Any]) -> dict[str, str]:
	return {"Authorization": f"Bearer {acct['token']}", "Content-Type": "application/json"}


def _default_get(url: str, **kwargs: Any) -> Any:
	import requests

	kwargs.setdefault("timeout", TIMEOUT)
	return requests.get(url, allow_redirects=False, **kwargs)


def _json(resp: Any, error: str) -> dict[str, Any]:
	code = getattr(resp, "status_code", 200)
	if isinstance(code, int) and code >= 400:
		raise DirectError(bridge._graph_err(error, resp))
	try:
		data = resp.json() or {}
	except Exception:
		raise DirectError(bridge._err(error, message="Unexpected response from WhatsApp.")) from None
	return data if isinstance(data, dict) else {}


def post_template(acct: dict[str, Any], body: dict[str, Any], http_post: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""``POST /{waba}/message_templates``; returns Meta's ``{id, status, category}``."""
	try:
		resp = (http_post or bridge._default_post)(
			f"{acct['url']}/{acct['version']}/{acct['business_id']}/message_templates",
			json=body, headers=_headers(acct), timeout=TIMEOUT,
		)
	except Exception as exc:
		raise DirectError(bridge._graph_err("create_failed", exc)) from None
	data = _json(resp, "create_failed")
	if not data.get("id"):
		raise DirectError(bridge._err("create_failed", message="Unexpected response from WhatsApp."))
	return data


def get_templates(acct: dict[str, Any], name: str | None = None, http_get: Callable[..., Any] | None = None) -> list[dict[str, Any]]:
	"""Every template of the WABA (all pages, at most ``MAX_PAGES``), optionally one name."""
	get = http_get or _default_get
	url = f"{acct['url']}/{acct['version']}/{acct['business_id']}/message_templates"
	params: dict[str, Any] | None = {"fields": _FIELDS, "limit": 100}
	if name:
		params["name"] = name
	out: list[dict[str, Any]] = []
	for _ in range(MAX_PAGES):
		try:
			resp = get(url, params=params, headers=_headers(acct))
		except Exception as exc:
			raise DirectError(bridge._graph_err("sync_failed", exc)) from None
		data = _json(resp, "sync_failed")
		out.extend(t for t in data.get("data") or [] if isinstance(t, dict))
		nxt = ((data.get("paging") or {}).get("next") or "")
		if not nxt or not bridge.is_sandbox_graph_url(nxt) and not nxt.startswith(bridge.GRAPH_HOST):
			break  # never follow a paging link to a host the credential may not be sent to
		url, params = nxt, None
	return out


def get_library(acct: dict[str, Any], filters: dict[str, Any], http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""``GET /message_template_library`` (read-only; not scoped to the WABA). Returns Meta's ``{data, paging}``."""
	from huf.ai.whatsapp.templates_direct.library import LIBRARY_FILTERS

	params = {k: str(v) for k, v in (filters or {}).items() if k in LIBRARY_FILTERS + ("limit", "after") and v not in (None, "")}
	try:
		resp = (http_get or _default_get)(f"{acct['url']}/{acct['version']}/message_template_library", params=params, headers=_headers(acct))
	except Exception as exc:
		raise DirectError(bridge._graph_err("library_failed", exc)) from None
	return _json(resp, "library_failed")


def post_edit(acct: dict[str, Any], template_id: str, body: dict[str, Any], http_post: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""``POST /{template-id}`` with the FULL components (Meta's edit); returns Meta's ``{success}``."""
	try:
		resp = (http_post or bridge._default_post)(
			f"{acct['url']}/{acct['version']}/{template_id}", json=body, headers=_headers(acct), timeout=TIMEOUT,
		)
	except Exception as exc:
		raise DirectError(bridge._graph_err("edit_failed", exc)) from None
	return _json(resp, "edit_failed")


def _default_delete(url: str, **kwargs: Any) -> Any:
	import requests

	kwargs.setdefault("timeout", TIMEOUT)
	return requests.delete(url, allow_redirects=False, **kwargs)


def delete_template(acct: dict[str, Any], name: str, template_id: str | None = None,
		http_delete: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""``DELETE /{waba}/message_templates?name=`` (with ``hsm_id``: only that language). Returns Meta's ``{success}``."""
	params = {"name": name, **({"hsm_id": template_id} if template_id else {})}
	try:
		resp = (http_delete or _default_delete)(
			f"{acct['url']}/{acct['version']}/{acct['business_id']}/message_templates", params=params, headers=_headers(acct),
		)
	except Exception as exc:
		raise DirectError(bridge._graph_err("delete_failed", exc)) from None
	return _json(resp, "delete_failed")
