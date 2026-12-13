"""Request-parameter gates for the SSE chat endpoint (``/huf/stream``)."""

from __future__ import annotations

import frappe

from huf.ai.agent.chat_guards import model_override, regenerate
from huf.ai.agent.chat_guards.tools_toggle import parse_stream_tools_enabled


def read_request(get_param, body):
	"""``(regenerate, prompt, tools_enabled)`` of an SSE request.

	A regenerate request needs no prompt (the stored user message is replayed). ``tools_enabled=0/false``
	starts a NEW conversation with tools off; absent or empty means on. Read raw because ``get_param`` drops 0.
	"""
	is_regenerate = regenerate.is_truthy(get_param("regenerate", False))
	prompt = get_param("prompt") or get_param("message", "")
	tools_on = parse_stream_tools_enabled(
		frappe.form_dict.get("tools_enabled"), body.get("tools_enabled"), bool(get_param("create_new", False))
	)
	return is_regenerate, prompt or ("(regenerate)" if is_regenerate else prompt), tools_on


def checked_model_override(agent_doc, provider, model, get_param):
	"""``(provider, model, denied)`` under the REST rule (B-15).

	Guests never override; a model equal to the agent's (or the one inherited by the caller's own
	conversation) is not an override.
	"""
	if frappe.session.user == "Guest":
		return None, None, False
	conversation_id = None if get_param("create_new") else (get_param("conversation_id") or get_param("conversation"))
	return provider, model, model_override.stream_override_denied(agent_doc, provider, model, conversation_id)


def regenerate_turn(conversation_id, client_safe_error):
	"""``(prompt, error)``: validate and apply a regenerate of the conversation's last user message."""
	if not conversation_id:
		return None, "Regenerate needs an existing conversation"
	try:
		turn = regenerate.prepare_regenerate(conversation_id)
	except (frappe.ValidationError, frappe.PermissionError, frappe.DoesNotExistError) as e:
		return None, client_safe_error(e)
	regenerate.apply_regenerate(turn)
	return turn.prompt, None
