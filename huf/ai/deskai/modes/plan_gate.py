"""DeskAI plan-first gate: a conversation can require an approved plan before anything is proposed.

While ``plan_first`` is set and the plan is not approved, every DeskAI write (``deskai_propose_*``)
tool is refused server-side with a message telling the agent to call ``deskai_propose_plan``. The
user's own browser approves, edits or rejects the plan; only approval opens the gate. This runs in
front of the approval modes: a refused proposal never reaches ``maybe_auto_apply``.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.api_support import require_permission
from huf.ai.deskai.contracts import VERSION

STATE_TTL = 24 * 3600
MAX_PLAN_CHARS = 12_000
CHAT_CHANNEL = "deskai"
PLAN_TOOL = "deskai_propose_plan"
WRITE_PREFIX = "deskai_propose_"
PLAN_FIRST_RE = re.compile(
	r"\b(?:"
	r"plan\s+(?:it\s+|this\s+|that\s+)?first"
	r"|(?:show|give|send|write|draft|let)\s+(?:me\s+)?(?:see\s+)?(?:the|a|your)\s+plan"
	r"|before\s+(?:you\s+)?(?:do|doing|start|starting|build|building|change|changing|make|making)\b[^.\n]{0,40}\bplan"
	r"|(?:propose|present|outline)\s+(?:a|the|your)\s+plan"
	r"|plan\s+before\s+(?:you\s+)?(?:do|build|start|chang|mak|act)"
	r"|don'?t\s+(?:do|build|change|apply)\s+anything\s+(?:until|before)[^.\n]{0,40}\bplan"
	r")",
	re.IGNORECASE,
)


def detect_plan_first(prompt: Any) -> bool:
	"""True when the prompt asks to see a plan before any change is made."""
	return isinstance(prompt, str) and bool(PLAN_FIRST_RE.search(prompt[:4000]))


def is_write_tool(tool_name: Any) -> bool:
	return isinstance(tool_name, str) and tool_name.startswith(WRITE_PREFIX) and tool_name != PLAN_TOOL


def _key(conversation_id: str) -> str:
	return f"huf_deskai_plan:{conversation_id}"


def _user() -> str | None:
	user = getattr(getattr(frappe, "session", None), "user", None)
	return None if not user or user == "Guest" else user


def _load(conversation_id: Any) -> dict[str, Any]:
	if not isinstance(conversation_id, str) or not conversation_id:
		return {}
	raw = frappe.cache().get_value(_key(conversation_id))
	try:
		state = json.loads(raw) if isinstance(raw, str | bytes) else raw
	except ValueError:
		return {}
	return dict(state) if isinstance(state, Mapping) else {}


def _save(conversation_id: str, state: dict[str, Any]) -> None:
	frappe.cache().set_value(_key(conversation_id), json.dumps(state), expires_in_sec=STATE_TTL)


def _client_view(state: Mapping[str, Any]) -> dict[str, Any]:
	return {
		"version": VERSION,
		"plan_first": bool(state.get("plan_first")),
		"approved": bool(state.get("approved")),
		"plan": state.get("plan") or "",
		"revision": int(state.get("revision") or 0),
		"status": status_of(state),
	}


def status_of(state: Mapping[str, Any]) -> str:
	if not state.get("plan_first"):
		return "off"
	if state.get("approved"):
		return "approved"
	return "proposed" if state.get("plan") else "needed"


def refusal(conversation_id: Any, tool_name: Any) -> str | None:
	"""Refusal text for a write tool while the gate is closed, else None. Fails open on cache trouble."""
	if not is_write_tool(tool_name):
		return None
	try:
		state = _load(conversation_id)
	except Exception:  # noqa: BLE001 - bookkeeping trouble must not break chats that never asked for a plan
		return None
	if not state.get("plan_first") or state.get("approved"):
		return None
	if state.get("plan"):
		return (
			"This conversation is in plan-first mode and the plan has not been approved yet. Nothing may be "
			"proposed or changed until the user approves it. Stop and wait; do not call write tools."
		)
	return (
		f"This conversation is in plan-first mode: no changes may be proposed before a plan is approved. "
		f"Call {PLAN_TOOL} now with a short markdown plan (steps, what will be created or changed), then stop "
		"and wait for the user to approve it."
	)


def _owned_conversation(conversation: Any) -> str:
	user = _user()
	if not user:
		frappe.throw("Authentication is required", frappe.AuthenticationError)
	row = (
		frappe.db.get_value("Agent Conversation", conversation, ["owner", "channel"], as_dict=True)
		if isinstance(conversation, str) and conversation
		else None
	)
	require_permission(
		bool(row) and row.owner == user and row.channel == CHAT_CHANNEL,
		"Conversation not found or access denied",
	)
	return conversation


def store_plan(conversation_id: str, plan: Any) -> dict[str, Any]:
	"""Record the agent's plan (markdown) and open it for review. Called by the propose-plan tool."""
	text = plan.strip() if isinstance(plan, str) else ""
	if not text:
		raise ValueError("plan must be non-empty markdown")
	user = _user()
	state = _load(conversation_id)
	state.update(
		plan_first=True,
		approved=False,
		plan=text[:MAX_PLAN_CHARS],
		revision=int(state.get("revision") or 0) + 1,
		user=user,
	)
	_save(conversation_id, state)
	try:
		frappe.publish_realtime(
			event=f"conversation:{conversation_id}",
			message={"type": "plan_proposed", "conversation_id": conversation_id, **_client_view(state)},
			user=user,
			after_commit=False,
		)
	except Exception:  # noqa: BLE001
		pass
	return _client_view(state)


