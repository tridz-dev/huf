"""Decision Runtime hooks for agent runs: Context Relevance, Input/Output Guardrail and Verification.

Every entry point honours the kill switch (``Agent Settings.decision_runtime_enabled``): while it is off
each function returns its input unchanged and performs no reads of tool exchanges, no decision calls and
no writes. A guardrail "safe" verdict never widens a permission or capability check; it can only turn an
allowed run into a blocked one.
"""

import frappe
from frappe import _
from frappe.utils import now_datetime

from huf.ai.transaction import safe_commit


def _enabled() -> bool:
	from huf.ai.decision.service import is_runtime_enabled

	return is_runtime_enabled()


def _origin(agent_name, run_name, conversation_name):
	from huf.ai.decision.types import DecisionOrigin

	return DecisionOrigin(
		origin_type="Agent Run",
		agent=agent_name,
		agent_run=run_name,
		conversation=conversation_name,
		owner_user=frappe.session.user,
	)


def compact_history(agent_doc, conversation_name: str, history: list, *, agent_name: str, agent_run: str | None) -> list:
	"""Context Relevance: drop confidently-irrelevant, completed, old tool exchanges (Enforce only).

	Off / no binding / Shadow / any decision failure returns ``history`` unchanged. Never raises.
	"""
	try:
		if not _enabled():
			return history
		from huf.ai.conversation.tool_exchanges import get_tool_exchange_candidates
		from huf.ai.decision.context_relevance import compact_context

		candidates = get_tool_exchange_candidates(conversation_name, history)
		if not candidates:
			return history
		kept_ids, _call = compact_context(agent_doc, candidates, _origin(agent_name, agent_run, conversation_name))
		if len(kept_ids) == len(candidates):
			return history
		kept = set(kept_ids)
		drop = set()
		for candidate in candidates:
			if candidate["id"] not in kept:
				drop.update(range(candidate["start"], candidate["end"] + 1))
		return [m for i, m in enumerate(history) if i not in drop] if drop else history
	except Exception:
		frappe.log_error(title="context_relevance:compact_history", message=frappe.get_traceback())
		return history


def input_blocked_message(agent_doc, prompt, *, agent_name: str, run_doc, conversation) -> str | None:
	"""Input Guardrail on the raw user prompt. Returns the message to show when blocked, else ``None``.

	Internal silent triggers are not user text and are skipped.
	"""
	if not prompt or str(prompt).startswith("[SILENT_TRIGGER]") or not _enabled():
		return None
	from huf.ai.decision.guardrails import check_input_guardrail

	verdict = check_input_guardrail(
		agent_doc,
		prompt,
		_origin(agent_name, run_doc.name, conversation.name),
		conversation_id=conversation.name,
		agent_run_id=run_doc.name,
	)
	if verdict.action != "block":
		return None
	return verdict.message or _("Your message could not be processed.")


def _persist_blocked(conv_manager, conversation, run_doc, message, provider, model, agent_name, extra: dict):
	agent_message = conv_manager.add_message(conversation, "agent", message, provider, model, agent_name, run_doc.name)
	frappe.db.set_value(
		"Agent Run",
		run_doc.name,
		{"status": "Success", "response": message, "end_time": now_datetime(), **extra},
		update_modified=True,
	)
	return agent_message


def finish_blocked_run_sync(conv_manager, conversation, run_doc, message, *, prompt, provider, model, agent_name):
	"""Persist a guardrail-blocked synchronous run and build its result dict."""
	from huf.ai.agent import integration

	agent_message = _persist_blocked(
		conv_manager, conversation, run_doc, message, provider, model, agent_name,
		{"prompt": prompt, "model": model, "provider": provider},
	)
	integration._emit_run_lifecycle_event(
		run_doc, conversation, "success",
		{"response": message, "agent_message_id": getattr(agent_message, "name", None)},
	)
	safe_commit()
	return {
		"success": True,
		"response": message,
		"client_side_tool_calls": [],
		"structured": None,
		"provider": provider,
		"agent_run_id": run_doc.name,
		"conversation_id": conversation.name,
		"session_id": conv_manager.session_id,
		"guardrail_blocked": True,
	}


def finish_blocked_run_stream(conv_manager, conversation, run_doc, message, *, provider, model, agent_name) -> dict:
	"""Persist a guardrail-blocked streaming run and build its final "complete" frame."""
	agent_message = _persist_blocked(conv_manager, conversation, run_doc, message, provider, model, agent_name, {})
	safe_commit()
	return {
		"type": "complete",
		"success": True,
		"response": message,
		"full_response": message,
		"agent_run_id": run_doc.name,
		"conversation_id": conversation.name,
		"agent_message_id": getattr(agent_message, "name", None),
		"session_id": conv_manager.session_id,
		"provider": provider,
		"guardrail_blocked": True,
	}


def guard_output(agent_doc, text, *, agent_name: str, run_doc, conversation):
	"""Output Guardrail then Output Verification on the final output; returns the text to persist/return.

	A block substitutes a safe message; usage accounting still reflects the real provider call. For
	streaming, deltas already sent cannot be retracted; only the persisted record and final frame change.
	"""
	if not _enabled():
		return text
	from huf.ai.decision.guardrails import check_output_guardrail, check_output_verification

	origin = _origin(agent_name, run_doc.name, conversation.name)
	kwargs = {"conversation_id": conversation.name, "agent_run_id": run_doc.name}
	verdict = check_output_guardrail(agent_doc, text, origin, **kwargs)
	if verdict.action != "block":
		verdict = check_output_verification(agent_doc, text, origin, **kwargs)
	if verdict.action == "block":
		return verdict.message or _("This response could not be delivered.")
	return text
