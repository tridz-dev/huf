"""Run one agent turn through the run owner's connector."""

from __future__ import annotations

import time
import uuid

import frappe
from frappe.utils import now_datetime

from huf.ai.subscription import session_binding, streaming, telemetry
from huf.ai.subscription.brain import broker
from huf.ai.subscription.brain.context import ContextRefused, acting_as, build_instructions, build_knowledge
from huf.ai.subscription.brain.types import BrainTurnRequest
from huf.ai.subscription.errors import SubscriptionErrorCode
from huf.ai.subscription.types import SubscriptionTurnResult

DEFAULT_TIMEOUT_SECONDS = 300
# The drainer job is killed after 600 s, so the whole wait has to end before that.
MAX_TIMEOUT_SECONDS = 500
QUEUE_GRACE_SECONDS = 60
BEAT_TIMEOUT_SECONDS = 30
WAIT_POLL_SECONDS = 0.25

NOT_OWNER_MESSAGE = (
	"Only the person who started this conversation can continue it with a connected computer. "
	"Start a new conversation instead."
)
OFFLINE_MESSAGE = (
	"No Claude connector is online for your account. Run `huf connect claude` on your computer, then try again."
)
LOST_MESSAGE = "The Claude connector stopped responding before it finished this turn. Please try again."
TIMEOUT_MESSAGE = "Claude did not finish this turn in time."
SIGN_IN_MESSAGE = (
	"Claude on your computer is not signed in with a Claude subscription. "
	"Run `claude auth login` there, then try again."
)
SESSION_LOST_MESSAGE = (
	"This conversation's Claude session is not on the connected computer. Start a new conversation to continue."
)

_CODE_MESSAGES = {
	SubscriptionErrorCode.AUTH_REQUIRED.value: SIGN_IN_MESSAGE,
	SubscriptionErrorCode.SESSION_NOT_FOUND.value: SESSION_LOST_MESSAGE,
	SubscriptionErrorCode.CLI_PROCESS_TIMEOUT.value: TIMEOUT_MESSAGE,
}


class BrainTurnFailed(Exception):
	"""The turn produced no answer; the message is safe to show the user."""


class BrainTurnCancelled(Exception):
	"""The user stopped the run."""


def execute_brain_turn(
	agent_doc, run_doc, conversation, provider_doc, runtime, prompt, files=None, model_override=None
) -> dict:
	from huf.ai.run_control import CANCELLED_BY_USER

	try:
		result, session_id, is_new = _run(
			agent_doc, run_doc, conversation, runtime, prompt, files, model_override
		)
	except BrainTurnCancelled:
		return _finish_failed(run_doc, conversation, CANCELLED_BY_USER)
	except (BrainTurnFailed, ContextRefused) as exc:
		return _finish_failed(run_doc, conversation, str(exc))
	return _finish_success(agent_doc, run_doc, conversation, provider_doc, runtime, result, session_id, is_new)


def _run_owner(run_doc) -> str:
	return getattr(run_doc, "owner", None) or frappe.session.user


def _run(agent_doc, run_doc, conversation, runtime, prompt, files, model_override):
	owner = _run_owner(run_doc)
	if owner == "Guest":
		raise BrainTurnFailed("Guests cannot use a Claude connector.")
	# The Claude session is on the conversation owner's computer: anyone else's connector would report it
	# missing, which would end the conversation for its owner.
	if getattr(conversation, "owner", None) != owner:
		raise BrainTurnFailed(NOT_OWNER_MESSAGE)
	if files:
		raise BrainTurnFailed("Files are not supported by the Claude connector yet.")
	if not broker.is_online(owner):
		raise BrainTurnFailed(OFFLINE_MESSAGE)

	session_id, resume = _resolve_session(conversation, runtime, model_override or agent_doc.model)
	with acting_as(owner):
		instructions = build_instructions(agent_doc)
		knowledge = build_knowledge(agent_doc, prompt)

	timeout = min(int(getattr(runtime, "timeout_seconds", None) or DEFAULT_TIMEOUT_SECONDS), MAX_TIMEOUT_SECONDS)
	deadline = time.time() + timeout + QUEUE_GRACE_SECONDS
	request = BrainTurnRequest(
		run_id=run_doc.name,
		conversation_id=conversation.name,
		prompt=prompt,
		instructions=instructions,
		knowledge=knowledge,
		session_id=session_id,
		resume=resume,
		model=model_override,
		timeout_seconds=timeout,
	)
	frappe.db.commit()  # nosemgrep: justified, no transaction may stay open while waiting for the connector
	turn_id = broker.enqueue(owner, request, deadline)
	result = _wait(turn_id, owner, run_doc.name, deadline)

	if result.get("status") != "success":
		code = result.get("error_code")
		if code == SubscriptionErrorCode.SESSION_NOT_FOUND.value and resume:
			frappe.db.set_value(
				"Agent Conversation",
				conversation.name,
				session_binding.binding_for_missing_session(),
				update_modified=False,
			)
		raise BrainTurnFailed(
			_CODE_MESSAGES.get(code)
			or streaming._sanitize_error_message(result.get("error") or "Claude could not answer this turn.")
		)
	return result, session_id, not resume


