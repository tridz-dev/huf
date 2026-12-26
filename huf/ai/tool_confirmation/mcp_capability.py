"""Deciding approvals for published MCP capabilities (T07-PR11).

A row whose ``tool`` starts with ``mcp_capability:`` was parked by
``huf.ai.external.invoke``. Deciding it differs from a normal tool confirmation in three ways:

* it may only be decided from an interactive Huf session: a request that carries an API key
  or token (what an MCP client holds) is refused, so a client can never approve itself;
* the approve-time re-check is "the capability is still published, enabled and readable by
  the requester", not the agent tool registry;
* approving does not run anything. The MCP client runs it once with a later invoke that
  passes the approval id and the same arguments.
"""

from __future__ import annotations

import frappe

_CREDENTIAL_HEADERS = ("Authorization", "X-Huf-Api-Key", "X-Huf-Authorization")


def is_mcp_row(doc) -> bool:
	from huf.ai.external.invoke import is_capability_approval

	return is_capability_approval(getattr(doc, "tool", None))


def is_remote_site_row(doc) -> bool:
	from huf.ai.remote_site.policy import is_remote_approval

	return is_remote_approval(getattr(doc, "tool", None))


def is_plain_mcp_row(doc) -> bool:
	from huf.ai.remote_site.tool_approval import is_approval

	return is_approval(getattr(doc, "tool", None))


def is_mcp_tool(tool) -> bool:
	from huf.ai.external.invoke import is_capability_approval

	return is_capability_approval(tool)


def build_card(bound: dict) -> dict:
	"""Approval-card summary from the bound arguments (redacted, truncated, readable lines)."""
	from huf.ai.external.approval_card import build_summary

	return build_summary(bound)


def guard_decision(doc) -> bool:
	"""True for a published-capability row; raises ``Forbidden`` when a credential decides it."""
	if not is_mcp_row(doc):
		return False
	from huf.ai.tool_confirmation import Forbidden

	if getattr(frappe, "request", None) and any(frappe.get_request_header(h) for h in _CREDENTIAL_HEADERS):
		raise Forbidden("approve this request from the Huf app, not with an API key or token")  # noqa: TRY003
	return True


def assert_decision_allowed(doc, user: str, mcp_row: bool) -> None:
	"""Approve-time re-check for either kind of row: ``RoleDenied``, or ``ArgsChanged`` for a page edited meanwhile."""
	from huf.ai.tool_confirmation import ArgsChanged, RoleDenied, assert_agent_scope, assert_user_may_run

	if not mcp_row and is_remote_site_row(doc):
		from huf.ai.remote_site import approval

		approval.recheck(doc, user)
		return
	if not mcp_row and is_plain_mcp_row(doc):
		from huf.ai.remote_site import tool_approval

		tool_approval.recheck(doc, user)
		return
	if not mcp_row:
		assert_agent_scope(doc, user)
		assert_user_may_run(doc.tool, user)
		return
	from huf.ai.external.invoke import recheck_for_decision

	try:
		recheck_for_decision(doc, user)
	except frappe.PermissionError as e:
		refusal = ArgsChanged if getattr(e, "code", None) == "draft_changed" else RoleDenied
		raise refusal(str(e)) from e


def mark_approved(doc) -> dict:
	from huf.ai.tool_confirmation import _close, _serialize

	doc.state = "approved"
	_close(doc)
	frappe.db.commit()
	return {"confirmation": _serialize(doc), "result": None}