@frappe.whitelist(methods=["POST"])
def set_plan_first(conversation: str | None = None, enabled: Any = True) -> dict[str, Any]:
	"""Turn plan-first on or off for one of the caller's DeskAI conversations (on resets approval)."""
	conversation = _owned_conversation(conversation)
	on = enabled not in (False, 0, "0", "false", "False", "off", "")
	state = _load(conversation)
	state.update(plan_first=on, approved=False, user=_user())
	if not on:
		state.pop("plan", None)
	_save(conversation, state)
	return _client_view(state)


@frappe.whitelist(methods=["POST"])
def note_prompt(conversation: str | None = None, prompt: str | None = None) -> dict[str, Any]:
	"""Switch plan-first on when the user's prompt asks for a plan first; otherwise change nothing."""
	conversation = _owned_conversation(conversation)
	state = _load(conversation)
	if detect_plan_first(prompt) and not (state.get("plan_first") and not state.get("approved")):
		return set_plan_first(conversation, True)
	return _client_view(state)


@frappe.whitelist(methods=["GET", "POST"])
def get_plan_state(conversation: str | None = None) -> dict[str, Any]:
	return _client_view(_load(_owned_conversation(conversation)))


@frappe.whitelist(methods=["POST"])
def approve_plan(conversation: str | None = None) -> dict[str, Any]:
	"""Approve the stored plan: the gate opens and write tools work again."""
	conversation = _owned_conversation(conversation)
	state = _load(conversation)
	if not state.get("plan_first") or not state.get("plan"):
		frappe.throw("There is no plan to approve", frappe.ValidationError)
	state["approved"] = True
	_save(conversation, state)
	return _client_view(state)


@frappe.whitelist(methods=["POST"])
def reject_plan(conversation: str | None = None) -> dict[str, Any]:
	"""Reject the plan: the gate stays closed and the agent must propose a new one."""
	conversation = _owned_conversation(conversation)
	state = _load(conversation)
	state.update(plan_first=True, approved=False)
	state.pop("plan", None)
	_save(conversation, state)
	return _client_view(state)


@frappe.whitelist(methods=["POST"])
def edit_plan(conversation: str | None = None, plan: str | None = None) -> dict[str, Any]:
	"""Replace the plan text with the user's edit; it still needs approval."""
	conversation = _owned_conversation(conversation)
	text = plan.strip() if isinstance(plan, str) else ""
	if not text:
		frappe.throw("The plan cannot be empty", frappe.ValidationError)
	state = _load(conversation)
	state.update(
		plan_first=True,
		approved=False,
		plan=text[:MAX_PLAN_CHARS],
		revision=int(state.get("revision") or 0) + 1,
	)
	_save(conversation, state)
	return _client_view(state)
