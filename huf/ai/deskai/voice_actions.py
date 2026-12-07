"""DeskAI voice control: relay function calls become action proposals only.

The realtime relay forwards provider frames. This module is the single place
that interprets them for DeskAI. A function-call frame never executes anything:
it is validated against the action registry and site policy, bound to the
session owner and the context the owner reported from the screen, and turned
into a one-time approval that only the action's own on-screen confirmation
route can claim. Disconnect, end of call, stop, and a policy change revoke every
approval the session still holds.

Session state is kept under one cache key per voice session. Ownership comes
from the server-side stash written by ``start_session``; a browser-supplied
session id alone grants nothing.
"""

# ruff: noqa: TRY003

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import frappe

from huf.ai.deskai import action_claims, action_registry
from huf.ai.deskai.contracts import (
	VERSION,
	VOICE_STATES,
	ContractError,
	validate_action,
	validate_context,
	validate_voice_event,
)
from huf.ai.deskai.settings_api import SETTINGS_DOCTYPE, _settings_payload

SESSION_KEY = "huf:deskai:voice:session:"
ADOPTED_KEY = "huf:deskai:voice:adopted:"  # approvals the on-screen card issued for a spoken proposal
CONTEXT_KEY = "huf:deskai:voice:context:"  # separate key: the relay rewrites the session record per frame
SESSION_TTL = 6 * 3600
REALTIME_RATE = 24000  # OpenAI Realtime GA: PCM16 mono at 24 kHz in both directions
MAX_ARGUMENTS = 16 * 1024
APPROVAL_DOCTYPE = action_claims.DOCTYPE
FUNCTION_CALL_DONE = "response.function_call_arguments.done"
CLIENT_STATES = frozenset({"muted", "listening", "interrupted"})
PROPOSAL_FRAME = "huf.deskai.proposal"
STATE_FRAME = "huf.deskai.voice_state"


# --- session lifecycle -------------------------------------------------------


def open_session(session_id: str, *, user: str | None, agent: str | None = None) -> dict[str, Any]:
	"""Register (or reconnect) a relay session for its authenticated owner.

	``user`` is the identity the server stashed at ``start_session``. A second
	connect with a different user, or any connect after the call ended, is
	rejected.
	"""
	_require_id(session_id)
	record = _read(session_id)
	if record is not None:
		if record["ended"]:
			raise ContractError("voice session has ended")
		if record["user"] != user:
			raise frappe.PermissionError("voice session belongs to another user")
	else:
		record = {
			"user": user,
			"site": frappe.local.site,
			"agent": agent,
			"seq": 0,
			"state": None,
			"ended": False,
			"generation": _policy_generation(),
			"context": None,
			"approvals": [],
			"calls": {},
		}
	_emit(record, session_id, "connecting")
	return {"session_id": session_id, "sequence": record["seq"]}


def end_call(session_id: str) -> None:
	"""Mark the call over (relay disconnect, provider close, end of call)."""
	record = _read(session_id)
	if record is None or record["ended"]:
		return
	_end(record, session_id)
	# Intended: called from the standalone sidecar, which has no request, so Frappe never auto-commits.
	frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit


@frappe.whitelist(methods=["POST"])
def stop_session(session_id: str) -> dict[str, Any]:
	"""Owner stops the call: revoke approvals, emit disconnected, end the engine session."""
	record = _owned(session_id)
	if not record["ended"]:
		_end(record, session_id)
	_end_engine_session(record, session_id)
	return {"version": VERSION, "session_id": session_id, "sequence": record["seq"]}


@frappe.whitelist(methods=["POST"])
def reconnect_session(session_id: str) -> dict[str, Any]:
	"""Owner re-attaches after a drop. Pending approvals do not survive a disconnect."""
	record = _owned(session_id)
	if record["ended"]:
		raise ContractError("voice session has ended")
	_revoke(record)
	_emit(record, session_id, "connecting")
	return {"version": VERSION, "session_id": session_id, "sequence": record["seq"]}


