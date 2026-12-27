"""Human reply API for Channel Conversations: send_reply / list_templates / return_to_ai / close.

Gate: Huf capability ``channels.reply`` or an integrations admin (``system.integrations.manage``).
Every send goes through the gateway's own adapter (WhatsApp bridge, Telegram, Slack, Teams; templates and the 24h window are WhatsApp-only), which call ``outbound_policy`` (site allow-list,
STOP, BSUID) before anything is posted.
"""

from __future__ import annotations

from typing import Any

import frappe
from frappe import _

from huf.ai.channels import conversation as conv
from huf.ai.events import producers as events
from huf.ai.whatsapp.management import idempotent_send

REPLY_CAPABILITY = "channels.reply"


def _can_reply() -> bool:
	from huf.ai.whatsapp.management import _can_manage_integrations
	from huf.permissions import has_capability

	return bool(_can_manage_integrations() or has_capability(frappe.session.user, REPLY_CAPABILITY))


def _require_reply() -> None:
	if not _can_reply():
		frappe.throw(_("Not permitted"), frappe.PermissionError)


def _load(conversation: str):
	if not conversation or not frappe.db.exists("Channel Conversation", conversation):
		return None
	return frappe.get_doc("Channel Conversation", conversation)


def _result(status: str, **extra: Any) -> dict[str, Any]:
	return {"status": status, **extra}


def send_free_text(gateway_name: str, handle: str, text: str) -> str:
	"""Send free-form text through the gateway adapter (outbound policy applied); returns the message id."""
	from huf.ai.gateway_adapters.types import GatewayReply
	from huf.ai.gateway_webhook import get_gateway_adapter

	gateway = frappe.get_doc("Gateway", gateway_name)
	delivery = get_gateway_adapter(gateway).send_reply(GatewayReply(conversation_id=handle, text=text))
	return str(delivery.provider_message_id)


def _send_template(gateway_name: str, handle: str, template: str, params: Any) -> str:
	account = frappe.db.get_value("Gateway", gateway_name, "whatsapp_account")
	if not account:
		return _send_template_direct(gateway_name, handle, template, params)
	from huf.ai.gateway_adapters import whatsapp_bridge as bridge

	res = bridge.send_template(
		account, handle, template, body_params=params or None, trusted=True, gateway_name=gateway_name
	)
	res = res if isinstance(res, dict) else {}
	return str(res.get("wamid") or res.get("message_id") or res.get("id") or res.get("name") or "")


def _send_template_direct(gateway_name: str, handle: str, template: str, params: Any) -> str:
	"""A gateway without a WhatsApp Account: the template comes from the lookup, its adapter sends it."""
	from huf.ai.channels.templates import lookup
	from huf.ai.gateway_webhook import get_gateway_adapter
	from huf.ai.whatsapp import outbound_policy as policy

	policy.check_recipient(gateway_name, handle)  # the same refusal order as the bridge: recipient, then template
	try:
		found = lookup.find_template(gateway_name, template)
	except lookup.TemplateAmbiguous as exc:
		raise policy.OutboundRefused(str(exc), "template_not_approved") from exc
	if not found or found["status"] != "APPROVED" or found["blocked"]:
		raise policy.OutboundRefused("The template is not approved here, so it was not sent.", "template_not_approved")
	adapter = get_gateway_adapter(frappe.get_doc("Gateway", gateway_name))
	delivery = adapter.send_template(handle, found["name"], found["language"], params or None, trusted=True)
	return str(delivery.provider_message_id)


_POLICY_CODES = frozenset({"recipient_not_allowlisted", "bsuid_recipient", "opted_out", "template_not_approved", "marketing_opted_out", "blocked_by_hook"})
CATEGORIES = ("service", "utility", "marketing")