def _resolve_session(conversation, runtime, model) -> tuple[str, bool]:
	"""Return ``(session id, resume)``. A new id is only bound to the conversation once a turn succeeds."""
	decision = session_binding.resolve_binding_for_turn(
		{
			"subscription_provider_session_id": conversation.subscription_provider_session_id,
			"subscription_provider_session_status": conversation.subscription_provider_session_status,
			"subscription_runtime": conversation.subscription_runtime,
			"model_name": model,
		},
		runtime.name,
		model,
	)
	if decision.action == session_binding.ACTION_REFUSE_MISMATCH:
		raise BrainTurnFailed(decision.reason)
	if decision.action == session_binding.ACTION_RESUME_EXISTING:
		return decision.provider_session_id, True
	return str(uuid.uuid4()), False


def _wait(turn_id: str, user: str, run_id: str, deadline: float) -> dict:
	from huf.ai.run_control import is_run_cancelled

	while True:
		turn = broker.read(turn_id)
		if turn["state"] == "done":
			return turn["result"]
		if turn["state"] not in ("queued", "claimed"):
			raise BrainTurnFailed(LOST_MESSAGE)

		now = time.time()
		if is_run_cancelled(run_id):
			broker.abort(turn_id, "cancelled")
			raise BrainTurnCancelled()
		reason = None
		if now >= deadline:
			reason = TIMEOUT_MESSAGE
		elif turn["state"] == "claimed" and now - (turn["beat"] or 0) > BEAT_TIMEOUT_SECONDS:
			reason = LOST_MESSAGE
		elif turn["state"] == "queued" and not broker.is_online(user):
			reason = OFFLINE_MESSAGE
		# A result may land just before the abort: only give up if the abort took effect.
		if reason and broker.abort(turn_id, "expired") != "done":
			raise BrainTurnFailed(reason)
		time.sleep(WAIT_POLL_SECONDS)


def _usage(raw) -> dict:
	"""Provider token counts under the names the telemetry mapper reads."""
	raw = raw if isinstance(raw, dict) else {}
	names = {
		"input_tokens": "input_tokens",
		"output_tokens": "output_tokens",
		"cache_read_input_tokens": "cached_tokens",
		"cache_creation_input_tokens": "cache_creation_tokens",
	}
	usage = {ours: raw[theirs] for theirs, ours in names.items() if type(raw.get(theirs)) is int and raw[theirs] >= 0}
	if usage:
		usage["total_tokens"] = sum(usage.values())
	return usage


def _publish(result: SubscriptionTurnResult, run_doc, conversation) -> None:
	"""Tell the run owner: the worker's own user may be someone else."""
	owner = _run_owner(run_doc)
	for event in streaming.map_turn_result_to_realtime_events(result, run_doc.name, conversation.name):
		frappe.publish_realtime(event=f"conversation:{conversation.name}", message=event, user=owner)


def _finish_failed(run_doc, conversation, reason: str) -> dict:
	from huf.ai.agent.integration import _guarded_finish_started_run

	_guarded_finish_started_run(
		run_doc.name, "Failed", response=reason, error_message=reason, end_time=now_datetime()
	)
	frappe.db.commit()  # nosemgrep: justified, the failure must be stored before clients are told
	_publish(
		SubscriptionTurnResult(status="error", final_text=reason, provider_session_id=None), run_doc, conversation
	)
	return {"success": False, "response": reason, "agent_run_id": run_doc.name, "status": "Failed"}


def _finish_success(agent_doc, run_doc, conversation, provider_doc, runtime, raw, session_id, is_new) -> dict:
	from huf.ai.agent.integration import _guarded_finish_started_run
	from huf.ai.conversation_manager import ConversationManager

	result = SubscriptionTurnResult(
		status="success",
		final_text=raw.get("text") or "",
		provider_session_id=session_id,
		usage=_usage(raw.get("usage")),
	)
	fields = telemetry.map_turn_result_to_agent_run_fields(result, runtime.name)
	if is_new:
		frappe.db.set_value(
			"Agent Conversation",
			conversation.name,
			session_binding.binding_for_new_session(session_id, runtime.name),
			update_modified=False,
		)
	stored = _guarded_finish_started_run(
		run_doc.name, "Success", **fields, response=result.final_text, end_time=now_datetime()
	)
	if not stored:
		frappe.db.commit()  # nosemgrep: justified, keep the session binding of a run ended elsewhere
		return {"success": False, "response": None, "agent_run_id": run_doc.name, "status": "Failed"}

	ConversationManager(agent_name=agent_doc.name).add_message(
		conversation,
		role="agent",
		content=result.final_text,
		provider=provider_doc.name,
		model=agent_doc.model,
		agent=agent_doc.name,
		run_name=run_doc.name,
	)
	frappe.db.commit()  # nosemgrep: justified, the answer must be stored before clients are told
	_publish(result, run_doc, conversation)
	return {"success": True, "response": result.final_text, "agent_run_id": run_doc.name, "status": "Success"}