@frappe.whitelist(methods=["POST"])
def report_state(session_id: str, state: str) -> dict[str, Any]:
	"""Owner reports a client-side state (mute, listening, interrupt)."""
	record = _owned(session_id)
	if record["ended"]:
		raise ContractError("voice session has ended")
	if state not in CLIENT_STATES:
		raise ContractError("voice state cannot be reported by the client")
	return _emit(record, session_id, state)


@frappe.whitelist(methods=["POST"])
def set_context(session_id: str, context: Any) -> dict[str, Any]:
	"""Owner reports what is on screen. Proposals bind to this, never to model output."""
	record = _owned(session_id)
	if record["ended"]:
		raise ContractError("voice session has ended")
	if isinstance(context, str):
		try:
			context = json.loads(context)
		except json.JSONDecodeError as exc:
			raise ContractError("context must be valid JSON") from exc
	data = validate_context(context)
	if data["user"] != record["user"] or data["site"] != frappe.local.site:
		raise frappe.PermissionError("context does not match the voice session")
	record["context"] = data
	frappe.cache().set_value(CONTEXT_KEY + session_id, data, expires_in_sec=SESSION_TTL)
	return {"version": VERSION, "context_id": data["context_id"]}


@frappe.whitelist(methods=["POST"])
def adopt_approval(session_id: str, approval_id: str) -> dict[str, Any]:
	"""Tie the approval the review card issued for a spoken proposal to this call.

	The card re-proposes through the text route, so the approval the user will confirm is not the one
	the relay issued. Adopting it means a disconnect, stop or policy change revokes it too.
	"""
	record = _owned(session_id)
	row = frappe.db.get_value(APPROVAL_DOCTYPE, approval_id, ["actor", "status", "site"], as_dict=True)
	if not row or row.actor != record["user"] or row.site != frappe.local.site or row.status != "Pending":
		raise frappe.PermissionError("approval is not available to this voice session")
	if record["ended"]:
		# The call dropped while the card was preparing its review: revoke it (no raise, which would roll back).
		frappe.db.sql(
			f"update `tab{APPROVAL_DOCTYPE}` set status='Invalidated' where name=%s and status='Pending'",  # noqa: S608
			approval_id,
		)
		return {"version": VERSION, "session_id": session_id, "approval_id": approval_id, "adopted": False}
	adopted = _cache_get(ADOPTED_KEY + session_id) or []
	frappe.cache().set_value(ADOPTED_KEY + session_id, [*adopted, approval_id], expires_in_sec=SESSION_TTL)
	# The relay may have ended the call between the check above and the write; re-check so it is not missed.
	ended = (_read(session_id) or {"ended": True})["ended"]
	if ended:
		frappe.db.sql(
			f"update `tab{APPROVAL_DOCTYPE}` set status='Invalidated' where name=%s and status='Pending'",  # noqa: S608
			approval_id,
		)
	return {"version": VERSION, "session_id": session_id, "approval_id": approval_id, "adopted": not ended}


@frappe.whitelist(methods=["POST"])
def get_state(session_id: str) -> dict[str, Any]:
	record = _owned(session_id)
	return {
		"version": VERSION,
		"session_id": session_id,
		"sequence": record["seq"],
		"state": record["state"],
		"ended": record["ended"],
	}


# --- relay hook --------------------------------------------------------------


def relay_frame(session_id: str, raw: str) -> dict[str, list[str]]:
	"""Inspect one provider text frame; return extra frames for each leg.

	Never raises: the audio relay must survive any DeskAI failure. Called by the
	relay after the verbatim frame was forwarded, in the relay's frappe context.
	"""
	out: dict[str, list[str]] = {"to_browser": [], "to_provider": []}
	try:
		event = json.loads(raw)
		if not isinstance(event, dict):
			return out
		record = _read(session_id)
		if record is None or record["ended"]:
			return out
		if event.get("type") == FUNCTION_CALL_DONE:
			_relay_call(record, session_id, event, out)
		else:
			state = _state_for(event, record["state"])
			if state:
				out["to_browser"].append(json.dumps(_emit(record, session_id, state, commit=True)))
	except Exception:  # noqa: BLE001 - the audio relay must survive any DeskAI failure
		frappe.log_error(title="DeskAI voice relay frame")
	return out


