"""``whatsapp`` tool action ``send_flow``: send a WhatsApp Flow (a native form) to the person in the run.

Used by a flow ``tool.call`` node and by an agent. The gateway, recipient scope, opt-out, allow-list and 24h window
checks are the ones every free-form send goes through (the caller passes the tool's own ``deliver`` pipeline), and the
message goes through the gateway's WhatsApp Account when one is linked, or straight to the Graph API (direct mode).
The flow token is signed with the run's Gateway Event and the recipient, so the answers can be tied back to the chat.
"""

from __future__ import annotations

import json
from typing import Any, Callable

import frappe

from huf.ai.channels import wa_flows
from huf.ai.gateway_adapters import whatsapp_bridge as bridge, whatsapp_messages as wm


def _refused(code: str, message: str) -> str:
	return json.dumps({"success": False, "error": code, "message": message})


def _data_arg(value: Any) -> tuple[Any, str | None]:
	if isinstance(value, str) and value.strip():
		try:
			value = json.loads(value)
		except ValueError:
			return None, "data must be a JSON object"
	if value in (None, "", {}):
		return None, None
	return (value, None) if isinstance(value, dict) else (None, "data must be a JSON object")


def deliver(kwargs: dict, recipient: str, event: str, deliver_typed: Callable[..., str]) -> str:
	"""Build and send the flow message. ``kwargs``: ``flow_name``, ``cta`` (button label), optional ``body``, ``screen``,
	``flow_data``; ``gateway_name`` is already bound by the tool."""
	flow_name = str(kwargs.get("flow_name") or "").strip()
	cta = str(kwargs.get("cta") or kwargs.get("display_text") or "").strip()
	if not flow_name or not cta:
		return _refused("invalid_params", "flow_name and cta (the button label) are required.")
	if not recipient:
		return _refused("invalid_params", "Recipient phone number ('to') is required.")
	data, error = _data_arg(kwargs.get("flow_data") if kwargs.get("flow_data") is not None else kwargs.get("data"))
	if error:
		return _refused("invalid_params", error)
	gateway = kwargs["gateway_name"]
	flow = frappe.db.get_value(
		"WhatsApp Flow Cache", {"gateway": gateway, "flow_name": flow_name}, ["flow_id", "status"], as_dict=True
	)
	if not flow:
		return _refused("flow_not_found", f"Unknown form {flow_name!r}. Sync the gateway's WhatsApp Flows first.")
	if str(flow.status or "").upper() != "PUBLISHED":
		return _refused("flow_not_sendable", f"The form {flow_name!r} is {flow.status}; publish it first.")
	token = wa_flows.sign_flow_token(flow.flow_id, event, recipient) if event else None
	spec = wa_flows.build_flow_spec(
		flow.flow_id, cta, str(kwargs.get("body") or kwargs.get("message") or ""),
		str(kwargs.get("screen") or "") or None, data, False, token,
	)
	reply_to = str(kwargs.get("reply_to") or "").strip() or None
	return deliver_typed(
		kwargs, recipient, wm.build_interactive_payload(recipient, "flow", spec, reply_to),
		lambda account: bridge.send_interactive(
			account, recipient, "flow", spec, reply_to=reply_to, gateway_name=gateway
		),
		"a WhatsApp Flow form",
	)
