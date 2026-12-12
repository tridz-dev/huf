"""Approval endpoints for the Huf public developer API (v1). T07-PR5.

GET  /approvals                 - pending approvals the caller may decide (scope approvals:read)
POST /approvals/{id}/decision   - approve or deny one pending approval (scope approvals:decide)

This is a unified read model over two existing primitives; no new DocType:
- source "agent_execution": Agent Execution Approval (parked code/SSH execution).
- source "agent_tool_confirmation": Agent Tool Confirmation (tool call held for
  the requesting user; deciding it resumes the agent run).

External Action Approval (#869) and the shared approval primitive (#512) are
deliberately not merged here. Decisions reuse the existing doctype decide paths,
so their permission, self-approval and expiry rules still apply.
"""

from __future__ import annotations

import json

import frappe
from frappe.utils import now_datetime

from huf.api.v1.context import RequestContext
from huf.api.v1.errors import AuthorizationError, ConflictError, NotFoundError, ValidationError
from huf.api.v1.scopes import require_agent_allowed, require_scope

MAX_PAGE_LENGTH = 100
DEFAULT_PAGE_LENGTH = 20

SOURCE_AGENT_EXECUTION = "agent_execution"
SOURCE_TOOL_CONFIRMATION = "agent_tool_confirmation"
SOURCES = (SOURCE_AGENT_EXECUTION, SOURCE_TOOL_CONFIRMATION)

EXECUTION_DOCTYPE = "Agent Execution Approval"
CONFIRMATION_DOCTYPE = "Agent Tool Confirmation"

_APPROVE_WORDS = ("approve", "approved", "yes", "true")
_DENY_WORDS = ("deny", "denied", "reject", "no", "false")


def _parse_limit(raw) -> int:
	try:
		limit = int(raw or DEFAULT_PAGE_LENGTH)
	except (TypeError, ValueError):
		raise ValidationError("limit must be an integer.")
	return max(1, min(limit, MAX_PAGE_LENGTH))


def _parse_decision(payload) -> bool:
	"""Return True for approve, False for deny; reject anything else."""
	decision = str(payload.get("decision") or "").strip().lower()
	if decision in _APPROVE_WORDS:
		return True
	if decision in _DENY_WORDS:
		return False
	raise ValidationError("decision must be 'approve' or 'deny'.")


def _iso(value) -> str | None:
	return str(value) if value else None


def _agent_permitted(context: RequestContext, agent_id: str | None) -> bool:
	"""Whether the key's agent restriction allows `agent_id` (no restriction = allowed)."""
	if not agent_id:
		return context.credential_agent_restriction is None
	try:
		require_agent_allowed(context, agent_id)
	except AuthorizationError:
		return False
	return True


def _execution_agent(doc) -> str | None:
	"""Agent that owns a parked execution, via its tool call's run."""
	if not doc.agent_tool_call:
		return None
	run = frappe.db.get_value("Agent Tool Call", doc.agent_tool_call, "agent_run")
	if not run:
		return None
	return frappe.db.get_value("Agent Run", run, "agent")


def _execution_item(row: dict, agent_id: str | None) -> dict:
	return {
		"id": row["name"],
		"source": SOURCE_AGENT_EXECUTION,
		"status": "pending",
		"agent_id": agent_id,
		"requested_by": row.get("requested_by"),
		"expires_at": _iso(row.get("expires_on")),
		"summary": {
			"execution_kind": row.get("execution_kind"),
			"requested_capability": row.get("requested_capability"),
			"code_ref": row.get("code_ref"),
		},
	}


def _card(raw) -> dict:
	"""The stored confirmation-card summary (for a published-capability approval it holds the
	redacted, truncated arguments). Rows are listed only to their requesting user."""
	try:
		card = json.loads(raw or "{}")
	except ValueError:
		return {}
	return card if isinstance(card, dict) else {}


def _confirmation_item(row: dict) -> dict:
	card = _card(row.get("summary"))
	return {
		"id": row["name"],
		"source": SOURCE_TOOL_CONFIRMATION,
		"status": "pending",
		"agent_id": row.get("agent"),
		"requested_by": row.get("user"),
		"expires_at": _iso(row.get("expires_at")),
		"summary": {
			"tool": row.get("tool"),
			"conversation_id": row.get("conversation"),
			"run_id": row.get("agent_run"),
			"action": card.get("action"),
			"details": card.get("sample"),
			**(
				{
					"capability": card.get("capability"),
					"arguments": card.get("arguments") or [],
					"arguments_truncated": bool(card.get("arguments_truncated")),
				}
				if "arguments" in card
				else {}
			),
		},
	}


def _list_execution_items(context: RequestContext, limit: int) -> list[dict]:
	from huf.ai.execution_api import get_pending_agent_execution_approvals

	items = []
	# The whitelisted helper already applies the approver scoping for the session user,
	# which the router has switched to the key owner for this request.
	for row in get_pending_agent_execution_approvals(limit=limit):
		agent_id = _execution_agent(frappe._dict({"agent_tool_call": row.get("agent_tool_call")}))
		if not _agent_permitted(context, agent_id):
			continue
		items.append(_execution_item(row, agent_id))
	return items


def _list_confirmation_items(context: RequestContext, limit: int) -> list[dict]:
	rows = frappe.get_all(
		CONFIRMATION_DOCTYPE,
		filters={"user": context.user, "state": "pending", "expires_at": (">", now_datetime())},
		fields=["name", "user", "tool", "agent", "agent_run", "conversation", "expires_at", "summary"],
		order_by="creation asc",
		limit_page_length=limit,
	)
	return [_confirmation_item(row) for row in rows if _agent_permitted(context, row.get("agent"))]