def _relay_call(record: dict, session_id: str, event: dict, out: dict[str, list[str]]) -> None:
	call_id = event.get("call_id") if isinstance(event.get("call_id"), str) else ""
	try:
		frappe.set_user(record["user"] or "Guest")
		proposal = _propose(record, session_id, event)
		message = {"status": "pending_on_screen_confirmation", "changed": False}
		out["to_browser"].append(json.dumps({"type": PROPOSAL_FRAME, **proposal}))
	except (ContractError, frappe.PermissionError) as exc:
		message = {"status": "rejected", "changed": False, "reason": str(exc)}
	# Intended: sidecar context without a request; the proposal row must be durable before the
	# provider is told it is pending, or an on-screen confirm could reference a rolled-back approval.
	frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	out["to_provider"].extend(_tool_result_frames(call_id, message))


def _tool_result_frames(call_id: str, message: dict) -> list[str]:
	item = {
		"type": "conversation.item.create",
		"item": {"type": "function_call_output", "call_id": call_id, "output": json.dumps(message)},
	}
	return [json.dumps(item), json.dumps({"type": "response.create"})]


def _state_for(event: Mapping, current: str | None) -> str | None:
	kind = event.get("type")
	if kind == "input_audio_buffer.speech_started":
		new = "interrupted" if current == "speaking" else "listening"
	elif kind in ("response.audio.delta", "response.output_audio.delta"):
		new = "speaking"
	elif kind in ("session.created", "session.updated", "response.done"):
		new = "listening"
	else:
		return None
	return None if new == current else new


# --- proposals ---------------------------------------------------------------


def _propose(record: dict, session_id: str, event: Mapping) -> dict[str, Any]:
	if not record["user"] or frappe.session.user != record["user"]:
		raise ContractError("voice actions require an authenticated session")
	call_id = event.get("call_id")
	if not isinstance(call_id, str) or not call_id.strip():
		raise ContractError("function call is missing call_id")
	if call_id in record["calls"]:
		return {**record["calls"][call_id], "replayed": True}
	_register_action_kinds()
	policy = _refresh_policy(record, session_id)
	kind = event.get("name")
	spec = action_registry.get(kind)
	allowed = policy["allowed_actions"]
	if kind not in allowed or spec.policy_capability not in allowed:
		raise ContractError("action is not enabled for DeskAI")
	context = record["context"]
	if context is None or context["docname"] is None:
		raise ContractError("no reviewed record context for this voice session")
	args = _call_arguments(event)
	# The record on screen is the only target. A model-supplied target is optional and, when present,
	# must agree with it; the tool schema does not ask for one.
	target = args.get("target", {"doctype": context["doctype"], "docname": context["docname"]})
	if (
		not isinstance(target, Mapping)
		or target.get("doctype") != context["doctype"]
		or target.get("docname") != context["docname"]
	):
		raise ContractError("action target does not match the record on screen")
	action = validate_action(
		{
			"version": VERSION,
			"kind": kind,
			"target": dict(target),
			"args": args["args"],
			"context_id": context["context_id"],
			"expected_revision": context["modified"],
			"idempotency_key": f"voice:{session_id}:{call_id}",
		}
	)
	approval_id = action_claims.issue_approval(action, policy_generation=int(policy["generation"]))
	result = {
		"version": VERSION,
		"session_id": session_id,
		"call_id": call_id,
		"approval_id": approval_id,
		"action": action,
		"requires_on_screen_confirmation": True,
	}
	record["approvals"].append(approval_id)
	record["calls"][call_id] = result
	_save(session_id, record)
	return result


def _call_arguments(event: Mapping) -> dict[str, Any]:
	raw = event.get("arguments")
	if not isinstance(raw, str) or len(raw) > MAX_ARGUMENTS:
		raise ContractError("function call arguments are missing or too large")
	try:
		args = json.loads(raw)
	except json.JSONDecodeError as exc:
		raise ContractError("function call arguments must be valid JSON") from exc
	if (
		not isinstance(args, dict)
		or set(args) not in ({"args"}, {"target", "args"})
		or not isinstance(args["args"], dict)
	):
		raise ContractError("function call arguments need args (and optionally the target on screen)")
	return args


# --- policy and revocation ---------------------------------------------------


