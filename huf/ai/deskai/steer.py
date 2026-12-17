"""DeskAI steering: the user's mid-run guidance, delivered at the next tool-loop round boundary.

Interrupt means steer, not stop. While a run is working the user can send a short note; it is queued
in a small Redis list keyed by the run and drained by the provider loop before the next model call,
which injects it as a ``[User guidance]`` user message. Only the run's owner may enqueue.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import re
from typing import Any

import frappe

MAX_MESSAGES = 5
MAX_CHARS = 2000
QUEUE_TTL = 3600
GUIDANCE_HEADER = "[User guidance]"
_TAGS = re.compile(r"<[^>]*>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BLANKS = re.compile(r"\n{3,}")


def _key(run_id: str) -> str:
	return f"huf_deskai_steer:{run_id}"


def sanitize(text: Any) -> str:
	"""Plain text only: no markup, no control characters, bounded length."""
	if not isinstance(text, str):
		return ""
	text = _CONTROL.sub("", _TAGS.sub("", text)).replace("\r\n", "\n").replace("\r", "\n")
	return _BLANKS.sub("\n\n", text).strip()[:MAX_CHARS]


def _user() -> str | None:
	user = getattr(getattr(frappe, "session", None), "user", None)
	return None if not user or user == "Guest" else user


CHAT_CHANNEL = "deskai"


def _conversation(conversation_id: Any) -> Any:
	if not isinstance(conversation_id, str) or not conversation_id:
		return None
	return frappe.db.get_value("Agent Conversation", conversation_id, ["owner", "channel"], as_dict=True)


def _owns_run(run_id: str, user: str) -> bool:
	"""The caller owns this run and it belongs to a DeskAI conversation (guidance is DeskAI-only)."""
	row = frappe.db.get_value("Agent Run", run_id, ["owner", "conversation"], as_dict=True)
	if not row:
		return False
	conversation = _conversation(row.conversation)
	if not conversation or conversation.channel != CHAT_CHANNEL:
		return False
	if row.owner == user:
		return True
	return conversation.owner == user


def enqueue(run_id: Any, text: Any) -> dict[str, Any]:
	"""Queue one guidance note for a run the caller owns. Raises PermissionError / ValidationError."""
	user = _user()
	if not user:
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	if not isinstance(run_id, str) or not run_id.strip() or not _owns_run(run_id, user):
		# Same answer for a missing run and someone else's run: ids cannot be probed.
		frappe.throw("Run not found or access denied", frappe.PermissionError)
	clean = sanitize(text)
	if not clean:
		frappe.throw("Guidance text is empty", frappe.ValidationError)
	cache = frappe.cache()
	if cache.llen(_key(run_id)) >= MAX_MESSAGES:
		frappe.throw(
			f"Too much guidance is waiting ({MAX_MESSAGES} notes); it will be applied shortly",
			frappe.ValidationError,
		)
	cache.rpush(_key(run_id), json.dumps({"text": clean, "user": user}))
	try:
		cache.expire_key(_key(run_id), QUEUE_TTL)
	except Exception:  # noqa: BLE001 - a missing TTL only leaves a short-lived list behind
		pass
	return {"queued": True, "pending": cache.llen(_key(run_id)), "text": clean}


def _decode(raw: Any) -> str:
	if isinstance(raw, bytes):
		raw = raw.decode("utf-8", "replace")
	try:
		item = json.loads(raw)
	except (TypeError, ValueError):
		return ""
	return sanitize(item.get("text")) if isinstance(item, dict) else ""


def drain(run_id: Any) -> list[str]:
	"""Pop every queued note for the run, oldest first. Never raises."""
	if not run_id:
		return []
	try:
		cache = frappe.cache()
		if not cache.llen(_key(run_id)):
			return []
		notes = []
		for _ in range(MAX_MESSAGES * 2):
			raw = cache.lpop(_key(run_id))
			if raw is None:
				break
			text = _decode(raw)
			if text:
				notes.append(text)
		return notes[:MAX_MESSAGES]
	except Exception:  # noqa: BLE001 - steering is best effort and must never break a run
		return []


def guidance_message(notes: list[str]) -> dict[str, str]:
	body = "\n".join(f"- {n}" for n in notes)
	return {
		"role": "user",
		"content": f"{GUIDANCE_HEADER}\nThe user sent this while you were working. Take it into account "
		f"from here on and adjust your plan if needed:\n{body}",
	}


def _is_deskai(conversation_id: Any) -> bool:
	"""True only for a DeskAI conversation, so the hook is a no-op for every other run. Never raises."""
	try:
		conversation = _conversation(conversation_id)
		return bool(conversation) and conversation.channel == CHAT_CHANNEL
	except Exception:  # noqa: BLE001
		return False


def apply_at_round_boundary(context: Any, messages: list) -> int:
	"""Drain queued guidance into ``messages`` and announce it. No-op (0) when nothing is queued."""
	run_id = context.get("agent_run_id") if isinstance(context, dict) else None
	if not run_id or not _is_deskai(context.get("conversation_id")):
		return 0
	notes = drain(run_id)
	if not notes:
		return 0
	messages.append(guidance_message(notes))
	conversation_id = context.get("conversation_id")
	if conversation_id:
		try:
			frappe.publish_realtime(
				event=f"conversation:{conversation_id}",
				message={
					"type": "guidance_applied",
					"conversation_id": conversation_id,
					"agent_run_id": run_id,
					"count": len(notes),
				},
				user=_conversation(conversation_id).owner,
				after_commit=False,
			)
		except Exception:  # noqa: BLE001
			pass
	return len(notes)


@frappe.whitelist(methods=["POST"])
def send_guidance(run_id: str | None = None, text: str | None = None) -> dict[str, Any]:
	"""Queue guidance for the caller's own running DeskAI run; it is applied at the next round."""
	return enqueue(run_id, text)


@frappe.whitelist(methods=["POST"])
def guidance_status(run_id: str | None = None) -> dict[str, Any]:
	"""How much guidance is still waiting for the caller's run; lets a client without realtime see what was applied."""
	user = _user()
	if not user or not isinstance(run_id, str) or not run_id or not _owns_run(run_id, user):
		frappe.throw("Not permitted", frappe.PermissionError)
	return {"pending": int(frappe.cache().llen(_key(run_id)) or 0)}
