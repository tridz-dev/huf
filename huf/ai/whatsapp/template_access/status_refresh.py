"""Ask Meta for a template's review status when Huf still holds it as PENDING and a send or lookup needs it.

Huf learns review results from the ``message_template_status_update`` webhook. That update can be lost: Meta (or a
test emulator) may answer before Huf has stored the template it just created, so nothing matches the update's template
id and the row keeps the PENDING that the create call returned; a webhook can also simply not arrive. Nothing read the
status again, so such a template stayed unsendable (FIN-1).

:func:`refresh_pending` closes that gap without a scheduler: when a send or a template lookup meets a PENDING row that
has a Meta id, it reads ``GET /{template id}?fields=status,category,rejected_reason`` once (at most once a minute per
template, site-wide), and stores a changed status on the row and in Huf's template state like a sync would. Any error
leaves the row as it was, so the send is refused as before.

:func:`refresh_disagreement` does the same when the row says APPROVED but Huf's template state contradicts it (Q-66).
"""

from __future__ import annotations

from typing import Any

import frappe

PENDING = "PENDING"
MIN_INTERVAL_SECONDS = 60
TIMEOUT_SECONDS = 5
FIELDS = "status,category,rejected_reason"


def _cache_key(account: str, docname: str) -> str:
	return f"huf_wa_tpl_status_refresh:{account}:{docname}"


def _claim(account: str, docname: str) -> bool:
	"""True for the first caller in a minute for this template."""
	try:
		return bool(frappe.cache().set(_cache_key(account, docname), "1", ex=MIN_INTERVAL_SECONDS, nx=True))
	except Exception:  # noqa: BLE001 - no cache, no refresh
		return False


def _release(account: str, docname: str) -> None:
	"""Drop the claim after a failed store, so the next send or lookup asks again instead of waiting a minute."""
	try:
		frappe.cache().delete(_cache_key(account, docname))
	except Exception:  # noqa: BLE001, S110 - the claim simply expires
		pass


def fetch_status(account: str, template_id: str, http_get=None) -> dict[str, Any] | None:
	"""Meta's ``{status, category, rejected_reason}`` for one template, or None on any error."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	acct = bridge.resolve_account(account)
	if not acct or acct.get("error"):
		return None
	try:
		resp = (http_get or bridge._default_get)(
			f"{acct['url']}/{acct['version']}/{template_id}",
			headers={"Authorization": f"Bearer {acct['token']}"},
			params={"fields": FIELDS},
			timeout=TIMEOUT_SECONDS,
		)
		resp.raise_for_status()
		data = resp.json() or {}
	except Exception:  # noqa: BLE001 - the row stays as it was
		return None
	return data if isinstance(data, dict) and data.get("status") else None


def refresh_pending(account: str | None, docname: str | None, status: str | None, http_get=None) -> str | None:
	"""The template's status, read again from Meta when it is PENDING (see the module docstring). Never raises."""
	if str(status or "").upper() != PENDING or not account or not docname:
		return status
	try:
		template_id = frappe.db.get_value("WhatsApp Templates", docname, "id")
		if not template_id or not _claim(account, docname):
			return status
		data = fetch_status(account, str(template_id), http_get)
		fresh = str((data or {}).get("status") or "").upper()
		if not fresh or fresh == PENDING:
			return status
		_store(account, docname, str(template_id), data, fresh)
		return fresh
	except Exception:  # noqa: BLE001 - never fail the send or lookup that asked
		frappe.logger("huf.whatsapp").warning("template status refresh failed", exc_info=True)
		return status


def _store(account: str, docname: str, template_id: str, data: dict, fresh: str) -> None:
	"""Meta's answer on the row and in the state. On failure the claim is released and the error raised."""
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	changes = {"status": fresh}
	if data.get("category"):
		changes["category"] = str(data["category"]).upper()
	try:
		frappe.db.set_value("WhatsApp Templates", docname, changes)
		stored = bridge.record_template_state(
			docname=docname, template_id=template_id, account=account, status=fresh, category=changes.get("category"),
			reason=data.get("rejected_reason"), source="sync",
		)
		if not stored:
			raise RuntimeError("template state not stored")  # noqa: TRY003, TRY301 - record_template_state never raises
	except Exception:
		_release(account, docname)
		raise


def refresh_disagreement(account: str | None, docname: str | None, http_get=None) -> bool:
	"""The row says APPROVED but Huf's template state says otherwise (Q-66): ask Meta, at most once a minute.

	Meta's answer is stored on both records, so they agree again and a later lookup does not ask. True when something
	was stored. Never raises; on any error both records stay as they were (the send stays refused).
	"""
	if not account or not docname:
		return False
	try:
		template_id = frappe.db.get_value("WhatsApp Templates", docname, "id")
		if not template_id or not _claim(account, docname):
			return False
		data = fetch_status(account, str(template_id), http_get)
		fresh = str((data or {}).get("status") or "").upper()
		if not fresh:
			return False
		_store(account, docname, str(template_id), data, fresh)
		return True
	except Exception:  # noqa: BLE001 - never fail the lookup that asked
		frappe.logger("huf.whatsapp").warning("template status re-read failed", exc_info=True)
		return False


def refresh_row(account: str | None, row: dict[str, Any] | None) -> str | None:
	""":func:`refresh_pending` for a ``WhatsApp Templates`` row read by the bridge (it carries no docname). Never raises."""
	if not row or str(row.get("status") or "").upper() != PENDING or not account:
		return (row or {}).get("status")
	try:
		docname = frappe.db.get_value(
			"WhatsApp Templates",
			{"whatsapp_account": account, "actual_name": row.get("actual_name") or row.get("template_name"),
				"language_code": row.get("language_code")},
			"name",
		)
	except Exception:  # noqa: BLE001
		docname = None
	return refresh_pending(account, docname, row.get("status"))