def _read_policy() -> dict[str, Any]:
	settings = frappe.get_doc(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)
	payload = _settings_payload(settings)
	payload["generation"] = int(settings.policy_generation or 0)
	return payload


def _policy_generation() -> int:
	return int(_read_policy()["generation"])


def _refresh_policy(record: dict, session_id: str) -> dict[str, Any]:
	"""Reject when voice is off; revoke held approvals when the policy moved."""
	policy = _read_policy()
	if not policy["enabled"] or not policy["voice_enabled"]:
		_revoke(record)
		_save(session_id, record)
		raise ContractError("DeskAI voice is disabled")
	if policy["generation"] != record["generation"]:
		_revoke(record)
		record["generation"] = policy["generation"]
		_save(session_id, record)
	return policy


def _revoke(record: dict) -> None:
	"""Consume every still-pending approval so no confirmation route can claim it."""
	for approval_id in [*record["approvals"], *record.get("adopted", [])]:
		frappe.db.sql(
			f"update `tab{APPROVAL_DOCTYPE}` set status='Invalidated' where name=%s and status='Pending'",  # noqa: S608
			approval_id,
		)
	record["approvals"] = []
	record["calls"] = {}


def _end(record: dict, session_id: str) -> None:
	_revoke(record)
	record["ended"] = True
	_emit(record, session_id, "disconnected")


def _end_engine_session(record: dict, session_id: str) -> None:
	if not record["agent"]:
		return
	try:
		from huf.ai.voice.api import end_session

		end_session(record["agent"], session_id)
	except Exception:  # noqa: BLE001 - approvals are already revoked; engine stop is best effort
		frappe.log_error(title="DeskAI voice engine stop")


# --- realtime session configuration -----------------------------------------

ARG_HINTS = {
	"web_page_create": (
		"Create a Web Page from the Web Template on screen. args: title (string), route (lowercase, "
		"e.g. hello), published (boolean, default false), values (object mapping each template field "
		"name to the text to show, e.g. the heading)."
	),
	"desk_page_register": (
		"Register a Desk page for the module on screen. args: module, page_name, title, island, roles."
	),
	"report_builder_save": (
		"Save a Report Builder report. args: report_name, ref_doctype, fields, optional filters, "
		"order_by, page_length."
	),
	"studio_draft_text": ("Draft a text change in Studio. args: app_name, section_id, text_block_id, text."),
}
_STR = {"type": "string"}
ARG_SCHEMAS = {
	"web_page_create": {
		"type": "object",
		"properties": {
			"title": _STR,
			"route": _STR,
			"published": {"type": "boolean"},
			"values": {
				"type": "object",
				"description": 'Template field name to text, e.g. {"heading": "Hello"}.',
				"additionalProperties": _STR,
			},
		},
		"required": ["title", "route", "published", "values"],
	},
	"desk_page_register": {
		"type": "object",
		"properties": {
			"module": _STR,
			"page_name": _STR,
			"title": _STR,
			"island": _STR,
			"roles": {"type": "array", "items": _STR},
		},
		"required": ["module", "page_name", "title", "island", "roles"],
	},
	"report_builder_save": {
		"type": "object",
		"properties": {
			"report_name": _STR,
			"ref_doctype": _STR,
			"fields": {"type": "array", "items": _STR},
			"filters": {"type": "object"},
			"order_by": _STR,
			"page_length": {"type": "integer"},
		},
		"required": ["report_name", "ref_doctype", "fields"],
	},
}
INSTRUCTIONS = (
	"You are the voice assistant inside Frappe Desk. Keep replies short. You can only propose changes: "
	"call the matching function with an args object holding the values the user asked for; the target is always the record "
	"on screen. Nothing is applied until the user confirms on screen, so say that a proposal is ready "
	"for review rather than claiming the change is done."
)


def _register_action_kinds() -> None:
	"""Import the handler modules so their kinds are registered in this process.

	Kinds register when their module is imported. The Frappe web workers import them through the
	whitelisted routes; the standalone voice sidecar never does, so without this its registry holds
	only the two Studio kinds and every spoken action is rejected as unknown.
	"""
	from huf.ai.deskai import page_action_api, report_action_api, webpage_action_api  # noqa: F401


