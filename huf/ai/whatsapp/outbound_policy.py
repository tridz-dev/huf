# Copyright (c) 2026, Huf and contributors
# For license information, please see license.txt

"""The single outbound policy choke point for WhatsApp sends.

Every send path (adapter text/media/template/fallback, the bridge template send, the agent tools)
calls into this module before anything is written or posted:

* :func:`check_recipient`: the site allow-list (``wa_outbound_allowlist``, when set), STOP (opt-out) and the BSUID refusal (a business-scoped user id is not a
  phone number Meta accepts as ``to``).
* :func:`check_template`: the template must be APPROVED (a paused/rejected/pending one is refused) and
  a MARKETING template is refused for a contact whose latest marketing preference is ``stop``.
* :func:`record_template_outreach` / :func:`has_received_template`: a contact who only ever received a
  proactive template has no access entry; this durable marker lets their STOP be recorded.

Refusals raise :class:`OutboundRefused` with a stable machine-readable ``code``.
"""

from __future__ import annotations

import re
from typing import Any

import frappe

OUTREACH = "template_outreach"  # Gateway Consent category: the contact was sent a proactive template
ALLOWLIST_KEY = "wa_outbound_allowlist"  # site config: E.164 digits allowed to receive any outbound WhatsApp send


class OutboundRefused(frappe.ValidationError):
	"""An outbound WhatsApp send was refused by policy. ``code`` is the stable reason."""

	def __init__(self, message: str, code: str):
		super().__init__(message)
		self.code = code


def _is_bsuid(recipient: Any) -> bool:
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	return bridge.is_bsuid(recipient)


def _digits(value: Any) -> str:
	return re.sub(r"\D", "", str(value or ""))


def allowlist_numbers() -> set[str] | None:
	"""Digits of the site-config ``wa_outbound_allowlist`` (a list or a comma string), or None when the key is absent.

	A key that is present but empty allows nothing (fail closed).
	"""
	raw = frappe.conf.get(ALLOWLIST_KEY)
	if raw is None:
		return None
	items = raw.split(",") if isinstance(raw, str) else list(raw) if isinstance(raw, (list, tuple, set)) else [raw]
	return {d for d in (_digits(item) for item in items) if d}


def check_allowlist(recipient: Any) -> None:
	"""Refuse any recipient that is not on the site-config ``wa_outbound_allowlist`` (no-op when the key is absent)."""
	allowed = allowlist_numbers()
	if allowed is None:
		return
	if _digits(recipient) not in allowed:
		raise OutboundRefused(
			"This number is not on the site's WhatsApp outbound allow-list; nothing was sent.",
			"recipient_not_allowlisted",
		)


def check_recipient(gateway: str | None, recipient: Any) -> None:
	"""Refuse a BSUID recipient, a number outside the site allow-list and a STOPped contact.

	``gateway`` None skips only the opt-out lookup.
	"""
	if _is_bsuid(recipient):
		raise OutboundRefused(
			"A business-scoped user id (BSUID) cannot be used as a WhatsApp recipient; send to the contact's phone number.",
			"bsuid_recipient",
		)
	check_allowlist(recipient)
	if gateway:
		from huf.ai import gateway_service

		if gateway_service.is_opted_out(gateway, str(recipient or "")):
			raise OutboundRefused(
				"This contact opted out (STOP); no messages are sent until they opt back in (START).",
				"opted_out",
			)


PRE_SEND_KINDS = ("text", "template", "media", "other")


