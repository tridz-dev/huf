"""Endpoints behind the DeskAI panel's History menu.

Only conversations the caller owns and that were opened by the DeskAI panel (channel ``deskai``)
are ever listed or read. Both endpoints check ownership before reading anything.
"""

from __future__ import annotations

import json
from typing import Any

import frappe

from huf.ai.api_support import require_permission
from huf.ai.deskai.steer import is_guidance_row

CHANNEL = "deskai"
CONTEXT_ITEM = "deskai_context"
TITLE_CHARS = 90
MAX_LIST = 50
MAX_ITEMS = 400
TOOL_LIMIT = 200


def _user() -> str:
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	return user


def _owned(conversation_id: Any, user: str) -> bool:
	if not isinstance(conversation_id, str) or not conversation_id.strip():
		return False
	row = frappe.db.get_value("Agent Conversation", conversation_id, ["owner", "channel"], as_dict=True)
	return bool(row and row.owner == user and row.channel == CHANNEL)


def _epoch(value: Any) -> float | None:
	"""Server datetimes are naive in the system timezone; send an absolute time the browser can age."""
	try:
		from zoneinfo import ZoneInfo

		from frappe.utils import get_datetime
		from frappe.utils.data import get_system_timezone

		return get_datetime(value).replace(tzinfo=ZoneInfo(get_system_timezone())).timestamp()
	except Exception:  # noqa: BLE001 - the client falls back to the plain string
		return None


def _parse(raw: Any) -> Any:
	if isinstance(raw, str):
		try:
			return json.loads(raw)
		except ValueError:
			return None
	return raw


def _guidance_notes(row: Any) -> list[str]:
	payload = _parse(getattr(row, "raw_payload", None))
	notes = payload.get("guidance") if isinstance(payload, dict) else None
	if isinstance(notes, list) and notes:
		return [str(n) for n in notes if str(n).strip()]
	# Fall back to the bullets of the stored model message.
	return [line[2:].strip() for line in str(row.content or "").splitlines() if line.startswith("- ")] or [
		str(row.content or "").strip()
	]


def _approval_live(approval_id: Any) -> bool:
	"""True while a proposal's one-time approval can still be applied (pending and not past its expiry)."""
	if not isinstance(approval_id, str) or not approval_id:
		return False
	try:
		import time

		record = frappe.db.get_value(
			"Huf DeskAI Action Approval", approval_id, ["status", "expires_at"], as_dict=True
		)
		return bool(record and record.status == "Pending" and int(record.expires_at or 0) > int(time.time()))
	except Exception:  # noqa: BLE001 - unknown means not actionable
		return False


def _title(text: str | None) -> str:
	line = " ".join(str(text or "").split())
	return line if len(line) <= TITLE_CHARS else line[: TITLE_CHARS - 1].rstrip() + "…"


def _first_user_message(conversation_id: str) -> str:
	rows = frappe.get_all(
		"Agent Message",
		filters={"conversation": conversation_id, "role": "user", "kind": "Message"},
		fields=["content"],
		order_by="creation asc",
		limit_page_length=1,
	)
	return rows[0].content if rows else ""


def _stored_context(raw: Any) -> dict[str, Any] | None:
	try:
		state = json.loads(raw) if isinstance(raw, str) else raw
		for item in (state or {}).get("items", []):
			if item.get("name") == CONTEXT_ITEM and isinstance(item.get("value"), dict):
				value = item["value"]
				return {k: str(value[k])[:140] for k in ("doctype", "docname", "route") if value.get(k)}
	except (ValueError, TypeError, AttributeError):
		pass
	return None


def record_context(conversation_id: str, context: dict[str, Any]) -> None:
	"""Remember where a chat started (first context only). Best effort; never blocks a turn."""
	try:
		from huf.ai.conversation_data_tools import handle_set_conversation_data

		current = frappe.db.get_value("Agent Conversation", conversation_id, "conversation_data")
		if _stored_context(current):
			return
		value = {k: context.get(k) for k in ("doctype", "docname", "route") if context.get(k)}
		if value:
			handle_set_conversation_data(
				CONTEXT_ITEM, value, source="deskai", conversation_id=conversation_id, auto_inject=False
			)
	except Exception:  # noqa: BLE001 - history labels must never break a chat turn
		frappe.log_error(title="DeskAI history: could not record context")


@frappe.whitelist()
def list_history(limit: int = 30) -> dict[str, Any]:
	"""The caller's recent DeskAI conversations, newest first, with a title taken from the first message."""
	user = _user()
	require_permission(frappe.has_permission("Agent Conversation", "read"), "Not permitted")
	try:
		limit = max(1, min(int(limit), MAX_LIST))
	except (TypeError, ValueError):
		limit = 30
	rows = frappe.get_all(
		"Agent Conversation",
		filters={"owner": user, "channel": CHANNEL},
		fields=["name", "last_activity", "creation", "conversation_data"],
		order_by="last_activity desc, creation desc",
		limit_page_length=limit,
	)
	items = []
	for row in rows:
		first = _first_user_message(row.name)
		if not first.strip():
			continue
		items.append(
			{
				"name": row.name,
				"title": _title(first),
				"last_activity": row.last_activity or row.creation,
				"timestamp": _epoch(row.last_activity or row.creation),
				"context": _stored_context(row.conversation_data),
			}
		)
	return {"items": items, "total": len(items), "start": 0, "limit": limit}


@frappe.whitelist()
def get_history(conversation_id: str) -> dict[str, Any]:
	"""One owned conversation as a time-ordered list of messages and tool results."""
	user = _user()
	require_permission(_owned(conversation_id, user), "Conversation not found or access denied")
	messages = frappe.get_all(
		"Agent Message",
		filters={"conversation": conversation_id, "role": ["in", ["user", "agent"]], "kind": "Message"},
		fields=["name", "role", "content", "creation", "client_message_id", "raw_payload", "agent_run"],
		order_by="creation asc",
		limit_page_length=MAX_ITEMS,
	)
	calls = frappe.get_all(
		"Agent Tool Call",
		filters={"conversation": conversation_id},
		fields=["name", "tool", "tool_result", "status", "creation"],
		order_by="creation asc",
		limit_page_length=TOOL_LIMIT,
	)
	items = []
	for m in messages:
		if not (m.content or "").strip():
			continue
		if m.role == "user" and is_guidance_row(getattr(m, "client_message_id", None)):
			# Mid-run guidance is stored as a user row for the model's context; the panel shows it as a chip.
			items.append(
				{
					"type": "guidance",
					"notes": _guidance_notes(m),
					"run": getattr(m, "agent_run", None),
					"creation": m.creation,
				}
			)
			continue
		items.append({"type": "message", "role": m.role, "content": m.content, "creation": m.creation})
	for call in calls:
		result = _parse(call.tool_result)
		if isinstance(result, dict):
			item = {"type": "tool", "tool": call.tool, "result": result, "name": call.name, "creation": call.creation}
			if result.get("status") == "proposed":
				# The panel restores the actionable card only while the approval can still be applied.
				item["proposal_live"] = _approval_live(result.get("approval_id"))
				if not item["proposal_live"]:
					item["result"] = {k: v for k, v in result.items() if k not in ("confirm", "approval_id")}
			items.append(item)
	items.sort(key=lambda item: str(item["creation"]))
	return {"conversation": conversation_id, "items": items}