def realtime_session_config(session_id: str) -> dict[str, Any]:
	"""GA ``session.update`` payload for the provider: audio formats, transcription, VAD and tools.

	Tools are the registered action kinds that site policy currently allows. Declaring them lets the
	model call them; every call still becomes a proposal through ``relay_frame``.
	"""
	_register_action_kinds()
	record = _read(session_id)
	context = (record or {}).get("context") or {}
	tools: list[dict[str, Any]] = []
	try:
		allowed = _read_policy()["allowed_actions"]
	except Exception:  # noqa: BLE001 - voice must still connect without tools
		allowed = []
	for kind in sorted(action_registry.kinds()):
		spec = action_registry.get(kind)
		if kind not in allowed or spec.policy_capability not in allowed:
			continue
		tools.append(
			{
				"type": "function",
				"name": kind,
				"description": ARG_HINTS.get(kind, kind),
				"parameters": {
					"type": "object",
					"properties": {"args": ARG_SCHEMAS.get(kind, {"type": "object"})},
					"required": ["args"],
				},
			}
		)
	screen = (
		f" The record on screen is {context['doctype']} {context['docname']}."
		if context.get("docname")
		else ""
	)
	return {
		"type": "session.update",
		"session": {
			"type": "realtime",
			"output_modalities": ["audio"],
			"instructions": INSTRUCTIONS + screen,
			"audio": {
				"input": {
					"format": {"type": "audio/pcm", "rate": REALTIME_RATE},
					"transcription": {"model": "whisper-1"},
					"turn_detection": {"type": "server_vad"},
				},
				"output": {"format": {"type": "audio/pcm", "rate": REALTIME_RATE}, "voice": "alloy"},
			},
			"tools": tools,
			"tool_choice": "auto",
		},
	}


# --- state and storage -------------------------------------------------------


def _emit(record: dict, session_id: str, state: str, *, commit: bool = False) -> dict[str, Any]:
	if state not in VOICE_STATES:
		raise ContractError("voice event.state is unsupported")
	record["seq"] += 1
	record["state"] = state
	event = validate_voice_event(
		{"version": VERSION, "session_id": session_id, "sequence": record["seq"], "state": state}
	)
	_save(session_id, record)
	if commit:
		# Intended: relay frames run in the sidecar without a request, so state must be flushed here.
		frappe.db.commit()  # nosemgrep: huf-no-explicit-frappe-commit
	return {"type": STATE_FRAME, **event}


def _owned(session_id: str) -> dict[str, Any]:
	_require_id(session_id)
	user = getattr(getattr(frappe, "session", None), "user", None)
	if not user or user == "Guest":
		raise frappe.AuthenticationError("authentication is required")
	record = _read(session_id)
	if record is None or record["user"] != user or record["site"] != frappe.local.site:
		raise frappe.PermissionError("voice session is not available to this user")
	return record


def _require_id(session_id: Any) -> None:
	if not isinstance(session_id, str) or not session_id.strip():
		raise ContractError("session_id must be a non-empty string")


def _cache_get(key: str) -> Any:
	"""Read a cache key bypassing ``frappe.local.cache``.

	``get_value`` memoises every read (even a miss) in the per-context local cache. The sidecar keeps one
	frappe context for the whole call, so without this it would never see what the web workers write
	(the reported screen context, adopted approvals).
	"""
	cache = frappe.cache()
	local = getattr(getattr(frappe, "local", None), "cache", None)
	if isinstance(local, dict) and hasattr(cache, "make_key"):
		local.pop(cache.make_key(key), None)
	return cache.get_value(key)


def _read(session_id: str) -> dict[str, Any] | None:
	record = _cache_get(SESSION_KEY + session_id)
	if record is not None:
		record["context"] = _cache_get(CONTEXT_KEY + session_id)
		record["adopted"] = _cache_get(ADOPTED_KEY + session_id) or []
	return record


def _save(session_id: str, record: dict) -> None:
	frappe.cache().set_value(
		SESSION_KEY + session_id, {**record, "context": None, "adopted": []}, expires_in_sec=SESSION_TTL
	)
