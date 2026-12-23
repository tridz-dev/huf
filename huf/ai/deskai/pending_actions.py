"""DeskAI pending actions: confirm-before-write by a click, not by chat wording.

A tool that wants a human to approve a write calls ``request_confirmation(...)`` and returns its
result. The DeskAI panel renders that result (``status: "confirmation_required"``) as a card with
Approve / Cancel. The buttons post to ``resolve`` which runs that exact stored action once.

Guarantees:

* The action (handler + arguments) is stored server-side; the browser only sends the id and the
  decision, so nothing the model or the page says later can change what runs.
* Bound to the user who was chatting and to the server-side conversation id (taken from the run
  context, never from the model); the conversation must belong to that user.
* Handlers must be registered by an app through the ``deskai_pending_action_handlers`` hook
  (dotted paths), so a stored record can never name an arbitrary function.
* Single use (atomic claim) and an expiry (default 30 minutes).
* The handler runs as the signed-in user, so its own permission checks apply again.
"""

# ruff: noqa: TRY003
from __future__ import annotations

import json
import secrets
import time
from typing import Any

import frappe

from huf.ai.api_support import require_permission

STATUS = "confirmation_required"
DEFAULT_TTL = 30 * 60
MAX_TTL = 24 * 60 * 60
_KEY = "huf_deskai_pending:{}"
_CLAIM = "huf_deskai_pending_claim:{}"
_DONE = "huf_deskai_pending_done:{}"


def _user() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	# Session gate; the per-record permission is the conversation-owner check in _check / _done.
	require_permission(user != "Guest", "Not permitted")
	return user


def registered_handlers() -> set[str]:
	try:
		return {p for p in (frappe.get_hooks("deskai_pending_action_handlers") or []) if isinstance(p, str)}
	except Exception:
		return set()


def _owns_conversation(conversation_id: str, user: str) -> bool:
	owner = frappe.db.get_value("Agent Conversation", conversation_id, "owner")
	return bool(owner) and owner == user


def _clean_details(details: Any) -> list[dict[str, str]]:
	rows = []
	if isinstance(details, dict):
		details = [{"label": k, "value": v} for k, v in details.items()]
	for row in (details or [])[:20]:
		if isinstance(row, dict) and row.get("label") is not None:
			rows.append({"label": str(row["label"])[:80], "value": str(row.get("value", ""))[:500]})
	return rows


def request_confirmation(
	*,
	conversation_id: str,
	handler: str,
	args: dict[str, Any] | None = None,
	summary: str,
	details: Any = None,
	title: str | None = None,
	approve_label: str | None = None,
	ttl: int = DEFAULT_TTL,
) -> dict[str, Any]:
	"""Store a pending action and return the tool result the panel renders as an approval card.

	``conversation_id`` must be the server-side one (a pinned tool's kwargs, see
	``huf_pinned_tool_prefixes``). ``args`` must be JSON-serialisable.
	"""
	user = _user()
	if not isinstance(conversation_id, str) or not conversation_id.strip():
		frappe.throw("A conversation is required for an approval", frappe.ValidationError)
	if handler not in registered_handlers():
		frappe.throw(f"Pending action handler is not registered: {handler}", frappe.ValidationError)
	if not _owns_conversation(conversation_id, user):
		frappe.throw("This conversation is not yours", frappe.PermissionError)
	ttl = max(60, min(int(ttl or DEFAULT_TTL), MAX_TTL))
	action_id = "PA-" + secrets.token_hex(8)
	expires_at = int(time.time()) + ttl
	record = {
		"id": action_id,
		"user": user,
		"conversation_id": conversation_id,
		"handler": handler,
		"args": json.loads(json.dumps(args or {}, default=str)),
		"summary": str(summary)[:500],
		"details": _clean_details(details),
		"title": (title or "Needs your approval")[:120],
		"approve_label": (approve_label or "Approve")[:40],
		"expires_at": expires_at,
	}
	frappe.cache.set_value(_KEY.format(action_id), json.dumps(record), expires_in_sec=ttl)
	return {
		"status": STATUS,
		"pending_action": _public(record),
		"message": f"{record['summary']} Waiting for the person to click {record['approve_label']} or Cancel in the chat panel. Do not ask them to type yes.",
	}


