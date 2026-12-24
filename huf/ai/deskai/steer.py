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


ID_PREFIX = "guidance:"


def is_guidance_row(client_message_id: Any) -> bool:
	return isinstance(client_message_id, str) and client_message_id.startswith(ID_PREFIX)


def _batch_key(run_id: str, notes: list[str], seq: Any = None) -> str:
	"""Stable id of one guidance batch: its per-run ordinal (kept in the run context, so concurrent
	writers cannot both claim the same number) plus a hash of the notes. A retry of the same batch
	therefore maps to the same key."""
	import hashlib

	digest = hashlib.sha1("\n".join(notes).encode("utf-8")).hexdigest()[:10]  # noqa: S324 - id, not security
	return f"{ID_PREFIX}{run_id}:{seq}:{digest}" if seq is not None else f"{ID_PREFIX}{run_id}:{digest}"


def persist_guidance(context: Any, notes: list[str], seq: Any = None) -> bool:
	"""Store one applied guidance batch as a user Agent Message of the run, so a reload, the History view
	and the next turn's rebuilt context all still have it. Idempotent per batch (``seq`` + notes hash):
	a second call for the same batch inserts nothing. Never raises."""
	try:
		run_id = context.get("agent_run_id")
		conversation_id = context.get("conversation_id")
		if not (run_id and conversation_id and notes):
			return False
		content = guidance_message(notes)["content"]
		key = _batch_key(run_id, notes, seq)
		if frappe.db.exists("Agent Message", {"client_message_id": key, "conversation": conversation_id}):
			return False
		from types import SimpleNamespace

		from huf.ai.conversation_manager import ConversationManager
		from huf.ai.transaction import transaction_checkpoint

		manager = ConversationManager(agent_name=context.get("agent_name"), channel=CHAT_CHANNEL)
		manager.add_message(
			SimpleNamespace(name=conversation_id),
			"user",
			content,
			None,
			None,
			context.get("agent_name"),
			run_name=run_id,
			raw_payload={"guidance": notes},
			client_message_id=key,
		)
		transaction_checkpoint(reason="deskai_guidance")
		return True
	except Exception:  # noqa: BLE001 - history is best effort; the run itself must not fail
		try:
			frappe.log_error(title="DeskAI guidance persist", message=frappe.get_traceback())
		except Exception:  # noqa: BLE001
			pass
		return False


def _next_seq(context: Any) -> int:
	seq = int(context.get("_guidance_seq") or 0) + 1
	context["_guidance_seq"] = seq
	return seq


def write_deferred(context: Any, upto: int | None = None) -> int:
	"""Persist guidance batches the provider recorded for this run at item offset <= ``upto`` (all when None).

	The non-streaming path writes a run's tool rows only after the provider loop ends, so each batch waits
	here until the writer reaches its offset; that keeps the row between the tool results of the round
	before it and the tool call of the round after it."""
	pending = context.get("_guidance_applied") if isinstance(context, dict) else None
	if not pending:
		return 0
	due = [b for b in pending if upto is None or b["position"] <= upto]
	context["_guidance_applied"] = [b for b in pending if b not in due]
	return sum(1 for batch in due if persist_guidance(context, batch["notes"], batch.get("seq")))


def apply_at_round_boundary(
	context: Any, messages: list, position: int | None = None, live: bool = False
) -> int:
	"""Drain queued guidance into ``messages`` and announce it. No-op (0) when nothing is queued.

	``live`` stores the Agent Message row now (the streaming path writes its rows as they happen);
	``position`` (the count of run items so far) defers the write to ``write_deferred``."""
	run_id = context.get("agent_run_id") if isinstance(context, dict) else None
	if not run_id or not _is_deskai(context.get("conversation_id")):
		return 0
	notes = drain(run_id)
	if not notes:
		return 0
	messages.append(guidance_message(notes))
	seq = _next_seq(context)
	if live:
		persist_guidance(context, notes, seq)
	elif position is not None:
		context.setdefault("_guidance_applied", []).append({"position": position, "notes": notes, "seq": seq})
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
					"notes": notes,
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
	from huf.ai.api_support import require_permission

	user = _user()
	if not user:
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	# Same answer for a missing run and someone else's run: ids cannot be probed.
	require_permission(
		lambda: bool(user) and isinstance(run_id, str) and bool(run_id.strip()) and _owns_run(run_id, user),
		"Run not found or access denied",
	)
	return enqueue(run_id, text)


@frappe.whitelist(methods=["POST"])
def guidance_status(run_id: str | None = None) -> dict[str, Any]:
	"""How much guidance is still waiting for the caller's run; lets a client without realtime see what was applied."""
	from huf.ai.api_support import require_permission

	user = _user()
	require_permission(lambda: bool(user) and isinstance(run_id, str) and bool(run_id) and _owns_run(run_id, user))
	return {"pending": int(frappe.cache().llen(_key(run_id)) or 0)}