def deliver_reply(conversation, text=None, template=None, params=None, attachments=None, category: str = "service") -> dict[str, Any]:
	"""Permission-free core of :func:`send_reply` (callers have already authorised the sender).

	``category``: service (default, human reply) | utility (transactional) | marketing (needs a recorded
	marketing opt-in and no emergency stop)."""
	if category not in CATEGORIES:
		return _result("error", error="invalid_category")
	doc = conversation if not isinstance(conversation, str) else _load(conversation)
	if doc is None:
		return _result("error", error="not_found")
	if doc.status == "closed":
		return _result("error", error="conversation_closed")
	if attachments:
		return _result("error", error="attachments_unsupported")
	from huf.ai.whatsapp import outbound_policy as policy

	if category == "marketing":
		from huf.ai.channels.automation import reminder_policy

		if reminder_policy.kill_switch_active(doc.gateway):
			return _result("refused", error="emergency_stop", message="Marketing sends are stopped")
		if not reminder_policy.has_marketing_opt_in(doc.gateway, doc.contact_handle):
			return _result("refused", error="no_marketing_opt_in", message="No recorded marketing opt-in for this contact")
	whatsapp = conv.window_applies(doc.get("channel"))
	try:
		if template and not whatsapp:
			return _result("error", error="templates_unsupported")
		if template:
			message_id = _send_template(doc.gateway, doc.contact_handle, template, params)
			preview = f"[template] {template}"
		elif not (text or "").strip():
			return _result("error", error="text_required")
		elif not conv.is_within_24h(doc):
			return _result("needs_template", needs_template=True)
		else:
			message_id = send_free_text(doc.gateway, doc.contact_handle, text)
			preview = text
	except policy.OutboundRefused as exc:
		return _result("refused", error=exc.code, message=str(exc))
	except Exception as exc:
		from huf.ai.gateway_adapters.whatsapp_bridge import BridgeError

		code = exc.payload.get("error") if isinstance(exc, BridgeError) else None
		if code in _POLICY_CODES:  # the bridge re-wraps outbound-policy refusals as BridgeError
			return _result("refused", error=code, message=str(exc.payload.get("message") or exc)[:300])
		frappe.logger("huf").warning(f"Channel reply failed for {doc.name}: {code or type(exc).__name__}")
		return _result("failed", error=code or "send_failed", message=str(exc)[:300])
	conv.touch_outbound(doc, preview=preview)
	return _result("sent", message_id=message_id)


@frappe.whitelist(methods=["POST"])
@idempotent_send
def send_reply(conversation: str, text: str | None = None, template: str | None = None, params: Any = None, attachments: Any = None) -> dict[str, Any]:
	"""Send a human reply. Inside 24h of the customer's last message: free text. Outside: ``needs_template``
	unless ``template`` is given."""
	_require_reply()
	if isinstance(params, str):
		params = frappe.parse_json(params)
	return deliver_reply(conversation, text=text, template=template, params=params, attachments=attachments)


@frappe.whitelist()
def list_templates(gateway: str) -> dict[str, Any]:
	"""Approved templates of the gateway (any ``huf_template_lookup`` provider), for the reply composer."""
	from huf.ai.channels.templates import lookup

	_require_reply()
	if not gateway or not frappe.db.exists("Gateway", gateway):
		return {"success": False, "error": "not_found"}
	rows = [_composer_row(t) for t in lookup.list_templates(gateway, status="APPROVED") if not t["blocked"]]
	return {"success": True, "templates": rows}


def _composer_row(t: dict[str, Any]) -> dict[str, Any]:
	"""The composer's row shape (``name`` is the record the send names; header details when the store keeps them)."""
	extra = t.get("extra") or {}
	return {
		"name": t["ref"] or t["name"], "template_name": t["name"], "actual_name": t["name"], "category": t["category"],
		"language_code": t["language"], "status": t["status"], "template": t["body"],
		"header_type": extra.get("header_type") or ((t["parameters"].get("header") or {}).get("type") or "").title(),
		"header": extra.get("header") or "", "provider": t["provider"],
	}


@frappe.whitelist(methods=["POST"])
def return_to_ai(conversation: str) -> dict[str, Any]:
	"""Give a handed-off conversation back to the AI (the handoff link is kept for the record)."""
	_require_reply()
	doc = _load(conversation)
	if doc is None:
		return _result("error", error="not_found")
	if doc.status != "handed_off":
		return _result("error", error="not_handed_off")
	doc.db_set("status", "ai")
	events.handoff_returned(doc)
	return _result("ok", conversation_status="ai")


@frappe.whitelist(methods=["POST"])
def close(conversation: str) -> dict[str, Any]:
	"""Close a conversation; the next inbound opens a fresh one."""
	_require_reply()
	doc = _load(conversation)
	if doc is None:
		return _result("error", error="not_found")
	doc.db_set("status", "closed")
	return _result("ok", conversation_status="closed")