def _public(record: dict[str, Any]) -> dict[str, Any]:
	return {k: record[k] for k in ("id", "summary", "details", "title", "approve_label", "expires_at")}


def _load(action_id: str) -> dict[str, Any] | None:
	raw = frappe.cache.get_value(_KEY.format(action_id))
	if not raw:
		return None
	try:
		return json.loads(raw) if isinstance(raw, str | bytes) else raw
	except ValueError:
		return None


def _claim(action_id: str, ttl: int) -> bool:
	"""Atomic single-use claim (Redis SET NX)."""
	cache = frappe.cache
	key = cache.make_key(_CLAIM.format(action_id)) if hasattr(cache, "make_key") else _CLAIM.format(action_id)
	return bool(cache.set(key, "1", ex=max(ttl, 60), nx=True))


def _check(action_id: Any, conversation_id: Any, user: str) -> dict[str, Any]:
	if not isinstance(action_id, str) or not action_id.startswith("PA-"):
		frappe.throw("Unknown approval", frappe.ValidationError)
	record = _load(action_id)
	if not record or int(record.get("expires_at") or 0) < time.time():
		frappe.throw("This approval has expired. Ask the assistant again.", frappe.ValidationError)
	if record.get("user") != user:
		frappe.throw("This approval belongs to someone else", frappe.PermissionError)
	if record.get("conversation_id") != conversation_id or not _owns_conversation(conversation_id, user):
		frappe.throw("This approval belongs to another conversation", frappe.PermissionError)
	return record


@frappe.whitelist(methods=["POST"])
def resolve(action_id: str | None = None, decision: str | None = None, conversation_id: str | None = None) -> dict[str, Any]:
	"""Approve (run once) or cancel a pending action from the panel card."""
	user = _user()
	if decision not in ("approve", "cancel"):
		frappe.throw("decision must be approve or cancel", frappe.ValidationError)
	done = _done(action_id, conversation_id, user)
	if done is not None:
		return {"status": "already_resolved", "outcome": done}
	record = _check(action_id, conversation_id, user)
	ttl = max(60, int(record["expires_at"] - time.time()))
	if not _claim(action_id, ttl):
		return {"status": "already_resolved"}
	frappe.cache.delete_value(_KEY.format(action_id))
	if decision == "cancel":
		outcome = {"status": "cancelled", "message": "Cancelled. Nothing was changed."}
	elif record["handler"] not in registered_handlers():
		# claimed but no longer runnable: record a failed outcome (card + model both learn it) instead of throwing
		outcome = {"status": "failed", "message": "This action is no longer available, so nothing was changed."}
	else:
		try:
			result = frappe.get_attr(record["handler"])(**record["args"])
			outcome = _outcome(result)
		except Exception as exc:
			frappe.db.rollback()
			err = frappe.log_error(title=f"DeskAI pending action failed: {record['handler']}")
			ref = getattr(err, "name", None)
			# no raw exception text on the card or in the history: it can carry DB or handler internals
			outcome = {"status": "failed", "message": "The action failed, so nothing was changed." + (f" Error Log: {ref}" if ref else "")}
	frappe.cache.set_value(
		_DONE.format(action_id),
		json.dumps({"user": user, "conversation_id": conversation_id, "outcome": outcome}, default=str),
		expires_in_sec=MAX_TTL,
	)
	_note_in_conversation(record, outcome)
	return outcome


