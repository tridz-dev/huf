"""Confirmation card summaries: a tool's own summarizer or an arg-key heuristic."""

from __future__ import annotations

from types import SimpleNamespace

import frappe
from frappe.utils import cint

from huf.ai.tool_confirmation import mcp_capability
from huf.ai.tool_confirmation.errors import SummaryUnresolved
from huf.ai.tool_confirmation.hashing import canonical_args

_SAMPLE_LEN = 200


def _first(args: dict, *keys):
	return next((args[k] for k in keys if args.get(k) not in (None, "", [], {})), None)


def _tool_meta(tool: str) -> dict:
	return (
		frappe.db.get_value(
			"Agent Tool Function",
			{"tool_name": tool},
			["is_outbound", "confirmation_summary_path"],
			as_dict=True,
		)
		or {}
	)


def build_summary(tool: str, args: dict, user: str | None = None, meta: dict | None = None) -> dict:
	"""Summary for the confirmation card. A tool's ``confirmation_summary_path`` summarizer wins over the
	arg-key heuristic. An outbound tool whose recipient_count stays unresolved raises SummaryUnresolved."""
	if mcp_capability.is_mcp_tool(tool):  # published capability: card built from the bound arguments
		return mcp_capability.build_card(args)
	if mcp_capability.is_remote_site_row(SimpleNamespace(tool=tool)):  # managed remote site write
		from huf.ai.remote_site import approval

		return approval.card(args)
	if mcp_capability.is_plain_mcp_row(SimpleNamespace(tool=tool)):  # gated tool on an ordinary MCP server
		from huf.ai.remote_site import tool_approval

		return tool_approval.card(args)
	meta = _tool_meta(tool) if meta is None else meta
	path = (meta or {}).get("confirmation_summary_path")
	summary = None
	if path:
		try:
			summary = frappe.get_attr(path)(canonical_args(args), user or frappe.session.user)
		except Exception:
			frappe.log_error(title="tool_confirmation: summarizer failed")
			summary = None
		if isinstance(summary, dict):
			summary = {**_heuristic_summary(tool, args or {}), **{k: v for k, v in summary.items() if v is not None},
				"recipient_count": summary.get("recipient_count")}
	if summary is None:
		summary = _heuristic_summary(tool, args or {})
	if (meta or {}).get("is_outbound") and summary.get("recipient_count") is None:
		raise SummaryUnresolved(f"cannot resolve the recipient count for outbound tool '{tool}'")
	return summary


def _heuristic_summary(tool: str, args: dict) -> dict:
	rec = _first(args, "recipients", "to", "phones", "phone_numbers", "contacts", "audience_members")
	if isinstance(rec, (list, tuple, set)):
		count = len(rec)
	elif rec is not None:
		count = 1
	else:
		count = cint(_first(args, "recipient_count", "count")) or None
	text = _first(args, "message", "body", "text", "content")
	channel = _first(args, "channel", "channel_type")
	if not channel:
		channel = next((c for c in ("whatsapp", "sms", "email", "slack") if c in tool.lower()), None)
	return {
		"action": str(_first(args, "action") or tool.replace("_", " ")),
		"recipient_count": count,
		"template": _first(args, "template", "template_name"),
		"channel": channel,
		"sample": str(text)[:_SAMPLE_LEN] if text is not None else None,
	}
