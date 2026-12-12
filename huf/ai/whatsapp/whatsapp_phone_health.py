# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""WhatsApp phone-number health: messaging-limit tier and quality rating (F10).

Read-only. Two sources write the same ``Gateway`` fields (``wa_messaging_limit_tier``,
``wa_quality_rating``):

* a Graph ``GET /<phone_number_id>?fields=messaging_limit_tier,quality_rating`` (daily scheduler
  job and a manual, whitelisted button), and
* the ``phone_number_quality_update`` webhook (routed like ``account_update``: only the receiving
  gateway, and only when the WABA id matches).

Fail closed: any fetch error is logged and recorded in ``wa_health_error``; an old tier/rating is
never cleared or overwritten with an empty value. No Meta setting is ever changed (GET only), and
the access token is never logged or returned.
"""

from __future__ import annotations

from typing import Any, Callable

import frappe
from frappe.utils import now_datetime

FIELDS = "messaging_limit_tier,quality_rating,display_phone_number"
_TIMEOUT = 15


def _default_get(*args: Any, **kwargs: Any) -> Any:
	import requests

	kwargs.setdefault("timeout", _TIMEOUT)
	return requests.get(*args, **kwargs)


def _safe(text: Any, token: str) -> str:
	out = str(text or "")
	if token:
		out = out.replace(token, "***")
	return out[:300]


def fetch_phone_health(acct: dict[str, Any], http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""One read-only GET. ``{"ok": True, <present fields>}`` or ``{"ok": False, "error": ...}``. Never raises."""
	token = str(acct.get("token") or "")
	try:
		url = f"{acct['url']}/{acct['version']}/{acct['phone_id']}"
		r = (http_get or _default_get)(url, params={"fields": FIELDS}, headers={"Authorization": f"Bearer {token}"})
		if r.status_code != 200:
			try:
				msg = ((r.json() or {}).get("error") or {}).get("message")
			except Exception:
				msg = None
			return {"ok": False, "error": _safe(f"HTTP {r.status_code}: {msg or ''}", token)}
		data = r.json() or {}
	except Exception as exc:
		return {"ok": False, "error": _safe(f"request failed: {exc}", token)}
	out: dict[str, Any] = {"ok": True}
	for key in ("messaging_limit_tier", "quality_rating", "display_phone_number"):
		value = str(data.get(key) or "").strip()
		if value:
			out[key] = value
	if "messaging_limit_tier" not in out and "quality_rating" not in out:
		return {"ok": False, "error": "Meta returned neither messaging_limit_tier nor quality_rating."}
	return out


def _account_for_gateway(gateway: str) -> dict[str, Any] | None:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	name = bridge.gateway_account(gateway)
	acct = bridge.resolve_account(name) if name else None
	if not acct or acct.get("error") or not acct.get("phone_id") or not acct.get("token"):
		return None
	return acct


def refresh_gateway(gateway: str, http_get: Callable[..., Any] | None = None) -> dict[str, Any]:
	"""Fetch and store tier/quality for one gateway. On any error the old values stay (only the error note is set)."""
	acct = _account_for_gateway(gateway)
	if not acct:
		return {"ok": False, "error": "no_account"}
	result = fetch_phone_health(acct, http_get)
	if not result["ok"]:
		frappe.log_error(f"gateway={gateway} {result['error']}", "WhatsApp phone health fetch failed")
		frappe.db.set_value("Gateway", gateway, {"wa_health_error": result["error"][:300]}, update_modified=False)
		return result
	values: dict[str, Any] = {"wa_health_checked_at": now_datetime(), "wa_health_error": ""}
	if result.get("messaging_limit_tier"):
		values["wa_messaging_limit_tier"] = result["messaging_limit_tier"]
	if result.get("quality_rating"):
		values["wa_quality_rating"] = result["quality_rating"]
	if result.get("display_phone_number"):
		values["wa_display_phone_number"] = result["display_phone_number"]
	frappe.db.set_value("Gateway", gateway, values, update_modified=False)
	return result


def refresh_all_gateways() -> int:
	"""Daily scheduler job: every enabled WhatsApp gateway; one failure never stops the rest."""
	done = 0
	for name in frappe.get_all("Gateway", filters={"provider": "WhatsApp", "is_enabled": 1}, pluck="name"):
		try:
			done += 1 if refresh_gateway(name)["ok"] else 0
		except Exception:
			frappe.log_error(frappe.get_traceback(), "WhatsApp phone health job failed")
	return done


@frappe.whitelist(methods=["POST"])
def refresh_phone_health(gateway: str) -> dict[str, Any]:
	"""Manual button: read-only refresh of one gateway (needs write permission on it)."""
	frappe.has_permission("Gateway", "write", gateway, throw=True)
	result = refresh_gateway(gateway)
	return {"ok": result["ok"], "error": result.get("error")}


def apply_quality_update(event: dict[str, Any], gateway: str) -> bool:
	"""Apply a ``phone_number_quality_update`` value (``current_limit``, optional ``quality_rating``) to ``gateway``.

	Only non-empty values are written; an event carrying neither changes nothing.
	"""
	values: dict[str, Any] = {}
	tier = str(event.get("current_limit") or "").strip()
	rating = str(event.get("quality_rating") or "").strip().upper()
	if tier:
		values["wa_messaging_limit_tier"] = tier[:40]
	if rating:
		values["wa_quality_rating"] = rating[:40]
	if not values:
		return False
	values["wa_health_checked_at"] = now_datetime()
	frappe.db.set_value("Gateway", gateway, values, update_modified=False)
	return True