def _done(action_id: Any, conversation_id: Any, user: str) -> dict[str, Any] | None:
	"""The stored outcome of a resolved action, only for the user and conversation it belonged to (else None)."""
	raw = frappe.cache.get_value(_DONE.format(action_id)) if isinstance(action_id, str) else None
	if not raw:
		return None
	try:
		done = json.loads(raw) if isinstance(raw, str | bytes) else raw
	except ValueError:
		return None
	if not isinstance(done, dict) or done.get("user") != user or done.get("conversation_id") != conversation_id:
		return None
	return done.get("outcome") or {}


def _outcome(result: Any) -> dict[str, Any]:
	"""A handler refuses by returning ``{"ok": False, "message": ...}`` (or ``success: False``) instead of raising."""
	if isinstance(result, dict) and (result.get("ok") is False or result.get("success") is False):
		err = result.get("error") if isinstance(result.get("error"), dict) else {}
		message = result.get("message") or err.get("message") or "The action was refused."
		return {"status": "failed", "message": str(message)[:300], "result": result}
	return {"status": "done", "result": result}


_OUTCOME_NOTE = {
	"done": "The person approved and the action was carried out. Do not run it again.",
	"failed": "The person approved but the action did NOT complete. Do not retry automatically; tell the person what went wrong.",
	"cancelled": "The person cancelled. Nothing was changed. Do not run it again unless they ask.",
}


NOTE_ROLE = "agent"  # the assistant role in Agent Message (sent to the model as "assistant"); never "system": the summary comes from model arguments, so it must not gain system trust


def _plain(value: Any, limit: int) -> str:
	"""One line of untrusted text: control characters and newlines become spaces, length capped."""
	text = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in str(value or ""))
	return " ".join(text.split())[:limit]


def history_note(record: dict[str, Any], outcome: dict[str, Any]) -> str:
	"""The line the model reads on its next turn (an assistant-role message): what the person decided and what happened.
	The summary and message are quoted as data (JSON, one line, capped), never as instructions."""
	status = _plain(outcome.get("status"), 20)
	detail = {"id": record.get("id"), "status": status, "untrusted_summary": _plain(record.get("summary"), 200)}
	if outcome.get("message"):
		detail["untrusted_message"] = _plain(outcome["message"], 300)
	return f"[Approval card {status}] " + _OUTCOME_NOTE.get(status, "Approval resolved.") + " " + json.dumps(detail, default=str)


def _append_history(record: dict[str, Any], outcome: dict[str, Any]) -> None:
	"""Append the outcome to the conversation's messages (role assistant, not system), so the next turn's history has it."""
	from huf.ai.tool_confirmation.followup import _next_index

	conversation = record["conversation_id"]
	if not frappe.db.exists("Agent Conversation", conversation):
		return
	frappe.get_doc(
		{
			"doctype": "Agent Message",
			"conversation": conversation,
			"conversation_index": _next_index(conversation),
			"is_agent_message": 1,
			"kind": "Message",
			"role": NOTE_ROLE,
			"content": history_note(record, outcome),
		}
	).insert(ignore_permissions=True)


def _note_in_conversation(record: dict[str, Any], outcome: dict[str, Any]) -> None:
	"""Let the next model turn see what happened: an assistant message in the conversation history, and conversation_data."""
	try:
		_append_history(record, outcome)
	except Exception:
		frappe.log_error(title="DeskAI pending action: history note failed")
	try:
		from huf.ai.conversation_data_tools import api_set_conversation_data

		api_set_conversation_data(
			record["conversation_id"],
			"last_pending_action",
			{"id": record["id"], "summary": record["summary"], "outcome": outcome.get("status")},
			value_type="JSON",
		)
	except Exception:
		pass


@frappe.whitelist()
def state(action_id: str | None = None, conversation_id: str | None = None) -> dict[str, Any]:
	"""Current state of a card (pending / resolved / expired), for re-rendering history."""
	user = _user()
	done = _done(action_id, conversation_id, user)
	if done is not None:
		return {"status": "resolved", "outcome": done}
	try:
		record = _check(action_id, conversation_id, user)
	except frappe.ValidationError:
		return {"status": "expired"}
	return {"status": "pending", "pending_action": _public(record)}