def check_pre_send(gateway: str | None, to: Any, kind: str, context: dict[str, Any] | None = None) -> None:
	"""Run the external ``huf_gateway_pre_send`` hook right before a Graph POST (fail closed).

	``kind`` is one of ``text`` / ``template`` / ``media`` / ``other``. ``context`` is a small dict, e.g.
	``{"source": "<caller>", "consent_confirmation": bool, "subtype": "..."}``; ``consent_confirmation`` is True
	only for the STOP/START confirmation reply so a guard can let it through to an opted-out contact.

	Hook handlers (registered under ``huf_gateway_pre_send`` in an external app's ``hooks.py``) are called as
	``handler(gateway=, to=, kind=, context=)`` and MUST be side-effect-free (this gate only): observe and decide only, no
	database writes, no messages, no network. Return ``None`` to allow; ANY other return value (including
	``False``) or an exception refuses with
	:class:`OutboundRefused` code ``blocked_by_hook`` (non-retryable). No hooks registered means allow.

	``gateway`` None: a no-op without a registered hook, else refused (fail closed, ``blocked_by_hook``).
	"""
	if not gateway:
		if not frappe.get_hooks("huf_gateway_pre_send"):
			return
		frappe.logger("huf").warning(f"huf_gateway_pre_send refused: no gateway, kind={kind}")
		raise OutboundRefused("Blocked by gateway hook", "blocked_by_hook")
	from huf.ai.whatsapp.gateway_hooks import gate_hook

	gate_hook("huf_gateway_pre_send", gateway=gateway, to=to, kind=kind, context=dict(context or {}))


def check_template(gateway: str | None, recipient: Any, row: dict[str, Any] | None) -> None:
	"""G5, fail closed: refuse a missing template row or any status but APPROVED, and MARKETING to a
	contact who stopped marketing."""
	if not row:
		raise OutboundRefused("The template is not known here, so it was not sent.", "template_not_approved")
	status = str(row.get("status") or "").upper()
	if status != "APPROVED":
		shown = status.lower() or "without a status"
		raise OutboundRefused(f"The template is {shown}, not approved, so it was not sent.", "template_not_approved")
	if gateway and str(row.get("category") or "").upper() == "MARKETING":
		from huf.ai.whatsapp import account_events as events

		if not events.is_marketing_allowed(gateway, recipient):
			raise OutboundRefused(
				"This contact stopped marketing messages; a marketing template was not sent.", "marketing_opted_out"
			)


def gateways_for_account(account: str) -> list[str]:
	if not account:
		return []
	return frappe.get_all(
		"Gateway", filters={"provider": "WhatsApp", "whatsapp_account": account}, pluck="name", limit_page_length=0
	)


def enforce_template(
	account: str, recipient: Any, row: dict[str, Any] | None, gateway: str | None = None
) -> None:
	"""Bridge-level gate: the named gateway, else every gateway linked to the account (fail closed)."""
	gateways = [gateway] if gateway else gateways_for_account(account)
	if row:  # FIN-1: a PENDING row whose review webhook was lost is read again from Meta (at most once a minute)
		from huf.ai.whatsapp.template_access import status_refresh

		row["status"] = status_refresh.refresh_row(account, row)
	check_recipient(None, recipient)
	for name in gateways or [None]:
		check_recipient(name, recipient)
		check_template(name, recipient, row)


def has_received_template(gateway: str, recipient: Any) -> bool:
	from huf.ai.whatsapp import account_events as events

	key = events._norm_sender(recipient)
	return bool(key) and events._latest_consent(gateway, key, OUTREACH) is not None


def record_template_outreach(gateway: str, recipient: Any) -> None:
	"""Remember that ``recipient`` was sent a proactive template on ``gateway`` (idempotent)."""
	from huf.ai.whatsapp import account_events as events

	key = events._norm_sender(recipient)
	if not gateway or not key or not frappe.db.exists("Gateway", gateway):
		return
	if events._latest_consent(gateway, key, OUTREACH) is not None:
		return
	try:
		events._insert_consent(gateway, key, OUTREACH, "resume", "proactive template sent")
	except Exception:  # the template was already delivered; a lost marker must not fail the send
		frappe.log_error(title="WhatsApp template outreach marker not recorded")


def note_template_sent(
	account: str,
	recipient: Any,
	gateway: str | None = None,
	template: str | None = None,
	language: str | None = None,
	solution: str | None = None,
) -> None:
	"""After a successful template send: mark the contact as reached on each applicable gateway.

	With ``template`` (and a ``solution``) the usage is also recorded for Solutions; that part never fails a send.
	"""
	for name in [gateway] if gateway else gateways_for_account(account):
		record_template_outreach(name, recipient)
	if template and solution:
		try:
			from huf.ai.solutions import template_usage

			template_usage.record_observed(account, template, language, solution)
		except Exception:
			frappe.log_error(title="Template usage not recorded")
