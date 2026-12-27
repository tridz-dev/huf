"""Reset one customer's session on one gateway.

Support and test tools need to put a contact back to "never wrote in": a flow that remembered the customer's step
(``state.set``), a run still waiting for their answer, the entry-policy member row that stops a "once per member" flow
from starting again, and the 24h window of their conversation. This module does that for one ``(gateway, contact)``.

Scope is the gateway's chat flows: flows with a chat trigger on the gateway, plus the gateway's default flow. Saved flow
data (``Flow State``) is matched by key: a row goes when its key contains the contact id, which is how flows key
per-customer data (``session:{sender}``); pass ``state_keys`` to name exact keys instead. Rows of Data Tables can be removed
too, by naming the table and the field that holds the contact id.

Sandbox gateways (Graph API on the site's ``whatsapp_sandbox_graph_hosts`` allowlist) can always be reset; a live gateway
needs ``allow_live`` because the customer is real.
"""

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.utils import cint

from huf.ai.flow import state as flow_state
from huf.ai.flow.gateways.authority import gateway_nodes, may_write_gateway
from huf.ai.flow.runs import member

MIN_CONTACT_CHARS = 3
CONVERSATION_MODES = ("reset", "close", "keep")


def _variants(contact: str) -> list[str]:
	"""The spellings a contact id is stored under: as typed, lower case without ``@``, and digits only for phone numbers."""
	text = str(contact or "").strip()
	out = [text, member._normalize_sender(text)]
	if re.fullmatch(r"[+\d\s().\-]+", text):
		out.append("+" + out[-1])
	return [v for i, v in enumerate(out) if v and v not in out[:i]]


def gateway_flows(gateway: str) -> list[str]:
	"""Flows that answer on ``gateway``: chat triggers naming it, and its default flow."""
	flows = set()
	for row in frappe.get_all(
		"Flow Definition", filters={"definition_json": ["like", f"%{gateway}%"]}, fields=["name", "definition_json"], limit_page_length=0
	):
		try:
			defn = json.loads(row.definition_json or "{}")
		except ValueError:
			continue
		if any(name == gateway for _node, name in gateway_nodes(defn)):
			flows.add(row.name)
	default_flow = frappe.db.get_value("Gateway", gateway, "default_flow")
	if default_flow:
		flows.add(default_flow)
	return sorted(flows)


def _is_sandbox(gateway: str) -> bool:
	"""Whether the gateway's adapter says it talks to a sandbox stand-in (False for a provider without the notion)."""
	from huf.ai.gateway_webhook import get_gateway_adapter

	try:
		return bool(get_gateway_adapter(frappe.get_doc("Gateway", gateway)).is_sandbox())
	except Exception:
		return False


def _check(gateway: str, contact: str, allow_live: bool) -> None:
	if not gateway or not frappe.db.exists("Gateway", gateway):
		frappe.throw(_("Gateway {0} was not found.").format(gateway), frappe.DoesNotExistError)
	if not may_write_gateway(gateway):
		frappe.throw(_("You need write access to Gateway {0} to reset a contact.").format(gateway), frappe.PermissionError)
	if len(str(contact or "").strip()) < MIN_CONTACT_CHARS:
		frappe.throw(_("A contact id is required."), frappe.ValidationError)
	if not allow_live and not _is_sandbox(gateway):
		frappe.throw(
			_("Gateway {0} is not a sandbox gateway. Pass allow_live to reset a real customer.").format(gateway),
			frappe.PermissionError,
		)


def _forget_flow_state(flows: list[str], variants: list[str], state_keys: list[str] | None) -> int:
	removed = 0
	for flow_id in flows:
		if state_keys:
			removed += sum(1 for key in state_keys if flow_state.delete_state(flow_id, key))
			continue
		names = set()
		for variant in variants:
			names.update(
				frappe.get_all(
					flow_state.DOCTYPE,
					filters={"flow_id": flow_id, "state_key": ["like", f"%{variant}%"]},
					pluck="name",
					limit_page_length=0,
				)
			)
		for name in names:
			frappe.db.delete(flow_state.DOCTYPE, {"name": name})
		removed += len(names)
	return removed


def _forget_conversations(gateway: str, variants: list[str], mode: str) -> int:
	if mode == "keep":
		return 0
	rows = frappe.get_all(
		"Channel Conversation",
		filters={"gateway": gateway, "contact_handle": ["in", variants]},
		pluck="name",
		limit_page_length=0,
	)
	for name in rows:
		if mode == "close":
			frappe.db.set_value("Channel Conversation", name, "status", "closed", update_modified=False)
		else:
			frappe.db.set_value(
				"Channel Conversation",
				name,
				{"last_inbound_at": None, "last_outbound_at": None, "last_message_preview": "", "status": "ai"},
				update_modified=False,
			)
	return len(rows)


def _resolve_tables(tables: list[dict]) -> list[tuple[str, str, str]]:
	"""``[(table, doctype, field)]``, checked before anything is removed."""
	from huf.permissions import has_capability

	if tables and not has_capability(frappe.session.user, "data.tables.manage"):
		frappe.throw(_("Removing table rows needs the data.tables.manage capability."), frappe.PermissionError)
	out = []
	for spec in tables:
		table, field = str((spec or {}).get("table") or ""), str((spec or {}).get("field") or "")
		doctype = frappe.db.get_value("Huf Data Table", {"table_name": table}, "doctype_name") or (
			table if frappe.db.exists("Huf Data Table", {"doctype_name": table}) else None
		)
		if not doctype or not field or not frappe.get_meta(doctype).has_field(field):
			frappe.throw(_("Table {0} with field {1} was not found.").format(table, field), frappe.ValidationError)
		out.append((table, doctype, field))
	return out


def _forget_table_rows(targets: list[tuple[str, str, str]], variants: list[str]) -> dict[str, int]:
	removed: dict[str, int] = {}
	for table, doctype, field in targets:
		names = frappe.get_all(doctype, filters={field: ["in", variants]}, pluck="name", limit_page_length=0)
		for name in names:
			frappe.delete_doc(doctype, name, ignore_permissions=True, force=True)
		removed[table] = len(names)
	return removed


def reset_contact(
	gateway: str,
	contact: str,
	*,
	conversation: str = "reset",
	state_keys: list[str] | None = None,
	tables: list[dict] | None = None,
	allow_live: bool = False,
) -> dict:
	"""Put ``contact`` back to a first-time customer of ``gateway``; returns what was removed."""
	if conversation not in CONVERSATION_MODES:
		frappe.throw(_("conversation must be one of: {0}.").format(", ".join(CONVERSATION_MODES)), frappe.ValidationError)
	_check(gateway, contact, cint(allow_live) == 1)
	variants = _variants(contact)
	targets = _resolve_tables(tables or [])
	flows = gateway_flows(gateway)
	members = 0
	for flow_id in flows:
		for key in {member._normalize_sender(contact)}:
			members += 1 if member.remove_member(flow_id, key) else 0  # cancels unfinished runs, withdraws unsent messages
	return {
		"gateway": gateway,
		"contact": contact,
		"flows": flows,
		"members_removed": members,
		"flow_state_removed": _forget_flow_state(flows, variants, state_keys),
		"conversations": _forget_conversations(gateway, variants, conversation),
		"table_rows_removed": _forget_table_rows(targets, variants),
	}