def handle_list_approvals(context: RequestContext) -> dict:
	"""GET /huf/api/v1/approvals - pending approvals the caller can decide.

	Query: `source` (agent_execution|agent_tool_confirmation), `limit`.
	Items are ordered soonest-expiring first. Agent restrictions on the key apply.
	"""
	require_scope(context, "approvals:read")
	form = frappe.local.form_dict

	source = (form.get("source") or "").strip().lower() or None
	if source and source not in SOURCES:
		raise ValidationError(f"Unsupported source '{source}'. Use one of: {', '.join(SOURCES)}.")
	limit = _parse_limit(form.get("limit"))

	items: list[dict] = []
	if source in (None, SOURCE_AGENT_EXECUTION):
		items.extend(_list_execution_items(context, limit))
	if source in (None, SOURCE_TOOL_CONFIRMATION):
		items.extend(_list_confirmation_items(context, limit))

	items.sort(key=lambda item: (item["expires_at"] is None, item["expires_at"] or "", item["id"]))
	return {"items": items[:limit], "limit": limit}


def _raise_for_permission_or_state(exc: Exception) -> None:
	if isinstance(exc, frappe.PermissionError):
		raise NotFoundError("Approval was not found.")
	raise ConflictError(str(exc))


def _decide_execution(context: RequestContext, approval_id: str, approve: bool, comment: str | None) -> dict:
	from huf.huf.doctype.agent_execution_approval.agent_execution_approval import (
		_can_decide,
		approve_execution,
		reject_execution,
	)

	doc = frappe.get_doc(EXECUTION_DOCTYPE, approval_id)
	# Not-approver and unknown both look identical to the caller (no existence leak).
	if not _can_decide(doc, context.user):
		raise NotFoundError("Approval was not found.")
	require_agent_allowed(context, _execution_agent(doc))

	target = "Approved" if approve else "Rejected"
	if doc.status != "Pending":
		if doc.status == target and doc.decided_by == context.user:
			return _decision_shape(
				SOURCE_AGENT_EXECUTION, approval_id, doc.status, approve, doc.decided_by, replay=True
			)
		raise ConflictError(f"Approval '{approval_id}' is already {doc.status}.")

	try:
		if approve:
			approve_execution(approval_id, comment)
		else:
			reject_execution(approval_id, comment)
	except (frappe.PermissionError, frappe.ValidationError) as exc:
		_raise_for_permission_or_state(exc)

	frappe.db.commit()
	doc.reload()
	return _decision_shape(SOURCE_AGENT_EXECUTION, approval_id, doc.status, approve, doc.decided_by)


def _decide_confirmation(context: RequestContext, approval_id: str, approve: bool) -> dict:
	from huf.ai import tool_confirmation as tc

	doc = frappe.get_doc(CONFIRMATION_DOCTYPE, approval_id)
	if doc.user != context.user:
		raise NotFoundError("Approval was not found.")
	require_agent_allowed(context, doc.agent)

	wanted = "Approved" if approve else "Denied"
	if doc.state != "pending":
		if doc.decision == wanted and doc.decided_by == context.user:
			return _decision_shape(
				SOURCE_TOOL_CONFIRMATION, approval_id, doc.state, approve, doc.decided_by, replay=True
			)
		raise ConflictError(f"Approval '{approval_id}' is already {doc.state}.")

	try:
		outcome = tc.decide(approval_id, approve)
	except tc.ConfirmationError as exc:
		_map_confirmation_error(exc)

	frappe.db.commit()
	state = outcome["confirmation"]["state"]
	return _decision_shape(SOURCE_TOOL_CONFIRMATION, approval_id, state, approve, context.user)


def _map_confirmation_error(exc) -> None:
	status = getattr(exc, "http_status_code", 400)
	message = str(exc) or getattr(exc, "code", "confirmation error")
	if status == 404:
		raise NotFoundError("Approval was not found.")
	if status in (409, 410):
		raise ConflictError(message)
	if status == 403:
		raise AuthorizationError(message)
	raise ValidationError(message)


def _decision_shape(
	source: str, approval_id: str, state: str, approve: bool, decided_by, replay: bool = False
) -> dict:
	return {
		"id": approval_id,
		"source": source,
		"decision": "approve" if approve else "deny",
		"status": (state or "").lower(),
		"decided_by": decided_by,
		"idempotent_replay": replay,
	}


def handle_decide_approval(context: RequestContext, approval_id: str) -> dict:
	"""POST /huf/api/v1/approvals/{approval_id}/decision - approve or deny.

	Body: `decision` (approve|deny, required) and optional `comment`. Only the
	approver the doctype already allows may decide. Repeating the same decision
	returns the recorded state (`idempotent_replay: true`); the opposite decision
	on a decided approval is a conflict. Unknown ids and non-approvers both
	return 404.
	"""
	require_scope(context, "approvals:decide")
	payload = frappe.local.form_dict
	approve = _parse_decision(payload)
	comment = (payload.get("comment") or "").strip() or None

	if frappe.db.exists(EXECUTION_DOCTYPE, approval_id):
		return _decide_execution(context, approval_id, approve, comment)
	if frappe.db.exists(CONFIRMATION_DOCTYPE, approval_id):
		return _decide_confirmation(context, approval_id, approve)
	raise NotFoundError("Approval was not found.")
