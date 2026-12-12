"""Confirm-before-send: park a ``requires_confirmation`` tool call until the requesting user approves.

Flow: ``tool_policy.check_tool_call`` calls :func:`park` for EVERY run (gateway, web, mobile) when a tool
is flagged ``requires_confirmation``. The call is stored in ``Agent Tool Confirmation`` (canonical args
hash, requesting user, 15 min expiry, single use) and a ``confirmation_request`` is returned to the model
instead of running the tool. :func:`decide` (whitelisted) lets ONLY the requesting user approve or deny;
on approve it re-verifies the hash, re-checks permission now, executes as that user and appends the result
to the conversation. The row doubles as the audit record (who / what / when / hash).
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import frappe

from huf.ai.api_support import require_permission
from huf.ai.tool_confirmation.hashing import (  # noqa: F401 (re-exported)
	_hmac_key,
	args_hash,
	canonical_args,
	iso_utc,
	verify_args_hash,
)
from frappe.utils import add_to_date, cint, get_datetime, now_datetime
from huf.ai.tool_confirmation import mcp_capability

DOCTYPE = "Agent Tool Confirmation"
EXPIRY_MINUTES = 15
APPROVED_STALE_MINUTES = 45  # must exceed the run_approved job timeout (1800s = 30 min)
_EXECUTING = "__executing__"
ERROR_CAP = 500  # one cap for every stored or surfaced error text, incl. remote_site.approval (RFS-091)
_SAMPLE_LEN = 200
CANCELLED_REASON = "cancelled"  # Agent Tool Confirmation.reason of a request expired by cancelling its run


class ConfirmationError(frappe.ValidationError):
	code = "confirmation_error"
	http_status_code = 400

	def __init__(self, message=""):
		super().__init__(f"{self.code}: {message}" if message else self.code)


def _err(code: str, status: int, base=ConfirmationError):
	return type(code, (base,), {"code": code, "http_status_code": status})


NotFound = _err("confirmation_not_found", 404)
Forbidden = _err("confirmation_forbidden", 403)
Expired = _err("confirmation_expired", 410)
AlreadyDecided = _err("confirmation_already_decided", 409)
ArgsChanged = _err("confirmation_args_changed", 409)
RoleDenied = _err("confirmation_role_denied", 403)
SummaryUnresolved = _err("confirmation_summary_unresolved", 400)
ExecutionFailed = _err("confirmation_execution_failed", 500)


# ------------------------------------------------------------------ helpers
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
		from huf.ai.mcp_support import tool_approval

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


def _redact(obj):
	try:
		from huf.ai.secrets import redact

		return redact(obj)
	except Exception:
		return {"redacted": True}


def _grant_field(doc) -> dict:
	"""``grant_key`` lets the Try panel approve this parked call once in a draft test (see draft_approvals)."""
	# Only draft-test rows carry a grant: a real pending row must not be replayable from the Try panel.
	if not str(getattr(doc, "name", "") or "").startswith("draft-"):
		return {}
	if getattr(doc, "state", None) != "pending" or not getattr(doc, "raw_args", None):
		return {}
	try:
		from huf.ai import draft_approvals

		key = draft_approvals.grant_key(doc.tool, json.loads(doc.raw_args))
		return {
			"grant_key": key,
			"grant_tool": doc.tool,
			"grant_nonce": draft_approvals.issue_nonce(key, doc.get("agent") if hasattr(doc, "get") else None),
		}
	except Exception:
		return {}


def _serialize(doc) -> dict:
	return {
		"type": "confirmation_request",
		"id": doc.name,
		"tool": doc.tool,
		"tool_call_id": doc.get("tool_call_id") or None,
		"state": doc.state,
		"summary": json.loads(doc.summary or "{}"),
		"expires_at": iso_utc(doc.expires_at),
		"conversation": doc.conversation or None,
		"requires_confirmation": True,
		**_grant_field(doc),
		# "not executed (and not going to run)": an approved row is queued/in flight, so it is not denied.
		"denied": doc.state not in ("approved", "executed"),
		"message": "Awaiting user approval. The action was not executed."
		if doc.state == "pending"
		else f"Confirmation {doc.state}.",
		**({"error": doc.error} if doc.error else {}),
		**({"reason": doc.reason} if getattr(doc, "reason", None) else {}),
	}


def _publish(event_type: str, doc, agent_run=None, after_commit=False):
	if not doc.conversation:
		return
	try:
		frappe.publish_realtime(
			event=f"conversation:{doc.conversation}",
			message={
				"type": event_type,
				"conversation_id": doc.conversation,
				"agent_run_id": agent_run or doc.agent_run,
				"confirmation": _serialize(doc),
			},
			user=doc.user,
			after_commit=after_commit,
		)
	except Exception:
		frappe.log_error(title="tool_confirmation: realtime publish failed")


# ------------------------------------------------------------------ park
def park(
	tool_name: str, args: dict, agent_run_id=None, conversation_id=None, agent_name=None, tool_call_id=None
) -> dict:
	"""Store the call and return the ``confirmation_request`` dict. Raises on failure (caller fails closed)."""
	user = frappe.session.user
	if not user or user == "Guest":
		raise Forbidden("guests cannot approve tool calls")
	from huf.ai.tool_confirmation import flow_publish

	args = flow_publish.bind_request(tool_name, canonical_args(args))  # may raise PublishRequestRejected
	summary = build_summary(tool_name, args, user)  # may raise SummaryUnresolved: nothing is stored
	# A Try-panel draft test keeps no inbox row: the card carries a one-shot grant, and a stored pending row
	# beside it would let the same call run twice (grant, then Approve in the inbox).
	is_draft = bool(agent_run_id) and frappe.db.get_value("Agent Run", agent_run_id, "run_kind") == "draft_test"
	doc = frappe.get_doc(
		{
			"doctype": DOCTYPE,
			"user": user,
			"tool": tool_name,
			"state": "pending",
			"conversation": conversation_id or "",
			"agent_run": agent_run_id or "",
			"agent": agent_name or "",
			"tool_call_id": tool_call_id or "",
			"expires_at": add_to_date(now_datetime(), minutes=EXPIRY_MINUTES),
			"args_hash": args_hash(args),
			"summary": json.dumps(summary, default=str),
			"redacted_args": json.dumps(_redact(args), default=str),
			"raw_args": json.dumps(args, default=str),
		}
	)
	if is_draft:
		doc.name = f"draft-{doc.args_hash[:12]}"
		return _serialize(doc)
	doc.insert(ignore_permissions=True)
	# The card must never reach the browser before the row can be read: commit the row, then publish
	# only after that commit (N-2: a fast Approve/Deny used to 404 on a row still in the run's transaction).
	frappe.db.commit()
	# Published right after the commit, not queued for the next one: nothing else commits in between.
	_publish("approval-requested", doc, agent_run_id, after_commit=False)
	return _serialize(doc)


# ------------------------------------------------------------------ permission
def assert_user_may_run(tool_name: str, user: str) -> None:
	"""Re-check, at approval time, that ``user`` may still run the tool."""
	from huf.ai.tools import registry

	tool_doc = frappe.db.get_value("Agent Tool Function", {"tool_name": tool_name}, "name")
	if not tool_doc:
		raise RoleDenied(f"tool '{tool_name}' no longer exists")
	try:
		registry.assert_tool_role(frappe.get_doc("Agent Tool Function", tool_doc), user)
	except frappe.PermissionError as e:
		raise RoleDenied(str(e)) from e
	if not registry.PermissionAwareToolRegistry._can_use_tool(frappe.get_doc("Agent Tool Function", tool_doc), user):
		raise RoleDenied(f"user '{user}' may no longer use '{tool_name}'")


def has_executing_approval(tool_name: str, args: dict, user: str) -> bool:
	"""True when ``user`` holds an approved, currently executing confirmation for ``tool_name`` whose stored
	arguments carry the same values for every key of ``args`` and still match their hash. Lets a sensitive
	handler fail closed when it is reached without the approval flow."""
	if not user or user == "Guest":
		return False
	rows = frappe.get_all(
		DOCTYPE,
		filters={"tool": tool_name, "user": user, "state": "approved", "result": _EXECUTING},
		fields=["raw_args", "args_hash"],
		limit_page_length=20,
	)
	for row in rows:
		try:
			stored = json.loads(row.raw_args or "{}")
		except ValueError:
			continue
		if verify_args_hash(stored, row.args_hash) and all(stored.get(k) == v for k, v in (args or {}).items()):
			return True
	return False


def flow_publish_summary(args: dict, user: str | None = None) -> dict:
	"""Confirmation card text for ``publish_flow_draft`` (``confirmation_summary_path``)."""
	from huf.ai.tool_confirmation import flow_publish

	return flow_publish.summary(args, user)


def assert_agent_scope(doc, user: str) -> None:
	"""Re-apply agent-level scoping at approval time (tool still on the agent, user still allowed)."""
	agent = getattr(doc, "agent", None)
	if not agent:
		return
	if not frappe.db.exists("Agent", agent):
		raise RoleDenied(f"agent '{agent}' no longer exists")
	agent_doc = frappe.get_doc("Agent", agent)
	tool_names = {
		frappe.db.get_value("Agent Tool Function", row.tool, "tool_name") for row in (agent_doc.get("agent_tool") or [])
	}
	if doc.tool not in tool_names:
		raise RoleDenied(f"tool '{doc.tool}' is no longer enabled on agent '{agent}'")
	from huf.ai.agent.access import check_agent_access

	if not check_agent_access(agent_doc, user):
		raise RoleDenied(f"user '{user}' may no longer use agent '{agent}'")


def _execute(doc, args: dict):
	if mcp_capability.is_remote_site_row(doc):  # re-checked and run through the managed policy path
		from huf.ai.remote_site import approval

		return approval.execute(doc, args)
	if mcp_capability.is_plain_mcp_row(doc):  # re-checked and run through execute_mcp_tool(approved=True)
		from huf.ai.mcp_support import tool_approval

		return tool_approval.execute(doc, args)
	from huf.ai.tools.invocation import RunContext, invoke_tool_sync

	ctx = RunContext(
		conversation_id=doc.conversation or None,
		agent_run_id=doc.agent_run or None,
		user=doc.user,
	)
	# role already re-checked in decide(); skip the shared-path role check only for this resume call
	return invoke_tool_sync(doc.tool, args, ctx=ctx, _skip_role_check=True)


def _next_index(conversation: str) -> int:
	# Lock the conversation row (a derived-table FOR UPDATE does not lock) so concurrent appenders serialise.
	frappe.db.get_value("Agent Conversation", conversation, "name", for_update=True)
	row = frappe.db.sql(
		"select max(conversation_index) from `tabAgent Message` where conversation=%s", conversation
	)
	return cint(row[0][0] if row and row[0] else 0) + 1


_OUTCOME_NOTE = {
	"executed": "The user approved and the action was executed. Do not run it again.",
	"denied": "The user denied this action. It was NOT executed. Do not retry it or run an equivalent action.",
	"failed": "The user approved but the action FAILED and may not have completed. Do not retry automatically; "
	"report the failure to the user and let them decide.",
}


def _append_followup(doc, state: str, result):
	"""Record the outcome so the model sees it on the next turn and does not re-call the tool.

	With the original ``tool_call_id`` the outcome is stored as the tool result for THAT call (valid history).
	Without one it is a system note, which the history builder keeps (an id-less tool row would be dropped
	by repair_message_sequence as an orphan)."""
	try:  # the chat's tool-call row follows the decision (Awaiting Approval -> Completed/Failed)
		from huf.ai.run_control import resolve_parked_tool_call

		resolve_parked_tool_call(doc, state)
	except Exception:
		frappe.log_error(title="tool_confirmation: tool call row update failed")
	if not doc.conversation or not frappe.db.exists("Agent Conversation", doc.conversation):
		return
	payload = {
		"type": "confirmation_result",
		"id": doc.name,
		"tool": doc.tool,
		"state": state,
		"result": result,
		"message": _OUTCOME_NOTE.get(state, f"Confirmation {state}."),
		**({"reason": doc.reason} if getattr(doc, "reason", None) else {}),
	}
	call_id = getattr(doc, "tool_call_id", None)
	row = {
		"doctype": "Agent Message",
		"conversation": doc.conversation,
		"conversation_index": _next_index(doc.conversation),
		"is_agent_message": 1,
	}
	if call_id:
		row.update(content=json.dumps(payload, default=str), kind="Tool Result", role="tool", tool_call_id=call_id)
	else:
		row.update(
			content=f"[Confirmation {state}: tool '{doc.tool}'] {payload['message']} "
			+ json.dumps({k: payload[k] for k in ("id", "state", "result")}, default=str),
			kind="Message",
			role="system",
		)
	frappe.get_doc(row).insert(ignore_permissions=True)
	_append_visible_reply(doc, state, payload)


_ACTION_LEN, _ERROR_LEN = 200, 300


def _plain(value, limit: int) -> str:
	"""Text for the chat: control characters dropped, whitespace collapsed, capped at ``limit``."""
	text = "".join(" " if ch.isspace() else ch for ch in str(value or "") if ch.isprintable() or ch.isspace())
	return " ".join(text.split())[:limit]


def denied_tool_for_run(run) -> str | None:
	"""The tool of a call of ``run`` that the user denied, if any (the run must then not end as a plain Success)."""
	if not run:
		return None
	try:
		return frappe.db.get_value(DOCTYPE, {"agent_run": run, "state": "denied"}, "tool") or None
	except Exception:
		return None


def _visible_text(doc, state, payload) -> str:
	try:
		action = (json.loads(doc.summary or "{}") or {}).get("action")
	except (ValueError, TypeError, AttributeError):
		action = None
	action = _plain(action, _ACTION_LEN) if action else None
	what = f"The action ({action})" if action else f"The action ({_plain(doc.tool, _ACTION_LEN)})"
	if state == "executed":
		return f"{what} was approved and has been done."
	if state == "denied":
		return f"{what} was denied. It was not run."
	error = ""
	result = payload.get("result")
	if isinstance(result, dict):
		error = _plain(result.get("error"), _ERROR_LEN)
	return f"{what} was approved but failed." + (f" {error}" if error else "") + " Please check and try again if needed."


def _append_visible_reply(doc, state, payload):
	"""A plain assistant message in the chat, so the earlier "pending approval, please confirm" text is
	followed by the outcome (RFS-110). Chat conversations only; never for expiry/cancel."""
	if state not in ("executed", "denied", "failed"):
		return
	try:
		frappe.get_doc(
			{
				"doctype": "Agent Message",
				"conversation": doc.conversation,
				"conversation_index": _next_index(doc.conversation),
				"is_agent_message": 1,
				"kind": "Message",
				"role": "agent",
				"content": _visible_text(doc, state, payload),
				"agent": getattr(doc, "agent", None) or None,
				"agent_run": getattr(doc, "agent_run", None) or None,
				"status": "Completed",
			}
		).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="tool_confirmation: visible follow-up failed")


def _mark_run_denied(doc):
	"""A denied call was not executed: the run that parked it no longer ends as a plain Success (RFS-132)."""
	run = getattr(doc, "agent_run", None)
	if not run:
		return
	try:
		if frappe.db.get_value("Agent Run", run, "status") != "Success":
			return
		frappe.db.set_value(
			"Agent Run",
			run,
			{
				"status": "Failed",
				"error_code": "approval_denied",
				"error_message": f"Approval denied: '{doc.tool}' was not executed.",
			},
			update_modified=True,
		)
	except Exception:
		frappe.log_error(title="tool_confirmation: marking run denied failed")


# ------------------------------------------------------------------ API
@frappe.whitelist()
def get_pending(conversation=None):
	require_permission(frappe.session.user != "Guest", "Login required")
	filters = {"user": frappe.session.user, "state": "pending", "expires_at": (">", now_datetime())}
	if conversation:
		filters["conversation"] = conversation
	names = frappe.get_all(DOCTYPE, filters=filters, pluck="name", order_by="creation asc")
	return {"confirmations": [_serialize(frappe.get_doc(DOCTYPE, n)) for n in names]}


def _lock_for_decide(id):
	"""Lock the confirmation row for a decision, surviving a snapshot conflict.

	Contract: a concurrent cancel/decide that committed after this request's snapshot makes MariaDB raise
	1020 "record has changed since last read" (QueryDeadlockError). Nothing of ours was written yet, so we
	rollback() - which discards the WHOLE request transaction, not just this read - and re-read once in a fresh
	transaction. If the row conflicts a second time in a row we do not retry again: the row is being decided
	concurrently, so the caller gets AlreadyDecided (a clean 409-style result) rather than a raw database error.
	"""
	try:
		return frappe.get_doc(DOCTYPE, id, for_update=True)
	except frappe.QueryDeadlockError:
		frappe.db.rollback()
	except frappe.QueryTimeoutError:
		# Lock wait timeout: the run that parked the card still holds the row. Wait, then re-read (up to 3 tries).
		return _lock_after_timeout(id)
	try:
		return frappe.get_doc(DOCTYPE, id, for_update=True)
	except frappe.QueryDeadlockError:
		frappe.db.rollback()
		raise AlreadyDecided(f"{id} was decided concurrently")
	except frappe.QueryTimeoutError:
		return _lock_after_timeout(id)


def _lock_after_timeout(id, attempts=2, pause=1.0):
	for attempt in range(attempts):
		frappe.db.rollback()
		time.sleep(pause)
		try:
			return frappe.get_doc(DOCTYPE, id, for_update=True)
		except frappe.QueryTimeoutError:
			if attempt == attempts - 1:
				frappe.db.rollback()
				raise
		except frappe.QueryDeadlockError:
			frappe.db.rollback()
			raise AlreadyDecided(f"{id} was decided concurrently")


def _row_visible(id, attempts=3, pause=0.4) -> bool:
	"""The card is published while the run that parked it may not have committed yet, so a decision that
	arrives within a moment of the card can miss the row. Wait briefly (fresh snapshot each time) before 404."""
	if not isinstance(id, str) or not id or len(id) > 140 or any(c.isspace() for c in id):
		return False  # not a possible row name: nothing to wait for (at most ~0.8s otherwise)
	for attempt in range(attempts):
		if frappe.db.exists(DOCTYPE, id):
			return True
		if attempt < attempts - 1:
			frappe.db.rollback()  # nothing written yet: only ends the read snapshot
			time.sleep(pause)
	return False


@frappe.whitelist(methods=["POST"])
def decide(id, approve):
	if isinstance(approve, str):
		approve = approve.strip().lower() in ("1", "true", "yes")
	approve = bool(approve)
	user = frappe.session.user
	if not _row_visible(id):
		raise NotFound(str(id))
	doc = _lock_for_decide(id)
	if doc.user != user:
		raise Forbidden("only the requesting user may decide")
	if doc.state != "pending":
		if doc.state == "expired":
			raise Expired(id)
		raise AlreadyDecided(f"{id} is {doc.state}")
	if get_datetime(doc.expires_at) <= now_datetime():
		_close(doc, state="expired")
		frappe.db.commit()
		raise Expired(id)

	mcp_row = mcp_capability.guard_decision(doc)  # published-capability rows: interactive only
	doc.decision = "Approved" if approve else "Denied"
	doc.decided_by, doc.decided_at = user, now_datetime()
	if not approve:
		doc.state = "denied"
		_close(doc, clear_args=True)
		_append_followup(doc, "denied", None)
		_mark_run_denied(doc)
		_publish("approval-resolved", doc)
		return {"confirmation": _serialize(doc), "result": None}

	try:
		args = json.loads(doc.raw_args or "{}")
		if not verify_args_hash(args, doc.args_hash):
			doc.state, doc.error = "failed", "args hash mismatch"
			_close(doc, clear_args=True)
			frappe.db.commit()
			raise ArgsChanged(id)
		mcp_capability.assert_decision_allowed(doc, user, mcp_row)
	except RoleDenied:
		doc.state, doc.error = "failed", "permission re-check failed"
		_close(doc, clear_args=True)
		frappe.db.commit()
		raise

	if mcp_row:  # executed later by the MCP invoke that carries this id and the same arguments
		return mcp_capability.mark_approved(doc)
	# Single use: mark before executing so a crash/retry can never run it twice. The tool itself runs in a
	# background job (a long bulk tool must not hit the HTTP worker timeout); clients refresh on
	# ``approval-resolved``. Contract states: approved -> executed | failed.
	doc.state = "approved"
	_close(doc)
	frappe.db.commit()
	frappe.enqueue(
		"huf.ai.tool_confirmation.run_approved",
		queue="long",
		timeout=1800,
		enqueue_after_commit=True,
		id=doc.name,
		user=user,
	)
	return {"confirmation": _serialize(doc), "result": None}


def run_approved(id, user):
	"""Background job: execute an approved confirmation as the requesting user and record the outcome."""
	previous = frappe.session.user
	frappe.set_user(user)
	try:
		doc = frappe.get_doc(DOCTYPE, id, for_update=True)
		if doc.state != "approved" or doc.result or doc.user != user:
			return  # already running/finished (duplicate job) or tampered: never run twice
		doc.result = _EXECUTING
		doc.save(ignore_permissions=True)
		frappe.db.commit()
		result = None
		ran = False
		try:
			args = json.loads(doc.raw_args or "{}")
			if not verify_args_hash(args, doc.args_hash):
				raise ArgsChanged(id)
			res = _execute(doc, args)
			ran = True
			result = res.as_dict() if hasattr(res, "as_dict") else res
			ok = bool(getattr(res, "success", True))
			doc.state = "executed" if ok else "failed"
			doc.result = json.dumps(_redact(result), default=str)
			if not ok:
				doc.error = str(getattr(res, "error", "") or "")[:ERROR_CAP]
		except Exception as e:
			doc.state, doc.error = "failed", str(e)[:ERROR_CAP]
			doc.result = ""
			frappe.log_error(title="tool_confirmation: execution failed")
		# Commit the outcome BEFORE any follow-up/publish so a later failure can never lose the executed fact.
		# Executed wins over a sweeper that marked the row failed while the job was still running.
		if ran and frappe.db.get_value(DOCTYPE, id, "state") != "approved":
			frappe.log_error(title="tool_confirmation: row changed during execution")
			if doc.state == "executed":
				doc.error = "sweeper_marked_failed_but_executed"
		_close(doc, clear_args=True)
		frappe.db.commit()
		try:
			_append_followup(doc, doc.state, _redact(result) if result is not None else {"error": doc.error})
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="tool_confirmation: follow-up failed")
		try:
			_publish("approval-resolved", doc)
		except Exception:
			frappe.log_error(title="tool_confirmation: publish failed")
	finally:
		frappe.set_user(previous)


def _close(doc, state=None, clear_args=False):
	if state:
		doc.state = state
	if clear_args:
		doc.raw_args = ""
	doc.save(ignore_permissions=True)


def _sweep_row(name, values, state, only_if_pending=False, own_transaction=True):
	"""Update one row, tell the model (so it does not re-call the tool) and the user; isolated per row.

	``only_if_pending`` re-checks the state under a row lock first, so a concurrent ``decide`` that already
	moved the row on (approved/executed/denied) is never overwritten. Returns False when skipped.
	``own_transaction=False`` leaves commit and rollback to the caller (the cancel path runs inside the
	request that just failed the run), so neither is issued here.
	"""
	savepoint = f"sweep_row_{abs(hash(name))}"
	try:
		if only_if_pending:
			if frappe.db.get_value(DOCTYPE, name, "state", for_update=True) != "pending":
				# No rollback: that would discard the caller's uncommitted work (e.g. a run just failed).
				return False
		if not own_transaction:
			frappe.db.savepoint(savepoint)
		frappe.db.set_value(DOCTYPE, name, values, update_modified=False)
		doc = frappe.get_doc(DOCTYPE, name)
		_append_followup(doc, state, {"error": doc.error} if doc.error else {})
		if own_transaction:
			frappe.db.commit()
		else:
			try:
				frappe.db.release_savepoint(savepoint)
			except Exception:
				pass  # releasing is housekeeping; the row is already updated
		# On the caller's transaction the event must wait for its commit (a later rollback must not show Cancelled).
		_publish("approval-resolved", doc, after_commit=not own_transaction)
		return True
	except Exception:
		if own_transaction:
			frappe.db.rollback()
		else:
			try:
				frappe.db.rollback(save_point=savepoint)
			except Exception:
				frappe.log_error(title="tool_confirmation: sweep savepoint rollback failed")
		frappe.log_error(title="tool_confirmation: sweep row failed")
		return False


def _legacy_call_id(run_id, name, claimed=()) -> str:
	"""A confirmation without a tool_call_id: match its parked tool call row by tool name (as the UI does)."""
	tool = frappe.db.get_value(DOCTYPE, name, "tool")
	if not tool:
		return ""
	rows = frappe.get_all(
		"Agent Tool Call",
		filters={"agent_run": run_id, "tool": tool, "status": "Awaiting Approval"},
		fields=["name", "call_id"],
	)
	for row in rows:
		call_id = row.get("call_id") or row.name
		if call_id not in claimed:
			return call_id
	return ""


def cancel_pending_ids_for_run(run_id, reason) -> list:
	"""Expire every pending confirmation of a run; returns the model call ids of the rows actually expired.

	Each row is locked and re-checked, so one a user just decided is left alone.
	"""
	names = frappe.db.get_all(DOCTYPE, filters={"agent_run": run_id, "state": "pending"}, pluck="name")
	settled = []
	for name in names:
		call_id = frappe.db.get_value(DOCTYPE, name, "tool_call_id") or _legacy_call_id(run_id, name, claimed=settled)
		if _sweep_row(
			name, {"state": "expired", "raw_args": "", "error": reason, "reason": CANCELLED_REASON}, "expired",
			only_if_pending=True, own_transaction=False,
		):
			settled.append(call_id or "")
	return settled


def cancel_pending_for_run(run_id, reason) -> int:
	"""Expire every pending confirmation of a run (user cancelled it); it can no longer be approved.

	``decide`` refuses an ``expired`` row, and ``raw_args`` are cleared. The model and the open chat are told
	like any other expiry. Returns how many rows were expired.
	"""
	return len(cancel_pending_ids_for_run(run_id, reason))


def sweep_expired() -> dict:
	"""Scheduler job: expire stale pending rows and clear raw_args from every non-pending row."""
	now = now_datetime()
	expired = frappe.db.get_all(
		DOCTYPE, filters={"state": "pending", "expires_at": ("<=", now)}, pluck="name"
	)
	for name in expired:
		_sweep_row(name, {"state": "expired", "raw_args": ""}, "expired")
	stale = frappe.db.get_all(
		DOCTYPE,
		filters={"state": "approved", "modified": ("<=", add_to_date(now, minutes=-APPROVED_STALE_MINUTES))},
		or_filters=[["result", "is", "not set"], ["result", "=", ""], ["result", "=", _EXECUTING]],
		pluck="name",
	)
	for name in stale:
		_sweep_row(
			name,
			{"state": "failed", "error": "execution_timeout_unknown", "raw_args": "", "result": ""},
			"failed",
		)
	cleared = frappe.db.get_all(
		DOCTYPE, filters={"state": ("!=", "pending"), "raw_args": ("is", "set")}, pluck="name"
	)
	for name in cleared:
		frappe.db.set_value(DOCTYPE, name, "raw_args", "", update_modified=False)
	frappe.db.commit()
	return {"expired": len(expired), "cleared": len(cleared), "stale_approved": len(stale)}
